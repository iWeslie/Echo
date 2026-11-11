"""Shortlist new reference recordings for a voice from user-confirmed clips (silent).

A reference recording conditions every synthesis and both fine-tunes are bound to it,
so it must be one clean speaker, steady level, no background, 5-10 s. The confirmed
clips are mostly 2-3 s, so candidates are single clips of at least --min-single
seconds, runs of 2-3 consecutive lines from the same episode (gap <= --max-gap s), and
two clean lines from one scene (same episode, within --scene-window s), which keep one
recording condition. Lines whose subtitle starts with punctuation were cut mid-sentence
and are skipped.

Every clip is scored (CAM++ similarity to the confirmed-clip centroid, ASR errors vs
the subtitle, noise floor in pauses, harmonic-to-gap ratio = how far the gaps
between voice harmonics sit below the harmonics, i.e. no wind/ambience under the
voice, peak and clipping). Clips the user excluded in source-review.json (by text)
are skipped. Candidates rank by those scores and a 5-9 s duration fit, at most
--per-episode from one episode, and are written as:

  <output>/candidates.json, candidates.md       scores, texts, source clips
  <output>/candidate-NN.wav                     24 kHz mono, as it would be installed
  <data>/voice-reviews/review_<time>_reference  grid listening run, one capsule each

  Engine/.venv/bin/python Tools/reference_candidates.py --data Assets --output Artifacts/qa/reference-candidates-2026-11
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import STATION  # noqa: E402  (wav44k of the 167 confirmed clips)

RATE = 24000
UNITS_PER_SECOND = 16000  # the trailing _start_end in clip ids


def load24(path):
    import numpy as np
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly
    wave, rate = sf.read(path, dtype='float64')
    if wave.ndim == 2:
        wave = wave.mean(axis=1)
    factor = gcd(rate, RATE)
    return resample_poly(wave, RATE // factor, rate // factor)


def harmonic_to_gap(wave):
    """Median over voiced frames of harmonic level minus the gap floor (dB), 300-3000 Hz."""
    import numpy as np
    from scipy.signal import stft
    f, t, z = stft(wave, RATE, nperseg=2048, noverlap=2048 - 240)
    magnitude, step = np.abs(z), f[1]
    candidates = np.arange(110, 360, 1.0)
    band = (f >= 300) & (f <= 3000)
    ratios = []
    for i in range(len(t)):
        column = magnitude[:, i]
        scores = [np.log(column[np.round(np.arange(1, 9) * c / step).astype(int)] + 1e-9).sum() for c in candidates]
        c = candidates[int(np.argmax(scores))]
        idx = np.round(np.arange(1, 9) * c / step).astype(int)
        if column[idx].mean() <= 4 * np.median(column[band]):
            continue
        distance = np.abs(f[band] - np.maximum(1, np.round(f[band] / c)) * c)
        harmonic = 20 * np.log10(np.median(column[band][distance < .1 * c]) + 1e-9)
        gap = 20 * np.log10(np.percentile(column[band][distance > .3 * c], 30) + 1e-9)
        ratios.append(harmonic - gap)
    return float(np.median(ratios)) if ratios else None


def join_texts(texts):
    """Joined lines read as separate sentences: end each with punctuation."""
    return ''.join(t if re.search(r'[。！？!?…，,]$', t) else t + '。' for t in texts)


def excluded_texts(data, vid):
    path = data / 'voices' / vid / 'source-review.json'
    if not path.exists():
        return set()
    review = json.loads(path.read_text())
    texts = {x.get('text', '') for x in review.get('excluded_sources', [])}
    texts |= {x.get('rejected_phrase', '') for x in review.get('excluded_sources', [])}
    return {re.sub(r'\W', '', t) for t in texts if t}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Assets')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--clips', type=Path, default=STATION.parent)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--count', type=int, default=14)
    parser.add_argument('--min-single', type=float, default=3.5)
    parser.add_argument('--max-gap', type=float, default=3.0)
    parser.add_argument('--scene-window', type=float, default=20.0)
    parser.add_argument('--per-episode', type=int, default=3)
    parser.add_argument('--min-sim', type=float, default=.82, help='every line at least this similar to the centroid')
    parser.add_argument('--max-floor', type=float, default=-45, help='pause noise floor p90 (dBFS) at most this')
    parser.add_argument('--no-review', action='store_true')
    args = parser.parse_args()
    import numpy as np
    import soundfile as sf
    import voice_metrics as vm
    data = args.data.resolve()
    vm.setup(data)
    from voicedock.analysis import embedding
    from voicedock.models import models
    center = vm.centroid(STATION)
    models.load('asr-standard')
    skip = excluded_texts(data, args.voice_id) | {re.sub(r'\W', '', '看来塔顶不止一只')}
    clips = json.loads((args.clips / 'clips.json').read_text())['clips']
    rows = []
    for clip in clips:
        if any(s and (s in re.sub(r'\W', '', clip['text']) or re.sub(r'\W', '', clip['text']) in s) for s in skip):
            continue
        if not re.match(r'\w', clip['text']):  # cut in mid-sentence
            continue
        start, end = map(int, re.findall(r'_(\d+)_(\d+)$', clip['id'])[0])
        wave = load24(args.clips / 'wav44k' / f'{clip["id"]}.wav')
        wave16 = vm.load16(args.clips / 'wav44k' / f'{clip["id"]}.wav')
        heard = models.transcribe(wave16)
        floor = vm.pause_floor(wave16)
        rows.append(dict(clip=clip['file'], id=clip['id'], media=clip['media'], text=clip['text'],
                         start_s=start / UNITS_PER_SECOND, end_s=end / UNITS_PER_SECOND, seconds=len(wave) / RATE,
                         sim=float(np.dot(embedding(wave16), center)), asr=heard,
                         errors=vm.edit_distance(vm.normalized(clip['text']), vm.normalized(heard)),
                         pause_p90_dbfs=floor.get('pause_p90_dbfs'), hgr_db=harmonic_to_gap(wave),
                         peak=float(np.abs(wave).max()), clipped=float(np.mean(np.abs(wave) > .98)),
                         rms_dbfs=float(20 * np.log10(np.sqrt(np.mean(wave ** 2)) + 1e-12))))
        rows[-1]['wave'] = wave
    # Candidates: long single clips and runs of consecutive lines in one episode.
    by_media = {}
    for row in rows:
        by_media.setdefault(row['media'], []).append(row)
    groups = [[r] for r in rows if r['seconds'] >= args.min_single]
    for items in by_media.values():
        items.sort(key=lambda r: r['start_s'])
        for i in range(len(items)):
            run = [items[i]]
            for nxt in items[i + 1:i + 3]:
                if nxt['start_s'] - run[-1]['end_s'] > args.max_gap:
                    break
                run = run + [nxt]
                if 5 <= sum(r['seconds'] for r in run) + .35 * (len(run) - 1) <= 10:
                    groups.append(list(run))
            for other in items[i + 1:]:
                if other['start_s'] - items[i]['end_s'] > args.scene_window:
                    break
                if other is items[i + 1] and other['start_s'] - items[i]['end_s'] <= args.max_gap:
                    continue  # already a consecutive run
                if 5 <= items[i]['seconds'] + other['seconds'] + .35 <= 10:
                    groups.append([items[i], other, 'scene'])
    hgr = np.array([r['hgr_db'] for r in rows if r['hgr_db'] is not None])
    sims = np.array([r['sim'] for r in rows])

    def kind(group):
        if group[-1] == 'scene':
            return 'scene'
        return 'single' if len(group) == 1 else 'joined'
    groups = [g for g in groups]
    def score(group):
        group = [r for r in group if r != 'scene']
        seconds = sum(r['seconds'] for r in group) + .35 * (len(group) - 1)
        fit = 1 - min(1, max(0, 5 - seconds, seconds - 9) / 3)
        worst_sim = min(r['sim'] for r in group)
        worst_hgr = min((r['hgr_db'] for r in group if r['hgr_db'] is not None), default=hgr.min())
        floor = max((r['pause_p90_dbfs'] or -120) for r in group)
        errors = sum(r['errors'] for r in group)
        clipped = max(r['clipped'] for r in group)
        level = max(r['rms_dbfs'] for r in group) - min(r['rms_dbfs'] for r in group)
        value = (3 * (worst_sim - sims.mean()) / sims.std() + 2 * (worst_hgr - hgr.mean()) / hgr.std()
                 - max(0, floor + 60) / 10 - 1.5 * errors - (5 if clipped > .0005 else 0)
                 - max(0, level - 6) / 3 + 2 * fit)
        return value, seconds
    ranked = sorted(((*score(g), [r for r in g if r != 'scene'], kind(g)) for g in groups), key=lambda x: -x[0])
    chosen, used, per_media = [], set(), {}
    quota = {'single': args.count // 2, 'joined': args.count // 4 + 1, 'scene': args.count // 4 + 1}
    taken = dict(single=0, joined=0, scene=0)
    for value, seconds, group, how in ranked:
        if taken[how] >= quota[how] or value < 0:
            continue
        if min(r['sim'] for r in group) < args.min_sim or max((r['pause_p90_dbfs'] or -120) for r in group) > args.max_floor:
            continue
        keys = {r['clip'] for r in group}
        media = group[0]['media']
        if keys & used or per_media.get(media, 0) >= args.per_episode:
            continue
        chosen.append((value, seconds, group, how))
        taken[how] += 1
        used |= keys
        per_media[media] = per_media.get(media, 0) + 1
        if len(chosen) == args.count:
            break
    args.output.mkdir(parents=True, exist_ok=True)
    silence = np.zeros(round(.35 * RATE))
    report = []
    chosen.sort(key=lambda x: (['single', 'joined', 'scene'].index(x[3]), -x[0]))
    for n, (value, seconds, group, how) in enumerate(chosen, 1):
        parts = []
        for k, r in enumerate(group):
            parts += ([silence] if k else []) + [r['wave']]
        wave = np.concatenate(parts)
        wave *= 10 ** ((-20 - 20 * np.log10(np.sqrt(np.mean(wave ** 2)) + 1e-12)) / 20)  # -20 dBFS RMS
        if np.abs(wave).max() > .97:
            wave *= .97 / np.abs(wave).max()
        path = args.output / f'candidate-{n:02d}.wav'
        sf.write(path, wave.astype(np.float32), RATE, subtype='PCM_16')
        report.append(dict(n=n, file=path.name, score=round(value, 2), seconds=round(len(wave) / RATE, 2),
                           text=join_texts([r['text'] for r in group]), group=how,
                           kind={'single': '单段', 'joined': f'{len(group)} 句相邻', 'scene': '同场景两句'}[how],
                           episode=group[0]['media'], clips=[{k: (round(v, 3) if isinstance(v, float) else v)
                                                              for k, v in r.items() if k != 'wave'} for r in group]))
    (args.output / 'candidates.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    lines = ['# 参考录音候选', '', '| # | 类型 | 时长 | 分数 | 最低相似度 | 谐波/间隙 dB | 停顿底噪 p90 | 听写错字 | 文字 |', '|---|---|---|---|---|---|---|---|---|']
    for r in report:
        lines.append(f'| {r["n"]} | {r["kind"]} | {r["seconds"]} 秒 | {r["score"]} | {min(c["sim"] for c in r["clips"]):.3f} | '
                     f'{min((c["hgr_db"] or 0) for c in r["clips"]):.1f} | {max((c["pause_p90_dbfs"] or -120) for c in r["clips"]):.1f} | '
                     f'{sum(c["errors"] for c in r["clips"])} | {r["text"]} |')
    (args.output / 'candidates.md').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))
    if args.no_review:
        return
    db = sqlite3.connect(f'file:{data / "history.sqlite"}?mode=ro', uri=True)
    voice = json.loads(db.execute('SELECT data FROM voices WHERE id=?', (args.voice_id,)).fetchone()[0])
    stamp = datetime.now()
    rid = 'review_' + stamp.strftime('%Y%m%d-%H%M%S') + '_reference'
    folder = data / 'voice-reviews' / rid
    folder.mkdir(parents=True)
    pcm, pos, sentences, gap = [], 0.0, [], np.zeros(round(.6 * RATE), np.float32)
    for r in report:
        wave, _ = sf.read(args.output / r['file'], dtype='float32')
        group = r['group']
        sentences.append(dict(index=r['n'] - 1, text=r['text'], label=f'候选 {r["n"]} · {r["seconds"]:.1f} 秒', group=group,
                              start=round(pos, 4), end=round(pos + len(wave) / RATE, 4)))
        pcm += [wave, gap]
        pos += (len(wave) + len(gap)) / RATE
    sf.write(folder / 'audio.wav', np.concatenate(pcm), RATE, subtype='PCM_16')
    (folder / 'run.json').write_text(json.dumps(dict(
        id=rid, title=f'新参考录音候选 · {voice["name"]}', preset='reference', voice_id=voice['id'], voice_name=voice['name'],
        model='reference', seed=None, created_at=stamp.astimezone(timezone.utc).isoformat(timespec='seconds'), sample_rate=RATE,
        audio='audio.wav', source='grid', sentences=sentences,
        groups=[dict(id='single', name='单段原声'), dict(id='joined', name='相邻几句连起来'),
                dict(id='scene', name='同一场景两句连起来')]), ensure_ascii=False, indent=2))
    print(folder)


if __name__ == '__main__':
    main()
