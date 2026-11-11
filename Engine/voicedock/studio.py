"""Resumable disk-backed media processing. No full-video memory allocations."""

import hashlib
import contextlib
import json
import math
import os
import shutil
import subprocess
import signal
import sys
import threading
import time
import zipfile
from pathlib import Path
import numpy as np
import soundfile as sf
from . import store
from .models import models, EXECUTOR, INTERACTIVE

JOBS = {}
_LOCAL = threading.local()
_STUDIO_LOCK = threading.Lock()
FFMPEG = (
    os.getenv("VOICEDOCK_FFMPEG")
    or shutil.which("ffmpeg")
    or "/opt/homebrew/bin/ffmpeg"
)
FFPROBE = (
    os.getenv("VOICEDOCK_FFPROBE")
    or shutil.which("ffprobe")
    or "/opt/homebrew/bin/ffprobe"
)


def run(args,on_poll=None):
    process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
    from .memory_usage import track_background,forget_background
    track_background(process.pid,'ocr' if Path(args[0]).name == 'SubtitleOCR' else 'media')
    job=getattr(_LOCAL,"job",None)
    suspended=False
    resumed_message=None
    pause_began=None
    if job:
        try: os.setpriority(os.PRIO_PROCESS,process.pid,19)
        except OSError: pass
    try:
        while True:
            try:
                stdout,stderr=process.communicate(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                if job and job.get("cancel"): raise InterruptedError("任务已暂停，已完成的阶段可继续复用")
                pause=bool(job and INTERACTIVE.is_set())
                if pause!=suspended and process.poll() is None:
                    try: os.killpg(process.pid,signal.SIGSTOP if pause else signal.SIGCONT)
                    except ProcessLookupError: pass
                    suspended=pause
                    if pause:
                        pause_began=time.perf_counter()
                        resumed_message=job.get('message','处理中')
                        job["message"]="等待听写或对话完成，后台处理已暂停"
                    else:
                        job['background_wait_s']=job.get('background_wait_s',0)+time.perf_counter()-pause_began
                        pause_began=None
                        if job.get('message')=='等待听写或对话完成，后台处理已暂停': job['message']=resumed_message
                if on_poll: on_poll()
        if process.returncode: raise RuntimeError(stderr[-1600:])
        return stdout
    finally:
        if pause_began is not None:
            job['background_wait_s']=job.get('background_wait_s',0)+time.perf_counter()-pause_began
        forget_background(process.pid)
        if process.poll() is None:
            if suspended:
                with contextlib.suppress(ProcessLookupError): os.killpg(process.pid,signal.SIGCONT)
            with contextlib.suppress(ProcessLookupError): os.killpg(process.pid,signal.SIGTERM)
            try: process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError): os.killpg(process.pid,signal.SIGKILL)
                process.communicate()


def probe(path):
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise ValueError("请选择音频或视频文件")
    data = json.loads(
        run(
            [
                FFPROBE,
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(p),
            ]
        )
    )
    with p.open("rb") as f:
        head = f.read(1024 * 1024)
        f.seek(max(0, p.stat().st_size - 1024 * 1024))
        tail = f.read(1024 * 1024)
    data.update(
        size=p.stat().st_size, fingerprint=hashlib.sha256(head + tail).hexdigest()
    )
    return data


def add_media(pid, path, audio_stream=0, subtitle_stream=None):
    data = probe(path)
    tracks=[stream for stream in data.get("streams",[]) if stream.get("codec_type")=="audio"]
    if not 0 <= audio_stream < len(tracks): raise ValueError("素材没有所选音轨")
    mid = store.uid("media")
    data["audio_stream"] = audio_stream
    data["subtitle_stream"] = subtitle_stream
    data["name"] = Path(path).name
    folder = store.ROOT / "projects" / pid / "media" / mid
    folder.mkdir(parents=True)
    (folder / "media.json").write_text(json.dumps(data, ensure_ascii=False))
    with store.project_db(pid) as db:
        db.execute(
            "INSERT INTO media VALUES(?,?,?)",
            (mid, str(Path(path).resolve()), json.dumps(data)),
        )
    return dict(id=mid, path=path, data=data)


# Soft removal preserves original files, cached analysis, clips and timeline edits.
ACTIVE_CANDIDATES = "media_id NOT IN (SELECT id FROM media WHERE COALESCE(json_extract(data,'$.removed_at'),'')!='')"

