"""Machine scoring of a grid listening-review run (silent; nothing is played).

For every clip of a grid run (Tools/breeze_filler_generate.py) it combines the
voice_metrics.py output written beside the run (<QA>/<run>-metrics.json: CAM++
similarity to the 167-clip centroid, ASR transcript, VAD edges) with acoustic
island, spectral tilt, pitch and pause checks, and raises flags named after the
listener's reject reasons (VoiceDock/Resources/VoiceReviewReasons.json), so
machine and listener can be compared with Tools/voice_review_reasons.py:

  identity.whole    similarity to the user's centroid < 0.48, or on clips with >= 6
                    Han chars / >= 1.1 s main clause: similarity < 0.56 or >= 0.085
                    below the best take of the same sentence
  identity.partial  clips >= 2 s: one half clearly the user (>= 0.55), the other clearly
                    not (< 0.25)
  identity.high     collapsed low-band energy (100-600 Hz <= 10%) with positive high-mid
                    spectral tilt (> 2.5 dB) and elevated median F0 (>= 310 Hz)
  quality.muffled   collapsed low-band energy with positive spectral tilt at lower F0
  text.wrong        character error rate > 0.34 (bracketed actions removed first)
  event.read        an action such as [笑] heard as the word itself
  start.noise       a click in the first 30 ms or an isolated leading click island
  end.noise         a click in the last 30 ms, steady tail hum, or a spurious trailing
                    island after a post-sentence silence gap
  end.extra         a distinct post-sentence trailing vocal/breath island
  middle.noise      a weak or extra acoustic island inside an internal pause
  middle.slow       clause shattered into more acoustic islands than natural phrasing
  middle.pause_wrong prosody broken across excess internal islands
  end.silence_long  more than 0.6 s of non-speech after the last word
  end.drag          a syllable held steady > 0.9 s (Tools/breeze_long_detect.py)
  middle.pause_long a pause >= 1.0 s inside the clip (or >= 0.72 s with shattered islands)
  quality.clip      > 0.1 % of samples at full scale

The score is 100 minus the weights of the raised flags. Results stay out of the
run folder (the app owns run.json/audio.wav/marks.json) and are not shown in the
app, so they cannot bias listening.

  Engine/.venv/bin/python Tools/breeze_grid_autoscore.py Build/TestData/voice-reviews/review_..._fillers
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Engine'))
sys.path.insert(0, str(ROOT / 'Tools'))
QA = ROOT / 'Artifacts/qa/breeze-fillers-2026-11'

WEIGHTS = {
    'identity.whole': 45,
    'identity.partial': 35,
    'identity.high': 30,
    'text.wrong': 25,
    'event.read': 25,
    'end.drag': 25,
    'end.extra': 20,
    'end.noise': 20,
    'middle.noise': 20,
    'middle.slow': 20,
    'middle.pause_wrong': 15,
    'middle.pause_long': 15,
    'start.noise': 15,
    'quality.muffled': 20,
    'end.silence_long': 10,
    'quality.clip': 20,
}
ACTIONS = {'[笑]': '笑', '[轻笑]': '笑', '[叹气]': '叹气', '[吸气]': '吸气', '[清嗓子]': '清嗓子', '[咳嗽]': '咳嗽'}


def spoken(text):
    return re.sub(r'\[[^\]]*\]', '', text)


def frames_db(part, rate, ms=5):
    import numpy as np
    size = max(1, rate * ms // 1000)
    count = len(part) // size
    if count == 0:
        return np.array([])
    x = part[:count * size].astype(np.float64).reshape(count, size)
    return 20 * np.log10(np.sqrt(np.mean(x ** 2, axis=1)) + 1e-10)


def click(edge, rest):
    """A 5 ms frame in `edge` > 12 dB above the median of `rest` and above -40 dBFS."""
    import numpy as np
    if len(edge) == 0 or len(rest) == 0:
        return False
    peak = float(edge.max())
    return peak > -40 and peak > float(np.median(rest)) + 12


def edges(wave, rate, trail):
    """(start click, end click, steady sound after the last word, its dBFS)."""
    import numpy as np
    db = frames_db(wave, rate)
    start = click(db[:6], db[6:20])
    end = click(db[-6:], db[-20:-6])
    hum, level = False, None
    if trail > .3:
        tail = db[-round(trail * 200):]
        level = float(np.median(tail))
        hum = level > -45 and float(np.percentile(tail, 90) - np.percentile(tail, 10)) < 6
    return start, end, hum, level


def spectral_stats(wave, rate=24000):
    import numpy as np
    hop = max(1, int(rate * 0.010))
    win = max(hop, int(rate * 0.025))
    if len(wave) < win:
        return dict(low_ratio=0.1, tilt_db=0.0, f0_med=280.0)
    n = 1 + (len(wave) - win) // hop
    frames = np.lib.stride_tricks.sliding_window_view(wave, win)[::hop][:n]
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    active = frames[rms > np.max(rms) * 0.15]
    if len(active) == 0:
        active = frames
    window = np.hanning(win)
    spec = np.abs(np.fft.rfft(active * window, axis=1)) ** 2
    freqs = np.fft.rfftfreq(win, 1.0 / rate)
    tot = np.sum(spec[:, (freqs >= 80) & (freqs <= 8000)], axis=1) + 1e-12
    low = np.sum(spec[:, (freqs >= 100) & (freqs <= 600)], axis=1) / tot
    hmid = np.sum(spec[:, (freqs >= 1800) & (freqs <= 4000)], axis=1) / tot
    low_ratio = float(np.median(low))
    hmid_ratio = float(np.median(hmid))
    tilt_db = float(10.0 * np.log10((hmid_ratio + 1e-9) / (low_ratio + 1e-9)))
    f0s = []
    min_lag = max(1, int(rate / 500))
    max_lag = max(min_lag + 1, int(rate / 120))
    for fr in active:
        fr = fr - np.mean(fr)
        e = float(np.sum(fr * fr))
        if e < 1e-6:
            continue
        ac = np.correlate(fr, fr, mode='full')[len(fr) - 1:] / e
        seg = ac[min_lag:max_lag]
        if len(seg) > 0 and np.max(seg) > 0.55:
            lag = min_lag + int(np.argmax(seg))
            f0s.append(rate / lag)
    f0_med = float(np.median(f0s)) if f0s else 0.0
    return dict(low_ratio=round(low_ratio, 4), tilt_db=round(tilt_db, 1), f0_med=round(f0_med, 1))


def half_similarity(wave16, center):
    """CAM++ similarity of each half to the centroid (None when too short)."""
    import numpy as np
    from voicedock.analysis import embedding
    if wave16 is None or center is None or len(wave16) < 2.0 * 16000:
        return None
    middle = len(wave16) // 2
    try:
        return [float(np.dot(embedding(part), center)) for part in (wave16[:middle], wave16[middle:])]
    except ValueError:
        return None


def resolve_centroid_path(explicit, spec_centroid, data_root):
    for candidate in [explicit, spec_centroid, Path(data_root) / 'voices/voice_8aac2ca47ee940c0/confirmed-material']:
        if not candidate:
            continue
        p = Path(candidate)
        if p.is_file() and p.suffix == '.npy':
            return p
        if p.is_dir() and any(p.glob('*.wav')):
            return p
    return Path(explicit or spec_centroid)


def evaluate_clip(wave, rate, text, group='', similarity=None, best_sim=None,
                  asr=None, lead=0.0, trail=0.0, wave16=None, center=None):
    import numpy as np
    import voice_metrics as vm
    import breeze_long_detect as detect
    from voicedock.sentence_pcm import decompose_islands, expected_max_islands

    flags = []
    isls, peak_db, _ = decompose_islands(wave, rate)
    max_nat = expected_max_islands(text)

    temp_isls = list(isls)
    while len(temp_isls) >= 2:
        last = temp_isls[-1]
        prev = temp_isls[-2]
        gap_s = last['start_s'] - prev['end_s']
        prev_total_dur = sum(x['dur_s'] for x in temp_isls[:-1])
        if ((len(temp_isls) > max_nat and gap_s >= 0.28 and (last['dur_s'] <= 0.60 or last['peak_db'] < peak_db - 6.0))
                or (prev_total_dur >= 0.70 and gap_s >= 0.35 and (last['dur_s'] <= 0.45 or last['peak_db'] < peak_db - 8.0))
                or (last['peak_db'] < peak_db - 14.0 and gap_s >= 0.20)):
            if gap_s >= 0.40 or (last['peak_db'] > -22.0 and last['dur_s'] >= 0.18):
                flags.append('end.extra')
            flags.append('end.noise')
            temp_isls.pop()
        else:
            break

    if len(temp_isls) >= 2:
        first = temp_isls[0]
        nxt = temp_isls[1]
        if first['dur_s'] <= 0.12 and first['peak_db'] < peak_db - 12.0 and (nxt['start_s'] - first['end_s']) >= 0.12:
            flags.append('start.noise')
            temp_isls.pop(0)

    kept_isls = [temp_isls[0]] if temp_isls else []
    for i in range(1, len(temp_isls) - 1):
        cur = temp_isls[i]
        if cur['peak_db'] < peak_db - 7.5 and cur['dur_s'] <= 0.50:
            flags.append('middle.noise')
        else:
            kept_isls.append(cur)
    if len(temp_isls) >= 2:
        kept_isls.append(temp_isls[-1])

    if len(kept_isls) > max_nat:
        flags.append('middle.slow')
        flags.append('middle.pause_wrong')
        if len(isls) >= max_nat + 2:
            flags.append('middle.noise')
    elif len(isls) >= max_nat + 2:
        flags.append('middle.slow')

    found = detect.analyze(wave, rate, spoken(text))
    max_gap = max([kept_isls[i]['start_s'] - kept_isls[i - 1]['end_s'] for i in range(1, len(kept_isls))], default=0.0)
    raw_max_gap = max([temp_isls[i]['start_s'] - temp_isls[i - 1]['end_s'] for i in range(1, len(temp_isls))], default=0.0)
    longest_pause_s = found.get('longest_pause_s', 0) or 0.0
    if longest_pause_s >= 1.0 or max_gap >= 1.0 or raw_max_gap >= 1.0 or (len(kept_isls) > max_nat and max_gap >= 0.72):
        flags.append('middle.pause_long')

    if kept_isls and group != 'whisper':
        main_isl = max(kept_isls, key=lambda x: x['dur_s'])
        mw = wave[int(main_isl['start_s'] * rate):int(main_isl['end_s'] * rate)]
        sp = spectral_stats(mw, rate)
        if sp['tilt_db'] > 2.5 and sp['low_ratio'] <= 0.10:
            flags.append('identity.high' if sp['f0_med'] >= 310 else 'quality.muffled')

    han_chars = len(re.findall(r'[\u4e00-\u9fff]', spoken(text)))
    main_dur = max((x['dur_s'] for x in kept_isls), default=0.0)
    if similarity is not None:
        ref_best = similarity if best_sim is None else best_sim
        if similarity < 0.48 or ((han_chars >= 6 or main_dur >= 1.10) and (similarity < 0.56 or (similarity < 0.735 and (ref_best - similarity) >= 0.085))):
            flags.append('identity.whole')

    halves = half_similarity(wave16, center)
    if halves and max(halves) >= .55 and min(halves) < .25 and 'identity.whole' not in flags:
        flags.append('identity.partial')

    want, heard = vm.normalized(spoken(text)), vm.normalized(asr or '')
    cer = vm.edit_distance(want, heard) / max(1, len(want)) if asr is not None else None
    if cer is not None and cer > .34:
        flags.append('text.wrong')
    for action, word in ACTIONS.items():
        if action in text and word in heard and word not in want:
            flags.append('event.read')
            break

    start_click, end_click, hum, tail_db = edges(wave, rate, trail)
    if start_click:
        flags.append('start.noise')
    if end_click or hum:
        flags.append('end.noise')
    if trail > .6:
        flags.append('end.silence_long')
    if 'held' in found['flags']:
        flags.append('end.drag')
    if np.mean(np.abs(wave) > .98) > .001:
        flags.append('quality.clip')

    flags = list(dict.fromkeys(flags))
    notes = dict(
        sim=None if similarity is None else round(similarity, 3),
        halves=None if halves is None else [round(x, 3) for x in halves],
        cer=None if cer is None else round(cer, 3),
        asr=asr,
        lead_s=round(lead, 3),
        trail_s=round(trail, 3),
        start_click=start_click,
        end_click=end_click,
        tail_hum=hum,
        tail_dbfs=None if tail_db is None else round(tail_db, 1),
        held_s=found.get('held_s'),
        longest_pause_s=round(max(longest_pause_s, max_gap, raw_max_gap), 3),
        islands=len(isls),
        kept_islands=len(kept_isls),
        seconds=round(len(wave) / max(1, rate), 2),
    )
    return flags, notes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path, help='grid run folder (run.json, audio.wav)')
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--metrics', type=Path, help='default <QA>/<run id>-metrics.json')
    parser.add_argument('--centroid', type=Path, help='default: the one voice_metrics used')
    args = parser.parse_args()
    import voice_metrics as vm
    import breeze_long_detect as detect
    vm.setup(args.data)
    record = json.loads((args.run / 'run.json').read_text())
    rid = record['id']
    metrics_path = args.metrics or QA / f'{rid}-metrics.json'
    metrics = {row['id']: row for row in json.loads(metrics_path.read_text())['items']}
    spec = json.loads((QA / f'{rid}-metrics-input.json').read_text())
    centroid_path = resolve_centroid_path(args.centroid, spec.get('centroid'), args.data)
    center = vm.centroid(centroid_path)
    audio = str(args.run / record['audio'])
    groups = {g['id']: g['name'] for g in record.get('groups', [])}

    best_sim_by_text = {}
    for sentence in record['sentences']:
        m = metrics.get(str(sentence['index']), {})
        sim = m.get('sim_centroid')
        if sim is not None:
            key = (sentence.get('group', ''), sentence['text'])
            best_sim_by_text[key] = max(best_sim_by_text.get(key, 0.0), sim)

    rows = []
    for sentence in record['sentences']:
        key = str(sentence['index'])
        metric = metrics.get(key, {})
        wave, rate = detect.load(audio, sentence['start'], sentence['end'])
        similarity = metric.get('sim_centroid')
        best_sim = best_sim_by_text.get((sentence.get('group', ''), sentence['text']), similarity)
        lead, trail = metric.get('leading_silence_s') or 0, metric.get('trailing_silence_s') or 0
        wave16 = vm.load16(audio, sentence['start'], sentence['end'])
        flags, notes = evaluate_clip(
            wave, rate, sentence['text'],
            group=sentence.get('group', ''),
            similarity=similarity,
            best_sim=best_sim,
            asr=metric.get('asr'),
            lead=lead,
            trail=trail,
            wave16=wave16,
            center=center,
        )
        rows.append(dict(
            index=sentence['index'],
            group=sentence.get('group'),
            seed=sentence.get('seed'),
            filler=sentence.get('filler'),
            text=sentence['text'],
            label=sentence.get('label'),
            score=max(0, 100 - sum(WEIGHTS.get(f, 15) for f in flags)),
            flags=flags,
            **notes,
        ))
    by_group = {}
    for row in rows:
        by_group.setdefault(row['group'], []).append(row)
    summary = dict(
        clips=len(rows),
        mean_score=round(sum(r['score'] for r in rows) / max(1, len(rows)), 1),
        flagged=sum(bool(r['flags']) for r in rows),
        flags={f: sum(f in r['flags'] for r in rows) for f in WEIGHTS},
        groups={
            g: dict(
                name=groups.get(g, g),
                clips=len(v),
                mean_score=round(sum(r['score'] for r in v) / len(v), 1),
                flagged=sum(bool(r['flags']) for r in v),
            )
            for g, v in by_group.items()
        },
    )
    out = QA / f'{rid}-autoscore.json'
    out.write_text(json.dumps(dict(run=rid, weights=WEIGHTS, summary=summary, items=rows), ensure_ascii=False, indent=2))
    lines = [
        f'# 机评：{record.get("title", rid)}（{rid}）', '',
        f'{summary["clips"]} 条，平均 {summary["mean_score"]} 分，{summary["flagged"]} 条有标记。'
        '机评不在 App 里显示，用来和用户的剔除原因对照。', '',
        '| 标记 | 条数 |', '|---|---|',
    ] + [f'| {f} | {n} |' for f, n in summary['flags'].items() if n]
    for group, items in by_group.items():
        lines += [
            '', f'## {groups.get(group, group)}（平均 {summary["groups"][group]["mean_score"]}）', '',
            '| # | 分 | 句子 | 种子 | 标记 | 相似度 | 听写 |', '|---|---|---|---|---|---|---|',
        ]
        for r in sorted(items, key=lambda r: r['score']):
            lines.append(
                f'| {r["index"] + 1} | {r["score"]} | {r["text"]} | {r["seed"]} | {"、".join(r["flags"]) or "—"} '
                f'| {r["sim"]} | {r["asr"] or ""} |'
            )
    (QA / f'{rid}-autoscore.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
