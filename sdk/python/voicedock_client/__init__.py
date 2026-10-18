"""Async client: PCM16 chunks are yielded immediately, never buffered until completion."""

import asyncio
import contextlib
import json
import httpx
from websockets.asyncio.client import connect


class VoiceDockError(RuntimeError):
    pass


class VoiceDock:
    def __init__(self, base_url, token, voice_id=None, on_event=None, robot=False, audio_format=self.audio_format):
        if audio_format not in ["pcm_s16le", "opus"] or (audio_format == "opus" and not robot):
            raise ValueError("Opus is supported by the robot bridge; use PCM16 for the local API")
        self.audio_format = audio_format
        self.base = base_url.rstrip("/")
        self.token = token
        self.voice_id = voice_id
        self.on_event = on_event
        self.robot = robot

    def _connection(self, path):
        return connect(
            self.base.replace("http://", "ws://").replace("https://", "wss://") + path,
            additional_headers={"Authorization": f"Bearer {self.token}"},
            max_size=4 * 1024 * 1024,
        )

    async def _open_connection(self, path):
        for attempt in range(3):
            try:
                return await self._connection(path)
            except OSError:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.25 * 2**attempt)

    @contextlib.asynccontextmanager
    async def _session(self, path):
        ws = await self._open_connection(path)
        try:
            yield ws
        finally:
            await ws.close()

    def _codec(self, rate, encode=False):
        if self.audio_format == "opus":
            from .opus import OpusCodec
            return OpusCodec(rate, encode=encode)
        return None

    async def _event(self, event):
        if event.get("type") == "error":
            raise VoiceDockError(event.get("message", "Engine error"))
        if self.on_event:
            result = self.on_event(event)
            if asyncio.iscoroutine(result):
                await result

    async def health(self):
        async with httpx.AsyncClient() as client:
            r = await client.get(
                self.base + "/v1/health",
                headers={"Authorization": f"Bearer {self.token}"},
            )
            r.raise_for_status()
            return r.json()

    async def say(self, text, voice_id=None):
        async def phrases():
            yield text

        return b"".join([chunk async for chunk in self.stream_say(phrases(), voice_id)])

    async def stream_say(self, text_iter, voice_id=None):
        # Retry connections only before any data is sent. Replaying spoken text after a reconnect duplicates speech.
        ws = await self._open_connection("/robot/v1" if self.robot else "/v1/tts/stream")
        decoder = self._codec(24000)
        try:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="say",
                        voice_id=voice_id or self.voice_id,
                        sample_rate=24000,
                        format=self.audio_format,
                        play_on="robot",
                    )
                )
            )

            async def send():
                async for text in text_iter:
                    await ws.send(json.dumps(dict(type="text", delta=text)))
                await ws.send(json.dumps(dict(type="end")))

            sender = asyncio.create_task(send())
            try:
                async for message in ws:
                    if isinstance(message, bytes):
                        yield decoder.process(message) if decoder else message
                    else:
                        event = json.loads(message)
                        await self._event(event)
                        if event.get("type") in ["done", "cancelled"]:
                            break
                await sender
            finally:
                sender.cancel()
        finally:
            if decoder: decoder.close()
            await ws.close()

    async def listen(self, audio_iter, context=None):
        async with self._session(
            "/robot/v1" if self.robot else "/v1/asr/stream"
        ) as ws:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="listen",
                        sample_rate=16000,
                        format=self.audio_format,
                        context=context or {},
                        two_pass=True,
                    )
                )
            )

            async def send():
                encoder = self._codec(16000, encode=True)
                pending = bytearray()
                try:
                    async for frame in audio_iter:
                        if encoder:
                            pending.extend(frame)
                            while len(pending) >= 640:
                                await ws.send(encoder.process(bytes(pending[:640])))
                                del pending[:640]
                        else:
                            await ws.send(frame)
                    if encoder and pending:
                        await ws.send(encoder.process(bytes(pending).ljust(640,b"\0")))
                    await ws.send(json.dumps(dict(type="stop")))
                finally:
                    if encoder: encoder.close()

            sender = asyncio.create_task(send())
            try:
                async for message in ws:
                    if not isinstance(message, str):
                        continue
                    event = json.loads(message)
                    await self._event(event)
                    yield event
                    if event.get("type") == "final":
                        break
                await sender
            finally:
                sender.cancel()

    async def converse(self, user_text_iter, voice_id=None):
        async with self._session(
            "/robot/v1" if self.robot else "/v1/converse"
        ) as ws:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="converse",
                        voice_id=voice_id or self.voice_id,
                        format=self.audio_format,
                    )
                )
            )

            encoder = self._codec(16000, encode=True)
            decoder = self._codec(24000)

            async def send():
                pending = bytearray()
                async for item in user_text_iter:
                    if isinstance(item, bytes):
                        pending.extend(item)
                        while len(pending) >= 640:
                            frame = bytes(pending[:640]); del pending[:640]
                            await ws.send(encoder.process(frame) if encoder else frame)
                    elif isinstance(item, dict):
                        await ws.send(json.dumps(item))
                    else:
                        await ws.send(json.dumps(dict(type="user_text", text=item)))
                if pending:
                    frame = bytes(pending).ljust(640, b"\0")
                    await ws.send(encoder.process(frame) if encoder else frame)

            sender = asyncio.create_task(send())
            try:
                async for message in ws:
                    if isinstance(message, bytes):
                        yield decoder.process(message) if decoder else message
                    else:
                        event = json.loads(message)
                        await self._event(event)
                        yield event
                        if event.get("type") == "turn_done" and sender.done():
                            break
            finally:
                sender.cancel()
                if encoder: encoder.close()
                if decoder: decoder.close()
