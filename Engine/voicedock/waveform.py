"""Memory-mapped waveforms. A three-hour source never becomes a UI-sized JSON blob."""

import json
import math
import numpy as np
import soundfile as sf

STEPS = (256, 2048, 16384)


def build(folder, check=lambda: None):
    source = folder / "analysis.flac"
    info = sf.info(source)
    cache = folder / "waveform"
    cache.mkdir(exist_ok=True)
    levels = {step: np.lib.format.open_memmap(cache / f"{step}.npy", mode="w+", dtype="float32", shape=(math.ceil(info.frames / step), 2)) for step in STEPS}
    offset = 0
    with sf.SoundFile(source) as audio:
        for block in audio.blocks(blocksize=65536, dtype="float32"):
            check()
            for step, target in levels.items():
                padded = np.pad(block, (0, (-len(block)) % step)).reshape(-1, step)
                i = offset // step
                target[i:i+len(padded), 0] = padded.min(axis=1)
                target[i:i+len(padded), 1] = padded.max(axis=1)
            offset += len(block)
    for level in levels.values():
        level.flush()
    metadata = dict(frames=info.frames, sample_rate=info.samplerate, duration_s=info.duration)
    (cache / "index.json").write_text(json.dumps(metadata))
    return metadata


def window(folder, start=0.0, end=None, width=1200):
    source = folder / "analysis.flac"
    info = sf.info(source)
    start = max(0.0, min(float(start), info.duration))
    end = min(info.duration, max(start + 1/info.samplerate, float(end if end is not None else info.duration)))
    width = max(1, min(2048, int(width)))
    begin, stop = int(start*info.samplerate), max(int(start*info.samplerate)+1, int(end*info.samplerate))
    per_pixel = (stop - begin)/width
    step = max((x for x in STEPS if x <= per_pixel), default=1)
    if step > 1 and (folder / "waveform" / f"{step}.npy").exists():
        values = np.load(folder / "waveform" / f"{step}.npy", mmap_mode="r")
        lo, hi = begin//step, math.ceil(stop/step)
        raw = values[lo:hi]
    elif step > 1:
        # One-time migration for projects made before binary waveform caches.
        build(folder)
        return window(folder, start, end, width)
    else:
        # At sample-level zoom this is at most width*256 samples, bounded to ~2 MiB.
        with sf.SoundFile(source) as f:
            f.seek(begin)
            x = f.read(min(stop-begin, width*256), dtype="float32")
        raw = np.column_stack([x, x])
        step = 1
    count = min(width, len(raw))
    result = []
    for i in range(count):
        block = raw[i*len(raw)//count:(i+1)*len(raw)//count]
        result.append([float(block[:, 0].min()), float(block[:, 1].max())])
    words = []
    path = folder / "transcripts.json"
    if path.exists():
        for part in json.loads(path.read_text()):
            if part["end"] < start or part["start"] > end:
                continue
            for word in part.get("words", []):
                a, b = part["start"]+word["start"], part["start"]+word["end"]
                if a <= end and b >= start:
                    words.append(dict(text=word["text"], start=a, end=b))
    return dict(start=start, end=end, duration=info.duration, sample_rate=info.samplerate,
                source_step=step, peaks=result, words=words[:1000])
