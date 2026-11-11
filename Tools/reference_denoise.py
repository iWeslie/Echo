"""Remove background noise from a voice's reference recording (silent; nothing is played).

The reference recording conditions every Breeze/Qwen synthesis and is bound to both
fine-tunes, so noise in it reaches every output. Candidates (same length and rate;
outside --region every sample is unchanged except roformer):

  roformer.wav           the project's verified Mel-Band RoFormer vocal stem (studio
                         separation). On weslie2's wind it changed nothing: the model
                         counts that noise as part of the voice.
  adaptive-strong.wav    inside --region: Wiener gain from a sliding 0.4 s 30th-percentile
                         noise estimate minus the same percentile outside the region
                         (only the excess is removed), floor -18 dB, 50 ms crossfades.
  adaptive-harmonic.wav  v1 (2026-11-03): adaptive-strong, then inside --core bins between
                         harmonics lowered by up to 15 dB. The user still heard wind and a
                         "howl": keeping only narrow bands around the harmonics left the wind
                         inside them following the pitch, and the region missed 1.05-1.25 /
                         2.55-2.75 s and everything under 150 Hz.
  v2.wav                 v2: per frame, the noise spectrum is read from the gaps between
                         harmonics and interpolated under them; only its excess over the
                         natural floor of this recording's clean speech (same estimate, median
                         over --clean spans) is removed by a Wiener gain applied to every bin
                         (no comb, no over-suppression), from 40 Hz up. --pass START END ALPHA
                         FLOOR_DB runs it; later passes refine the worst spots.
  The learned denoisers (aufr33 Mel-Band RoFormer denoise / aggr, UVR-DeNoise) were also
  tried on weslie2: no change at all, like the vocal separator.

  <out>/*-0-4k.png       spectrograms (0.25 s grid)
  <out>/compare.json     noise between harmonics (500-3000 Hz, quietest 30 % of bins) in
                         --region and --core, CAM++ similarity to the 167-clip centroid,
                         ASR transcript vs the reference text, SHA256

Nothing in the voice changes here; Tools/reference_install.py adds a chosen candidate.

  Engine/.venv/bin/python Tools/reference_denoise.py --data Assets --voice-id voice_8aac2ca47ee940c0 \
      --region 1.25 2.55 --core 1.38 1.98 --output Artifacts/qa/reference-denoise-2026-11
"""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import STATION  # noqa: E402  (the 167 user-confirmed clips)


def voice_record(data, vid):
    db = sqlite3.connect(f'file:{data / "history.sqlite"}?mode=ro', uri=True)
    row = db.execute('SELECT data FROM voices WHERE id=?', (vid,)).fetchone()
    if not row:
        raise SystemExit(f'voice {vid} not found in {data}')
    return json.loads(row[0])


def separate(source, data, work):
    from voicedock.separation import local_separator, MODEL
    separator = local_separator(data / 'models/separation', output_dir=str(work), output_format='WAV',
                                chunk_duration=60, use_soundfile=True)
    separator.load_model(model_filename=MODEL)
    files = [Path(work) / f if not Path(f).is_absolute() else Path(f) for f in separator.separate(str(source))]
    vocal = next(f for f in files if 'vocal' in f.name.lower())
    other = next((f for f in files if f != vocal), None)
    return vocal, other