def media_records(pid, removed=False):
    with store.project_db(pid) as db:
        rows=store.rows(db,"SELECT * FROM media ORDER BY rowid")
    records=[dict(row,data=json.loads(row['data'])) for row in rows]
    return [row for row in records if bool(row['data'].get('removed_at')) == removed]

def set_media_removed(pid,mid,removed):
    if any(job.get('project_id')==pid and job.get('state')=='running' for job in JOBS.values()):
        raise ValueError('请先暂停项目处理，再移除或恢复素材')
    with store.project_db(pid) as db:
        row=db.execute('SELECT * FROM media WHERE id=?',(mid,)).fetchone()
        if not row: raise ValueError('素材不存在')
        data=json.loads(row['data'])
        if removed: data.setdefault('removed_at',store.now())
        else: data.pop('removed_at',None)
        db.execute('UPDATE media SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),mid))
    return dict(id=mid,path=row['path'],data=data)

def require_active_media(pid,mid):
    with store.project_db(pid) as db:
        row=db.execute('SELECT data FROM media WHERE id=?',(mid,)).fetchone()
    if row and json.loads(row['data']).get('removed_at'): raise ValueError('素材已移出项目，请先恢复')


def match_score(embedding, positives, negatives=(), penalty=0.5, same_cluster=False):
    def norm(e):
        e = np.asarray(e, dtype=float)
        return e / max(float(np.linalg.norm(e)), 1e-9)

    center = norm(np.mean([norm(e) for e in positives], axis=0))
    vector = norm(embedding)
    return float(
        np.dot(vector, center)
        - penalty * max([0, *[float(np.dot(vector, norm(e))) for e in negatives]])
        + (0.03 if same_cluster else 0)
    )


def speaker_embedding(audio, sr):
    from .analysis import embedding

    return embedding(audio, sr)


def measure_clip(pid, row):
    """Measure the exact selected samples on the same vocal source used by export."""
    from .analysis import embedding, overlap_ratio
    import pyloudnorm as pyln
    folder=store.ROOT/"projects"/pid/"media"/row["media_id"]
    source=folder/("vocals16.flac" if (folder/"vocals16.flac").exists() else "analysis.flac")
    if not source.exists(): raise ValueError("请先处理素材，再修改裁剪范围")
    start=int(row.get("start_sample") if row.get("start_sample") is not None else row["start_ms"]*16)
    end=int(row.get("end_sample") if row.get("end_sample") is not None else row["end_ms"]*16)
    from .video_matching import separated_source
    targeted=separated_source(pid,row,'analysis')
    source_offset=0
    if targeted: source,source_offset=targeted
    local_start=start-round(source_offset*16000);local_end=end-round(source_offset*16000)
    with sf.SoundFile(source) as stream:
        if local_start<0 or local_end>len(stream) or not 1 <= end-start <= 480000: raise ValueError("请选择素材内的有效裁剪范围，单次质量分析最多 30 秒")
        stream.seek(local_start);x=stream.read(end-start,dtype="float32")
    if x.ndim>1: x=x.mean(axis=1)
    energy=float(np.mean(x*x))
    measured=pyln.Meter(16000).integrated_loudness(np.pad(x,(0,max(0,6400-len(x)))))
    loudness=float(measured) if math.isfinite(measured) else -70
    vector=embedding(x) if len(x)>=4000 and energy>1e-10 else np.zeros(192,dtype=np.float32)
    overlap=overlap_ratio(x) if energy>1e-10 else 0
    noise=float(np.percentile(x*x,10))
    snr=10*math.log10(max(energy,1e-12)/max(noise,1e-12))
    ratio=0.0
    accompaniment=folder/"accomp.wav"
    targeted_music=separated_source(pid,row,'accomp')
    music_offset=0
    if targeted_music: accompaniment,music_offset=targeted_music
    if accompaniment.exists():
        from scipy.signal import resample_poly
        with sf.SoundFile(accompaniment) as track:
            rate=track.samplerate
            track.seek(round((start/16000-music_offset)*rate))
            music=track.read(round((end-start)/16000*rate),dtype="float32",always_2d=True).mean(axis=1)
        divisor=math.gcd(rate,16000)
        music=resample_poly(music,16000//divisor,rate//divisor)
        count=min(len(music),len(x))
        if count: ratio=float(np.mean(music[:count]**2)/max(float(np.mean(x[:count]**2)),1e-12))
    return dict(clip_ratio=float(np.mean(np.abs(x)>0.99)),lufs=loudness,embedding=json.dumps(vector.tolist()),snr_db=snr,overlap=int(overlap>0.05),accomp_ratio=ratio)


def pipeline_signature(info,options,asr):
    defaults=dict(clean_recording=False,single_speaker=False,
        separator_model="model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt",
        min_duration=3,pyannote=False,cluster_threshold=0.65,word_alignment=True,frame_subtitles_only=False)
    # OCR region and matching thresholds do not change acoustic inference.
    settings={key:options.get(key,value) for key,value in defaults.items()}
    # Preserve existing acoustic cache identities. Duration filtering belongs
    # to the candidate stage and no longer invalidates separation/ASR.
    settings['min_duration']=3
    return hashlib.sha256(json.dumps(dict(pipeline_version=7,source=info.get('fingerprint'),
        options=settings,audio_stream=info.get('audio_stream',0),subtitle_stream=info.get('subtitle_stream'),
        asr=asr),sort_keys=True).encode()).hexdigest()


def pipeline_stage_signature(acoustic_signature,index,options):
    if index<9: return acoustic_signature
    return hashlib.sha256(json.dumps(dict(acoustic=acoustic_signature,candidate_version=2,
        min_duration=options.get('min_duration',0)),sort_keys=True).encode()).hexdigest()


def pipeline(pid, mid, options, jid):
    job = JOBS[jid]
    folder = store.ROOT / "projects" / pid / "media" / mid
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM media WHERE id=?", (mid,)).fetchone()
    if not row:
        raise ValueError("素材不存在")
    require_active_media(pid,mid)
    source, info = row["path"], json.loads(row["data"])
    signature = pipeline_signature(info,options,models.active_asr)

    def check():
        previous=job.get('message','处理中');wait_began=None
        while True:
            if job.get("cancel"): raise InterruptedError("任务已暂停，可继续")
            if not INTERACTIVE.is_set(): break
            if wait_began is None: wait_began=time.perf_counter()
            job["message"] = "等待听写或对话完成"
            time.sleep(0.15)
        if wait_began is not None:
            job['background_wait_s']=job.get('background_wait_s',0)+time.perf_counter()-wait_began
            if job.get('message')=='等待听写或对话完成': job['message']=previous

    def progress(fraction):
        local = (max(1,job.get("stage",1))-1+max(0,min(1,fraction)))/10
        job["progress"] = (job.get("series_index",0)+local)/job.get("series_total",1)


    def stage(index, label, fn):
        began=time.perf_counter()
        waited=job.get('background_wait_s',0)
        if job.get("cancel"):
            raise InterruptedError("任务已暂停，可继续")
        marker = folder / f"stage-{index}.done"
        job.update(stage=index, message=label)
        progress(0)
        cached = False
        stage_signature=pipeline_stage_signature(signature,index,options)
        if marker.exists():
            try:
                cached = json.loads(marker.read_text()).get("signature") == stage_signature
            except (ValueError, AttributeError):
                pass
        if not cached or index >= int(options.get("rerun_from", 11)):
            fn()
            marker.write_text(
                json.dumps({"signature": stage_signature, "completed_at": store.now()})
            )
        job["log"].append(f"S{index} {label}")
        elapsed=time.perf_counter()-began;priority_wait=job.get('background_wait_s',0)-waited
        job.setdefault('stage_timings',[]).append(dict(media_id=mid,stage=index,label=label,
            elapsed_s=elapsed,foreground_wait_s=priority_wait,active_s=max(0,elapsed-priority_wait),
            cached=cached and index<int(options.get('rerun_from',11))))
        with store.project_db(pid) as db:
            db.execute(
                "INSERT OR REPLACE INTO jobs VALUES(?,?)", (jid, json.dumps(job))
            )

    audio = ["-map", f"0:a:{info.get('audio_stream', 0)}", "-vn", "-ac", "1"]
    def inspect():
        from .subtitles import extract
        probe(source)
        cues=[] if options.get('frame_subtitles_only') else extract(source,info,folder,FFMPEG,run)
        (folder/"subtitles.json").write_text(json.dumps(cues,ensure_ascii=False))
        if cues: job["log"].append(f"提取 {len(cues)} 条本地字幕用于核对")
    stage(1, "探测素材与字幕", inspect)
    from .video_studio import prepare_audio, prepare_proxy
    stage(2, "抽取音轨", lambda: prepare_audio(pid,mid,job,force=int(options.get("rerun_from",11))<=2))
    def proxy(): prepare_proxy(pid,mid,job,force=int(options.get("rerun_from",11))<=3)

    stage(3, "准备视频画面", proxy)

    def peaks():
        from .waveform import build
        if not (folder/"waveform/index.json").exists() or int(options.get("rerun_from",11))<=4: build(folder, check)

    stage(4, "计算多级波形", peaks)

    def separate():
        if options.get("clean_recording", False):
            for name in ["vocals.wav", "accomp.wav", "vocals16.flac"]:
                (folder/name).unlink(missing_ok=True)
            job["log"].append("用户选择干净录音：跳过人声分离")
            return
        if options.get("separator_model", "model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt") != "model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt":
            raise ValueError("当前本地档位使用已验证的人声分离模型")
        cache = folder / ("separation-" + signature[:12])
        cache.mkdir(exist_ok=True)
        total = sf.info(folder / "master.wav").duration
        records = []
        parts = []
        missing = False
        for index, offset in enumerate(np.arange(0, total, 60)):
            check()
            while INTERACTIVE.is_set():
                check(); time.sleep(0.15)
            part = cache / f"{index:06d}"
            part.mkdir(exist_ok=True)
            metadata = part / "complete.json"
            parts.append(dict(offset=float(offset),folder=str(part)))
            if metadata.exists():
                record = json.loads(metadata.read_text())
                if all((part/name).exists() for name in record.values()):
                    records.append((part, record)); continue
            missing = True
        if missing:
            request=cache/'request.json';report=cache/'worker-report.json';checkpoint=cache/'progress.json'
            request.write_text(json.dumps(dict(source=str(folder/'master.wav'),ffmpeg=FFMPEG,total=total,parts=parts,progress=str(checkpoint))))
            job['message']=f'人声分离 · 加载本地模型，{len(records)}/{len(parts)} 块已完成'
            def separation_progress():
                if INTERACTIVE.is_set(): return
                try: point=json.loads(checkpoint.read_text())
                except (OSError,ValueError): return
                current=min(len(parts),point['completed']+(1 if point.get('phase')=='processing' else 0))
                job['message']=f"人声分离 {current}/{len(parts)}，已完成分块可恢复"
                progress(point['completed']/len(parts))
            run([sys.executable,str(Path(__file__).with_name('separation_worker.py')),'--manifest',str(request),
                 '--models',str(store.ROOT/'models'/'separation'),'--report',str(report)],on_poll=separation_progress)
            records=[(Path(item['folder']),json.loads((Path(item['folder'])/'complete.json').read_text())) for item in parts]
        from .audio_join import join
        overlaps=[min(total,(index+1)*60+0.5)-((index+1)*60-0.5) for index in range(len(records)-1)]
        for key in ["vocals","accomp"]:
            join([part/record[key] for part,record in records],folder/(key+".wav"),overlaps,check)

    stage(5, "分离人声 / 干净录音", separate)

    def vad():
        from .analysis import voice_activity

        source = folder / "analysis.flac"
        if (folder / "vocals.wav").exists():
            run(
                [
                    FFMPEG,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(folder / "vocals.wav"),
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    str(folder / "vocals16.flac"),
                ]
            )
            source = folder / "vocals16.flac"
        stamps = voice_activity(source, check=check, progress=progress)
        (folder / "vad.json").write_text(json.dumps(stamps))

    stage(6, "检测语音区间", vad)

    def diarize():
        if options.get("single_speaker", False):
            stamps = json.loads((folder / "vad.json").read_text())
            (folder / "diarization.json").write_text(
                json.dumps([dict(s, speaker="speaker_0") for s in stamps])
            )
            return
        if not options.get("pyannote", False):
            from .analysis import cluster

            result = cluster(
                (folder / "vocals16.flac" if (folder / "vocals16.flac").exists() else folder / "analysis.flac"),
                json.loads((folder / "vad.json").read_text()),
                options.get("cluster_threshold", 0.65),
                check=check, progress=progress,
            )
            (folder / "diarization.json").write_text(json.dumps(result))
            job["log"].append("CAM++ 在线聚类；重叠检测在质量阶段执行")
            return
        from pyannote.audio import Pipeline

        token = os.environ.get("HF_TOKEN")
        if not token:
            raise RuntimeError(
                "多人说话人分离需要已接受 pyannote 条款的 Hugging Face token"
            )
        pipe = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-community-1", token=token
        )
        result = pipe(str(folder / "analysis.flac"))
        diarization = getattr(result, "speaker_diarization", result)
        (folder / "diarization.json").write_text(
            json.dumps(
                [
                    dict(start=s.start, end=s.end, speaker=k)
                    for s, _, k in diarization.itertracks(yield_label=True)
                ]
            )
        )

    stage(7, "识别说话人", diarize)

    def transcribe():
        from .subtitles import compare
        stamps=json.loads((folder/"diarization.json").read_text())
        from .subtitles import reference_cues
        cues=reference_cues(folder,frame_only=options.get("frame_subtitles_only",False))
        results=[]
        cache=folder/("transcription-"+signature[:12]);cache.mkdir(exist_ok=True)
        with sf.SoundFile(folder/("vocals16.flac" if (folder/"vocals16.flac").exists() else "analysis.flac")) as stream:
            for index,part in enumerate(stamps):
                check()
                start,end=float(part["start"]),float(part["end"])
                for offset in np.arange(start,end,15):
                    check()
                    stop=min(offset+15,end)
                    marker=cache/f"{round(offset*16000)}-{round(stop*16000)}.json"
                    if marker.exists(): result=json.loads(marker.read_text())
                    else:
                        stream.seek(round(offset*16000))
                        clip=stream.read(round((stop-offset)*16000),dtype="float32")
                        text=EXECUTOR.submit(models.transcribe,clip).result()
                        check()
                        words=EXECUTOR.submit(models.align,clip,text).result() if options.get("word_alignment",True) and text else []
                        result=dict(start=float(offset),end=stop,speaker=mid+":"+part["speaker"],text=text,words=words,**compare(cues,offset,stop,text))
                        temporary=marker.with_suffix(".partial")
                        temporary.write_text(json.dumps(result,ensure_ascii=False));temporary.replace(marker)
                    result.update(compare(cues,offset,stop,result["text"]))
                    results.append(result)
                progress((index+1)/max(1,len(stamps)))
                job["message"]=f"转写 {index+1}/{len(stamps)}，已完成分段可恢复"
        (folder/"transcripts.json").write_text(json.dumps(results,ensure_ascii=False))

    stage(8, "转写与词级对齐", transcribe)

    def candidates():
        parts = json.loads((folder / "transcripts.json").read_text())
        with store.project_db(pid) as db:
            for part in parts:
                check()
                dur = part["end"] - part["start"]
                if not math.isfinite(dur) or dur <= 0 or dur < options.get("min_duration", 0):
                    continue
                cid = f"clip_{mid}_{int(part['start'] * 1000)}"
                db.execute(
                    "INSERT OR IGNORE INTO candidates(id,media_id,start_ms,end_ms,speaker_cluster,text,dur_s) VALUES(?,?,?,?,?,?,?)",
                    (
                        cid,
                        mid,
                        int(part["start"] * 1000),
                        int(part["end"] * 1000),
                        part["speaker"],
                        part["text"],
                        dur,
                    ),
                )
                db.execute("UPDATE candidates SET speaker_cluster=? WHERE id=? AND instr(speaker_cluster,':')=0", (part["speaker"],cid))
                db.execute("UPDATE candidates SET subtitle_text=?,subtitle_difference=? WHERE id=?", (part.get("subtitle_text",""),part.get("subtitle_difference"),cid))

    stage(9, "生成候选片段", candidates)

    def quality():
        with store.project_db(pid) as db:
            rows=db.execute("SELECT * FROM candidates WHERE media_id=? AND deleted=0",(mid,)).fetchall()
            for index,row in enumerate(rows):
                check();progress(index/max(1,len(rows)))
                values=measure_clip(pid,dict(row))
                db.execute("UPDATE candidates SET "+",".join(key+"=?" for key in values)+" WHERE id=?",(*values.values(),row["id"]))
                db.commit()
        job["log"].append("已计算 CAM++ 声纹、LUFS、削波、估计 SNR、重叠说话与伴奏/人声能量比")

    stage(10, "分析基础音频质量", quality)
    job.update(
        state="running" if job.get("kind") == "series" else "done",
        progress=(job.get("series_index",0)+1)/job.get("series_total",1),
        message="预处理完成",
        capabilities=["waveform", "transcription", "candidates", "clipping"],
    )


def start_job(kind, target, *args):
    jid = store.uid("job")
    JOBS[jid] = dict(
        id=jid,
        kind=kind,
        state="running",
        progress=0,
        message="准备中",
        stage=0,
        log=[],
        created_at=store.now(),
    )

    if kind in ["pipeline", "series"]:
        JOBS[jid].update(project_id=args[0],media_id=args[1] if kind == "pipeline" else None,options=args[2])
        with store.project_db(args[0]) as db:
            db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?)",(jid,json.dumps(JOBS[jid])))

    def work():
        _LOCAL.job = JOBS[jid]
        try:
            if kind in ["pipeline", "series", "breeze-training"]:
                while not _STUDIO_LOCK.acquire(timeout=0.15):
                    if JOBS[jid].get("cancel"): raise InterruptedError("已暂停等待中的任务")
                    JOBS[jid]["message"] = "等待前一个视频任务结束"
                try: target(*args, jid)
                finally: _STUDIO_LOCK.release()
            else: target(*args, jid)
        except InterruptedError as e:
            JOBS[jid].update(state="paused", message=str(e))
        except Exception as e:
            JOBS[jid].update(state="error", message=str(e), error=type(e).__name__)
        finally:
            if kind in ["pipeline", "series"]:
                with store.project_db(args[0]) as db:
                    db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?)",(jid,json.dumps(JOBS[jid])))
            _LOCAL.job = None

    # MLX work is submitted to the sole executor by the server.
    return jid, work


