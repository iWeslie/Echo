"""Offline voice-quality scoring shared by the Qwen/Breeze benchmarks (silent, no engine server).

Run in its own process after synthesis has finished so it never competes with a TTS model
for the GPU. It reads WAV files plus a JSON list of segments and writes per-segment and
aggregate metrics:

- speaker similarity: CAM++ embedding (Engine/voicedock/analysis.py) cosine against the
  reference recording and against a target centroid (e.g. the 167 user-confirmed clips);
- ASR error rate: Qwen3-ASR (asr-standard) transcript vs. the intended text, character
  edit distance on case-folded alphanumerics (the engine's normalized_text);
- pause noise floor: median / p90 RMS (dBFS) of 20 ms frames that Silero VAD marks as
  non-speech inside each segment, and the trailing silence length.

Usage (from the repo root):
  Engine/.venv/bin/python Tools/voice_metrics.py --data Build/TestData --input cases.json --output metrics.json
where cases.json is {"reference": "<wav>", "centroid": "<npy|dir of wavs>", "items": [
  {"id": ..., "audio": "<wav>", "start": s, "end": s, "text": ...}, ...]}.
"""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def setup(data):
    os.environ['VOICEDOCK_DATA'] = str(Path(data).resolve())
    os.environ.setdefault('HF_HUB_OFFLINE', '1')
    os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
    sys.path.insert(0, str(ROOT / 'Engine'))


def load16(path, start=None, end=None):
    import numpy as np
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        first = 0 if start is None else max(0, round(start * rate))
        last = len(f) if end is None else min(len(f), round(end * rate))
        f.seek(first)
        wave = f.read(max(0, last - first), dtype='float32')
    if wave.ndim == 2:
        wave = wave.mean(axis=1)
    factor = gcd(rate, 16000)
    return resample_poly(wave, 16000 // factor, rate // factor).astype(np.float32)


def normalized(text):
    return ''.join(c.casefold() for c in text if c.isalnum())


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def speech_mask(wave):
    """Silero VAD probability per 512-sample frame at 16 kHz (official ONNX, same as analysis.py)."""
    import numpy as np
    from voicedock.models import models
    models.load('vad')
    session = models.loaded['vad']
    state = np.zeros((2, 1, 128), dtype=np.float32)
    context = np.zeros((1, 64), dtype=np.float32)
    probabilities = []
    for offset in range(0, len(wave), 512):
        block = np.pad(wave[offset:offset + 512], (0, max(0, 512 - len(wave[offset:offset + 512])))).reshape(1, -1)
        output, state = session.run(None, dict(input=np.concatenate([context, block], axis=1), state=state,
                                               sr=np.array(16000, dtype=np.int64)))
        context = block[:, -64:]
        probabilities.append(float(output[0][0]))
    return np.array(probabilities)


def pause_floor(wave):
    import numpy as np
    probability = speech_mask(wave)
    speech = probability >= 0.5
    if not speech.any():
        return dict(pause_median_dbfs=None, pause_p90_dbfs=None, trailing_silence_s=len(wave) / 16000, voiced=False)
    first, last = int(np.argmax(speech)), len(speech) - 1 - int(np.argmax(speech[::-1]))
    frames = []
    for index in range(len(speech)):
        # Non-speech frames, excluding 2 frames (64 ms) on either side of speech edges.
        if not speech[max(0, index - 2):index + 3].any():
            chunk = wave[index * 512:(index + 1) * 512]
            if len(chunk):
                frames.append(float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2)) + 1e-10))
    db = 20 * np.log10(np.array(frames)) if frames else np.array([])
    return dict(pause_median_dbfs=float(np.median(db)) if len(db) else None,
                pause_p90_dbfs=float(np.percentile(db, 90)) if len(db) else None,
                pause_frames=len(frames), leading_silence_s=first * 512 / 16000,
                trailing_silence_s=(len(speech) - 1 - last) * 512 / 16000, voiced=True)


def centroid(source):
    import numpy as np
    from voicedock.analysis import embedding
    source = Path(source)
    if source.suffix == '.npy':
        return np.load(source)
    vectors = [embedding(load16(path)) for path in sorted(source.glob('*.wav'))]
    center = np.mean(vectors, axis=0)
    return center / np.linalg.norm(center)


def score(spec, asr=True):
    import numpy as np
    from voicedock.analysis import embedding
    from voicedock.models import models
    reference = embedding(load16(spec['reference'])) if spec.get('reference') else None
    center = centroid(spec['centroid']) if spec.get('centroid') else None
    if asr:
        models.load('asr-standard')
    rows = []
    for item in spec['items']:
        wave = load16(item['audio'], item.get('start'), item.get('end'))
        row = dict(id=item['id'], text=item['text'], seconds=len(wave) / 16000)
        row.update(pause_floor(wave))
        try:
            vector = embedding(wave)
            row['sim_reference'] = float(np.dot(vector, reference)) if reference is not None else None
            row['sim_centroid'] = float(np.dot(vector, center)) if center is not None else None
        except ValueError:
            row['sim_reference'] = row['sim_centroid'] = None
        if asr:
            heard = models.transcribe(wave)
            want = normalized(item['text'])
            row.update(asr=heard, errors=edit_distance(want, normalized(heard)), chars=len(want))
        rows.append(row)
    return rows


def summary(rows):
    import numpy as np
    def mean(key):
        values = [r[key] for r in rows if r.get(key) is not None]
        return float(np.mean(values)) if values else None
    chars = sum(r.get('chars', 0) for r in rows)
    plain = [r for r in rows if not any(c.isdigit() for c in r['text'])]
    return dict(segments=len(rows), sim_reference=mean('sim_reference'), sim_centroid=mean('sim_centroid'),
                sim_centroid_min=min((r['sim_centroid'] for r in rows if r.get('sim_centroid') is not None), default=None),
                cer=sum(r.get('errors', 0) for r in rows) / chars if chars else None,
                cer_without_digits=(sum(r.get('errors', 0) for r in plain) / max(1, sum(r.get('chars', 0) for r in plain)))
                if chars else None,
                pause_median_dbfs=mean('pause_median_dbfs'), pause_p90_dbfs=mean('pause_p90_dbfs'),
                long_tail_segments=sum(1 for r in rows if (r.get('trailing_silence_s') or 0) > 1.0),
                unvoiced_segments=sum(1 for r in rows if not r.get('voiced', True)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--no-asr', action='store_true')
    parser.add_argument('--save-centroid', type=Path, help='also write the centroid vector (.npy)')
    args = parser.parse_args()
    setup(args.data)
    spec = json.loads(args.input.read_text())
    if args.save_centroid and spec.get('centroid'):
        import numpy as np
        np.save(args.save_centroid, centroid(spec['centroid']))
    rows = score(spec, asr=not args.no_asr)
    groups = {}
    for row, item in zip(rows, spec['items']):
        groups.setdefault(item.get('group', 'all'), []).append(row)
    result = dict(summary=summary(rows), groups={k: summary(v) for k, v in groups.items()}, items=rows)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(dict(summary=result['summary'], groups=result['groups']), ensure_ascii=False, indent=2))
