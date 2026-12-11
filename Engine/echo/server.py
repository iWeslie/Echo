"""Authenticated loopback HTTP/WebSocket API, shared by the app and robot SDK."""

import asyncio
import contextlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import zipfile
from pathlib import Path
import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field
from . import store, studio
from .models import models, compute, EXECUTOR, INTERACTIVE, download_endpoint
from .text import SentenceSplitter, clean_text
from .context_worker_client import worker as correction_worker
from .memory_usage import MemoryHistory, process_memory
from .breeze_options import DEFAULTS as BREEZE_DEFAULTS, validate as validate_breeze
from .localization import language as interface_language, localize, localized_job, localized_models, localized_texts
MEMORY_HISTORY = None
_MEMORY_LOCK = threading.Lock()
_TTS_WARM_UNTIL = 0.0
_TTS_ACTIVE = 0
_TTS_WARM_CANCELLED = threading.Event()


class _WarmSpeechGate:
    def is_set(self):
        return INTERACTIVE.is_set() or _TTS_WARM_CANCELLED.is_set()


_TTS_WARM_GATE = _WarmSpeechGate()

TOKEN = os.environ.get("ECHO_TOKEN") or secrets.token_urlsafe(32)
DEFAULT_SYSTEM_PROMPTS = {
    "zh-Hans": "你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。",
    "en": "Your answer will be turned directly into speech. Use short, conversational sentences. Start with one sentence of no more than twelve words that answers directly. Don’t use Markdown, lists, emoji, or code blocks.",
}
CONFIG = dict(
    llm_model="llm-local",
    asr_model="asr-standard",
    # What dictation listens for: "zh" is Chinese with English mixed in, "en" is English.
    asr_language="zh",
    tts_model="tts-standard",
    cleanup_enabled=False,
    history_days=30,
    download_endpoint="https://huggingface.co",
    download_source="huggingface",
    memory_profile="standard",
    # The default follows the interface language; a saved prompt is the person's own.
    system_prompt=DEFAULT_SYSTEM_PROMPTS[interface_language()],
    history_enabled=True,
    context_chars=300,
    breeze=dict(BREEZE_DEFAULTS),
)
CONFIG_PATH = store.ROOT / "settings.json"
if CONFIG_PATH.exists():
    saved = json.loads(CONFIG_PATH.read_text())
    CONFIG.update({k: v for k, v in saved.items() if k in CONFIG})

try:
    models.download_endpoint = download_endpoint(CONFIG.get("download_endpoint"))
except ValueError:
    models.download_endpoint = "https://huggingface.co"
CONFIG["download_endpoint"] = models.download_endpoint
models.download_source = CONFIG['download_source'] if CONFIG.get('download_source') in ['huggingface','modelscope'] else 'huggingface'
CONFIG['download_source'] = models.download_source
try:
    CONFIG['breeze'] = validate_breeze(CONFIG.get('breeze'))
except ValueError:
    CONFIG['breeze'] = dict(BREEZE_DEFAULTS)
from . import asr_language
try:
    asr_language.select(CONFIG.get('asr_language'))
except ValueError:
    CONFIG['asr_language'] = asr_language.selected()

for role in ["asr", "tts", "llm"]:
    mid = CONFIG.get(role + "_model")
    if mid in [x["id"] for x in models.catalog() if x["role"] == role]:
        setattr(models, "active_" + role, mid)


@contextlib.asynccontextmanager
async def lifespan(application):
    task = asyncio.create_task(maintenance())
    memory_task = asyncio.create_task(memory_sampling())
    try:
        yield
    finally:
        task.cancel()
        memory_task.cancel()
        await correction_worker.close()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        with contextlib.suppress(asyncio.CancelledError): await memory_task


app = FastAPI(title="Echo Engine", version="1.0.0", lifespan=lifespan)
_MUTATION_LOCK = threading.Lock()
_ACTIVE_MUTATIONS = 0

ROBOT = {"server": None, "task": None, "port": 0, "host": "0.0.0.0"}


@app.middleware("http")
async def authentication(request: Request, call_next):
    from starlette.responses import JSONResponse

    if not hmac.compare_digest(
        request.headers.get("authorization", ""), f"Bearer {TOKEN}"
    ):
        return JSONResponse(
            dict(code="UNAUTHORIZED", message=localize("需要本地引擎凭据")), status_code=401
        )
    global _ACTIVE_MUTATIONS
    from .project_location import MOVING
    changing = request.method not in ["GET", "HEAD", "OPTIONS"]
    if changing:
        with _MUTATION_LOCK:
            if MOVING.is_set() and not (request.url.path.startswith('/v1/jobs/') and request.url.path.endswith('/pause')):
                return JSONResponse(dict(code="PROJECT_MIGRATING", message=localize("项目目录正在迁移，请稍后再试")), status_code=503)
            _ACTIVE_MUTATIONS += 1
    try:
        try:
            return await call_next(request)
        except (ValueError, FileNotFoundError) as e:
            return JSONResponse(dict(code="INVALID_REQUEST", message=localize(str(e))), status_code=400)
    finally:
        if changing:
            with _MUTATION_LOCK: _ACTIVE_MUTATIONS -= 1


@app.exception_handler(ValueError)
async def invalid(request, exc):
    from starlette.responses import JSONResponse

    return JSONResponse(dict(code="INVALID_REQUEST", message=localize(str(exc))), status_code=400)


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    # Same response as FastAPI's own handler; only an engine-written detail is
    # shown in the interface language.
    from fastapi.exception_handlers import http_exception_handler

    detail = localize(exc.detail) if isinstance(exc.detail, str) else exc.detail
    if detail != exc.detail:
        exc = HTTPException(exc.status_code, detail=detail, headers=exc.headers)
    return await http_exception_handler(request, exc)


@app.get("/v1/health")
def health():
    import resource
    from .diagnostics import resident_mb

    catalog = models.catalog()
    processes=[process_memory(os.getpid())]
    if correction_worker.process and correction_worker.process.returncode is None:
        processes.append(process_memory(correction_worker.process.pid))
    from .memory_usage import background_processes
    processes.extend(process_memory(pid) for _,pid in background_processes())
    physical=sum(p['footprint_mb'] for p in processes if p is not None)
    return dict(
        status="ok",
        version="0.1.0",
        contract_version="1.0.0",
        models=localized_models(catalog),
        active_tts=models.active_tts,
        active_asr=models.active_asr,
        memory_mb=physical or resident_mb(round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,1)),
        context_correction=dict(ready=correction_worker.ready or models.active_llm in models.loaded,
            available=any(x['id']==models.active_llm and x.get('state') in ['installed','loaded'] for x in catalog),
            paused=correction_worker.realtime_limited,
            idle=correction_worker.idle_released and models.active_llm not in models.loaded),
        data_root=str(store.ROOT),
        capabilities=dict(
            asr="cached-streaming",
            tts="mlx-breeze" if models.active_tts == 'tts-breeze' else "mlx-qwen3",
            studio="optional-backends",
            llm="local-mlx",
            deployment="offline",
            training="local-reference-adaptation",
        ),
    )


@app.get('/v1/system/memory')
def memory_history(limit: int = 720):
    try: return memory_history_store().summary(limit)
    except (OSError,sqlite3.Error): raise HTTPException(503,detail='暂时无法读取内存记录')


def memory_history_store():
    global MEMORY_HISTORY
    with _MEMORY_LOCK:
        if MEMORY_HISTORY is None: MEMORY_HISTORY = MemoryHistory(store.ROOT / 'logs/memory-history.sqlite')
    return MEMORY_HISTORY


def record_memory_sample():
    return memory_history_store().record(correction_worker,list(models.loaded),
        'speech' if INTERACTIVE.is_set() else 'idle')


async def memory_sampling():
    while True:
        correction_worker.check_memory_budget()
        if not INTERACTIVE.is_set():
            await compute(maintain_asr_residency)
        try:
            await asyncio.to_thread(record_memory_sample)
        except (OSError,sqlite3.Error):
            pass  # Optional history cannot stop live speech if storage is unavailable.
        await asyncio.sleep(10)


def maintain_asr_residency():
    from .asr import speech_memory
    from .memory_usage import available_memory_mb, system_memory_pressure_level
    available = available_memory_mb()
    # Keep the existing recognition weights, not idle TTS/analysis models.
    # Hysteresis leaves at least several GiB for the rest of this Mac. Normal
    # memory pressure is required; an unknown reading never admits retention.
    only_asr = models.active_asr in models.loaded and set(models.loaded) <= {models.active_asr, 'vad'}
    minimum = 4096 if speech_memory.idle_asr else 6144
    keep = only_asr and system_memory_pressure_level() == 1 and available is not None and available >= minimum
    speech_memory.maintain_idle_asr(keep)
    return dict(retained=speech_memory.idle_asr, available_mb=available)


@app.get("/v1/models")
def model_list():
    return localized_models(models.catalog())


def _breeze_training_active():
    return any(job.get('kind') == 'breeze-training' and job.get('state') == 'running'
               for job in list(studio.JOBS.values()))