def project_jobs(pid):
    with store.project_db(pid) as db:
        records=[json.loads(row[0]) for row in db.execute("SELECT data FROM jobs")]
        for record in records:
            current=JOBS.get(record["id"])
            if current: record.update(current)
            elif record.get("state")=="running":
                record.update(state="paused",message="引擎已重启，已完成的阶段可继续")
                record.pop("cancel",None)
                db.execute("UPDATE jobs SET data=? WHERE id=?",(json.dumps(record),record["id"]))
    return sorted(records,key=lambda item:item.get("created_at",""),reverse=True)[:20]


def export_clip(pid, cid, path=None):
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("片段不存在")
    require_active_media(pid,row["media_id"])
    start = (row["start_sample"] if row["start_sample"] is not None else row["start_ms"]*16)/16000
    end = (row["end_sample"] if row["end_sample"] is not None else row["end_ms"]*16)/16000
    if end <= start:
        raise ValueError("无效裁剪区间")
    folder = store.ROOT / "projects" / pid / "media" / row["media_id"]
    source = (
        folder / "vocals.wav"
        if (folder / "vocals.wav").exists()
        else folder / "master.wav"
    )
    from .video_matching import separated_source
    targeted=separated_source(pid,dict(row),'export')
    if targeted:
        source,offset=targeted;start-=offset;end-=offset
    elif not source.exists(): source=folder/'analysis.flac'
    out = Path(path or store.ROOT / "projects" / pid / "clips" / f"{cid}.wav")
    out.parent.mkdir(exist_ok=True, parents=True)
    run(
        [
            FFMPEG,
            "-y",
            "-v",
            "error",
            "-ss",
            str(start),
            "-i",
            str(source),
            "-t",
            str(end-start),
            "-ar",
            "24000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(out),
        ]
    )
    return out, dict(row)


