"""Actual three-profile TTS inference; cold and warmed samples are kept separate."""
import json
import os
from pathlib import Path
import sys
import time
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(VOICEDOCK_DATA=str(ROOT/"Build/TestData"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
sys.path.insert(0,str(ROOT/"Engine"))
from voicedock.models import models, EXECUTOR
from voicedock import store

voice = store.voice(json.loads((ROOT/"Build/TestData/qa-state.json").read_text())["voice"])
ref = voice["references"][0]
report = []
for mid in ["tts-standard", "tts-light", "tts-quality"]:
    def switch():
        models.load(mid)
    before = time.monotonic()
    EXECUTOR.submit(switch).result()
    loaded = time.monotonic()-before
    for trial in range(3):
        chunks, first = [], []
        began = time.monotonic()
        def output(audio, rate):
            if not first: first.append((time.monotonic()-began)*1000)
            chunks.append(audio)
        text = "你好，欢迎来到声音工作室。" if trial < 2 else "This voice is running entirely on this Mac."
        EXECUTOR.submit(models.synthesize,text,store.ROOT/"voices"/voice["id"]/ref["audio"],ref["text"],output).result()
        elapsed = time.monotonic()-began
        audio = np.concatenate(chunks)
        path = ROOT/f"Artifacts/qa/{mid}-{trial}.wav"
        sf.write(path,audio,24000,subtype="PCM_16")
        item = dict(model=mid,trial=trial,cold=trial==0,load_s=loaded,first_ms=first[0],rtf=elapsed/(len(audio)/24000),duration_s=len(audio)/24000)
        report.append(item)
        print(json.dumps(item),flush=True)
        (ROOT/"Artifacts/qa/model-profiles.json").write_text(json.dumps(report,indent=2))
print("PASS: all three local TTS profiles generated real audio",flush=True)