@app.post("/v1/models/{mid}/{action}")
async def model_action(mid: str, action: str):
    if mid not in [m["id"] for m in models.catalog()] or action not in [
        "download",
        "load",
        "unload",
    ]:
        raise HTTPException(404)
    if action != "download" and INTERACTIVE.is_set():
        raise HTTPException(409,detail="当前正在使用语音模型，请结束听写、合成或对话后再操作")
    if action == 'load' and _breeze_training_active():
        raise HTTPException(409, detail='后台微调进行中，请暂停或等待完成后再加载模型')
    if action == 'unload' and mid == models.active_llm:
        await correction_worker.close()
    jid, work = studio.start_job("model", lambda jid: model_work(mid, action, jid))
    if action == "download":
        asyncio.create_task(asyncio.to_thread(work))
    else:
        asyncio.get_running_loop().run_in_executor(EXECUTOR, work)
    return localized_job(studio.JOBS[jid])


def model_work(mid, action, jid):
    if action == "download":
        def progress(data):
            total = data["total_bytes"]
            studio.JOBS[jid].update(progress=data["downloaded_bytes"]/total if total else 0,
                message=f"已下载 {data['downloaded_bytes']/1e6:.1f} / {total/1e6:.1f} MB")
        models.download(mid, progress)
    else:
        getattr(models, action)(mid)
    if action == "load" and models.entry(mid)["role"] == "asr":
        models.transcribe(np.zeros(16000, dtype=np.float32))
    studio.JOBS[jid].update(state="done", progress=1, message="已完成")


@app.get("/v1/config")
def configuration():
    return dict(CONFIG, deployment="local", llm_model=models.active_llm)


@app.post("/v1/config")
async def configure(payload: dict):
    changing_model = any(payload.get(role+'_model', getattr(models, 'active_'+role)) != getattr(models, 'active_'+role)
                         for role in ('asr', 'tts', 'llm'))
    if changing_model:
        # A background preparation is not an interactive stream. Cancel it,
        # then apply model identity on the same serial owner as inference;
        # mutating active_tts on the event loop could switch mid-prefill.
        _TTS_WARM_CANCELLED.set()
        return await compute(_apply_configuration, payload)
    return _apply_configuration(payload)


def _apply_configuration(payload):
    if _breeze_training_active() and any(payload.get(role+'_model', getattr(models, 'active_'+role)) != getattr(models, 'active_'+role)
                                       for role in ('asr', 'tts', 'llm')):
        raise HTTPException(409, detail='后台微调进行中，请暂停或等待完成后再切换模型')
    if INTERACTIVE.is_set() and any(payload.get(role+"_model",getattr(models,"active_"+role)) != getattr(models,"active_"+role) for role in ["asr","tts","llm"]):
        raise HTTPException(409,detail="请先结束当前听写、合成或对话，再切换模型")
    if any(k in payload for k in ["claude_key", "claude_model", "api_key", "llm_endpoint"]):
        raise ValueError("Echo 使用本地开源模型，不接受云端凭据或远程推理地址")
    candidate = {**CONFIG, **{key:value for key,value in payload.items() if key in CONFIG}}
    candidate['breeze'] = validate_breeze(candidate['breeze'])
    candidate["download_endpoint"] = download_endpoint(candidate["download_endpoint"])
    if candidate['download_source'] not in ['huggingface','modelscope']: raise ValueError('无效的模型下载来源')
    if candidate['asr_language'] not in asr_language.LANGUAGES: raise ValueError('无效的识别语言')
    if INTERACTIVE.is_set() and candidate['asr_language'] != CONFIG['asr_language']:
        raise HTTPException(409,detail="请先结束当前听写、合成或对话，再切换识别语言")
    candidate["history_days"] = max(0,min(365,int(candidate["history_days"])))
    for key in ["history_enabled","cleanup_enabled"]:
        if not isinstance(candidate[key],bool): raise ValueError("无效的隐私开关设置")
    for role in ["asr","tts","llm"]:
        if candidate[role+"_model"] not in [item["id"] for item in models.catalog() if item["role"]==role]:
            raise ValueError("无效的本地模型")
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(candidate, ensure_ascii=False))
    temp.replace(CONFIG_PATH)
    CONFIG.clear();CONFIG.update(candidate)
    models.download_endpoint = CONFIG["download_endpoint"]
    models.download_source = CONFIG['download_source']
    asr_language.select(CONFIG['asr_language'])
    for role in ["asr","tts","llm"]: setattr(models,"active_"+role,CONFIG[role+"_model"])
    return configuration()


@app.get("/v1/diagnostics")
def diagnostics():
    from .diagnostics import report
    result = report(models)
    return dict(result, models=localized_models(result["models"]))


@app.post("/v1/diagnostics/export")
def diagnostics_export():
    from .diagnostics import export
    return dict(path=str(export(models)))


@app.post("/v1/system/memory-pressure")
async def memory_pressure(payload: dict | None = None):
    level = (payload or {}).get('level','warning')
    if level not in ['normal','warning','critical']:
        raise ValueError('无效内存压力级别')
    if level == 'critical':
        _TTS_WARM_CANCELLED.set()  # Signal before waiting for the Metal owner.
    await correction_worker.set_memory_pressure(level != 'normal')
    from .asr import speech_memory
    await compute(speech_memory.set_critical, level == 'critical')
    if level == 'normal':
        _TTS_WARM_CANCELLED.clear()
        return dict(released=[],background_paused=correction_worker.realtime_limited)
    for job in studio.JOBS.values():
        if job.get("kind") == "pipeline" and job.get("state") == "running": job["cancel"] = True
    released = []
    from .memory_usage import available_memory_mb
    headroom = available_memory_mb()
    keep_prepared = (level == 'warning' and (_TTS_ACTIVE > 0 or time.monotonic() < _TTS_WARM_UNTIL)
                     and headroom is not None and headroom >= 2048)
    for mid in list(models.loaded):
        role = models.entry(mid)["role"]
        if role == 'tts' and mid == models.active_tts and keep_prepared:
            continue
        if (role in ["aligner", "overlap"] or (role == 'tts' and level == 'critical')
                or (not INTERACTIVE.is_set() and role in ["tts", "llm"])):
            await compute(models.unload,mid)
            released.append(mid)
    return dict(released=released,background_paused=True)


@app.post("/v1/profile")
async def memory_profile(payload: dict):
    profiles = {"low":("asr-light","tts-light"),"standard":("asr-standard","tts-standard"),"quality":("asr-standard","tts-quality")}
    name = payload.get("profile","standard")
    if name not in profiles: raise ValueError("无效内存档位")
    asr,tts = profiles[name]
    required=[asr,tts,"llm-local","vad"]
    await configure(dict(asr_model=asr,tts_model=tts,memory_profile=name))
    return dict(profile=name,models=required,missing=[x["id"] for x in models.catalog() if x["id"] in required and x["state"]=="missing"])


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
def media_list(pid: str, removed: bool = False):
    return studio.media_records(pid,removed)


@app.delete("/v1/projects/{pid}/media/{mid}")
def remove_media(pid: str,mid: str):
    return studio.set_media_removed(pid,mid,True)


@app.post("/v1/projects/{pid}/media/{mid}/restore")
def restore_media(pid: str,mid: str):
    return studio.set_media_removed(pid,mid,False)


@app.post("/v1/media/probe")
async def media_probe(payload: dict):
    return await asyncio.to_thread(studio.probe, payload["path"])


