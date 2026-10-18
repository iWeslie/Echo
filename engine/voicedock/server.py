"""Authenticated loopback HTTP/WebSocket API, shared by the app and robot SDK."""

import asyncio
import contextlib
import hmac
import json
import os
import secrets
import threading
import time
import zipfile
from pathlib import Path
import httpx
import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from . import store, studio
from .models import models, compute, EXECUTOR, INTERACTIVE
from .text import SentenceSplitter, StablePrefix, clean_text

TOKEN = os.environ.get("VOICEDOCK_TOKEN") or secrets.token_urlsafe(32)
CONFIG = dict(
    claude_model="claude-haiku-5-5",
    system_prompt="你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。",
    history_enabled=True,
    context_chars=300,
)
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY", "")


@contextlib.asynccontextmanager
async def lifespan(application):
    task = asyncio.create_task(maintenance())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="VoiceDock Engine", version="1.0.0", lifespan=lifespan)
ROBOT = {"server": None, "task": None, "port": 0}


@app.middleware("http")
async def authentication(request: Request, call_next):
    from starlette.responses import JSONResponse

    if not hmac.compare_digest(
        request.headers.get("authorization", ""), f"Bearer {TOKEN}"
    ):
        return JSONResponse(
            dict(code="UNAUTHORIZED", message="需要本地引擎凭据"), status_code=401
        )
    try:
        return await call_next(request)
    except (ValueError, FileNotFoundError) as e:
        return JSONResponse(
            dict(code="INVALID_REQUEST", message=str(e)), status_code=400
        )


@app.exception_handler(ValueError)
async def invalid(request, exc):
    from starlette.responses import JSONResponse

    return JSONResponse(dict(code="INVALID_REQUEST", message=str(exc)), status_code=400)


@app.get("/v1/health")
def health():
    import resource

    return dict(
        status="ok",
        version="0.1.0",
        contract_version="1.0.0",
        models=models.catalog(),
        memory_mb=round(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576, 1
        ),
        data_root=str(store.ROOT),
        capabilities=dict(
            asr="rolling-window",
            tts="mlx-qwen3",
            studio="optional-backends",
            training="requires-remote-cuda",
        ),
    )


@app.get("/v1/models")
def model_list():
    return models.catalog()


@app.post("/v1/models/{mid}/{action}")
async def model_action(mid: str, action: str):
    if mid not in [m["id"] for m in models.catalog()] or action not in [
        "download",
        "load",
        "unload",
    ]:
        raise HTTPException(404)
    jid, work = studio.start_job("model", lambda jid: model_work(mid, action, jid))
    asyncio.get_running_loop().run_in_executor(EXECUTOR, work)
    return studio.JOBS[jid]


def model_work(mid, action, jid):
    getattr(models, action)(mid)
    if action == "load" and models.entry(mid)["role"] == "asr":
        models.transcribe(np.zeros(16000, dtype=np.float32))
    studio.JOBS[jid].update(state="done", progress=1, message="已完成")


@app.get("/v1/config")
def configuration():
    return dict(CONFIG, claude_key_present=bool(ANTHROPIC_KEY))


@app.post("/v1/config")
async def configure(payload: dict):
    global ANTHROPIC_KEY
    if "claude_key" in payload:
        ANTHROPIC_KEY = payload.pop("claude_key")
    for key in CONFIG:
        if key in payload:
            CONFIG[key] = payload[key]
    if payload.get("asr_model") in [
        x["id"] for x in models.catalog() if x["role"] == "asr"
    ]:
        models.active_asr = payload["asr_model"]
    if payload.get("tts_model") in [
        x["id"] for x in models.catalog() if x["role"] == "tts"
    ]:
        models.active_tts = payload["tts_model"]
    return configuration()


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@app.get("/v1/projects")
def projects():
    with store.connect() as db:
        return store.rows(db, "SELECT * FROM projects ORDER BY created_at DESC")


@app.post("/v1/projects")
def new_project(body: ProjectInput):
    return store.create_project(body.name)


@app.get("/v1/projects/{pid}/media")
def media_list(pid: str):
    with store.project_db(pid) as db:
        result = store.rows(db, "SELECT * FROM media")
    return [dict(r, data=json.loads(r["data"])) for r in result]


