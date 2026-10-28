"""Keep short references complete; align longer ICL context at real pauses.

Never infer a transcript by cutting at a guessed character count. A mismatch,
missing aligner, uncertain boundary or short reference keeps the full context.
"""
import hashlib
import json
import math
from pathlib import Path
import unicodedata


def letters(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def choose(words, text, duration):
    if duration < 4.5 or not words:
        return None
    positions = []
    for i, c in enumerate(text):
        positions.extend([i] * len(letters(c)))
    normalized = letters(text)
    if "".join(letters(w["text"]) for w in words) != normalized or len(positions) != len(normalized):
        return None
    count, candidates = 0, []
    previous = 0.0
    for index, word in enumerate(words[:-1]):
        start, end, following = float(word["start"]), float(word["end"]), float(words[index+1]["start"])
        if not all(math.isfinite(x) for x in (start, end, following)) or start < previous or not start <= end <= following <= duration:
            return None
        previous = start
        count += len(letters(word["text"]))
        if not count or count >= len(positions):
            continue
        if 2.4 <= end <= 3.3 and following - end >= .16:
            frames = round((end + following) / .16)
            stop = frames * .08
            if not end + .04 <= stop <= following - .04 or stop >= duration - .5:
                continue
            excerpt = text[:positions[count]].rstrip()
            candidates.append((abs(stop - 2.9), dict(frames=frames, text=excerpt)))
    return min(candidates, key=lambda x: x[0])[1] if candidates else None


def prepare(path, text, align, root, revision, allow_compute=True):
    """A maximum of 32 derived manifests. No recording is edited or copied."""
    import soundfile as sf
    path, root = Path(path), Path(root)
    info = sf.info(path)
    # A shortened ICL phrase can lose the speaker's expressive context even
    # though the x-vector still sees the original audio. The listening-approved
    # complete-reference path stays bounded for ordinary <=10s references.
    # Bypass old derived windows too; never rewrite the recording or transcript.
    if info.duration <= 10 or info.duration > 30:
        return None
    digest = hashlib.sha256(path.read_bytes() + (text + revision + "aligned-phrase-v1").encode()).hexdigest()
    marker = root / (digest + ".json")
    try:
        cached = json.loads(marker.read_text())
        value = cached["window"]
        if value is None or (type(value["frames"]) is int and 25 <= value["frames"] <= 48
                and text.startswith(value["text"]) and 0 < len(value["text"]) < len(text)
                and value["frames"] * .08 < info.duration - .5):
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not allow_compute:
        return None
    from scipy.signal import resample_poly
    import numpy as np
    audio, rate = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    audio = resample_poly(audio, 16000, rate).astype(np.float32)
    window = choose(align(audio, text), text, info.duration)
    try:
        root.mkdir(parents=True, exist_ok=True)
        partial = marker.with_suffix(".partial")
        partial.write_text(json.dumps(dict(window=window), ensure_ascii=False))
        partial.replace(marker)
        for old in sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[32:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return window