@app.post("/v1/recordings/analyze")
async def recording_analyze(payload: dict):
    from scipy.signal import resample_poly
    from .evaluation import edit_distance
    import math
    import re
    path = Path(payload["path"]).expanduser().resolve(strict=True)
    info = sf.info(path)
    if not 0.5 <= info.duration <= 60:
        raise ValueError("录音分析支持 0.5–60 秒")
    audio, rate = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    divisor = math.gcd(rate, 16000)
    audio = resample_poly(audio, 16000//divisor, rate//divisor).astype(np.float32)
    text = await compute(models.transcribe, audio)
    normalize = lambda s: re.sub(r"\W", "", s.lower())
    a, b = normalize(str(payload.get("expected", ""))), normalize(text)
    difference = edit_distance(a, b)/max(1, len(a)) if a else 0
    return dict(text=text, difference=difference, retry=difference > 0.2, duration_s=info.duration,
                clipping=float(np.mean(np.abs(audio)>0.99)), rms=float(np.sqrt(np.mean(audio*audio))))


@app.post("/v1/projects/{pid}/media")
async def media_add(pid: str, payload: dict):
    return await asyncio.to_thread(
        studio.add_media, pid, payload["path"], int(payload.get("audio_stream", 0)), payload.get("subtitle_stream")
    )


@app.post("/v1/projects/{pid}/media/{mid}/relocate")
async def relocate_media(pid: str, mid: str, payload: dict):
    from .media_files import relocate
    return await asyncio.to_thread(relocate,pid,mid,payload["path"])


@app.get("/v1/projects/{pid}/storage")
async def project_storage(pid: str):
    from .media_files import storage
    return await asyncio.to_thread(storage,pid)


@app.post("/v1/projects/{pid}/cache/clear")
async def clear_project_cache(pid: str):
    from .media_files import storage
    return await asyncio.to_thread(storage,pid,True)


@app.post("/v1/projects/{pid}/pipeline/run")
async def run_pipeline(pid: str, payload: dict):
    jid, work = studio.start_job(
        "pipeline", studio.pipeline, pid, payload["media_id"], payload
    )
    asyncio.create_task(asyncio.to_thread(work))
    return localized_job(studio.JOBS[jid])


@app.post("/v1/projects/{pid}/series/run")
async def series_run(pid: str, payload: dict):
    from .video_studio import series, validate_series
    mids=validate_series(pid,payload)
    if payload.get("timeline_references"):
        from .video_studio import validate_references
        validate_references(pid,mids)
    jid,work=studio.start_job('series',series,pid,mids,payload)
    asyncio.create_task(asyncio.to_thread(work))
    return localized_job(studio.JOBS[jid])


@app.get('/v1/projects/{pid}/media/{mid}/timeline')
async def get_timeline(pid: str,mid: str):
    from .video_studio import timeline
    return await asyncio.to_thread(timeline,pid,mid)


@app.post('/v1/projects/{pid}/media/{mid}/timeline')
async def save_timeline(pid: str,mid: str,payload: dict):
    from .video_studio import timeline
    return await asyncio.to_thread(timeline,pid,mid,payload)


@app.get("/v1/projects/{pid}/media/{mid}/video")
async def video_status(pid: str,mid: str,include_cues: bool = False):
    from .video_studio import status
    return await asyncio.to_thread(status,pid,mid,include_cues)


@app.post("/v1/projects/{pid}/media/{mid}/subtitle-region")
async def save_subtitle_region(pid: str,mid: str,payload: dict):
    from .video_studio import media,region,atomic
    _,folder=media(pid,mid)
    roi=region(payload.get('roi'))
    atomic(folder/'subtitle-region.json',dict(roi=roi))
    return dict(roi=roi)


@app.get("/v1/projects/{pid}/jobs")
def project_jobs(pid: str):
    return [localized_job(item) for item in studio.project_jobs(pid)]


@app.get("/v1/jobs/{jid}")
def job(jid: str):
    if jid not in studio.JOBS:
        raise HTTPException(404)
    return localized_job(studio.JOBS[jid])


@app.post("/v1/jobs/{jid}/pause")
def pause(jid: str):
    if jid not in studio.JOBS:
        raise HTTPException(404)
    studio.JOBS[jid]["cancel"] = True
    return localized_job(studio.JOBS[jid])


@app.get("/v1/projects/{pid}/candidates")
def candidates(pid: str, status: str = "", limit: int = 200, offset: int = 0):
    from .video_studio import exclusions
    excluded=exclusions(pid)
    with store.project_db(pid) as db:
        result=store.rows(db,"SELECT * FROM candidates WHERE deleted=0 AND "+studio.ACTIVE_CANDIDATES+" AND (?='' OR status=?) ORDER BY score DESC,start_ms LIMIT ? OFFSET ?",
                          (status,status,min(500,max(1,limit)),max(0,offset)))
    return [dict(row,quality_issues=localized_texts(excluded.get(row['id'],[]))) for row in result]


@app.patch("/v1/clips/{cid}")
def update_clip(cid: str, payload: dict):
    pid=payload["project_id"]
    allowed={"status","text","start_ms","end_ms","tags","seed","start_sample","end_sample","deleted"}
    values={key:value for key,value in payload.items() if key in allowed}
    if 'seed' in values and values['seed'] not in [0,1]: raise ValueError('无效的种子状态')
    if values.get("status","pending") not in ["pending","accepted","rejected"]: raise ValueError("无效状态")
    if values.get("status") == "rejected": values["seed"] = 0
    if values.get('status') == 'accepted':
        from .video_studio import exclusions
        if exclusions(pid).get(cid): raise ValueError('此片段已被质量检查排除，请先重新处理或调整匹配条件')
    if "deleted" in values and values["deleted"] not in [0,1]: raise ValueError("无效片段可见状态")
    if "tags" in values:
        tags=values["tags"]
        if not isinstance(tags,list) or len(tags)>50 or any(not isinstance(tag,str) or len(tag)>128 for tag in tags): raise ValueError("无效片段标签")
        values["tags"]=json.dumps(tags,ensure_ascii=False)
    with store.project_db(pid) as db:
        existing=db.execute("SELECT * FROM candidates WHERE id=?",(cid,)).fetchone()
    if not existing: raise HTTPException(404)
    row=dict(existing)
    if values.get('status')=='accepted' and row.get('verification_state') in ('pending','failed'):
        raise ValueError('此片段仍在核对音频与字幕，完成后才能加入训练集')
    if values.get('seed') == 1 and row['status'] == 'rejected' and 'status' not in values: values['status'] = 'accepted'
    before_start=row["start_sample"] if row["start_sample"] is not None else row["start_ms"]*16
    before_end=row["end_sample"] if row["end_sample"] is not None else row["end_ms"]*16
    start=int(values["start_sample"] if "start_sample" in values else values["start_ms"]*16 if "start_ms" in values else before_start)
    end=int(values["end_sample"] if "end_sample" in values else values["end_ms"]*16 if "end_ms" in values else before_end)
    if start<0 or end<=start: raise ValueError("裁剪结束时间必须晚于开始时间")
    values.update(start_sample=start,end_sample=end,start_ms=round(start/16),end_ms=round(end/16),dur_s=(end-start)/16000)
    if start!=before_start or end!=before_end:
        values.update(studio.measure_clip(pid,dict(row,**values)))
        from .video_matching import separated_source
        if row.get('verification_state') and not separated_source(pid,dict(row,**values),'analysis'):
            values.update(verification_state='pending',status='pending')
    if start!=before_start or end!=before_end or 'text' in values:
        from .subtitles import compare,reference_cues
        folder=store.ROOT/'projects'/pid/'media'/row['media_id']
        frame_only=(folder/'ocr-subtitles.json').exists()
        cues=reference_cues(folder,frame_only=frame_only)
        text=values.get('text',row['text'])
        if cues or frame_only:
            values.update(compare(cues,start/16000,end/16000,text))
        elif row.get('subtitle_text'):
            values['subtitle_difference']=compare([dict(start=0,end=1,text=row['subtitle_text'])],0,1,text)['subtitle_difference']
    with store.project_db(pid) as db:
        db.execute("UPDATE candidates SET "+",".join(key+"=?" for key in values)+" WHERE id=?",(*values.values(),cid))
        return dict(db.execute("SELECT * FROM candidates WHERE id=?",(cid,)).fetchone())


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


@app.get("/v1/projects/{pid}/media/{mid}/waveform")
def waveform_window(pid: str, mid: str, start: float = 0, end: float | None = None, width: int = 1200):
    from .waveform import window
    with store.project_db(pid) as db:
        if not db.execute("SELECT id FROM media WHERE id=?", (mid,)).fetchone():
            raise HTTPException(404)
    return window(store.ROOT / "projects" / pid / "media" / mid, start, end, width)


@app.post("/v1/projects/{pid}/media/{mid}/clips")
async def create_selected_clip(pid: str, mid: str, payload: dict):
    import math
    with store.project_db(pid) as db:
        if not db.execute("SELECT id FROM media WHERE id=?", (mid,)).fetchone():
            raise HTTPException(404)
    folder = store.ROOT / "projects" / pid / "media" / mid
    start, end = float(payload["start"]), float(payload["end"])
    duration = sf.info(folder / "analysis.flac").duration
    if not math.isfinite(start+end) or start < 0 or end > duration or not 0.1 <= end-start <= 30:
        raise ValueError("请选择 0.1–30 秒的有效素材区间")
    with sf.SoundFile(folder / ("vocals16.flac" if (folder/"vocals16.flac").exists() else "analysis.flac")) as f:
        f.seek(round(start*16000)); audio = f.read(round((end-start)*16000), dtype="float32")
    text = str(payload.get("text", "")) or await compute(models.transcribe, audio)
    cid = store.uid("clip")
    row = dict(id=cid, media_id=mid, start_ms=round(start*1000), end_ms=round(end*1000),
               start_sample=round(start*16000), end_sample=round(end*16000), text=text,
               dur_s=end-start, seed=int(payload.get("seed", True)))
    row.update(await asyncio.to_thread(studio.measure_clip, pid, row))
    from .subtitles import compare, reference_cues
    row.update(compare(reference_cues(folder), start, end, text))
    with store.project_db(pid) as db:
        keys=list(row)
        db.execute("INSERT INTO candidates("+",".join(keys)+") VALUES("+",".join("?" for _ in keys)+")", tuple(row.values()))
        return dict(db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone())


@app.post("/v1/projects/{pid}/match")
def match(pid: str, payload: dict):
    from .video_studio import match_candidates
    return match_candidates(pid,payload)


@app.get("/v1/projects/{pid}/review-queue")
def review_queue(pid: str):
    with store.project_db(pid) as db:
        ids={row[0] for row in db.execute('SELECT id FROM candidates WHERE deleted=0 AND '+studio.ACTIVE_CANDIDATES)}
    path=store.ROOT/'projects'/pid/'review-queue.json'
    value=json.loads(path.read_text()) if path.exists() else dict(matched=False,clip_ids=[])
    value['clip_ids']=[cid for cid in value['clip_ids'] if cid in ids]
    if isinstance(value.get('excluded'),dict):
        value['excluded']={cid:localized_texts(issues) for cid,issues in value['excluded'].items()}
    return value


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


@app.post("/v1/voices/{vid}/references")
async def reference_add(vid: str, payload: dict):
    return await asyncio.to_thread(studio.add_reference, vid, payload)


@app.post('/v1/voices/{vid}/breeze/train')
async def train_breeze_voice(vid: str, payload: dict):
    store.voice(vid)
    epochs = payload.get('epochs', 3)
    if isinstance(epochs, bool) or not isinstance(epochs, int) or not 1 <= epochs <= 3:
        raise ValueError('本地微调轮数须为 1–3')
    if INTERACTIVE.is_set():
        raise HTTPException(409, detail='请先结束当前语音任务，再开始后台微调')
    if _breeze_training_active():
        raise HTTPException(409, detail='已有 Breeze 微调任务正在运行')
    if next(item for item in models.catalog() if item['id'] == 'tts-breeze')['state'] == 'missing':
        raise ValueError('请先下载 Breeze TTS 2 · 8bit')
    if any(job.get('kind') == 'model' and job.get('state') == 'running' for job in list(studio.JOBS.values())):
        raise HTTPException(409, detail='请等待当前模型操作完成后再开始微调')
    from .breeze_training import run_job
    # Reserve before yielding to unloading: simultaneous requests cannot start
    # two acoustic training workers or race a fresh model load into memory.
    jid, work = studio.start_job('breeze-training', run_job, vid, epochs)
    async def begin():
        try:
            for mid in list(models.loaded):
                if models.entry(mid)['role'] in ('tts', 'llm', 'aligner', 'overlap'):
                    await compute(models.unload, mid)
            await asyncio.to_thread(work)
        except Exception as error:
            studio.JOBS[jid].update(state='error', message=str(error), error=type(error).__name__)
    asyncio.create_task(begin())
    return localized_job(studio.JOBS[jid])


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
    from datetime import datetime, timedelta, timezone
    with store.connect() as db:
        if CONFIG["history_days"]:
            cutoff = (datetime.now(timezone.utc)-timedelta(days=CONFIG["history_days"])).isoformat()
            db.execute("DELETE FROM history WHERE created_at<?", (cutoff,))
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
        path, media_type="application/x-ndjson", filename="echo-metrics.jsonl"
    )