@app.post("/v1/media/probe")
async def media_probe(payload: dict):
    return await asyncio.to_thread(studio.probe, payload["path"])


@app.post("/v1/projects/{pid}/media")
async def media_add(pid: str, payload: dict):
    return await asyncio.to_thread(
        studio.add_media, pid, payload["path"], int(payload.get("audio_stream", 0))
    )


@app.post("/v1/projects/{pid}/pipeline/run")
async def run_pipeline(pid: str, payload: dict):
    jid, work = studio.start_job(
        "pipeline", studio.pipeline, pid, payload["media_id"], payload
    )
    asyncio.create_task(asyncio.to_thread(work))
    return studio.JOBS[jid]


@app.get("/v1/jobs/{jid}")
def job(jid: str):
    if jid not in studio.JOBS:
        raise HTTPException(404)
    return studio.JOBS[jid]


@app.post("/v1/jobs/{jid}/pause")
def pause(jid: str):
    if jid not in studio.JOBS:
        raise HTTPException(404)
    studio.JOBS[jid]["cancel"] = True
    return studio.JOBS[jid]


@app.get("/v1/projects/{pid}/candidates")
def candidates(pid: str, status: str = "", limit: int = 200, offset: int = 0):
    with store.project_db(pid) as db:
        return store.rows(
            db,
            "SELECT * FROM candidates WHERE (?='' OR status=?) ORDER BY score DESC,start_ms LIMIT ? OFFSET ?",
            (status, status, min(500, max(1, limit)), max(0, offset)),
        )


@app.patch("/v1/clips/{cid}")
def update_clip(cid: str, payload: dict):
    pid = payload["project_id"]
    allowed = {"status", "text", "start_ms", "end_ms", "tags", "seed"}
    values = {k: v for k, v in payload.items() if k in allowed}
    if values.get("status", "pending") not in ["pending", "accepted", "rejected"]:
        raise ValueError("无效状态")
    if "tags" in values:
        values["tags"] = json.dumps(values["tags"], ensure_ascii=False)
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
        if not row:
            raise HTTPException(404)
        start = values.get("start_ms", row["start_ms"])
        end = values.get("end_ms", row["end_ms"])
        if start < 0 or end <= start:
            raise ValueError("裁剪结束时间必须晚于开始时间")
        values["dur_s"] = (end - start) / 1000
        db.execute(
            "UPDATE candidates SET "
            + ",".join(k + "=?" for k in values)
            + " WHERE id=?",
            (*values.values(), cid),
        )
        return dict(
            db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
        )


@app.get("/v1/projects/{pid}/clips/{cid}/audio")
async def clip_audio(pid: str, cid: str):
    path, _ = await asyncio.to_thread(studio.export_clip, pid, cid)
    return FileResponse(path, media_type="audio/wav")


@app.get("/v1/projects/{pid}/media/{mid}/peaks")
def media_peaks(pid: str, mid: str):
    with store.project_db(pid) as db:
        if not db.execute("SELECT id FROM media WHERE id=?", (mid,)).fetchone():
            raise HTTPException(404)
    path = store.ROOT / "projects" / pid / "media" / mid / "peaks.json"
    return json.loads(path.read_text()) if path.exists() else {}


@app.post("/v1/projects/{pid}/match")
def match(pid: str, payload: dict):
    with store.project_db(pid) as db:
        clips = store.rows(db, "SELECT * FROM candidates")
        positives = [r for r in clips if r["seed"] or r["status"] == "accepted"]
        if not positives:
            raise ValueError("请先标记目标人物种子")
        if not all(json.loads(r["embedding"]) for r in clips):
            raise HTTPException(
                409,
                detail="声纹后端尚未安装。请先配置 CAM++ / 兼容的说话人编码器，避免把未经验证的声学特征当作声纹。",
            )
        neg = [json.loads(r["embedding"]) for r in clips if r["status"] == "rejected"]
        result = []
        for r in clips:
            if (
                r["status"] != "pending"
                or not payload.get("min_duration", 3)
                <= r["dur_s"]
                <= payload.get("max_duration", 15)
                or r["overlap"]
            ):
                continue
            score = studio.match_score(
                json.loads(r["embedding"]),
                [json.loads(p["embedding"]) for p in positives],
                neg,
                payload.get("penalty", 0.5),
                r["speaker_cluster"] in [p["speaker_cluster"] for p in positives],
            )
            db.execute("UPDATE candidates SET score=? WHERE id=?", (score, r["id"]))
            if score >= payload.get("threshold", 0.65):
                result.append(dict(r, score=score))
    return sorted(result, key=lambda r: -r["score"])


