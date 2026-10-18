"""Resumable disk-backed media processing. No full-video memory allocations."""

import hashlib
import json
import math
import os
import shutil
import subprocess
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


def run(args):
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    while True:
        try:
            stdout, stderr = p.communicate(timeout=0.15)
            break
        except subprocess.TimeoutExpired:
            job = getattr(_LOCAL, "job", None)
            if job and job.get("cancel"):
                p.terminate()
                try:
                    p.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill(); p.communicate()
                raise InterruptedError("任务已暂停，已完成的阶段可继续复用")
    if p.returncode:
        raise RuntimeError(stderr[-1600:])
    return stdout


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


def add_media(pid, path, audio_stream=0):
    data = probe(path)
    mid = store.uid("media")
    data["audio_stream"] = audio_stream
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


def match_score(embedding, positives, negatives=(), penalty=0.5, same_cluster=False):
    def norm(e):
        e = np.asarray(e, dtype=float)
        return e / max(float(np.linalg.norm(e)), 1e-9)

    center = norm(np.mean([norm(e) for e in positives], axis=0))
    vector = norm(embedding)
    return float(
        np.dot(vector, center)
        - penalty * max([float(np.dot(vector, norm(e))) for e in negatives] or [0])
        + (0.03 if same_cluster else 0)
    )


def speaker_embedding(audio, sr):
    from .analysis import embedding

    return embedding(audio, sr)


