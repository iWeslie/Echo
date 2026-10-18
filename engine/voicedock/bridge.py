"""Separate optional LAN listener; the local administrative API is never exposed."""

import contextlib
import os
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from .server import Events, authorize, tts_session, converse_session, asr_session

robot_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@robot_app.websocket("/robot/v1")
async def robot(ws: WebSocket):
    token = os.environ.get("VOICEDOCK_ROBOT_TOKEN", "")
    if len(token) < 24:
        await ws.close(code=4403)
        return
    if not await authorize(ws, token):
        return
    events = Events(ws)
    transport = ws
    mac = None
    try:
        start = await ws.receive_json()
        encoding = start.get("format", "pcm_s16le")
        if encoding == "opus":
            from .opus import OpusSocket
            transport = OpusSocket(ws)
            events = Events(transport)
            start = dict(start, format="pcm_s16le")
        elif encoding != "pcm_s16le":
            raise ValueError("桥接支持 PCM16 或 Opus")
        play_on = start.get("play_on", "mac")
        if play_on not in ["mac", "robot"]: raise ValueError("播放位置需为 mac 或 robot")
        if play_on == "mac" and start.get("mode", "say") != "listen":
            from .playback import MacAudioSocket
            mac = MacAudioSocket(transport, start.get("mode", "say"))
            await mac.begin(start)
            transport = mac
            events = Events(transport)
        if start.get("mode") == "listen":
            await asr_session(transport, events, start)
        elif start.get("mode", "say") == "say":
            await tts_session(transport, events, start)
        else:
            await converse_session(transport, events, start)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await events.error(e)
    finally:
        if mac is not None:
            await mac.end()
        elif transport is not ws:
            transport.close_codec()
        with contextlib.suppress(Exception):
            await ws.close()