@app.post("/v1/projects/{pid}/dataset/export")
async def dataset_export(pid: str):
    return await asyncio.to_thread(studio.dataset, pid)


@app.get("/v1/voices")
def voice_list():
    return store.voices()


@app.post("/v1/voices")
async def voice_create(payload: dict):
    if payload.get("voicepack"):
        return await asyncio.to_thread(studio.import_voice, payload["voicepack"])
    return await asyncio.to_thread(studio.create_voice, payload)


@app.post("/v1/voices/{vid}/export")
def voice_export(vid: str, payload: dict):
    v = store.voice(vid)
    if v["source"].get("third_party_media") and not payload.get("usage_ack"):
        raise ValueError("导出第三方音色需要重新确认使用范围")
    out = store.ROOT / "exports" / f"{vid}.voicepack"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in (store.ROOT / "voices" / vid).rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(store.ROOT / "voices" / vid))
    return dict(path=str(out))


@app.get("/v1/history")
def history(q: str = ""):
    with store.connect() as db:
        return store.rows(
            db,
            "SELECT * FROM history WHERE text LIKE ? ORDER BY created_at DESC LIMIT 200",
            ("%" + q + "%",),
        )


@app.delete("/v1/history")
def clear_history():
    with store.connect() as db:
        db.execute("DELETE FROM history")
    return dict(ok=True)


@app.get("/v1/metrics")
def metrics():
    with store.connect() as db:
        return [
            json.loads(r[0])
            for r in db.execute(
                "SELECT data FROM metrics ORDER BY created_at DESC LIMIT 100"
            )
        ]


@app.get("/v1/metrics/export")
def metrics_export():
    path = store.ROOT / "exports" / "metrics.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in metrics()))
    return FileResponse(
        path, media_type="application/x-ndjson", filename="voicedock-metrics.jsonl"
    )


class Events:
    def __init__(self, ws):
        self.ws, self.sid, self.seq = ws, store.uid("session"), 0

    async def send(self, kind, **values):
        self.seq += 1
        await self.ws.send_json(
            dict(
                type=kind,
                session_id=self.sid,
                seq=self.seq,
                t_mono_ms=round(time.monotonic() * 1000, 3),
                **values,
            )
        )

    async def error(self, e):
        await self.send("error", code=type(e).__name__, message=str(e), retryable=False)


async def authorize(ws, token=TOKEN):
    if not hmac.compare_digest(ws.headers.get("authorization", ""), f"Bearer {token}"):
        await ws.close(code=4401)
        return False
    await ws.accept()
    return True


@app.websocket("/v1/asr/stream")
async def asr(ws: WebSocket):
    if not await authorize(ws):
        return
    events = Events(ws)
    INTERACTIVE.set()
    try:
        await asr_session(ws, events)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await events.error(e)
    finally:
        INTERACTIVE.clear()
        with contextlib.suppress(Exception):
            await ws.close()