class Events:
    def __init__(self, ws):
        self.ws, self.sid, self.seq = ws, store.uid("session"), 0
        self.lock = asyncio.Lock()

    async def send(self, kind, **values):
        prepare=getattr(self.ws,"prepare_event",None)
        if prepare: kind,values=await prepare(kind,values)
        async with self.lock:
            self.seq += 1
            await self.ws.send_json(dict(type=kind, session_id=self.sid, seq=self.seq,
                t_mono_ms=round(time.monotonic()*1000,3), **values))

    async def error(self, e):
        await self.send("error", code=type(e).__name__, message=localize(str(e)), retryable=False)


async def authorize(ws, token=TOKEN):
    if not hmac.compare_digest(ws.headers.get("authorization", ""), f"Bearer {token}"):
        await ws.close(code=4401)
        return False
    await ws.accept()
    return True


@app.websocket("/v1/playback/sink")
async def playback_sink(ws: WebSocket):
    if not await authorize(ws): return
    from .playback import hub
    try: await hub.attach(ws)
    except WebSocketDisconnect: pass
    except Exception:
        with contextlib.suppress(Exception): await ws.close(code=1011)


@app.post("/v1/asr/prepare")
async def prepare_asr(payload: dict | None = None):
    from .asr import prepare
    if INTERACTIVE.is_set():
        return {"prepared": False, "reason": "interactive_session_active"}
    INTERACTIVE.set()
    try:
        result = await compute(prepare)
        if payload and 'contextual_revision' in payload:
            correction_worker.enabled = bool(payload['contextual_revision'])
            if correction_worker.enabled:
                asyncio.create_task(correction_worker.prepare())
            else:
                await correction_worker.close()
        return result
    finally:
        INTERACTIVE.clear()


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
    from .asr import session

    await session(ws, events, start or await ws.receive_json(), CONFIG)


@app.post("/v1/tts/prepare")
async def prepare_speech(payload: dict):
    # Yield optional correction weights before measuring admission headroom.
    # A live Fn session retains priority and never waits for this background work.
    requested = time.monotonic()
    if INTERACTIVE.is_set():
        return await _prepare_speech(payload, requested)
    async with correction_worker.speech_scope():
        return await _prepare_speech(payload, requested)


def _speech_options(payload):
    if models.active_tts != 'tts-breeze':
        return None
    overrides = payload.get('breeze', {})
    if not isinstance(overrides, dict):
        raise ValueError('Breeze 声音设置须为对象')
    return validate_breeze({**CONFIG['breeze'], **overrides})


def _speech_reference(vid, index, options=None):
    if options is not None and options['mode'] == 'design':
        return None, '', 0
    voice = store.voice(vid)
    if not voice.get('references'):
        raise ValueError('请先添加参考录音')
    index = max(0, min(int(index), len(voice['references'])-1))
    ref = voice['references'][index]
    return store.ROOT/'voices'/voice['id']/ref['audio'], ref['text'], index


def _speech_splitter():
    from .tts import SpeechSplitter
    if models.active_tts == 'tts-breeze':
        from .breeze_options import text
        return SpeechSplitter(normalizer=text, merge_short_interjections=True)
    return SpeechSplitter()


async def _prepare_speech(payload: dict, requested):
    global _TTS_WARM_UNTIL
    from .memory_usage import available_memory_mb, system_memory_pressure_level
    from .tts import record_synthesis
    available = available_memory_mb()
    pressure, interactive = system_memory_pressure_level(), INTERACTIVE.is_set()
    state = dict(created_at=store.now(), available_mb=available, pressure=pressure, interactive=interactive)
    if _breeze_training_active():
        return dict(prepared=False, deferred=True, reason='background_training')
    # An existing model needs only bounded planning buffers. A cold quality
    # load still leaves about 2 GiB at warning admission. Critical pressure
    # always wins, and background work checks the live-input gate between calls.
    resident = models.active_tts in models.loaded
    target_model = models.active_tts
    minimum = 2048 if resident else (5120 if pressure == 2 else 4096)
    insufficient = (available is None and pressure == 2) or (available is not None and available < minimum)
    unrecovered_critical = _TTS_WARM_CANCELLED.is_set() and pressure not in (1, 2)
    if interactive or pressure == 4 or insufficient or unrecovered_critical:
        result = dict(prepared=False, deferred=True)
        await asyncio.to_thread(record_synthesis, store.ROOT, dict(state, **result), True)
        return result
    options = _speech_options(payload)
    reference, reference_text, _ = _speech_reference(payload.get('voice_id'), payload.get('reference_index', 0), options)
    preview = payload.get("preview_text", "")
    if not isinstance(preview, str) or len(preview) > 4000:
        raise ValueError("试听预备文本须为最多 4000 字的文字")
    complete_preview = payload.get('complete_preview', False)
    if not isinstance(complete_preview, bool):
        raise ValueError('complete_preview 须为布尔值')
    prompts = [clean_text(text) for text in _speech_splitter().feed(preview, final=True)][:16]
    _TTS_WARM_CANCELLED.clear()
    _TTS_WARM_UNTIL = time.monotonic() + 45
    try:
        preparing_started = requested
        def work():
            from .process_activity import ProcessActivity
            with ProcessActivity() as activity:
                arguments = (reference, reference_text)
                value = _resident_tts_call(models.prepare_tts, arguments,
                    asyncio_loop, prompts=prompts, cancelled=_TTS_WARM_GATE,
                    **({'options': options} if options is not None else {}),
                    **({'complete_preview': True} if complete_preview else {}))
                breeze_pair = (target_model == 'tts-breeze' and payload.get('paired') is not False
                               and os.environ.get('ECHO_BREEZE_PAIR', '1') == '1')
                if value.get('prepared') and (breeze_pair or (payload.get('paired') is True and options is None)):
                    from .qwen_pair import PairUnavailable
                    pair_started, prepared_pairs = time.monotonic(), 0
                    offsets = [0] if breeze_pair and len(prompts) >= 2 else ([] if breeze_pair else reversed(range(1, len(prompts)-1, 2)))
                    for offset in offsets:
                        if _TTS_WARM_GATE.is_set():
                            break
                        try:
                            pair = _resident_tts_call(models.prepare_tts_pair,
                                (*arguments, prompts[offset:offset+2]), asyncio_loop, cancelled=_TTS_WARM_GATE,
                                **({'options': options} if options is not None else {}))
                        except PairUnavailable:
                            break
                        prepared_pairs += int(pair.get('prepared', False))
                    if prompts and not _TTS_WARM_GATE.is_set():
                        _resident_tts_call(models.prepare_tts, arguments,
                            asyncio_loop, prompts=prompts[:1], cancelled=_TTS_WARM_GATE,
                            **({'options': options} if options is not None else {}))
                    value['prepared_pairs'] = prepared_pairs
                    value['pair_preparation_ms'] = round((time.monotonic()-pair_started)*1000, 2)
                value["helper_activity"] = bool(activity.token)
                return value
        asyncio_loop = asyncio.get_running_loop()
        result = await compute(work)
        # A critical notification can arrive while loading a model which was
        # absent from the notification handler's initial snapshot. Drain this
        # work before releasing that late allocation on the same model owner.
        if not result.get("prepared") and _TTS_WARM_CANCELLED.is_set() and target_model in models.loaded:
            await compute(models.unload, target_model)
            result["released_after_critical"] = True
        _TTS_WARM_UNTIL = time.monotonic() + 45 if result.get("prepared") else 0.0
        result["ready_ms"] = round((time.monotonic() - preparing_started) * 1000, 2)
    except Exception as error:
        # Keep text private even when tokenizer/prefill errors quote inputs.
        message = str(error).replace(str(store.ROOT), "<data>")
        if reference_text:
            message = message.replace(reference_text, '<reference>')
        for private_text in [preview, *prompts]:
            if private_text: message = message.replace(private_text, "<preview>")
        if preview:
            message = "试听文字预备失败"  # Exceptions can also quote only part of a draft.
        message = message[:400]
        import traceback
        frames = [dict(file=Path(x.filename).name, function=x.name, line=x.lineno)
                  for x in traceback.extract_tb(error.__traceback__)[-5:]]
        await asyncio.to_thread(record_synthesis, store.ROOT,
            dict(state, prepared=False, error_type=type(error).__name__, message=message, frames=frames), True)
        raise
    await asyncio.to_thread(record_synthesis, store.ROOT, dict(state, **result), True)
    return result


