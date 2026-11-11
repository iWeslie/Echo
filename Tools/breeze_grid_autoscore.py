"""Machine scoring of a grid listening-review run (silent; nothing is played).

For every clip of a grid run (Tools/breeze_filler_generate.py) it combines the
voice_metrics.py output written beside the run (<QA>/<run>-metrics.json: CAM++
similarity to the 167-clip centroid, ASR transcript, VAD edges) with signal checks,
and raises flags named after the listener's reject reasons
(VoiceDock/Resources/VoiceReviewReasons.json), so machine and listener can be
compared later with Tools/voice_review_reasons.py:

  identity.whole    similarity to the user's centroid < 0.55
  identity.partial  clips >= 2 s: one half clearly the user (>= 0.55), the other clearly
                    not (< 0.25); half-clip embeddings are noisy (median of the worse
                    half 0.43 on the 11-02 run), so only the extreme case is flagged
  text.wrong        character error rate > 0.34 (bracketed actions removed first)
  event.read        an action such as [笑] heard as the word itself
  start.noise       a click: a 5 ms frame in the first 30 ms > 12 dB above the next 70 ms
  end.noise         the same click test on the last 30 ms, or > 0.3 s of steady sound
                    (> -45 dBFS, under 6 dB spread) after the last word
  end.silence_long  more than 0.6 s of non-speech after the last word (clips are
                    edge-trimmed at -50 dBFS, so this is sound, not silence)
  Filler words are often not "speech" to Silero VAD, so VAD edges alone are not noise.
  end.drag          a syllable held steady > 0.9 s (Tools/breeze_long_detect.py)
  middle.pause_long a pause > 1 s inside the clip
  quality.clip      > 0.1 % of samples at full scale

The score is 100 minus the weights of the raised flags. Results stay out of the
run folder (the app owns run.json/audio.wav/marks.json) and are not shown in the
app, so they cannot bias listening.

  Engine/.venv/bin/python Tools/breeze_grid_autoscore.py DevAssets/voice-reviews/review_..._fillers
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
QA = ROOT / 'Artifacts/qa/breeze-fillers-2026-11'

WEIGHTS = {'identity.whole': 45, 'identity.partial': 35, 'text.wrong': 25, 'event.read': 25,
           'end.drag': 25, 'middle.pause_long': 15, 'start.noise': 15, 'end.noise': 15,
           'end.silence_long': 10, 'quality.clip': 20}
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


def half_similarity(wave16, center):
    """CAM++ similarity of each half to the centroid (None when too short)."""
    import numpy as np
    from voicedock.analysis import embedding
    if len(wave16) < 2.0 * 16000:
        return None
    middle = len(wave16) // 2
    try:
        return [float(np.dot(embedding(part), center)) for part in (wave16[:middle], wave16[middle:])]
    except ValueError:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path, help='grid run folder (run.json, audio.wav)')
    parser.add_argument('--data', type=Path, default=ROOT / 'DevAssets')
    parser.add_argument('--metrics', type=Path, help='default <QA>/<run id>-metrics.json')
    parser.add_argument('--centroid', type=Path, help='default: the one voice_metrics used')
    args = parser.parse_args()
    import numpy as np
    import voice_metrics as vm
    import breeze_long_detect as detect
    vm.setup(args.data)
    record = json.loads((args.run / 'run.json').read_text())
    rid = record['id']
    metrics_path = args.metrics or QA / f'{rid}-metrics.json'
    metrics = {row['id']: row for row in json.loads(metrics_path.read_text())['items']}
    spec = json.loads((QA / f'{rid}-metrics-input.json').read_text())
    center = vm.centroid(args.centroid or spec['centroid'])
    audio = str(args.run / record['audio'])
    groups = {g['id']: g['name'] for g in record.get('groups', [])}
    rows = []
    for sentence in record['sentences']:
        key = str(sentence['index'])
        metric = metrics.get(key, {})
        wave, rate = detect.load(audio, sentence['start'], sentence['end'])
        found = detect.analyze(wave, rate, spoken(sentence['text']))
        flags, notes = [], {}
        similarity = metric.get('sim_centroid')
        if similarity is not None and similarity < .55:
            flags.append('identity.whole')
        halves = half_similarity(vm.load16(audio, sentence['start'], sentence['end']), center)
        if halves and max(halves) >= .55 and min(halves) < .25 and 'identity.whole' not in flags:
            flags.append('identity.partial')
        want, heard = vm.normalized(spoken(sentence['text'])), vm.normalized(metric.get('asr') or '')
        cer = vm.edit_distance(want, heard) / max(1, len(want)) if metric.get('asr') is not None else None
        if cer is not None and cer > .34:
            flags.append('text.wrong')
        for action, word in ACTIONS.items():
            if action in sentence['text'] and word in heard and word not in want:
                flags.append('event.read')
                break
        lead, trail = metric.get('leading_silence_s') or 0, metric.get('trailing_silence_s') or 0
        start_click, end_click, hum, tail_db = edges(wave, rate, trail)
        if start_click:
            flags.append('start.noise')
        if end_click or hum:
            flags.append('end.noise')
        if trail > .6:
            flags.append('end.silence_long')
        if 'held' in found['flags']:
            flags.append('end.drag')
        if found.get('max_pause_s', 0) and found['max_pause_s'] > 1.0:
            flags.append('middle.pause_long')
        if np.mean(np.abs(wave) > .98) > .001:
            flags.append('quality.clip')
        notes.update(sim=None if similarity is None else round(similarity, 3),
                     halves=None if halves is None else [round(x, 3) for x in halves],
                     cer=None if cer is None else round(cer, 3), asr=metric.get('asr'),
                     lead_s=round(lead, 3), trail_s=round(trail, 3),
                     start_click=start_click, end_click=end_click, tail_hum=hum,
                     tail_dbfs=None if tail_db is None else round(tail_db, 1),
                     held_s=found.get('held_s'), seconds=round(sentence['end'] - sentence['start'], 2))
        rows.append(dict(index=sentence['index'], group=sentence.get('group'), seed=sentence.get('seed'),
                         filler=sentence.get('filler'), text=sentence['text'], label=sentence.get('label'),
                         score=max(0, 100 - sum(WEIGHTS[f] for f in flags)), flags=flags, **notes))
    by_group = {}
    for row in rows:
        by_group.setdefault(row['group'], []).append(row)
    summary = dict(clips=len(rows), mean_score=round(sum(r['score'] for r in rows) / max(1, len(rows)), 1),
                   flagged=sum(bool(r['flags']) for r in rows),
                   flags={f: sum(f in r['flags'] for r in rows) for f in WEIGHTS},
                   groups={g: dict(name=groups.get(g, g), clips=len(v),
                                   mean_score=round(sum(r['score'] for r in v) / len(v), 1),
                                   flagged=sum(bool(r['flags']) for r in v)) for g, v in by_group.items()})
    out = QA / f'{rid}-autoscore.json'
    out.write_text(json.dumps(dict(run=rid, weights=WEIGHTS, summary=summary, items=rows), ensure_ascii=False, indent=2))
    lines = [f'# 机评：{record.get("title", rid)}（{rid}）', '',
             f'{summary["clips"]} 条，平均 {summary["mean_score"]} 分，{summary["flagged"]} 条有标记。'
             '机评不在 App 里显示，用来和用户的剔除原因对照。', '',
             '| 标记 | 条数 |', '|---|---|'] + [f'| {f} | {n} |' for f, n in summary['flags'].items() if n]
    for group, items in by_group.items():
        lines += ['', f'## {groups.get(group, group)}（平均 {summary["groups"][group]["mean_score"]}）', '',
                  '| # | 分 | 句子 | 种子 | 标记 | 相似度 | 听写 |', '|---|---|---|---|---|---|---|']
        for r in sorted(items, key=lambda r: r['score']):
            lines.append(f'| {r["index"] + 1} | {r["score"]} | {r["text"]} | {r["seed"]} | {"、".join(r["flags"]) or "—"} '
                         f'| {r["sim"]} | {r["asr"] or ""} |')
    (QA / f'{rid}-autoscore.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