def dataset(pid):
    with store.project_db(pid) as db:
        clips = store.rows(
            db, "SELECT * FROM candidates WHERE status='accepted' AND deleted=0 AND id NOT LIKE 'reference_%' AND "+ACTIVE_CANDIDATES+" ORDER BY id"
        )
    from .video_studio import ensure_training_quality
    ensure_training_quality(pid,clips)
    if len(clips) < 2:
        raise ValueError("至少需要两条已接受片段才能划分训练集和验证集")
    root = store.ROOT / "projects" / pid / "datasets" / store.uid("dataset")
    (root / "wav").mkdir(parents=True)
    records = []
    ref = None
    for clip in clips:
        audio, _ = export_clip(pid, clip["id"], root / "wav" / f"{clip['id']}.raw.wav")
        normalized = audio.with_name(audio.name.replace(".raw", ""))
        run(
            [
                FFMPEG,
                "-y",
                "-v",
                "error",
                "-i",
                str(audio),
                "-af",
                "loudnorm=I=-20:TP=-1:LRA=11",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(normalized),
            ]
        )
        audio.unlink()
        relative = "wav/" + normalized.name
        ref = ref or relative
        records.append(dict(audio=relative, text=clip["text"], ref_audio=ref))
    split = max(1, min(len(records) - 1, int(len(records) * 0.9)))
    for name, group in [("train", records[:split]), ("val", records[split:])]:
        (root / f"{name}.jsonl").write_text(
            "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in group)
        )
    manifest=dict(project_id=pid,created_at=store.now(),sample_rate=24000,
        clips=[{key:clip.get(key) for key in ('id','media_id','start_ms','end_ms','text','subtitle_text',
                'subtitle_difference','snr_db','accomp_ratio','overlap','clip_ratio')} for clip in clips])
    (root/'review-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    return dict(path=str(root), train=split, val=len(records) - split)


def create_voice(payload):
    third = payload.get("third_party_media", False)
    if third and not payload.get("usage_ack"):
        raise ValueError("第三方素材需要确认使用范围")
    vid = store.uid("voice")
    root = store.ROOT / "voices" / vid
    (root / "ref").mkdir(parents=True)
    if payload.get("clip_id"):
        from .video_studio import ensure_training_quality
        ensure_training_quality(payload['project_id'],[dict(id=payload['clip_id'])])
        path, clip = export_clip(
            payload["project_id"], payload["clip_id"], root / "ref/calm.wav"
        )
        text = payload.get("text") or clip["text"]
    else:
        source = Path(payload["audio_path"]).expanduser().resolve(strict=True)
        path = root / "ref/calm.wav"
        run(
            [
                FFMPEG,
                "-y",
                "-v",
                "error",
                "-i",
                str(source),
                "-ar",
                "24000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(path),
            ]
        )
        text = payload.get("text", "").strip()
    if not text:
        raise ValueError("参考文字不能为空，请填写与参考音频一致的原文")
    duration = sf.info(path).duration
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("参考音频没有有效采样")
    data = dict(
        id=vid,
        name=payload.get("name", "新音色"),
        source=dict(
            type="import", project_id=payload.get("project_id"), third_party_media=third
        ),
        base_model="Qwen3-TTS-12Hz-0.6B-Base",
        mode="zero_shot",
        references=[
            dict(audio="ref/calm.wav", text=text, emotion="calm", duration_s=duration)
        ],
        usage_ack=payload.get("usage_ack", False),
        created_at=store.now(),
        eval=None,
    )
    (root / "voice.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return store.save_voice(data)


def add_reference(vid, payload):
    import re
    voice = store.voice(vid)
    if len(voice["references"]) >= 12:
        raise ValueError("每个音色最多保存 12 条参考录音")
    source = Path(payload["audio_path"]).expanduser().resolve(strict=True)
    text = str(payload.get("text", "")).strip()
    emotion = str(payload.get("emotion", "calm"))
    if not text or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", emotion):
        raise ValueError("请填写参考文字并选择语气")
    duration = float(probe(source)["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("参考录音没有有效采样")
    relative = "ref/" + store.uid("reference") + ".wav"
    root = store.ROOT / "voices" / vid
    run([FFMPEG, "-y", "-v", "error", "-i", str(source), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(root/relative)])
    entry = dict(audio=relative, text=text, emotion=emotion, duration_s=duration)
    # Optional display name, e.g. "新版 · 去噪" for a cleaned copy of an earlier reference.
    label = str(payload.get("label") or "").strip()
    if len(label) > 40:
        raise ValueError("参考录音名称最多 40 个字")
    if label:
        entry["label"] = label
    voice["references"].append(entry)
    (root / "voice.json").write_text(json.dumps(voice, ensure_ascii=False, indent=2))
    return store.save_voice(voice)


def import_voice(path):
    vid = store.uid("voice")
    root = store.ROOT / "voices" / vid
    with zipfile.ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist()) > 512 * 1024 * 1024:
            raise ValueError("音色包超过 512MB")
        for item in z.infolist():
            target = (root / item.filename).resolve()
            if not target.is_relative_to(root.resolve()):
                raise ValueError("音色包含无效路径")
        data = json.loads(z.read("voice.json"))
        for ref in data.get("references", []):
            if not (root / ref["audio"]).resolve().is_relative_to(root.resolve()):
                raise ValueError("无效参考路径")
        root.mkdir()
        z.extractall(root)
    data["id"] = vid
    if not data.get("references"):
        raise ValueError("音色包缺少参考音频")
    (root / "voice.json").write_text(json.dumps(data, ensure_ascii=False))
    return store.save_voice(data)