@contextlib.asynccontextmanager
async def _active_tts_lease():
    """Protect an in-flight phrase from warning eviction, independently of ASR.

    Event-loop-owned count includes overlapping/cancelling consumers while the
    serial model owner drains. Critical pressure and <2GiB headroom still win.
    A finite idle lease bridges sentence transitions; no permanent model pin.
    """
    global _TTS_ACTIVE, _TTS_WARM_UNTIL
    _TTS_ACTIVE += 1
    _TTS_WARM_UNTIL = time.monotonic() + 45
    try:
        yield
    finally:
        _TTS_ACTIVE -= 1
        _TTS_WARM_UNTIL = time.monotonic() + 45


async def synthesize_segment(events, text, vid, index, cancelled, speed=1.0, reference_index=0):
    started = time.monotonic()
    async with _active_tts_lease(), correction_worker.speech_scope():
        return await _synthesize_segment(events, text, vid, index, cancelled, speed, reference_index, started)


async def _release_competing_models_for_tts():
    """Yield optional models without making every playback cold-start ASR.

    A ready TTS model needs bounded working buffers, not another full load.
    Prefer releasing chat/analysis first; retain the exact warm ASR object when
    known normal/warning pressure and measured headroom cover playback plus a
    reserve. Warning alone does not justify discarding the next foreground
    decoder when both models are already resident. Critical pressure and
    unknown/insufficient readings still withdraw this admission.
    """
    from .memory_usage import available_memory_mb, system_memory_pressure_level
    available = available_memory_mb()
    pressure = system_memory_pressure_level()
    if pressure not in (2, 4) and (available is None or available >= 10240):
        return []
    released = []
    for mid in list(models.loaded):
        if models.entry(mid)["role"] in {"llm", "aligner", "overlap"}:
            await compute(models.unload, mid)
            released.append(mid)
    # Read again after optional allocations have actually left the serial owner.
    # Do not add their advertised sizes to an earlier, possibly stale reading.
    available = available_memory_mb()
    pressure = system_memory_pressure_level()
    resident = models.active_tts in models.loaded
    cold_size = models.entry(models.active_tts).get('size_gb', 0)*1024
    reserve = 4096 if resident else max(4096, cold_size+2048)
    keep_asr = pressure in (1, 2) and available is not None and available >= reserve
    if not keep_asr:
        for mid in list(models.loaded):
            if models.entry(mid)["role"] == "asr":
                await compute(models.unload, mid)
                released.append(mid)
    return released


def _resident_tts_call(function, arguments, loop, **keywords):
    """Share the serial owner's finite residency lease with recognition.

    Six GiB is a ceiling on existing buffers, never an allocation; on small
    devices the physical-memory bound is lower. Keep ready weights resident
    across short sentence gaps, and restore the original setting after idle.
    """
    from .asr import speech_memory
    from .scheduling import SPEECH_RESIDENCY_IDLE_SECONDS
    speech_memory.acquire(6144)
    try:
        result = function(*arguments, **keywords)
        if isinstance(result, dict):
            result['speech_residency_mb'] = round(speech_memory.limit/1048576, 2)
        return result
    finally:
        generation = speech_memory.release()
        if generation is not None and not loop.is_closed():
            def arm():
                loop.call_later(SPEECH_RESIDENCY_IDLE_SECONDS, lambda: asyncio.create_task(
                    compute(speech_memory.restore_if_idle, generation)))
            loop.call_soon_threadsafe(arm)


def _sentence_boundary(events, index):
    from .sentence_pcm import SentenceBoundaryPCM, SilenceCap
    if index == 0:
        events.tts_boundary_previous = None
    # Breeze only: cap long silent tails / pauses (ECHO_BREEZE_SILENCE_CAP=0 disables).
    cap = None
    if models.active_tts == 'tts-breeze' and os.environ.get('ECHO_BREEZE_SILENCE_CAP', '1') == '1':
        cap = SilenceCap(float(os.environ.get('ECHO_BREEZE_TAIL_KEEP_MS', 350)),
                         float(os.environ.get('ECHO_BREEZE_PAUSE_MAX_MS', 1000)))
    return SentenceBoundaryPCM(getattr(events, 'tts_boundary_previous', None), cap)


def _remember_sentence_boundary(events, text, boundary):
    from .sentence_pcm import pause_after
    events.tts_boundary_previous = (pause_after(text), boundary.trailing_ms)


async def _send_tts_pcm(events, pcm, rate, cancelled):
    for offset in range(0, len(pcm), 4800):
        if cancelled.is_set():
            break
        packet = pcm[offset:offset+4800]
        await events.ws.send_bytes(packet)
        sent = time.monotonic()
        previous = getattr(events, 'tts_supply_end', None)
        if previous is not None:
            events.tts_supply_gap_ms = max(events.tts_supply_gap_ms, max(0., sent-previous)*1000)
        events.tts_supply_end = max(previous or sent, sent)+len(packet)/(rate*2)


async def _synthesize_segment(events, text, vid, index, cancelled, speed, reference_index, started):
    if index == 0:
        events.tts_supply_end = None
        events.tts_supply_gap_ms = 0.0
    options = getattr(events, 'tts_options', None)
    path, reference_text, reference_index = _speech_reference(vid, reference_index, options)
    loop = asyncio.get_running_loop()
    from .pcm_bridge import PCMBridge
    queue = PCMBridge(loop, cancelled)
    all_audio = []
    rate = 24000
    first = None
    synthesis = {}
    boundary = _sentence_boundary(events, index)
    await events.send("segment", index=index, text=text)
    async def publish(pcm):
        nonlocal first
        if first is None:
            first = (time.monotonic()-started)*1000
        all_audio.append(pcm)
        await _send_tts_pcm(events, pcm, rate, cancelled)

    def output(audio, sr):
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        # Do not stall the model owner waiting for an event-loop acknowledgement
        # of each 80–240ms packet. A reserved, bounded slot is sufficient; only
        # a genuinely slow consumer applies backpressure.
        queue.put((pcm, sr))

    def work():
        failure = None
        try:
            # A model owner inherited from the app may otherwise stay on an
            # efficiency/background scheduling class while audio is requested.
            # Scope donation to this phrase; visual rendering keeps its higher
            # interactive class, and no priority survives cancel/failure.
            from .scheduling import SpeechPriority
            from .process_activity import ProcessActivity
            with ProcessActivity() as activity:
                # Playback synthesis is a foreground action. The GUI process
                # owns animation independently, so keep the serial Metal
                # owner at user-interactive QoS while it fills the stream.
                arguments = (clean_text(text), path, reference_text, output, cancelled, speed)
                if options is not None:
                    arguments += (options,)
                result = SpeechPriority(live_quality=0x21).run(_resident_tts_call, (
                    models.synthesize, arguments, loop))
                if isinstance(result, dict):
                    result["helper_activity"] = bool(activity.token)
            if isinstance(result, dict):
                synthesis.update(result)
        except Exception as e:
            if not cancelled.is_set():
                failure = e
        finally:
            queue.finish(failure)

    task = loop.run_in_executor(EXECUTOR, work)
    completed = False
    try:
        while True:
            result = await queue.get()
            if result is None:
                completed = True
                break
            if isinstance(result, Exception):
                completed = True  # This error already is the ordered terminal.
                await task
                raise result
            pcm, rate = result
            if cancelled.is_set():
                continue
            for part in boundary.feed(pcm):
                await publish(part)
        await task
        if not cancelled.is_set():
            for part in boundary.finish():
                await publish(part)
            _remember_sentence_boundary(events, text, boundary)
    finally:
        if not completed:
            cancelled.set()

            # Keep draining so an interrupted producer cannot deadlock the shared executor.
            async def drain():
                # The executor future can be done before its queued PCM and
                # terminal callbacks run. Drain through the ordered terminal,
                # so repeated cancellation releases every reserved packet.
                async with _active_tts_lease():
                    while True:
                        value = await queue.get()
                        if value is None or isinstance(value, Exception):
                            break
                    await task

            asyncio.create_task(drain())
    duration = sum(map(len, all_audio)) / (rate * 2)
    metric = dict(
        index=index,
        first_audio_ms=first or 0,
        first_audio_mono_ms=started * 1000 + (first or 0),
        rtf=(time.monotonic() - started) / max(duration, 0.001),
        duration_s=duration,
        max_pcm_supply_gap_ms=round(getattr(events, "tts_supply_gap_ms", 0.0), 2),
        memory_released=getattr(events, "tts_memory_released", []),
        pcm_bridge=queue.metrics(),
        boundary_pause_ms=boundary.added_samples/24,
        source_duration_s=boundary.source_samples/24000,
        synthesis=synthesis,
    )
    from .tts import record_synthesis
    await asyncio.to_thread(record_synthesis, store.ROOT, dict(
        session=events.sid, voice=vid, reference_index=reference_index,
        created_at=store.now(), cancelled=cancelled.is_set(), **metric))
    await events.send("segment_done", **metric)
    return b"".join(all_audio), metric


