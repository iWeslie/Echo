"""Continuous local microphone routing, pre-roll and Silero barge-in detection."""

import asyncio
import time
from collections import deque
import numpy as np
from .asr import StreamingVAD, session


class AudioInput:
    def __init__(self, events, on_text, on_interrupt, config, context=None):
        self.events, self.on_text, self.on_interrupt = events, on_text, on_interrupt
        self.config, self.context = config, context or {}
        self.vad = None
        self.ring = deque(maxlen=15)  # 300 ms at the negotiated 20 ms frame size.
        self.queue = None
        self.task = None
        self.interrupted = False
        self.last_voice_ms = time.monotonic()*1000

    async def feed(self, frame):
        if len(frame) != 640:
            raise ValueError("对话音频需要 20ms / 640 字节的 16kHz PCM16 帧")
        if self.vad is None:
            self.vad = await asyncio.to_thread(StreamingVAD)
        audio = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768
        probability = self.vad.feed(audio)
        if probability >= 0.5: self.last_voice_ms = time.monotonic()*1000
        self.ring.append(frame)
        if self.task and self.task.done():
            await self.task
            self.task, self.queue = None, None
            self.vad.seen_speech = False
            self.interrupted = False
        if self.vad.barge_in and not self.interrupted:
            self.interrupted = True
            await self.on_interrupt()
        if self.queue is None and probability >= 0.5:
            self.queue = asyncio.Queue(maxsize=64)
            for packet in self.ring:
                self.queue.put_nowait(dict(bytes=packet))
            self.task = asyncio.create_task(self.recognize(self.queue))
        elif self.queue:
            put = asyncio.create_task(self.queue.put(dict(bytes=frame)))
            done, _ = await asyncio.wait([put,self.task], return_when=asyncio.FIRST_COMPLETED)
            if self.task in done and not put.done():
                put.cancel()
                await asyncio.gather(put,return_exceptions=True)

    async def recognize(self, queue):
        owner = self

        class Socket:
            async def receive(self):
                return await queue.get()

        class Output:
            async def send(self, kind, **values):
                if kind == "final" and values.get("text"):
                    await owner.on_text(values["text"], dict(user_end=owner.last_voice_ms, asr_final=time.monotonic()*1000))
                elif kind == "partial":
                    await owner.events.send("user_partial", **values)

        await session(Socket(), Output(), dict(
            sample_rate=16000, format="pcm_s16le", two_pass=False,
            auto_endpoint=True, context=self.context,
        ), {**self.config, "history_enabled": False, "cleanup_enabled": False})

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
