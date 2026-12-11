"""A reference recording assembled from user-confirmed clips.

Training used to require the reference to be an untouched copy of one reviewed studio
clip (the "anchor", correlation >= .995), which proves where it came from. A reference
can instead be several confirmed-material clips (confirmed_material.py) joined with a
fixed silence, as chosen by the user on 2026-11-03 for weslie2. Its provenance is
proved the same way, piece by piece: references[0]['sources'] lists the clips in order
(`material_id`) and the gap; every span of the reference must correlate >= .995 with
its archived clip (level changes and 5 ms edge fades leave correlation ~1), the gaps
must be silent, and the length must match exactly. The clips themselves are then kept
out of training, as the anchor was.
"""
import hashlib
from pathlib import Path

from . import confirmed_material

MINIMUM_CORRELATION = .995
RATE = 24000


def declared(voice):
    """True when references[0] says it was assembled from confirmed clips."""
    sources = (voice.get('references') or [{}])[0].get('sources') or {}
    return bool(sources.get('clips'))


def binding(voice, folder):
    """Verify references[0] against its confirmed clips; return the binding or raise."""
    import numpy as np
    import soundfile as sf
    folder = Path(folder)
    reference = voice['references'][0]
    sources = reference.get('sources') or {}
    clips = sources.get('clips') or []
    if not clips or any(not clip.get('material_id') for clip in clips):
        raise ValueError('合成参考录音缺少逐段来源，无法核对')
    path = folder/reference['audio']
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    material = confirmed_material.load(folder)
    confirmed = {source['id']: source for source in confirmed_material.validate(material, folder, voice['id'], digest)}
    wave, rate = sf.read(path, dtype='float64')
    if rate != RATE or wave.ndim != 1:
        raise ValueError('参考录音必须是 24 kHz 单声道')
    gap = round(float(sources.get('gap_s', .4))*RATE)
    offset, correlations = 0, []
    for index, clip in enumerate(clips):
        source = confirmed.get(clip['material_id'])
        if source is None:
            raise ValueError('合成参考录音的来源不在人工确认原声里')
        if confirmed_material.normalized_text(source['text']) != confirmed_material.normalized_text(clip.get('text', '')):
            raise ValueError('合成参考录音的文字与人工确认原声不一致')
        if index:
            silence = wave[offset:offset+gap]
            if len(silence) != gap or np.abs(silence).max(initial=0) > 1e-4:
                raise ValueError('合成参考录音的段间停顿不是静音')
            offset += gap
        piece = confirmed_material.pcm(folder, source).astype(np.float64)
        span = wave[offset:offset+len(piece)]
        if len(span) != len(piece):
            raise ValueError('合成参考录音长度与来源不一致')
        correlation = float(np.corrcoef(span, piece)[0, 1])
        if not np.isfinite(correlation) or correlation < MINIMUM_CORRELATION:
            raise ValueError('合成参考录音与人工确认原声不一致')
        correlations.append(round(correlation, 6))
        offset += len(piece)
    if offset != len(wave):
        raise ValueError('合成参考录音长度与来源不一致')
    text = ''.join(confirmed[clip['material_id']]['text'] for clip in clips)
    if confirmed_material.normalized_text(text) != confirmed_material.normalized_text(reference['text']):
        raise ValueError('合成参考录音的文字与各段来源不一致')
    return dict(kind='assembled', reference_sha256=digest, material_ids=[clip['material_id'] for clip in clips],
                texts=[confirmed[clip['material_id']]['text'] for clip in clips], gap_s=gap/RATE,
                correlations=correlations, reference_correlation=min(correlations))
