"""Async client: PCM16 chunks are yielded immediately, never buffered until completion."""

import asyncio
import json
import httpx
from websockets.asyncio.client import connect


class VoiceDockError(RuntimeError):
    pass


class VoiceDock:
    def __init__(self, base_url, token, voice_id=None, on_event=None, robot=False):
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
        for attempt in range(3):
            try:
                ws = await self._connection(
                    "/robot/v1" if self.robot else "/v1/tts/stream"
                )
                break
            except OSError:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.25 * 2**attempt)
        try:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="say",
                        voice_id=voice_id or self.voice_id,
                        sample_rate=24000,
                        format="pcm_s16le",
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
                        yield message
                    else:
                        event = json.loads(message)
                        await self._event(event)
                        if event.get("type") in ["done", "cancelled"]:
                            break
                await sender
            finally:
                sender.cancel()
        finally:
            await ws.close()

    async def listen(self, audio_iter, context=None):
        async with self._connection(
            "/robot/v1" if self.robot else "/v1/asr/stream"
        ) as ws:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="listen",
                        sample_rate=16000,
                        format="pcm_s16le",
                        context=context or {},
                        two_pass=True,
                    )
                )
            )

            async def send():
                async for frame in audio_iter:
                    await ws.send(frame)
                await ws.send(json.dumps(dict(type="stop")))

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
        async with self._connection(
            "/robot/v1" if self.robot else "/v1/converse"
        ) as ws:
            await ws.send(
                json.dumps(
                    dict(
                        type="start",
                        mode="converse",
                        voice_id=voice_id or self.voice_id,
                        format="pcm_s16le",
                    )
                )
            )

            async def send():
                async for text in user_text_iter:
                    await ws.send(json.dumps(dict(type="user_text", text=text)))

            sender = asyncio.create_task(send())
            try:
                async for message in ws:
                    if isinstance(message, bytes):
                        yield message
                    else:
                        event = json.loads(message)
                        await self._event(event)
                        yield event
                        if event.get("type") == "turn_done" and sender.done():
                            break
            finally:
                sender.cancel()
