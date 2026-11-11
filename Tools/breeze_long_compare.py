"""Summarize Tools/breeze_long_eval.py runs side by side (silent, no engine).

  Engine/.venv/bin/python Tools/breeze_long_compare.py Artifacts/qa/breeze-long-2026-11/runs/{before,guard} --output table.json
Per run: long-tail / held / slow rates (breeze_long_detect), internal pauses over
1 s, total audio, mean real-time factor, and when metrics.json exists the CAM++
similarity and ASR error rate from Tools/voice_metrics.py.
"""
import argparse
import json
from pathlib import Path
import statistics


def row(folder):
    long = json.loads((folder / 'long.json').read_text())
    stream = json.loads((folder / 'stream.json').read_text())
    items = long['items']
    cases = stream['cases']
    result = dict(run=folder.name, **long['summary'],
                  pause_over_1s=sum(i.get('longest_pause_s', 0) > 1.0 for i in items),
                  mean_trailing_s=round(statistics.mean(i.get('trailing_s', 0) for i in items), 3),
                  audio_s=round(sum(c['duration_s'] for c in cases), 1),
                  rtf=round(sum(c['elapsed_s'] for c in cases) / sum(c['duration_s'] for c in cases), 3),
                  sentence_mismatch=sum(c['sentences'] != c.get('expected_sentences', c['sentences']) for c in cases))
    metrics = folder / 'metrics.json'
    if metrics.exists():
        summary = json.loads(metrics.read_text())['summary']
        for key in ('sim_centroid', 'sim_reference', 'sim_centroid_min', 'cer', 'cer_without_digits',
                    'pause_p90_dbfs', 'long_tail_segments'):
            result[key] = round(summary[key], 4) if isinstance(summary.get(key), float) else summary.get(key)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('runs', type=Path, nargs='+')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    rows = [row(folder) for folder in args.runs if (folder / 'long.json').exists()]
    keys = list(dict.fromkeys(k for r in rows for k in r))
    print('\t'.join(keys))
    for r in rows:
        print('\t'.join(str(r.get(k, '')) for k in keys))
    if args.output:
        args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