async def synthesize_pair_segments(events, texts, vid, index, cancelled, reference_index=0):
    """Candidate route, bounded handoff and normal sentence events/PCM format."""
    async with _active_tts_lease(), correction_worker.speech_scope():
        return await _synthesize_pair_segments(events, texts, vid, index, cancelled, reference_index)


async def _synthesize_pair_segments(events, texts, vid, index, cancelled, reference_index):
    started = time.monotonic()
    if index == 0:
        events.tts_supply_end, events.tts_supply_gap_ms = None, 0.0
    options = getattr(events, 'tts_options', None)
    path, reference_text, reference_index = _speech_reference(vid, reference_index, options)
    loop = asyncio.get_running_loop()
    from .pcm_bridge import PCMBridge
    bridge = PCMBridge(loop, cancelled)
    audio, first = [[], []], [None, None]
    boundaries = [None, None]
    synthesis = {}
    def output(lane, wave, rate):
        pcm = (np.clip(wave, -1, 1)*32767).astype('<i2').tobytes()
        bridge.put((lane, pcm, rate))
    def work():
        error = None
        try:
            from .process_activity import ProcessActivity
            from .scheduling import SpeechPriority
            with ProcessActivity() as activity:
                arguments = (texts, path, reference_text, output, cancelled)
                if options is not None:
                    arguments += (options,)
                result = SpeechPriority(live_quality=0x21).run(_resident_tts_call, (
                    models.synthesize_pair, arguments, loop))
                result['helper_activity'] = bool(activity.token)
                synthesis.update(result)
        except Exception as failure:
            if not cancelled.is_set():
                error = failure
        finally:
            bridge.finish(error)
    task = loop.run_in_executor(EXECUTOR, work)
    completed, current = False, None
    async def publish(lane, pcm):
        if first[lane] is None:
            first[lane] = (time.monotonic()-started)*1000
        audio[lane].append(pcm)
        await _send_tts_pcm(events, pcm, 24000, cancelled)
    async def finish_boundary(lane):
        for part in boundaries[lane].finish():
            await publish(lane, part)
        _remember_sentence_boundary(events, texts[lane], boundaries[lane])
    try:
        while True:
            item = await bridge.get()
            if item is None:
                completed = True
                break
            if isinstance(item, Exception):
                completed = True
                await task
                raise item
            lane, pcm, rate = item
            if cancelled.is_set():
                continue
            if lane != current:
                if lane not in (0, 1) or current == 1:
                    raise RuntimeError('双句输出顺序异常')
                if current is not None:
                    await finish_boundary(current)
                current = lane
                boundaries[lane] = _sentence_boundary(events, index+lane)
                await events.send('segment', index=index+lane, text=texts[lane])
            for part in boundaries[lane].feed(pcm):
                await publish(lane, part)
        await task
        if current is not None and not cancelled.is_set():
            await finish_boundary(current)
    finally:
        if not completed:
            cancelled.set()
            async def drain():
                async with _active_tts_lease():
                    while True:
                        value = await bridge.get()
                        if value is None or isinstance(value, Exception):
                            break
                    await task
            asyncio.create_task(drain())
    from .tts import record_synthesis
    metrics = []
    for lane in range(2):
        pcm = b''.join(audio[lane])
        duration = len(pcm)/(24000*2)
        metric = dict(index=index+lane, first_audio_ms=first[lane] or 0,
            first_audio_mono_ms=started*1000+(first[lane] or 0),
            rtf=(time.monotonic()-started)/max(duration, .001), duration_s=duration,
            pair_candidate=True, pair_first_index=index, pair_lane=lane,
            boundary_pause_ms=boundaries[lane].added_samples/24 if boundaries[lane] else 0,
            source_duration_s=boundaries[lane].source_samples/24000 if boundaries[lane] else 0,
            max_pcm_supply_gap_ms=round(getattr(events, 'tts_supply_gap_ms', 0.), 2),
            pcm_bridge=bridge.metrics(), synthesis=synthesis)
        await asyncio.to_thread(record_synthesis, store.ROOT, dict(session=events.sid,
            voice=vid, reference_index=reference_index, created_at=store.now(),
            cancelled=cancelled.is_set(), **metric))
        await events.send('segment_done', **metric)
        metrics.append(metric)
    return [b''.join(chunks) for chunks in audio], metrics


async def synthesize_lane_stream(events, source, texts, vid, index, cancelled, reference_index=0):
    """Breeze continuous lanes: one call for the whole sentence stream."""
    async with _active_tts_lease(), correction_worker.speech_scope():
        return await _synthesize_lane_stream(events, source, texts, vid, index, cancelled, reference_index)


async def _synthesize_lane_stream(events, source, texts, vid, index, cancelled, reference_index):
    started = time.monotonic()
    if index == 0:
        events.tts_supply_end, events.tts_supply_gap_ms = None, 0.0
    options = getattr(events, 'tts_options', None)
    path, reference_text, reference_index = _speech_reference(vid, reference_index, options)
    loop = asyncio.get_running_loop()
    from .pcm_bridge import PCMBridge
    bridge = PCMBridge(loop, cancelled)
    synthesis = {}
    def output(seq, wave, rate):
        pcm = (np.clip(wave, -1, 1)*32767).astype('<i2').tobytes()
        bridge.put((seq, pcm, rate))
    def work():
        error = None
        try:
            from .process_activity import ProcessActivity
            from .scheduling import SpeechPriority
            with ProcessActivity() as activity:
                arguments = (source, path, reference_text, output, cancelled)
                if options is not None:
                    arguments += (options,)
                result = SpeechPriority(live_quality=0x21).run(_resident_tts_call, (
                    models.synthesize_stream, arguments, loop))
                result['helper_activity'] = bool(activity.token)
                synthesis.update(result)
        except Exception as failure:
            if not cancelled.is_set():
                error = failure
        finally:
            bridge.finish(error)
    task = loop.run_in_executor(EXECUTOR, work)
    completed, current, packets, metrics = False, None, [], []
    audio, first, boundary = [], None, None
    async def publish(pcm):
        nonlocal first
        if first is None:
            first = (time.monotonic()-started)*1000
        audio.append(pcm)
        packets.append(pcm)
        await _send_tts_pcm(events, pcm, 24000, cancelled)
    async def close_segment():
        nonlocal audio, first, boundary
        for part in boundary.finish():
            await publish(part)
        _remember_sentence_boundary(events, texts[current], boundary)
        duration = sum(len(pcm) for pcm in audio)/(24000*2)
        metric = dict(index=index+current, first_audio_ms=first or 0,
            first_audio_mono_ms=started*1000+(first or 0),
            rtf=(time.monotonic()-started)/max(duration, .001), duration_s=duration,
            lane_stream=True, boundary_pause_ms=boundary.added_samples/24,
            source_duration_s=boundary.source_samples/24000,
            max_pcm_supply_gap_ms=round(getattr(events, 'tts_supply_gap_ms', 0.), 2),
            pcm_bridge=bridge.metrics(), synthesis=dict(synthesis))
        metrics.append(metric)
        audio, first, boundary = [], None, None
        await events.send('segment_done', **metric)
    try:
        while True:
            item = await bridge.get()
            if item is None:
                completed = True
                break
            if isinstance(item, Exception):
                completed = True
                await task
                raise item
            seq, pcm, rate = item
            if cancelled.is_set():
                continue
            if seq != current:
                # A sentence with nothing readable finishes silently, so seq may skip.
                if current is not None and seq <= current:
                    raise RuntimeError('连续合成输出顺序异常')
                if current is not None:
                    await close_segment()
                current = seq
                boundary = _sentence_boundary(events, index+seq)
                await events.send('segment', index=index+seq, text=texts[seq])
            for part in boundary.feed(pcm):
                await publish(part)
        await task
        if current is not None and not cancelled.is_set():
            await close_segment()
    finally:
        if not completed:
            cancelled.set()
            async def drain():
                async with _active_tts_lease():
                    while True:
                        value = await bridge.get()
                        if value is None or isinstance(value, Exception):
                            break
                    await task
            asyncio.create_task(drain())
    from .tts import record_synthesis
    for metric in metrics:
        metric['synthesis'] = synthesis
        await asyncio.to_thread(record_synthesis, store.ROOT, dict(session=events.sid,
            voice=vid, reference_index=reference_index, created_at=store.now(),
            cancelled=cancelled.is_set(), **metric))
    return b''.join(packets), len(metrics), synthesis


