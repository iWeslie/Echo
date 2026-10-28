"""Async client: PCM16 chunks are yielded immediately, never buffered until completion."""

import asyncio
import contextlib
import json
import httpx
from websockets.asyncio.client import connect


class VoiceDockError(RuntimeError):
    pass


class VoiceDock:
    def __init__(self, base_url, token, voice_id=None, on_event=None, robot=False, audio_format="pcm_s16le", play_on=None):
        if audio_format not in ["pcm_s16le", "opus"] or (audio_format == "opus" and not robot):
            raise ValueError("Opus is supported by the robot bridge; use PCM16 for the local API")
        self.play_on = play_on or ("mac" if robot else "robot")
        if self.play_on not in ["mac", "robot"]: raise ValueError("play_on must be mac or robot")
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

    async def say(self, text, voice_id=None, *, reference_index=0, speed=1.0, breeze=None):
        async def phrases():
            yield text

        return b"".join([chunk async for chunk in self.stream_say(phrases(), voice_id,
            reference_index=reference_index, speed=speed, breeze=breeze)])

    async def prepare_voice(self, voice_id=None, reference_index=0, preview_text="", *, breeze=None):
        """Prepare voice/optional known text, without generating an utterance."""
        if not isinstance(preview_text, str) or len(preview_text) > 4000:
            raise ValueError("preview_text must be a string of at most 4000 characters")
        payload = dict(voice_id=voice_id or self.voice_id, reference_index=reference_index,
                       preview_text=preview_text)
        if breeze is not None:
            payload['breeze'] = dict(breeze)
        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post(self.base + "/v1/tts/prepare",
                headers={"Authorization": f"Bearer {self.token}"},
                json=payload)
            response.raise_for_status()
            return response.json()

    async def stream_say(self, text_iter, voice_id=None, *, reference_index=0, speed=1.0, breeze=None):
        # Retry connections only before any data is sent. Replaying spoken text after a reconnect duplicates speech.
        ws = await self._open_connection("/robot/v1" if self.robot else "/v1/tts/stream")
        decoder = self._codec(24000)
        try:
            payload = dict(
                        type="start",
                        mode="say",
                        voice_id=voice_id or self.voice_id,
                        sample_rate=24000,
                        format=self.audio_format,
                        play_on=self.play_on,
                        reference_index=reference_index,
                        speed=speed,
                    )
            if breeze is not None:
                payload['breeze'] = dict(breeze)
            await ws.send(json.dumps(payload))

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

    async def converse(self, user_text_iter, voice_id=None, *, reference_index=0, speed=1.0, breeze=None):
        async with self._session(
            "/robot/v1" if self.robot else "/v1/converse"
        ) as ws:
            payload = dict(
                        type="start",
                        mode="converse",
                        play_on=self.play_on,
                        voice_id=voice_id or self.voice_id,
                        format=self.audio_format,
                        reference_index=reference_index,
                        speed=speed,
                    )
            if breeze is not None:
                payload['breeze'] = dict(breeze)
            await ws.send(json.dumps(payload))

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
            receiver = None
            finished_turn = False
            try:
                while True:
                    # A finite microphone iterator can finish just after turn_done.
                    # Watch both tasks so no additional server event is needed to exit.
                    if finished_turn and sender.done():
                        await sender
                        break
                    if receiver is None:
                        receiver = asyncio.create_task(ws.recv())
                    watchers = [receiver] + ([] if sender.done() else [sender])
                    done, _ = await asyncio.wait(watchers, return_when=asyncio.FIRST_COMPLETED)
                    if sender in done:
                        await sender
                    if receiver not in done:
                        continue
                    message = receiver.result()
                    receiver = None
                    if isinstance(message, bytes):
                        yield decoder.process(message) if decoder else message
                    else:
                        event = json.loads(message)
                        await self._event(event)
                        if event.get("type") == "user_final":
                            finished_turn = False
                        elif event.get("type") == "turn_done":
                            finished_turn = True
                        yield event
            finally:
                sender.cancel()
                if receiver is not None:
                    receiver.cancel()
                await asyncio.gather(sender, *([receiver] if receiver is not None else []), return_exceptions=True)
                if encoder: encoder.close()
                if decoder: decoder.close()