def pipeline(pid, mid, options, jid):
    job = JOBS[jid]
    folder = store.ROOT / "projects" / pid / "media" / mid
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM media WHERE id=?", (mid,)).fetchone()
    if not row:
        raise ValueError("素材不存在")
    source, info = row["path"], json.loads(row["data"])
    signature = hashlib.sha256(
        json.dumps(
            {
                "pipeline_version": 2,
                "source": info.get("fingerprint"),
                "options": options,
                "asr": models.active_asr,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()

    def check():
        if job.get("cancel"):
            raise InterruptedError("任务已暂停，可继续")

    def stage(index, label, fn):
        if job.get("cancel"):
            raise InterruptedError("任务已暂停，可继续")
        marker = folder / f"stage-{index}.done"
        job.update(stage=index, message=label, progress=(index - 1) / 10)
        cached = False
        if marker.exists():
            try:
                cached = json.loads(marker.read_text()).get("signature") == signature
            except (ValueError, AttributeError):
                pass
        if not cached or index >= int(options.get("rerun_from", 11)):
            fn()
            marker.write_text(
                json.dumps({"signature": signature, "completed_at": store.now()})
            )
        job["log"].append(f"S{index} {label}")
        with store.project_db(pid) as db:
            db.execute(
                "INSERT OR REPLACE INTO jobs VALUES(?,?)", (jid, json.dumps(job))
            )

    audio = ["-map", f"0:a:{info.get('audio_stream', 0)}", "-vn", "-ac", "1"]
    stage(1, "探测素材", lambda: probe(source))
    stage(
        2,
        "抽取音轨",
        lambda: run(
            [
                FFMPEG,
                "-y",
                "-v",
                "error",
                "-i",
                source,
                *audio,
                "-ar",
                "16000",
                str(folder / "analysis.flac"),
                *audio,
                "-ar",
                "44100",
                str(folder / "master.wav"),
            ]
        ),
    )

    def proxy():
        if not any(s["codec_type"] == "video" for s in info["streams"]):
            return
        run(
            [
                FFMPEG,
                "-y",
                "-v",
                "error",
                "-i",
                source,
                "-vf",
                "scale=-2:480",
                "-c:v",
                "h264_videotoolbox",
                "-b:v",
                "1000k",
                "-c:a",
                "aac",
                str(folder / "proxy.mp4"),
            ]
        )

    stage(3, "生成代理视频", proxy)

    def peaks():
        from .waveform import build
        build(folder, check)

    stage(4, "计算多级波形", peaks)

    def separate():
        if options.get("clean_recording", False):
            for name in ["vocals.wav", "accomp.wav", "vocals16.flac"]:
                (folder/name).unlink(missing_ok=True)
            job["log"].append("用户选择干净录音：跳过人声分离")
            return
        from audio_separator.separator import Separator
        cache = folder / ("separation-" + signature[:12])
        cache.mkdir(exist_ok=True)
        separator = None
        total = sf.info(folder / "master.wav").duration
        records = []
        for index, offset in enumerate(np.arange(0, total, 60)):
            check()
            while INTERACTIVE.is_set():
                check(); time.sleep(0.15)
            part = cache / f"{index:06d}"
            part.mkdir(exist_ok=True)
            metadata = part / "complete.json"
            if metadata.exists():
                record = json.loads(metadata.read_text())
                if all((part/name).exists() for name in record.values()):
                    records.append((part, record)); continue
            before = max(0, offset-1)
            length = min(total, offset+61)-before
            source = part / "source.wav"
            run([FFMPEG, "-y", "-v", "error", "-ss", str(before), "-i", str(folder/"master.wav"), "-t", str(length), str(source)])
            if separator is None:
                separator = Separator(output_dir=str(part), output_format="WAV",
                    model_file_dir=str(store.ROOT / "models" / "separation"), chunk_duration=60, use_soundfile=True)
                separator.load_model(model_filename=options.get("separator_model", "model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt"))
            separator.output_dir = str(part)
            separator.model_instance.output_dir = str(part)
            files = separator.separate(str(source))
            vocal = next((f for f in files if "vocal" in f.lower()), None)
            accompaniment = next((f for f in files if "instrumental" in f.lower() or "accomp" in f.lower()), None)
            if not vocal or not accompaniment:
                raise RuntimeError("分离模型未输出完整的人声与伴奏轨")
            record = {}
            for key, name in [("vocals",vocal),("accomp",accompaniment)]:
                original = part/name
                data, rate = sf.read(original, start=round((offset-before)*44100), frames=round(min(60,total-offset)*44100), dtype="float32", always_2d=True)
                # Separator output rate is read explicitly rather than assumed.
                info_part = sf.info(original)
                if rate != 44100:
                    data, rate = sf.read(original, start=round((offset-before)*info_part.samplerate), frames=round(min(60,total-offset)*info_part.samplerate), dtype="float32", always_2d=True)
                target = part/(key+".wav")
                sf.write(target, data, rate, subtype="FLOAT")
                record[key] = target.name
            metadata.write_text(json.dumps(record))
            records.append((part, record))
            job["message"] = f"人声分离 {index+1}/{math.ceil(total/60)}，已完成分块可恢复"
            source.unlink(missing_ok=True)
        for key in ["vocals", "accomp"]:
            first = sf.info(records[0][0]/records[0][1][key])
            with sf.SoundFile(folder/(key+".wav"), "w", samplerate=first.samplerate, channels=first.channels, subtype="FLOAT") as output:
                for part, record in records:
                    check()
                    with sf.SoundFile(part/record[key]) as stream:
                        for block in stream.blocks(blocksize=65536, dtype="float32", always_2d=True): output.write(block)
        models.unload("overlap")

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
        stamps = voice_activity(source)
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
                folder / "analysis.flac",
                json.loads((folder / "vad.json").read_text()),
                options.get("cluster_threshold", 0.65),
            )
            (folder / "diarization.json").write_text(json.dumps(result))
            job["log"].append("CAM++ 在线聚类；多人重叠检测尚未启用")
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
        stamps = json.loads((folder / "diarization.json").read_text())
        results = []
        with sf.SoundFile(folder / "analysis.flac") as f:
            for index, part in enumerate(stamps):
                if job.get("cancel"):
                    raise InterruptedError("任务已暂停")
                start, end = float(part["start"]), float(part["end"])
                for offset in np.arange(start, end, 15):
                    stop = min(offset + 15, end)
                    f.seek(int(offset * 16000))
                    clip = f.read(int((stop - offset) * 16000), dtype="float32")
                    while INTERACTIVE.is_set():
                        job["message"] = "等待听写或对话完成"
                        if job.get("cancel"):
                            raise InterruptedError("任务已暂停")
                        time.sleep(0.15)
                    text = EXECUTOR.submit(models.transcribe, clip).result()
                    words = (
                        EXECUTOR.submit(models.align, clip, text).result()
                        if options.get("word_alignment", True) and text
                        else []
                    )
                    results.append(
                        dict(
                            start=float(offset),
                            end=stop,
                            speaker=mid + ":" + part["speaker"],
                            text=text,
                            words=words,
                        )
                    )
                job["message"] = f"转写 {index + 1}/{len(stamps)}"
        (folder / "transcripts.json").write_text(
            json.dumps(results, ensure_ascii=False)
        )

    stage(8, "转写与词级对齐", transcribe)

    def candidates():
        parts = json.loads((folder / "transcripts.json").read_text())
        with store.project_db(pid) as db:
            for part in parts:
                dur = part["end"] - part["start"]
                if dur < options.get("min_duration", 3):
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

    stage(9, "生成候选片段", candidates)

    def quality():
        with store.project_db(pid) as db, sf.SoundFile(folder / "analysis.flac") as f:
            for row in db.execute(
                "SELECT * FROM candidates WHERE media_id=?", (mid,)
            ).fetchall():
                f.seek(int(row["start_ms"] * 16))
                x = f.read(int(row["dur_s"] * 16000), dtype="float32")
                if not len(x):
                    continue
                import pyloudnorm as pyln

                loudness = float(pyln.Meter(16000).integrated_loudness(x))
                loudness = loudness if math.isfinite(loudness) else -70
                vector = speaker_embedding(x, 16000)
                energy = x * x
                noise = float(np.percentile(energy, 10))
                signal = float(np.mean(energy))
                snr = 10 * math.log10(max(signal, 1e-12) / max(noise, 1e-12))
                from .analysis import overlap_ratio
                check()
                overlap = overlap_ratio(x)
                residual = 0.0
                accomp = folder / "accomp.wav"
                if accomp.exists():
                    from scipy.signal import resample_poly
                    with sf.SoundFile(accomp) as track:
                        rate = track.samplerate
                        track.seek(round(row["start_ms"]/1000*rate))
                        music = track.read(round(row["dur_s"]*rate), dtype="float32", always_2d=True).mean(axis=1)
                    divisor = math.gcd(rate,16000)
                    music = resample_poly(music,16000//divisor,rate//divisor)
                    vocal_path = folder / "vocals16.flac"
                    if vocal_path.exists():
                        with sf.SoundFile(vocal_path) as voice_track:
                            voice_track.seek(round(row["start_ms"]*16))
                            vocal = voice_track.read(len(x), dtype="float32")
                        size = min(len(vocal),len(music))
                        denominator = np.linalg.norm(vocal[:size])*np.linalg.norm(music[:size])
                        residual = float((np.dot(vocal[:size],music[:size])/max(denominator,1e-12))**2)
                db.execute(
                    "UPDATE candidates SET clip_ratio=?,lufs=?,embedding=?,snr_db=?,overlap=?,accomp_ratio=? WHERE id=?",
                    (
                        float(np.mean(np.abs(x) > 0.99)),
                        loudness,
                        json.dumps(vector.tolist()),
                        snr,
                        int(overlap > 0.05),
                        residual,
                        row["id"],
                    ),
                )
        job["log"].append(
            "已计算 CAM++ 声纹、LUFS、削波、估计 SNR、Pyannote 重叠检测与伴奏相关残留估计"
        )

    stage(10, "分析基础音频质量", quality)
    job.update(
        state="done",
        progress=1,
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

    def work():
        _LOCAL.job = JOBS[jid]
        try:
            target(*args, jid)
        except InterruptedError as e:
            JOBS[jid].update(state="paused", message=str(e))
        except Exception as e:
            JOBS[jid].update(state="error", message=str(e), error=type(e).__name__)
        finally:
            _LOCAL.job = None

    # MLX work is submitted to the sole executor by the server.
    return jid, work


def export_clip(pid, cid, path=None):
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("片段不存在")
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
            db, "SELECT * FROM candidates WHERE status='accepted' ORDER BY id"
        )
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
    return dict(path=str(root), train=split, val=len(records) - split)


def create_voice(payload):
    third = payload.get("third_party_media", False)
    if third and not payload.get("usage_ack"):
        raise ValueError("第三方素材需要确认使用范围")
    vid = store.uid("voice")
    root = store.ROOT / "voices" / vid
    (root / "ref").mkdir(parents=True)
    if payload.get("clip_id"):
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
                "-t",
                "12",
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
    if duration < 3:
        raise ValueError("参考音频至少需要 3 秒")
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
    if not 3 <= duration <= 12.1:
        raise ValueError("参考录音需要 3–12 秒，请先裁剪到完整句子")
    relative = "ref/" + store.uid("reference") + ".wav"
    root = store.ROOT / "voices" / vid
    run([FFMPEG, "-y", "-v", "error", "-i", str(source), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(root/relative)])
    voice["references"].append(dict(audio=relative, text=text, emotion=emotion, duration_s=duration))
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
