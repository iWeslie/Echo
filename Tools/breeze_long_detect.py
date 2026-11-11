"""Silent detector for Breeze "超长音": a syllable held for seconds, long internal
pauses, or a long silent tail after the last word.

For every segment (whole WAV or a start/end span with its text) it measures, on
10 ms frames of the 24 kHz audio:
- speech frames: RMS above max(-50 dBFS, loudest frame - 35 dB);
- held sound: the longest run of speech frames whose 64-band log-mel spectrum
  stays within `--steady` (mean abs dB change over a 50 ms lag) — a stretched
  vowel or hum is loud and spectrally flat for far longer than any syllable;
- trailing / longest internal silence;
- speech time against the text: Han characters, digits and Latin words count as
  syllables, expected about 0.21 s each (natural rate of the 167 confirmed clips).
A segment is flagged `held` when its held run is over `--held` seconds,
`tail` when the trailing silence is over 1 s, `slow` when its speech time is over
2.2 x expected + 0.6 s (catches drawn-out syllables that drift in pitch).

  Engine/.venv/bin/python Tools/breeze_long_detect.py --input metrics-input.json --output long.json
  Engine/.venv/bin/python Tools/breeze_long_detect.py --wav a.wav b.wav
"""
import argparse
import json
import re
from pathlib import Path

import numpy as np

SECONDS_PER_SYLLABLE = 0.21
HELD_S = 0.9
TAIL_S = 1.0
STEADY_DB = 2.6


def syllables(text):
    han = len(re.findall(r'[一-鿿]', text))
    digits = len(re.findall(r'[0-9]', text))
    words = re.findall(r'[A-Za-z]+', text)
    latin = sum(max(1, round(len(word) / 3)) if not word.isupper() else len(word) for word in words)
    return han + digits + latin


def _mel(rate, bins, bands=64):
    edges = np.linspace(0, 2595 * np.log10(1 + 8000 / 700), bands + 2)
    hz = 700 * (10 ** (edges / 2595) - 1)
    points = np.floor((bins - 1) * 2 * hz / rate).astype(int)
    bank = np.zeros((bands, bins))
    for band in range(bands):
        left, centre, right = points[band], points[band + 1], points[band + 2]
        for k in range(left, centre):
            bank[band, k] = (k - left) / max(1, centre - left)
        for k in range(centre, right):
            bank[band, k] = (right - k) / max(1, right - centre)
    return bank


def _runs(mask):
    runs, start = [], None
    for index, value in enumerate(list(mask) + [False]):
        if value and start is None:
            start = index
        elif not value and start is not None:
            runs.append((start, index))
            start = None
    return runs


def analyze(wave, rate, text='', held=HELD_S, steady=STEADY_DB):
    wave = np.asarray(wave, dtype=np.float32)
    if wave.ndim == 2:
        wave = wave.mean(axis=1)
    hop, size = rate // 100, int(rate * 0.025)
    count = max(0, 1 + (len(wave) - size) // hop)
    if count < 5:
        return dict(seconds=len(wave) / rate, flags=['empty'])
    frames = np.lib.stride_tricks.sliding_window_view(wave, size)[::hop][:count]
    rms = 20 * np.log10(np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-9)
    speech = rms > max(-50.0, float(rms.max()) - 35.0)
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(size), n=1 << (size - 1).bit_length(), axis=1)) ** 2
    mel = 10 * np.log10(spectrum @ _mel(rate, spectrum.shape[1]).T + 1e-10)
    lag = 5
    change = np.full(count, np.inf)
    change[lag:] = np.mean(np.abs(mel[lag:] - mel[:-lag]), axis=1)
    stable = speech & (change < steady)
    # Bridge single-frame wobbles so one noisy frame cannot split a held vowel.
    for index in range(1, count - 1):
        if not stable[index] and stable[index - 1] and stable[index + 1] and speech[index]:
            stable[index] = True
    steady_runs = _runs(stable)
    longest = max(steady_runs, key=lambda r: r[1] - r[0], default=(0, 0))
    held_s = (longest[1] - longest[0] + lag) / 100 if longest[1] > longest[0] else 0.0
    voiced = np.flatnonzero(speech)
    if voiced.size == 0:
        return dict(seconds=len(wave) / rate, flags=['empty'])
    first, last = voiced[0], voiced[-1]
    trailing = (count - 1 - last) / 100 + (len(wave) - (count - 1) * hop - size) / rate
    gaps = [b - a for a, b in _runs(~speech[first:last + 1])]
    pause = max(gaps, default=0) / 100
    speech_s = float(speech[first:last + 1].sum()) / 100
    units = syllables(text) if text else 0
    expected = units * SECONDS_PER_SYLLABLE
    flags = []
    if held_s > held:
        flags.append('held')
    if trailing > TAIL_S:
        flags.append('tail')
    if units and speech_s > 2.2 * expected + 0.6:
        flags.append('slow')
    return dict(seconds=round(len(wave) / rate, 3), syllables=units, expected_s=round(expected, 2),
                speech_s=round(speech_s, 2), held_s=round(held_s, 2),
                held_at_s=round((longest[0] - lag) / 100, 2) if held_s else None,
                trailing_s=round(max(0.0, trailing), 2), longest_pause_s=round(pause, 2),
                rate_ratio=round(speech_s / expected, 2) if expected else None, flags=flags)


def load(path, start=None, end=None):
    import soundfile as sf
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        first = 0 if start is None else max(0, round(start * rate))
        last = len(f) if end is None else min(len(f), round(end * rate))
        f.seek(first)
        return f.read(max(0, last - first), dtype='float32'), rate


def summarize(results):
    flagged = [r for r in results if r['flags']]
    count = len(results)
    def share(flag):
        return sum(flag in r['flags'] for r in results)
    return dict(segments=count, flagged=len(flagged), flagged_rate=round(len(flagged) / max(1, count), 4),
                held=share('held'), tail=share('tail'), slow=share('slow'),
                held_or_slow=sum(bool({'held', 'slow'} & set(r['flags'])) for r in results),
                max_held_s=max((r.get('held_s', 0) for r in results), default=0),
                max_trailing_s=max((r.get('trailing_s', 0) for r in results), default=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--input', type=Path, help='metrics-input.json ({items: [{id,audio,start,end,text}]})')
    parser.add_argument('--wav', type=Path, nargs='*', default=[])
    parser.add_argument('--text', default='', help='text for --wav files')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--held', type=float, default=HELD_S)
    parser.add_argument('--steady', type=float, default=STEADY_DB)
    args = parser.parse_args()
    items = json.loads(args.input.read_text())['items'] if args.input else []
    items += [dict(id=str(path), audio=str(path), text=args.text) for path in args.wav]
    results = []
    for item in items:
        wave, rate = load(item['audio'], item.get('start'), item.get('end'))
        results.append(dict(id=item['id'], text=item.get('text', ''),
                            **analyze(wave, rate, item.get('text', ''), args.held, args.steady)))
    report = dict(summary=summarize(results), items=results)
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report['summary'], ensure_ascii=False))
    for r in results:
        if r['flags']:
            print(r['id'], r['flags'], 'held', r.get('held_s'), 'tail', r.get('trailing_s'),
                  'speech', r.get('speech_s'), '/', r.get('expected_s'), r['text'])


if __name__ == '__main__':
    main()