async def _stream_breeze_lanes(events, sentences, initial, vid, cancelled, reference_index):
    """Feed the rest of the sentence stream to Breeze lanes from a worker thread."""
    import queue
    from .breeze_pair import WAIT
    from .qwen_pair import PairUnavailable
    handoff, texts = queue.Queue(), []
    for text in initial:
        handoff.put(text)
    async def pump():
        while True:
            item = await sentences.get()
            handoff.put(item)
            if item is None or isinstance(item, Exception):
                return
    pumping = asyncio.create_task(pump())
    def take(block):
        while True:
            try:
                item = handoff.get(timeout=.02) if block else handoff.get_nowait()
            except queue.Empty:
                if not block:
                    return WAIT
                if cancelled.is_set():
                    return None
                continue
            if isinstance(item, Exception):
                raise item
            if item is not None:
                texts.append(item)
            return item
    try:
        pcm, count, _ = await synthesize_lane_stream(events, take, texts, vid, 0, cancelled, reference_index)
        return pcm, count
    except PairUnavailable:
        # Raised before any PCM: read every sentence with the original single path.
        chunks, index = [], 0
        pending = list(texts)
        while not cancelled.is_set():
            text = pending.pop(0) if pending else await asyncio.to_thread(take, True)
            if text is None:
                break
            pcm, _ = await synthesize_segment(events, text, vid, index, cancelled, 1.0, reference_index)
            chunks.append(pcm)
            index += 1
        return b''.join(chunks), index
    finally:
        pumping.cancel()
        await asyncio.gather(pumping, return_exceptions=True)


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
    if _breeze_training_active():
        raise ValueError('后台微调进行中，请暂停或等待完成后再合成；Fn 听写仍可使用')
    if start.get("sample_rate", 24000) != 24000:
        raise ValueError("TTS 输出固定为 24kHz PCM16")
    vid = start.get("voice_id")
    events.tts_options = _speech_options(start)
    _speech_reference(vid, start.get('reference_index', 0), events.tts_options)
    events.tts_memory_released = await _release_competing_models_for_tts()
    cancelled = threading.Event()
    incoming = asyncio.Queue(maxsize=64)

    async def receive():
        try:
            while True:
                data = await ws.receive_json()
                if not isinstance(data, dict):
                    raise ValueError('语音合成消息须为 JSON 对象')
                if data.get("type") == "cancel":
                    cancelled.set()
                    await incoming.put({"type": "end"})
                    return
                await incoming.put(data)
        except (WebSocketDisconnect, RuntimeError):
            cancelled.set()
            await incoming.put({"type": "end"})
        except Exception as failure:
            await incoming.put(failure)

    receiver = asyncio.create_task(receive())
    splitter = _speech_splitter()
    sentences = asyncio.Queue(maxsize=4)
    async def split_input():
        produced = 0
        try:
            while not cancelled.is_set():
                data = await incoming.get()
                if isinstance(data, Exception):
                    raise data
                # A text message with final=true carries the whole remaining
                # input, so the sentence count is known before any synthesis.
                ended = data.get('type') == 'end' or (data.get('type') == 'text' and data.get('final') is True)
                delta = data.get('delta', '')
                phrases = list(splitter.feed(delta if isinstance(delta, str) else '', final=ended))
                if ended and data.get('final') is True:
                    await events.send('segment_plan', total=produced + len(phrases))
                for phrase in phrases:
                    if cancelled.is_set():
                        return
                    await sentences.put(phrase)
                    produced += 1
                if ended:
                    await sentences.put(None)
                    return
        except Exception as failure:
            await sentences.put(failure)
    producer = asyncio.create_task(split_input())
    path = store.ROOT / "exports" / f"{events.sid}.wav"
    output_file = sf.SoundFile(path, mode="w", samplerate=24000, channels=1, subtype="PCM_16")
    index = 0
    try:
        await events.send("ready", sample_rate=24000, format="pcm_s16le",
                          memory_released=events.tts_memory_released)
        while not cancelled.is_set():
            text = await sentences.get()
            if isinstance(text, Exception):
                raise text
            if text is None:
                break
            group, ended = [text], False
            # Never wait for a second sentence or slow the first response.
            # This path remains explicit/opt-in until native/listening gates.
            breeze_pair = (models.active_tts == 'tts-breeze' and start.get('paired') is not False
                           and os.environ.get('ECHO_BREEZE_PAIR', '1') == '1')
            if (breeze_pair or (start.get('paired') is True and events.tts_options is None and index > 0)) and float(start.get('speed', 1)) == 1:
                try:
                    following = sentences.get_nowait()
                    if isinstance(following, Exception):
                        raise following
                    if following is None:
                        ended = True
                    else:
                        group.append(following)
                except asyncio.QueueEmpty:
                    pass
            if (breeze_pair and index == 0 and not ended and float(start.get('speed', 1)) == 1
                    and os.environ.get('ECHO_BREEZE_LANES', '1') == '1'):
                from .breeze_options import instruction, validate as breeze_validate
                if not instruction(events.tts_options) and breeze_validate(events.tts_options)['mode'] != 'design':
                    await events.send('playback_plan', startup_buffer_ms=3000,
                                      policy='breeze-original-continuous-lanes-v1')
                    pcm, count = await _stream_breeze_lanes(events, sentences, group, vid, cancelled,
                        start.get('reference_index', 0))
                    output_file.write(np.frombuffer(pcm, dtype='<i2'))
                    index += count
                    break
            if breeze_pair and index == 0 and not ended:
                from .breeze_options import instruction
                if not instruction(events.tts_options):
                    await events.send('playback_plan', startup_buffer_ms=3000,
                                      policy='breeze-original-ordered-pair-v1')
            if len(group) == 2:
                from .qwen_pair import PairUnavailable
                try:
                    packets, _ = await synthesize_pair_segments(events, group, vid, index,
                        cancelled, start.get('reference_index', 0))
                    for pcm in packets:
                        output_file.write(np.frombuffer(pcm, dtype='<i2'))
                    index += 2
                    group = []
                except PairUnavailable:
                    pass  # Only raised before any PCM; preserve scalar support.
            for text in group:
                pcm, _ = await synthesize_segment(
                    events, text, vid, index, cancelled, float(start.get("speed", 1)), start.get("reference_index", 0)
                )
                output_file.write(np.frombuffer(pcm, dtype="<i2"))
                index += 1
                if cancelled.is_set():
                    break
            if ended:
                break
        output_file.close()
        if index and not cancelled.is_set():
            await events.send("done", audio_path=str(path), segments=index)
        else:
            path.unlink(missing_ok=True)
            await events.send("cancelled" if cancelled.is_set() else "done")
    finally:
        output_file.close()
        cancelled.set()
        receiver.cancel()
        producer.cancel()
        await asyncio.gather(receiver, producer, return_exceptions=True)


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
    from .llm import stream_reply, ReplyCache

    start = start or await ws.receive_json()
    if _breeze_training_active():
        raise ValueError('后台微调进行中，请暂停或等待完成后再开始对话；Fn 听写仍可使用')
    vid = start.get("voice_id")
    events.tts_options = _speech_options(start)
    _speech_reference(vid, start.get('reference_index', 0), events.tts_options)
    # Fail before opening a conversation when the offline model is absent.
    if next(x for x in models.catalog() if x["id"] == models.active_llm)["state"] == "missing":
        raise ValueError("请在设置的本地模型中下载 Qwen 对话模型；无需 API Key")
    messages = []
    reply_cache = ReplyCache()
    inbox = asyncio.Queue(maxsize=16)
    cancelled = threading.Event()
    active = False
    ended = False

    async def spoken_text(text, timings):
        await inbox.put(dict(type="user_text", text=text, _timings=timings))

    async def spoken_interrupt():
        if active and not cancelled.is_set():
            cancelled.set()
            await events.send("barge_in")

    from .conversation_audio import AudioInput
    audio_input = AudioInput(events, spoken_text, spoken_interrupt, CONFIG, start.get("context", {}))

    async def receive():
        nonlocal ended
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    raise WebSocketDisconnect()
                if message.get("bytes") is not None:
                    await audio_input.feed(message["bytes"])
                    continue
                event = json.loads(message.get("text", "{}"))
                kind = event.get("type")
                if kind in ["playback_started", "playback_finished"]:
                    turn_id = str(event.get("turn_id", ""))
                    receipt = time.monotonic()*1000
                    actual = float(event.get("client_mono_ms", receipt))
                    same_clock = event.get("clock") == "mac_uptime" and abs(actual-receipt) < 60000
                    with store.connect() as db:
                        row = db.execute("SELECT data FROM metrics WHERE id=?",(turn_id,)).fetchone()
                        if row:
                            record = json.loads(row[0])
                            record[kind] = actual if same_clock else receipt
                            record["playback_clock"] = "mac_uptime" if same_clock else "server_receipt"
                            if kind == "playback_started": record["audible_response_ms"] = record[kind]-record["user_end"]
                            db.execute("UPDATE metrics SET data=? WHERE id=?",(json.dumps(record),turn_id))
                    continue
                if kind in ["end", "cancel"]:
                    ended = True
                    cancelled.set()
                    await inbox.put(None)
                    return
                if kind == "barge_in" or (kind == "user_text" and active):
                    cancelled.set()
                    await events.send("barge_in")
                if kind == "user_text" and str(event.get("text", "")).strip():
                    await inbox.put(event)
        except Exception as e:
            ended = True
            cancelled.set()
            if not isinstance(e, (WebSocketDisconnect, RuntimeError)):
                await events.error(e)
            await inbox.put(None)

    receiver = asyncio.create_task(receive())
    await events.send("ready", sample_rate=24000, llm="local-mlx")
    INTERACTIVE.set()
    try:
        while not ended:
            user = await inbox.get()
            if user is None:
                return
            text = str(user["text"]).strip()[:8000]
            cancelled = threading.Event()
            active = True
            timings = {"user_end": time.monotonic()*1000, "asr_final": time.monotonic()*1000, **user.get("_timings",{})}
            turn_id = store.uid("turn")
            with store.connect() as db:
                db.execute("INSERT INTO metrics VALUES(?,?,?)", (turn_id,json.dumps(dict(id=turn_id,backend="local-mlx",input_kind="voice" if user.get("_timings") else "text",**timings)),store.now()))
            sentences = asyncio.Queue(maxsize=4)
            await events.send("user_final", text=text, turn_id=turn_id)
            messages.append(dict(role="user", content=text))
            answer = ""

            async def generate():
                nonlocal answer
                from .text import idle_ticks
                splitter = _speech_splitter()
                try:
                    source = stream_reply(messages, CONFIG["system_prompt"], cancelled, cache=reply_cache)
                    async for delta in idle_ticks(source):
                        if delta:
                            timings.setdefault("llm_first_token", time.monotonic() * 1000)
                            answer += delta
                            await events.send("llm_delta", delta=delta)
                        for phrase in splitter.feed(delta or ""):
                            timings.setdefault("first_sentence", time.monotonic() * 1000)
                            await sentences.put(phrase)
                    for phrase in splitter.feed(final=True):
                        timings.setdefault("first_sentence",time.monotonic()*1000)
                        await sentences.put(phrase)
                finally:
                    if not cancelled.is_set():
                        await sentences.put(None)

            async def speak():
                index = 0
                while not cancelled.is_set():
                    phrase = await sentences.get()
                    if phrase is None:
                        break
                    _, metric = await synthesize_segment(events, phrase, vid, index, cancelled, reference_index=start.get("reference_index", 0))
                    if index == 0:
                        timings["tts_first_audio"] = metric["first_audio_mono_ms"]
                    index += 1

            async def cancellation():
                while not cancelled.is_set():
                    await asyncio.sleep(0.02)

            tasks = [asyncio.create_task(generate()), asyncio.create_task(speak())]
            control = asyncio.create_task(cancellation())
            both = asyncio.gather(*tasks)
            try:
                done, _ = await asyncio.wait([both, control], return_when=asyncio.FIRST_COMPLETED)
                if control in done:
                    both.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await both
                else:
                    await both
                    if answer:
                        messages.append(dict(role="assistant", content=answer))
                    messages[:] = messages[-20:]
                    record = dict(id=turn_id, backend="local-mlx", input_kind="voice" if user.get("_timings") else "text", **timings)
                    if "tts_first_audio" in timings:
                        record["response_ms"] = timings["tts_first_audio"] - timings["user_end"]
                    with store.connect() as db:
                        previous = db.execute("SELECT data FROM metrics WHERE id=?",(turn_id,)).fetchone()
                        record = {**(json.loads(previous[0]) if previous else {}),**record}
                        db.execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?)", (record["id"], json.dumps(record), store.now()))
                    await events.send("metrics", **record)
                    await events.send("turn_done")
            finally:
                cancelled.set()
                control.cancel()
                if not both.done():
                    both.cancel()
                await asyncio.gather(both, control, return_exceptions=True)
                await asyncio.gather(*tasks, return_exceptions=True)
                active = False
                if messages and messages[-1]["role"] == "user":
                    messages.pop()
    finally:
        cancelled.set()
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)
        await audio_input.close()
        INTERACTIVE.clear()