def to_reference_format(path, length, rate, target_rms):
    import numpy as np
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly
    wave, source_rate = sf.read(path, dtype='float64')
    if wave.ndim == 2:
        wave = wave.mean(axis=1)
    if source_rate != rate:
        factor = gcd(source_rate, rate)
        wave = resample_poly(wave, rate // factor, source_rate // factor)
    wave = np.pad(wave, (0, max(0, length - len(wave))))[:length]
    rms = np.sqrt(np.mean(wave ** 2)) + 1e-12
    wave *= target_rms / rms
    peak = np.abs(wave).max()
    if peak > .97:
        wave *= .97 / peak
    return wave.astype(np.float32)


def harmonic_gap_noise(wave, rate, region):
    """Median dB of the quietest 30 % of 500–3000 Hz bins per frame inside region:
    the space between harmonics, where wind/ambience sits under speech."""
    import numpy as np
    from scipy.signal import stft
    start, end = (round(x * rate) for x in region)
    f, _, z = stft(wave[start:end], rate, nperseg=1024, noverlap=896)
    band = (f >= 500) & (f <= 3000)
    power = 20 * np.log10(np.abs(z[band]) + 1e-9)
    floor = np.sort(power, axis=0)[:int(band.sum() * .3)]
    return float(np.median(floor))


def adaptive(x, rate, start, end, alpha=2.0, floor_db=-18, pct=30, window_s=.4, fade=.05, low_hz=150):
    import numpy as np
    from scipy.signal import stft, istft
    from scipy.ndimage import uniform_filter, percentile_filter
    size, hop = 1024, 128
    f, t, z = stft(x, rate, nperseg=size, noverlap=size - hop)
    power = np.abs(z) ** 2
    local = percentile_filter(power, pct, size=(1, max(3, int(window_s * rate / hop))), mode='nearest')
    outside = (t < start - .1) | (t > end + .1)
    base = np.percentile(power[:, outside], pct, axis=1, keepdims=True)
    excess = np.maximum(local - base, 0)
    gain = np.sqrt(np.maximum(1 - alpha * excess / np.maximum(power, 1e-20), (10 ** (floor_db / 20)) ** 2))
    gain = uniform_filter(gain, size=(3, 5))
    gain[f < low_hz] = 1
    ramp = np.clip(np.minimum((t - start) / fade, (end - t) / fade), 0, 1)
    gain = 1 - (1 - gain) * ramp[None, :]
    _, y = istft(z * gain, rate, nperseg=size, noverlap=size - hop)
    out = x.copy()
    a, b = int((start - fade) * rate), int((end + fade) * rate)
    out[a:b] = y[:len(x)][a:b]
    return out


def harmonic(x, rate, start, end, floor_db=-15, fade=.06):
    import numpy as np
    from scipy.signal import stft, istft
    from scipy.ndimage import uniform_filter, median_filter
    size, hop = 2048, 128
    f, t, z = stft(x, rate, nperseg=size, noverlap=size - hop)
    magnitude, step = np.abs(z), f[1]
    candidates = np.arange(110, 320, .5)
    columns = np.where((t >= start - fade) & (t <= end + fade))[0]
    pitch, voiced = np.zeros(len(t)), np.zeros(len(t), bool)
    for i in columns:
        scores = [np.log(magnitude[idx[idx < len(f)], i] + 1e-9).sum()
                  for idx in (np.round(np.arange(1, 9) * c / step).astype(int) for c in candidates)]
        pitch[i] = candidates[int(np.argmax(scores))]
        idx = np.round(np.arange(1, 9) * pitch[i] / step).astype(int)
        voiced[i] = magnitude[idx, i].mean() > 4 * np.median(magnitude[(f > 300) & (f < 2500), i])
    pitch[columns] = median_filter(pitch[columns], 5)
    gain, floor = np.ones_like(magnitude), 10 ** (floor_db / 20)
    for i in columns:
        if voiced[i]:
            distance = np.abs(f - np.maximum(1, np.round(f / pitch[i])) * pitch[i])
            g = floor + (1 - floor) * np.exp(-.5 * (distance / (.11 * pitch[i])) ** 2)
            g[(f < 300) | (f > 4500)] = 1
            gain[:, i] = g
    gain = uniform_filter(gain, size=(1, 5))
    ramp = np.clip(np.minimum((t - start) / fade, (end - t) / fade), 0, 1)
    gain = 1 - (1 - gain) * ramp[None, :]
    _, y = istft(z * gain, rate, nperseg=size, noverlap=size - hop)
    out = x.copy()
    a, b = int((start - fade) * rate), int((end + fade) * rate)
    out[a:b] = y[:len(x)][a:b]
    return out


def excess_floor(x, x_clean, rate, start, end, alpha, floor_db, clean_spans, fade=.03):
    """v2: remove only the noise above the clean-speech floor, harmonic-aware, every bin."""
    import numpy as np
    from scipy.signal import stft, istft
    from scipy.ndimage import uniform_filter, median_filter
    size, hop = 2048, 120
    f, t, z = stft(x, rate, nperseg=size, noverlap=size - hop)
    power = np.abs(z) ** 2
    step = f[1]
    candidates = np.arange(110, 360, .5)

    def track(p):
        magnitude = np.sqrt(p)
        scores = [np.log(magnitude[np.round(np.arange(1, 9) * c / step).astype(int)] + 1e-9).sum() for c in candidates]
        c = candidates[int(np.argmax(scores))]
        idx = np.round(np.arange(1, 9) * c / step).astype(int)
        return c, magnitude[idx].mean() > 4 * np.median(magnitude[(f > 300) & (f < 2500)])

    def gaps(p, c, voiced):
        mask = np.abs(f - np.maximum(1, np.round(f / c)) * c) > .3 * c if voiced else np.ones_like(f, bool)
        idx = np.where(mask)[0]
        return np.interp(np.arange(len(f)), idx, median_filter(p[mask], size=max(3, int(150 / step)), mode='nearest'))

    _, tc, zc = stft(x_clean, rate, nperseg=size, noverlap=size - hop)
    pc = np.abs(zc) ** 2
    floors = []
    for a, b in clean_spans:
        estimates = [gaps(pc[:, i], *track(pc[:, i])) for i in np.where((tc >= a) & (tc <= b))[0] if track(pc[:, i])[1]]
        floors.append(np.median(np.array(estimates), axis=0))
    floor = np.maximum.reduce(floors)
    columns = np.where((t >= start - fade) & (t <= end + fade))[0]
    gain = np.ones_like(power)
    for i in columns:
        c, voiced = track(power[:, i])
        noise = gaps(power[:, i], c, voiced)
        if not voiced:  # keep fricatives: never count more than the local 30th percentile as noise
            noise = np.minimum(noise, np.percentile(power[:, max(0, i - 20):i + 20], 30, axis=1))
        excess = np.maximum(noise - floor, 0)
        gain[:, i] = np.sqrt(np.maximum(1 - alpha * excess / np.maximum(power[:, i], 1e-20), (10 ** (floor_db / 20)) ** 2))
    gain = uniform_filter(gain, size=(3, 3))
    gain[f < 40] = 1
    ramp = np.clip(np.minimum((t - start) / fade, (end - t) / fade), 0, 1)
    gain = 1 - (1 - gain) * ramp[None, :]
    _, y = istft(z * gain, rate, nperseg=size, noverlap=size - hop)
    out = x.copy()
    a, b = int((start - fade) * rate), int((end + fade) * rate)
    out[a:b] = y[:len(x)][a:b]
    return out


def spectrogram(path, out, fmax=4000, size=1024, hop=96, height=500):
    import numpy as np
    import soundfile as sf
    from PIL import Image, ImageDraw
    from scipy.signal import stft
    x, rate = sf.read(path, dtype='float32')
    f, t, z = stft(x, rate, nperseg=size, noverlap=size - hop)
    db = np.clip((20 * np.log10(np.abs(z[f <= fmax]) + 1e-9) + 110) / 90, 0, 1)[::-1]
    image = Image.fromarray((np.stack([db ** .8, db ** 2, (1 - db) * db * 2], -1) * 255).astype('uint8'))
    image = image.resize((int(len(t) * 1.2), height))
    draw, width, seconds = ImageDraw.Draw(image), image.width, len(x) / rate
    for s in np.arange(0, seconds, .25):
        X = int(s / seconds * width)
        draw.line([(X, 0), (X, height)], fill=(200, 200, 200) if s % 1 == 0 else (80, 80, 80))
        if s % .5 == 0:
            draw.text((X + 2, 2), f'{s:.2f}', fill=(255, 255, 255))
    for hz in range(0, fmax, 500):
        Y = int(height - hz / fmax * height)
        draw.line([(0, Y), (width, Y)], fill=(60, 60, 120))
        draw.text((2, Y - 12), f'{hz}Hz', fill=(180, 180, 255))
    image.save(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Assets')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--reference-index', type=int, default=0)
    parser.add_argument('--region', type=float, nargs=2, required=True, help='seconds where the noise was heard')
    parser.add_argument('--core', type=float, nargs=2, help='part of --region where noise is as loud as the voice')
    parser.add_argument('--pass', dest='passes', type=float, nargs=4, action='append', metavar=('START', 'END', 'ALPHA', 'FLOOR_DB'),
                        help='v2 pass (repeatable, applied in order)')
    parser.add_argument('--clean', type=float, nargs=2, action='append', help='clean-speech spans for the v2 floor')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--centroid', type=Path, default=STATION)
    args = parser.parse_args()
    import numpy as np
    import soundfile as sf
    import voice_metrics as vm
    data = args.data.resolve()
    vm.setup(data)
    voice = voice_record(data, args.voice_id)
    reference = voice['references'][args.reference_index]
    source = data / 'voices' / voice['id'] / reference['audio']
    original, rate = sf.read(source, dtype='float32')
    args.output.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, args.output / 'original.wav')
    with tempfile.TemporaryDirectory(prefix='voicedock-reference-denoise-') as work:
        vocal, other = separate(source, data, Path(work))
        target_rms = float(np.sqrt(np.mean(original.astype(np.float64) ** 2)))
        cleaned = to_reference_format(vocal, len(original), rate, target_rms)
        sf.write(args.output / 'roformer.wav', cleaned, rate, subtype='PCM_16')
        if other is not None:
            removed = to_reference_format(other, len(original), rate, 1.0)
            sf.write(args.output / 'removed-background.wav', removed / max(1e-6, np.abs(removed).max()) * .5,
                     rate, subtype='PCM_16')
    base, _ = sf.read(args.output / 'original.wav', dtype='float64')
    strong = adaptive(base, rate, *args.region)
    sf.write(args.output / 'adaptive-strong.wav', strong.astype(np.float32), rate, subtype='PCM_16')
    names = ['original', 'roformer', 'adaptive-strong']
    if args.core:
        sf.write(args.output / 'adaptive-harmonic.wav', harmonic(strong, rate, *args.core).astype(np.float32),
                 rate, subtype='PCM_16')
        names.append('adaptive-harmonic')
    if args.passes:
        clean = args.clean or [(2.9, 4.2), (4.7, 6.9)]
        v2 = base.copy()
        for start, end, alpha, floor_db in args.passes:
            v2 = excess_floor(v2, base, rate, start, end, alpha, floor_db, clean)
        sf.write(args.output / 'v2.wav', v2.astype(np.float32), rate, subtype='PCM_16')
        names.append('v2')
    from voicedock.analysis import embedding
    from voicedock.models import models
    center = vm.centroid(args.centroid)
    models.load('asr-standard')
    rows = {}
    for name in names:
        path = args.output / f'{name}.wav'
        spectrogram(path, args.output / f'{name}-0-4k.png')
        wave, _ = sf.read(path, dtype='float32')
        wave16 = vm.load16(path)
        heard = models.transcribe(wave16)
        want = vm.normalized(reference['text'])
        rows[name] = dict(
            sim_centroid=round(float(np.dot(embedding(wave16), center)), 4),
            asr=heard, errors=vm.edit_distance(want, vm.normalized(heard)), chars=len(want),
            region_gap_db=round(harmonic_gap_noise(wave, rate, args.region), 2),
            core_gap_db=round(harmonic_gap_noise(wave, rate, args.core), 2) if args.core else None,
            clean_gap_db=round(harmonic_gap_noise(wave, rate, (args.region[1] + .4, args.region[1] + 1.7)), 2),
            sha256=__import__('hashlib').sha256(path.read_bytes()).hexdigest())
    (args.output / 'compare.json').write_text(json.dumps(dict(
        voice_id=voice['id'], reference=str(source), text=reference['text'], region_s=args.region, core_s=args.core,
        centroid=str(args.centroid), results=rows), ensure_ascii=False, indent=2))
    print(json.dumps({k: {x: v[x] for x in ('sim_centroid', 'errors', 'region_gap_db', 'core_gap_db', 'clean_gap_db')}
                      for k, v in rows.items()}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
