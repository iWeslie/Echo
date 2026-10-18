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
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-1600:])
    return p.stdout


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
                "source": info.get("fingerprint"),
                "options": options,
                "asr": models.active_asr,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()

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
        # Stream blocks to a bounded multi-resolution waveform cache.
        levels = {}
        for step in [256, 2048, 16384]:
            points = []
            with sf.SoundFile(folder / "analysis.flac") as f:
                for block in f.blocks(blocksize=step):
                    points.append([float(block.min()), float(block.max())])
            levels[str(step)] = points
        (folder / "peaks.json").write_text(json.dumps(levels))

    stage(4, "计算多级波形", peaks)

    def separate():
        if options.get("clean_recording", False):
            job["log"].append("用户选择干净录音：跳过人声分离")
            return
        from audio_separator.separator import Separator

        separator = Separator(
            output_dir=str(folder),
            output_format="WAV",
            model_file_dir=str(store.ROOT / "models" / "separation"),
            chunk_duration=60,
            use_soundfile=True,
        )
        separator.load_model(
            model_filename=options.get(
                "separator_model", "model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt"
            )
        )
        files = separator.separate(str(folder / "master.wav"))
        vocal = next((f for f in files if "vocal" in f.lower()), None)
        if not vocal:
            raise RuntimeError("分离模型未输出人声轨")
        shutil.copyfile(folder / vocal, folder / "vocals.wav")
        accompaniment = next(
            (f for f in files if "instrumental" in f.lower() or "accomp" in f.lower()),
            None,
        )
        if accompaniment:
            shutil.copyfile(folder / accompaniment, folder / "accomp.wav")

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
                            speaker=part["speaker"],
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
                db.execute(
                    "UPDATE candidates SET clip_ratio=?,lufs=?,embedding=?,snr_db=? WHERE id=?",
                    (
                        float(np.mean(np.abs(x) > 0.99)),
                        loudness,
                        json.dumps(vector.tolist()),
                        snr,
                        row["id"],
                    ),
                )
        job["log"].append(
            "已计算 CAM++ 声纹、LUFS、削波与估计 SNR；重叠检测与 UTMOS 未启用"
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
        try:
            target(*args, jid)
        except InterruptedError as e:
            JOBS[jid].update(state="paused", message=str(e))
        except Exception as e:
            JOBS[jid].update(state="error", message=str(e), error=type(e).__name__)

    # MLX work is submitted to the sole executor by the server.
    return jid, work


def export_clip(pid, cid, path=None):
    with store.project_db(pid) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("片段不存在")
    if row["end_ms"] <= row["start_ms"]:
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
            str(row["start_ms"] / 1000),
            "-i",
            str(source),
            "-t",
            str((row["end_ms"] - row["start_ms"]) / 1000),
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