@app.post("/v1/training/preflight")
@app.post("/v1/training/jobs")
def remote_training_removed():
    raise HTTPException(410, "远程训练已移除；所有模型和音色在本机运行")


@app.post("/v1/eval/voice")
async def evaluate(payload: dict):
    from .evaluation import evaluate

    store.voice(payload["voice_id"])
    jid, work = studio.start_job("evaluation", evaluate, payload["voice_id"])
    asyncio.create_task(asyncio.to_thread(work))
    return localized_job(studio.JOBS[jid])


async def maintenance():
    while True:
        await asyncio.sleep(30)
        if correction_worker.ready and time.monotonic() - correction_worker.last_request > 60:
            await correction_worker.close()
            correction_worker.idle_released = True
        if not INTERACTIVE.is_set():
            for mid in list(models.loaded):
                role = models.entry(mid)["role"]
                if (role == 'tts' and time.monotonic()-models.last_tts > 60) or (role == 'llm' and time.monotonic()-models.last_llm > 90):
                    await compute(models.unload, mid)


@app.get("/v1/robot/config")
def robot_status():
    return dict(
        enabled=ROBOT["server"] is not None, port=ROBOT["port"], format="pcm_s16le", host=ROBOT.get("host","0.0.0.0")
    )


@app.post("/v1/robot/config")
async def robot_config(payload: dict):
    # Validate and reserve a replacement listener before touching a working one.
    enabled = bool(payload.get("enabled"))
    sock = None
    if enabled:
        token = payload.get("token", "")
        if not isinstance(token, str) or len(token) < 24:
            raise ValueError("机器人 token 至少 24 字符")
        import socket
        import uvicorn
        from .bridge import robot_app

        port = int(payload.get("port", 8765))
        host = payload.get("host", "0.0.0.0")
        if host not in ["127.0.0.1", "0.0.0.0"]:
            raise ValueError("无效桥接监听范围")
        if not (1024 <= port <= 65535 or (host == "127.0.0.1" and port == 0)):
            raise ValueError("桥接端口应在 1024–65535 之间")
        if ROBOT["server"] and ROBOT["port"] == port and ROBOT["host"] == host:
            os.environ["ECHO_ROBOT_TOKEN"] = token
            return robot_status()
        sock = socket.socket()
        try:
            sock.bind((host, port))
            sock.listen(16)
        except OSError as exc:
            sock.close()
            raise ValueError("无法监听该端口，请选择一个空闲端口") from exc
    try:
        if ROBOT["server"]:
            ROBOT["server"].should_exit = True
            await ROBOT["task"]
            ROBOT.update(server=None, task=None, port=0)
        if enabled:
            os.environ["ECHO_ROBOT_TOKEN"] = token
            server = uvicorn.Server(uvicorn.Config(robot_app, log_level="warning", access_log=False))
            ROBOT.update(server=server, port=sock.getsockname()[1], host=host,
                         task=asyncio.create_task(server.serve(sockets=[sock])))
            sock = None  # Ownership transferred to uvicorn.
            await asyncio.sleep(0.1)
        return robot_status()
    finally:
        if sock is not None:
            sock.close()


@app.get('/v1/projects/location')
def project_location_status():
    from .project_location import location
    return location()


@app.post('/v1/projects/location')
async def relocate_projects(payload: dict):
    from .project_location import MOVING, move
    if not isinstance(payload.get('path'), str) or not payload['path'].strip(): raise ValueError('请选择空的目标文件夹')
    with _MUTATION_LOCK:
        if _ACTIVE_MUTATIONS > 1 or INTERACTIVE.is_set() or any(job.get('state')=='running' for job in studio.JOBS.values()):
            raise HTTPException(409,detail='请等待语音和后台任务结束，再迁移项目')
        MOVING.set()
    def migrate(jid):
        try: move(payload['path'],studio.JOBS[jid])
        finally: MOVING.clear()
    try:
        jid,work=studio.start_job('project-move',migrate)
        asyncio.create_task(asyncio.to_thread(work))
        return localized_job(studio.JOBS[jid])
    except BaseException:
        MOVING.clear();raise


def project_preferences(pid):
    with store.project_db(pid): pass
    path=store.ROOT/'projects'/pid/'settings.json'
    return json.loads(path.read_text()) if path.exists() else {}


@app.get('/v1/projects/{pid}/preferences')
def get_project_preferences(pid: str): return project_preferences(pid)


@app.post('/v1/projects/{pid}/preferences')
def set_project_preferences(pid: str,payload: dict):
    import math
    values=project_preferences(pid)
    if 'threshold' in payload:
        threshold=float(payload['threshold'])
        if not math.isfinite(threshold) or not -2<=threshold<=1.05: raise ValueError('无效匹配阈值')
        values['threshold']=threshold
    path=store.ROOT/'projects'/pid/'settings.json'
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(values));temporary.replace(path)
    return values


@app.post('/v1/projects/{pid}/calibration')
async def speaker_calibration(pid: str,payload: dict):
    from .calibration import calibrate
    return await asyncio.to_thread(calibrate,pid,float(payload.get('penalty',0.5)))


@app.post('/v1/diagnostics/check')
async def diagnostics_check(payload: dict):
    from .diagnostics import check
    if INTERACTIVE.is_set(): raise HTTPException(409,detail='请先结束当前语音任务，再运行自检')
    jid,work=studio.start_job('self-test',lambda jid:check(models,jid, bool(payload.get('load_models',True))))
    asyncio.create_task(asyncio.to_thread(work))
    return localized_job(studio.JOBS[jid])


@app.post('/v1/projects/{pid}/seeds')
def set_target_seeds(pid: str,payload: dict):
    ids=payload.get('clip_ids',[])
    seed=payload.get('seed',1)
    if not isinstance(ids,list) or not ids or len(ids)>1000 or any(not isinstance(cid,str) for cid in ids) or seed not in [0,1]:
        raise ValueError('无效的种子片段选择')
    ids=list(dict.fromkeys(ids))
    with store.project_db(pid) as db:
        rows=store.rows(db,'SELECT * FROM candidates WHERE deleted=0 AND '+studio.ACTIVE_CANDIDATES+' AND id IN ('+','.join('?' for _ in ids)+')',ids)
        if len(rows)!=len(ids): raise ValueError('部分片段不存在，请刷新后再试')
        for cid in ids: db.execute("UPDATE candidates SET seed=?,status=CASE WHEN ?=1 AND status='rejected' THEN 'accepted' ELSE status END WHERE id=?",(seed,seed,cid))
        return store.rows(db,'SELECT * FROM candidates WHERE id IN ('+','.join('?' for _ in ids)+')',ids)
