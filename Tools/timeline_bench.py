"""Three-hour synthetic-source stress test, explicitly separate from real-film quality QA."""

import json
import os
from pathlib import Path
import shutil
import sys
import time
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
os.environ["VOICEDOCK_DATA"] = str(ROOT / "Build/TestData")
sys.path.insert(0, str(ROOT / "Engine"))
from voicedock import store, studio, waveform

path = ROOT / "Artifacts/qa/three-hour-synthetic.flac"
if not path.exists():
    t = np.arange(16000, dtype=np.float32)/16000
    block = (0.15*np.sin(t*2*np.pi*220) + 0.04*np.sin(t*2*np.pi*413)).astype(np.float32)
    with sf.SoundFile(path, "w", samplerate=16000, channels=1, subtype="PCM_16") as f:
        for _ in range(10800):
            f.write(block)
state = ROOT / "Artifacts/qa/timeline-project.json"
if state.exists():
    ids = json.loads(state.read_text())
else:
    project = store.create_project("长时间线验收 · 合成三小时音轨")
    media = studio.add_media(project["id"], str(path))
    ids = dict(project=project["id"], media=media["id"])
    state.write_text(json.dumps(ids))
folder = store.ROOT / "projects" / ids["project"] / "media" / ids["media"]
if not (folder / "analysis.flac").exists():
    os.link(path, folder / "analysis.flac")
began = time.monotonic()
waveform.build(folder)
build_s = time.monotonic()-began
timings = []
for span in [10800, 3600, 600, 60, 10, 1, 0.02]:
    for i in range(30):
        start = (10800-span)*(i/30)
        then = time.perf_counter()
        result = waveform.window(folder, start, start+span, 1400)
        timings.append((time.perf_counter()-then)*1000)
        assert len(result["peaks"]) <= 1400
        assert result["duration"] == 10800
        assert abs(result["start"]-start) < 1/16000
        if span == 0.02: assert result["source_step"] == 1
report = dict(**ids, source="synthetic 3-hour tone; not film or speech quality acceptance", build_s=build_s,
              windows=len(timings), median_ms=float(np.median(timings)), p95_ms=float(np.percentile(timings,95)), max_ms=max(timings))
(ROOT / "Artifacts/qa/timeline-benchmark.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