async def asr_session(ws, events, start=None):
    start = start or await ws.receive_json()
    if (
        start.get("sample_rate", 16000) != 16000
        or start.get("format", "pcm_s16le") != "pcm_s16le"
    ):
        raise ValueError("ASR 需要 16kHz 单声道 PCM16")
    frames = bytearray()
    stable = StablePrefix()
    last_decode = 0
    previous = ""
    context = start.get("context", {})
    await events.send("ready", sample_rate=16000)
    while True:
        try:
            message = await asyncio.wait_for(ws.receive(), timeout=0.4)
        except asyncio.TimeoutError:
            message = {}
        if message.get("type") == "websocket.disconnect":
            return
        if message.get("bytes") is not None:
            frame = message["bytes"]
            if len(frame) % 2:
                raise ValueError("PCM16 数据必须为偶数字节")
            frames.extend(frame)
            if len(frames) > 16000 * 2 * 60:
                raise ValueError("单次听写请控制在 60 秒内")
        stop = False
        if message.get("text"):
            control = json.loads(message["text"])
            if control.get("type") == "cancel":
                return
            stop = control.get("type") == "stop"
        if stop or (len(frames) >= 16000 and time.monotonic() - last_decode >= 0.5):
            if stop and not start.get("two_pass", True) and previous:
                await events.send(
                    "final", text=previous, latency_ms=dict(tail=0, second_pass=0)
                )
                return
            if frames and (
                stop and start.get("two_pass", True) or len(frames) >= 16000
            ):
                t = time.monotonic()
                audio = (
                    np.frombuffer(bytes(frames), dtype="<i2").astype(np.float32) / 32768
                )
                # Silence does not trigger hallucinated transcripts.
                text = (
                    await compute(models.transcribe, audio, context)
                    if np.sqrt(np.mean(audio * audio)) > 0.002
                    else ""
                )
                last_decode = time.monotonic()
                latency = (last_decode - t) * 1000
                if stop:
                    await events.send(
                        "final",
                        text=text,
                        latency_ms=dict(
                            tail=latency,
                            second_pass=latency if start.get("two_pass", True) else 0,
                        ),
                    )
                    if CONFIG["history_enabled"] and text:
                        with store.connect() as db:
                            db.execute(
                                "INSERT INTO history VALUES(?,?,?,?,?)",
                                (
                                    store.uid("dictation"),
                                    text,
                                    context.get("app", ""),
                                    store.now(),
                                    latency,
                                ),
                            )
                    return
                stable.update(text)
                if text != previous:
                    await events.send(
                        "partial", text=text, stable_len=len(stable.committed)
                    )
                previous = text
            elif stop:
                await events.send(
                    "final", text=previous, latency_ms=dict(tail=0, second_pass=0)
                )
                return


async def synthesize_segment(events, text, vid, index, cancelled, speed=1.0):
    voice = store.voice(vid)
    ref = voice["references"][0]
    path = store.ROOT / "voices" / vid / ref["audio"]
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue(maxsize=16)
    all_audio = []
    rate = 24000
    first = None
    started = time.monotonic()
    await events.send("segment", index=index, text=text)

    def output(audio, sr):
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        # Backpressure bounds in-flight audio even for slow robots.
        future = asyncio.run_coroutine_threadsafe(queue.put((pcm, sr)), loop)
        while not cancelled.is_set():
            try:
                future.result(timeout=0.2)
                return
            except TimeoutError:
                pass
        future.cancel()

    def work():
        try:
            models.synthesize(
                clean_text(text), path, ref["text"], output, cancelled, speed
            )
        except Exception as e:
            asyncio.run_coroutine_threadsafe(queue.put(e), loop).result()
        finally:
            asyncio.run_coroutine_threadsafe(queue.put(None), loop).result()

    task = loop.run_in_executor(EXECUTOR, work)
    completed = False
    try:
        while True:
            result = await queue.get()
            if result is None:
                completed = True
                break
            if isinstance(result, Exception):
                raise result
            pcm, rate = result
            if cancelled.is_set():
                continue
            if first is None:
                first = (time.monotonic() - started) * 1000
            all_audio.append(pcm)
            for offset in range(0, len(pcm), 4800):
                await events.ws.send_bytes(pcm[offset : offset + 4800])
        await task
    finally:
        if not completed:
            cancelled.set()

            # Keep draining so an interrupted producer cannot deadlock the shared executor.
            async def drain():
                while not task.done():
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(queue.get(), 0.2)

            asyncio.create_task(drain())
    duration = sum(map(len, all_audio)) / (rate * 2)
    metric = dict(
        index=index,
        first_audio_ms=first or 0,
        first_audio_mono_ms=started * 1000 + (first or 0),
        rtf=(time.monotonic() - started) / max(duration, 0.001),
        duration_s=duration,
    )
    await events.send("segment_done", **metric)
    return b"".join(all_audio), metric


@app.websocket("/v1/tts/stream")
async def tts(ws: WebSocket):
    if not await authorize(ws):
        return
    events = Events(ws)
    INTERACTIVE.set()
    try:
        await tts_session(ws, events)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await events.error(e)
    finally:
        INTERACTIVE.clear()
        with contextlib.suppress(Exception):
            await ws.close()


