"""Measured voice evaluation, with intelligibility and learned speaker similarity."""

import json
import time
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from . import store, studio
from .models import models, EXECUTOR
from .analysis import embedding

SENTENCES = [
    "你好，今天我们一起完成一个新的计划。",
    "声音留在这里，灵感可以去任何地方。",
    "请问下一班列车什么时候出发？",
    "太好了，我们终于完成了第一步！",
    "今天用 SwiftUI 写一个 macOS App。",
    "The quick brown fox jumps over the lazy dog.",
    "Please read version three point five carefully.",
    "Can you tell me what happens next?",
    "今天下午三点，我们会讨论 MLX 和 Claude 的接口。",
    "这是一段比较长的测试句子，用来检查连续生成时的清晰度，以及声音在句子结束时是否自然。",
]


def edit_distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def evaluate(vid, jid, limit=10):
    voice = store.voice(vid)
    ref = voice["references"][0]
    root = store.ROOT / "voices" / vid
    audio, sr = sf.read(root / ref["audio"], dtype="float32")
    reference = embedding(resample_poly(audio, 16000, sr).astype(np.float32))
    results = []
    folder = root / "evaluations" / jid
    folder.mkdir(parents=True)
    for index, text in enumerate(SENTENCES[:limit]):
        chunks = []
        first = []
        began = time.monotonic()

        def output(audio, sr):
            if not first:
                first.append((time.monotonic() - began) * 1000)
            chunks.append(audio)

        EXECUTOR.submit(
            models.synthesize, text, root / ref["audio"], ref["text"], output
        ).result()
        audio = np.concatenate(chunks)
        elapsed = time.monotonic() - began
        sf.write(folder / f"{index:02}.wav", audio, 24000, subtype="PCM_16")
        sample = resample_poly(audio, 2, 3).astype(np.float32)
        transcript = EXECUTOR.submit(models.transcribe, sample).result()
        import re

        a = re.sub(r"\W", "", text.lower())
        b = re.sub(r"\W", "", transcript.lower())
        result = dict(
            text=text,
            transcript=transcript,
            speaker_sim=float(reference @ embedding(sample)),
            cer=edit_distance(a, b) / max(1, len(a)),
            rtf=elapsed / (len(audio) / 24000),
            first_audio_ms=first[0],
        )
        results.append(result)
        studio.JOBS[jid].update(
            progress=(index + 1) / limit,
            message=f"评估测试句 {index + 1}/{limit}",
            results=results,
        )
    metrics = {
        key: float(np.mean([r[key] for r in results]))
        for key in ["speaker_sim", "cer", "rtf", "first_audio_ms"]
    }
    voice["eval"] = dict(metrics, test_count=len(results), evaluated_at=store.now())
    store.save_voice(voice)
    (root / "voice.json").write_text(json.dumps(voice, ensure_ascii=False, indent=2))
    (folder / "report.json").write_text(
        json.dumps(
            dict(metrics=metrics, sentences=results), ensure_ascii=False, indent=2
        )
    )
    studio.JOBS[jid].update(
        state="done",
        progress=1,
        message="评估完成",
        result=dict(metrics=metrics, path=str(folder)),
    )
