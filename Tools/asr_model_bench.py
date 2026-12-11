#!/usr/bin/env python3
"""Compare the local ASR models on the same audio: error rate, speed and memory.

Each model runs in its own fresh process (so memory numbers are not mixed) through
the engine's own final-pass path, `models.transcribe` (forced Chinese with English
allowed, the same decoder budget and vocabulary mask the app uses). Nothing is played.

Test sets
  station  the 167 real recordings confirmed by the user on 2026-10-29
           (weslie2-station-167, 8.1 min). Reference = the video's subtitle line.
           17 subtitles are shorter than what is actually said; `station_matched`
           leaves those out.
  presets  the 4 listening presets rendered by Breeze on 2026-11-05 (44 sentences,
           exact script text, includes Chinese/English mixing). Synthetic voice.

Memory: physical footprint of the process (what Activity Monitor shows) after load
and at its lifetime peak, plus MLX active/peak memory.

  Engine/.venv/bin/python Tools/asr_model_bench.py --models asr-standard asr-light
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
STATION = Path.home() / 'Documents/Him/Eilik/private/station-tts/samples/weslie2-station-167'
PRESETS = ['review_20261105-101338_daily', 'review_20261105-101439_long',
           'review_20261105-101516_mixed', 'review_20261105-101549_emotion']
OUT = ROOT / 'Artifacts/qa/asr-model-compare-2026-11'


def items(data):
    rows = []
    clips = json.loads((STATION / 'clips.json').read_text())['clips']
    for clip in clips:
        rows.append(dict(set='station', id=clip['file'], path=str(STATION / 'wav44k' / f"{clip['id']}.wav"),
                         text=clip['text'], matched=clip['text'] == clip['asr']))
    for rid in PRESETS:
        folder = Path(data) / 'voice-reviews' / rid
        record = json.loads((folder / 'run.json').read_text())
        for s in record['sentences']:
            rows.append(dict(set='presets', id=f'{rid}#{s["index"]}', path=str(folder / record['audio']),
                             start=s['start'], end=s['end'], text=s['text'], matched=True))
    return rows


def worker(mid, data):
    sys.path.insert(0, str(ROOT / 'Tools'))
    import voice_metrics as vm
    vm.setup(data)
    from voicedock.memory_usage import process_memory, mlx_memory
    from voicedock.models import models
    pid = os.getpid()
    rows = items(data)
    audio = [vm.load16(r['path'], r.get('start'), r.get('end')) for r in rows]
    before = process_memory(pid)
    began = time.perf_counter()
    models.load(mid)
    load_s = time.perf_counter() - began
    after_load = process_memory(pid)
    models.transcribe(audio[0])  # warm-up: first call compiles kernels
    results = []
    for row, wave in zip(rows, audio):
        t = time.perf_counter()
        try:
            text, error = models.transcribe(wave), None
        except Exception as exc:  # a truncated decode is reported, not hidden
            text, error = '', str(exc)
        elapsed = time.perf_counter() - t
        results.append(dict(id=row['id'], set=row['set'], matched=row['matched'], ref=row['text'], hyp=text,
                            error=error, seconds=round(len(wave) / 16000, 3), elapsed=round(elapsed, 4)))
    end = process_memory(pid)
    return dict(model=mid, repo=models.entry(mid)['repo'], load_s=round(load_s, 2),
                memory=dict(before_load_mb=before['footprint_mb'], after_load_mb=after_load['footprint_mb'],
                            model_mb=round(after_load['footprint_mb'] - before['footprint_mb'], 1),
                            end_mb=end['footprint_mb'], lifetime_peak_mb=end['peak_mb'], mlx=mlx_memory()),
                results=results)


def score(rows):
    sys.path.insert(0, str(ROOT / 'Tools'))
    import voice_metrics as vm
    edits = chars = 0
    wrong = 0
    for r in rows:
        want, heard = vm.normalized(r['ref']), vm.normalized(r['hyp'])
        e = vm.edit_distance(want, heard)
        edits += e
        chars += len(want)
        wrong += e > 0
    audio = sum(r['seconds'] for r in rows)
    took = sum(r['elapsed'] for r in rows)
    lat = sorted(r['elapsed'] for r in rows)
    return dict(clips=len(rows), cer=round(edits / max(1, chars), 4), clips_with_errors=wrong,
                audio_s=round(audio, 1), rtf=round(took / max(audio, 1e-9), 3),
                mean_latency_s=round(took / max(1, len(rows)), 3),
                p90_latency_s=round(lat[int(.9 * (len(lat) - 1))], 3) if lat else None,
                failures=sum(bool(r['error']) for r in rows))


def report(runs):
    sets = {'station': lambda r: r['set'] == 'station',
            'station_matched': lambda r: r['set'] == 'station' and r['matched'],
            'presets': lambda r: r['set'] == 'presets'}
    summary = {run['model']: dict(repo=run['repo'], load_s=run['load_s'], memory=run['memory'],
                                  **{k: score([r for r in run['results'] if f(r)]) for k, f in sets.items()})
               for run in runs}
    (OUT / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    lines = ['# 语音识别模型对比', '', '同一批音频、同一条识别路径（引擎的 `models.transcribe`），每个模型单独一个进程。静音。', '',
             '| 模型 | 真人 167 段错字率 | 去掉字幕不全的 150 段 | 合成 44 句（含中英混说） | 平均每段耗时 | 实时系数 | 加载后内存 | 模型占用 | 峰值内存 |',
             '|---|---|---|---|---|---|---|---|---|']
    for mid, s in summary.items():
        m = s['memory']
        lines.append(f"| {mid}（{s['repo'].split('/')[-1]}） | {s['station']['cer']:.2%} | {s['station_matched']['cer']:.2%} "
                     f"| {s['presets']['cer']:.2%} | {s['station']['mean_latency_s']:.2f} 秒 | {s['station']['rtf']:.3f} "
                     f"| {m['after_load_mb']:.0f} MB | {m['model_mb']:.0f} MB | {m['lifetime_peak_mb']:.0f} MB |")
    if len(runs) == 2:
        a, b = runs
        diff = [(x, y) for x, y in zip(a['results'], b['results']) if x['hyp'] != y['hyp']]
        lines += ['', f'两个模型结果不同的有 {len(diff)} 段（前 40 段）：', '',
                  f"| 参考 | {a['model']} | {b['model']} |", '|---|---|---|']
        lines += [f"| {x['ref']} | {x['hyp']} | {y['hyp']} |" for x, y in diff[:40]]
    (OUT / 'report.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps({k: {n: v for n, v in s.items() if n != 'repo'} for k, s in summary.items()}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--models', nargs='+', default=['asr-standard', 'asr-light'])
    parser.add_argument('--data', default=str(ROOT / 'Build/TestData'))
    parser.add_argument('--worker')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.worker:
        result = worker(args.worker, args.data)
        (OUT / f'{args.worker}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        return
    runs = []
    for mid in args.models:
        subprocess.run([sys.executable, __file__, '--worker', mid, '--data', args.data], check=True)
        runs.append(json.loads((OUT / f'{mid}.json').read_text()))
    report(runs)


if __name__ == '__main__':
    main()