async def tts_session(ws, events, start=None):
    start = start or await ws.receive_json()
    if start.get("sample_rate", 24000) != 24000:
        raise ValueError("TTS 输出固定为 24kHz PCM16")
    vid = start.get("voice_id")
    store.voice(vid)
    cancelled = threading.Event()
    incoming = asyncio.Queue(maxsize=64)

    async def receive():
        try:
            while True:
                data = await ws.receive_json()
                if data.get("type") == "cancel":
                    cancelled.set()
                    await incoming.put({"type": "end"})
                    return
                await incoming.put(data)
                if data.get("type") == "end":
                    return
        except (WebSocketDisconnect, RuntimeError):
            cancelled.set()
            await incoming.put({"type": "end"})

    receiver = asyncio.create_task(receive())
    splitter = SentenceSplitter()
    audio = []
    index = 0
    try:
        await events.send("ready", sample_rate=24000, format="pcm_s16le")
        while not cancelled.is_set():
            try:
                data = await asyncio.wait_for(incoming.get(), timeout=0.1)
            except asyncio.TimeoutError:
                data = {}
            ended = data.get("type") == "end"
            for text in splitter.feed(data.get("delta", ""), final=ended):
                pcm, _ = await synthesize_segment(
                    events, text, vid, index, cancelled, float(start.get("speed", 1))
                )
                audio.append(pcm)
                index += 1
                if cancelled.is_set():
                    break
            if ended:
                break
        if audio and not cancelled.is_set():
            path = store.ROOT / "exports" / f"{events.sid}.wav"
            sf.write(
                path,
                np.frombuffer(b"".join(audio), dtype="<i2"),
                24000,
                subtype="PCM_16",
            )
            await events.send("done", audio_path=str(path), segments=index)
        else:
            await events.send("cancelled" if cancelled.is_set() else "done")
    finally:
        cancelled.set()
        receiver.cancel()


@app.websocket("/v1/converse")
async def converse(ws: WebSocket):
    if not await authorize(ws):
        return
    events = Events(ws)
    try:
        await converse_session(ws, events)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        await events.error(e)
    finally:
        with contextlib.suppress(Exception):
            await ws.close()


async def converse_session(ws, events, start=None):
    start = start or await ws.receive_json()
    if not ANTHROPIC_KEY:
        raise ValueError("请在设置中添加 Claude API Key；密钥仅保存在 macOS 钥匙串")
    vid = start.get("voice_id")
    store.voice(vid)
    messages = []
    cancelled = threading.Event()
    await events.send("ready", sample_rate=24000)
    while True:
        user = await ws.receive_json()
        if user.get("type") in ["end", "cancel"]:
            return
        text = user.get("text", "").strip()
        if not text:
            continue
        cancelled.clear()
        timings = {"user_end": time.monotonic() * 1000}
        sentences = asyncio.Queue(maxsize=8)
        await events.send("user_final", text=text)
        messages.append(dict(role="user", content=text))

        async def generate():
            splitter = SentenceSplitter()
            answer = ""
            async with httpx.AsyncClient(timeout=45) as client:
                async with client.stream(
                    "POST",
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": ANTHROPIC_KEY,
                        "anthropic-version": "2023-06-01",
                    },
                    json=dict(
                        model=CONFIG["claude_model"],
                        max_tokens=1024,
                        system=CONFIG["system_prompt"],
                        messages=messages[-20:],
                        stream=True,
                    ),
                ) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"Claude API 返回 {response.status_code}")
                    async for line in response.aiter_lines():
                        if cancelled.is_set():
                            break
                        if not line.startswith("data: "):
                            continue
                        event = json.loads(line[6:])
                        delta = event.get("delta", {}).get("text", "")
                        if not delta:
                            continue
                        timings.setdefault("llm_first_token", time.monotonic() * 1000)
                        answer += delta
                        await events.send("llm_delta", delta=delta)
                        for phrase in splitter.feed(delta):
                            timings.setdefault(
                                "first_sentence", time.monotonic() * 1000
                            )
                            await sentences.put(phrase)
            for phrase in splitter.feed(final=True):
                await sentences.put(phrase)
            await sentences.put(None)
            messages.append(dict(role="assistant", content=answer))

        async def speak():
            index = 0
            while True:
                phrase = await sentences.get()
                if phrase is None:
                    break

                def first_audio():
                    pass

                pcm, metric = await synthesize_segment(
                    events, phrase, vid, index, cancelled
                )
                if index == 0:
                    timings["tts_first_audio"] = metric["first_audio_mono_ms"]
                index += 1

        async def interrupt():
            while True:
                event = await ws.receive_json()
                if event.get("type") in ["barge_in", "cancel"]:
                    cancelled.set()
                    await events.send("barge_in")
                    return

        tasks = [asyncio.create_task(generate()), asyncio.create_task(speak())]
        control = asyncio.create_task(interrupt())
        try:
            both = asyncio.gather(*tasks)
            done, _ = await asyncio.wait(
                [both, control], return_when=asyncio.FIRST_COMPLETED
            )
            if control in done:
                both.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await both
            else:
                await both
                record = dict(id=store.uid("turn"), **timings)
                if "tts_first_audio" in timings:
                    record["response_ms"] = (
                        timings["tts_first_audio"] - timings["user_end"]
                    )
                with store.connect() as db:
                    db.execute(
                        "INSERT INTO metrics VALUES(?,?,?)",
                        (record["id"], json.dumps(record), store.now()),
                    )
                await events.send("metrics", **record)
                await events.send("turn_done")
        finally:
            cancelled.set()
            control.cancel()
            for task in tasks:
                task.cancel()


@app.post("/v1/training/preflight")
async def training_preflight(payload: dict):
    import re
    import subprocess

    host = payload.get("host", "")
    user = payload.get("user", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", host) or not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_\-]*", user
    ):
        raise ValueError("请输入有效的 SSH 主机与用户名")
    p = await asyncio.to_thread(
        subprocess.run,
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            f"{user}@{host}",
            "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader",
        ],
        capture_output=True,
        text=True,
        timeout=12,
    )
    return dict(
        ready=p.returncode == 0,
        gpu=p.stdout.strip(),
        error=p.stderr[-500:] if p.returncode else "",
    )


@app.post("/v1/training/jobs")
async def training_job(payload: dict):
    from .training import train, validate_host, remote_script

    validate_host(payload)
    remote_script(payload.get("remote_dir", "/tmp/voicedock"))
    if not payload.get("upload_ack"):
        raise ValueError("请确认数据集会上传到指定的 SSH 主机")
    jid, work = studio.start_job("training", train, payload)
    asyncio.create_task(asyncio.to_thread(work))
    return studio.JOBS[jid]


@app.get("/v1/training/jobs/{jid}")
def training_status(jid: str):
    return job(jid)


@app.post("/v1/eval/voice")
async def evaluate(payload: dict):
    from .evaluation import evaluate

    store.voice(payload["voice_id"])
    jid, work = studio.start_job("evaluation", evaluate, payload["voice_id"])
    asyncio.create_task(asyncio.to_thread(work))
    return studio.JOBS[jid]


async def maintenance():
    while True:
        await asyncio.sleep(30)
        if not INTERACTIVE.is_set() and time.monotonic() - models.last_tts > 300:
            for mid in list(models.loaded):
                if models.entry(mid)["role"] == "tts":
                    await compute(models.unload, mid)


@app.get("/v1/robot/config")
def robot_status():
    return dict(
        enabled=ROBOT["server"] is not None, port=ROBOT["port"], format="pcm_s16le"
    )


@app.post("/v1/robot/config")
async def robot_config(payload: dict):
    if ROBOT["server"]:
        ROBOT["server"].should_exit = True
        await ROBOT["task"]
        ROBOT.update(server=None, task=None, port=0)
    if payload.get("enabled"):
        token = payload.get("token", "")
        if len(token) < 24:
            raise ValueError("机器人 token 至少 24 字符")
        import socket
        import uvicorn
        from .bridge import robot_app

        port = int(payload.get("port", 8765))
        if not 1024 <= port <= 65535:
            raise ValueError("桥接端口应在 1024–65535 之间")
        sock = socket.socket()
        sock.bind(("0.0.0.0", port))
        sock.listen(16)
        os.environ["VOICEDOCK_ROBOT_TOKEN"] = token
        server = uvicorn.Server(
            uvicorn.Config(robot_app, log_level="warning", access_log=False)
        )
        ROBOT.update(
            server=server,
            port=port,
            task=asyncio.create_task(server.serve(sockets=[sock])),
        )
        await asyncio.sleep(0.1)
    return robot_status()
