"""Summarize the listener's reject reasons in a grid listening-review run.

Reads <run>/run.json and <run>/marks.json (written only by the app) and the reason
catalog VoiceDock/Resources/VoiceReviewReasons.json, and reports:

- how often each reason was chosen, weighted by severity (1–5, unset counts as 3);
- reasons per emotion group, per seed and per filler word, so a fix can target them;
- every rejected clip with its reasons, severity and 其他原因 note;
- when <QA>/<run>-autoscore.json exists (Tools/breeze_grid_autoscore.py): for each
  reason the machine can detect, how many listener rejections it caught and how many
  machine flags the listener did not reject (calibration for the next round).

Writes <QA>/<run>-reasons.md and .json; nothing in the run folder changes.

  python3 Tools/voice_review_reasons.py Build/TestData/voice-reviews/review_..._fillers
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'VoiceDock/Resources/VoiceReviewReasons.json'
QA = ROOT / 'Artifacts/qa/breeze-fillers-2026-11'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path)
    parser.add_argument('--output', type=Path, default=QA)
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text())
    names = {r['id']: r['name'] for c in catalog['categories'] for r in c['reasons']}
    category_of = {r['id']: c['name'] for c in catalog['categories'] for r in c['reasons']}
    record = json.loads((args.run / 'run.json').read_text())
    marks_path = args.run / 'marks.json'
    marks = json.loads(marks_path.read_text()) if marks_path.exists() else {}
    groups = {g['id']: g['name'] for g in record.get('groups', [])}
    clips = {str(s['index']): s for s in record['sentences']}
    rejected = {k: m for k, m in marks.items() if m.get('verdict') == 'reject' and k in clips}
    liked = [k for k, m in marks.items() if m.get('verdict') == 'like']

    count, weight = Counter(), Counter()
    per = {key: defaultdict(Counter) for key in ('group', 'seed', 'filler')}
    totals = {key: Counter() for key in ('group', 'seed', 'filler')}
    for clip in clips.values():
        for key in totals:
            totals[key][str(clip.get(key))] += 1
    rows = []
    for key, mark in sorted(rejected.items(), key=lambda kv: int(kv[0])):
        clip = clips[key]
        reasons = mark.get('reasons') or []
        severity = mark.get('severity')
        listed = reasons + (['other'] if mark.get('note') else []) or ['unexplained']
        for reason in listed:
            count[reason] += 1
            weight[reason] += severity or 3
            for field in per:
                per[field][str(clip.get(field))][reason] += 1
        rows.append(dict(index=clip['index'], group=clip.get('group'), seed=clip.get('seed'), filler=clip.get('filler'),
                         text=clip['text'], severity=severity, reasons=reasons, note=mark.get('note', '')))

    agreement = None
    auto_path = args.output / f'{record["id"]}-autoscore.json'
    if auto_path.exists():
        auto = {str(r['index']): r for r in json.loads(auto_path.read_text())['items']}
        agreement = {}
        for flag in json.loads(auto_path.read_text())['weights']:
            flagged = {k for k, r in auto.items() if flag in r['flags']}
            chosen = {k for k, m in rejected.items() if flag in (m.get('reasons') or [])}
            agreement[flag] = dict(machine=len(flagged), listener=len(chosen), both=len(flagged & chosen),
                                   machine_not_rejected=len(flagged - set(rejected)),
                                   listener_missed_by_machine=len(chosen - flagged))

    def label(reason):
        return {'other': '其他原因（手写）', 'unexplained': '只剔除、没写原因'}.get(reason, names.get(reason, reason))
    report = dict(run=record['id'], clips=len(clips), liked=len(liked), rejected=len(rejected),
                  reasons=[dict(id=r, name=label(r), category=category_of.get(r), count=count[r], weighted=weight[r])
                           for r, _ in weight.most_common()],
                  by_group={g: dict(rejected=sum(1 for x in rows if x['group'] == g), clips=totals['group'][g],
                                    reasons=dict(per['group'][g].most_common())) for g in totals['group']},
                  by_seed={s: dict(rejected=sum(1 for x in rows if str(x['seed']) == s), clips=totals['seed'][s],
                                   reasons=dict(per['seed'][s].most_common())) for s in totals['seed']},
                  by_filler={f: dict(rejected=sum(1 for x in rows if str(x['filler']) == f), clips=totals['filler'][f])
                             for f in totals['filler']},
                  agreement=agreement, rejected_clips=rows)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / f'{record["id"]}-reasons.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))

    lines = [f'# 剔除原因汇总：{record.get("title", record["id"])}', '',
             f'共 {len(clips)} 条：喜欢 {len(liked)}，剔除 {len(rejected)}。加权 = 严重程度之和（未打分按 3）。', '',
             '| 原因 | 类别 | 次数 | 加权 |', '|---|---|---|---|']
    lines += [f'| {r["name"]} | {r["category"] or "—"} | {r["count"]} | {r["weighted"]} |' for r in report['reasons']]
    lines += ['', '## 按情绪组', '', '| 组 | 剔除 / 总数 | 主要原因 |', '|---|---|---|']
    for g, v in sorted(report['by_group'].items(), key=lambda kv: -kv[1]['rejected'] / max(1, kv[1]['clips'])):
        top = '、'.join(f'{label(r)}×{n}' for r, n in list(v['reasons'].items())[:4])
        lines.append(f'| {groups.get(g, g)} | {v["rejected"]} / {v["clips"]} | {top or "—"} |')
    lines += ['', '## 按种子', '', '| 种子 | 剔除 / 总数 | 主要原因 |', '|---|---|---|']
    for s, v in report['by_seed'].items():
        top = '、'.join(f'{label(r)}×{n}' for r, n in list(v['reasons'].items())[:4])
        lines.append(f'| {s} | {v["rejected"]} / {v["clips"]} | {top or "—"} |')
    if agreement:
        lines += ['', '## 机评与听感对照', '',
                  '| 原因 | 机评标出 | 用户选了 | 两者都有 | 机评标了但用户没剔除 | 用户选了但机评漏掉 |', '|---|---|---|---|---|---|']
        lines += [f'| {label(f)} | {a["machine"]} | {a["listener"]} | {a["both"]} | {a["machine_not_rejected"]} | '
                  f'{a["listener_missed_by_machine"]} |' for f, a in agreement.items()]
    lines += ['', '## 每条剔除', '', '| # | 组 | 种子 | 句子 | 严重 | 原因 | 其他 |', '|---|---|---|---|---|---|---|']
    lines += [f'| {r["index"] + 1} | {groups.get(r["group"], r["group"])} | {r["seed"]} | {r["text"]} | {r["severity"] or "—"} | '
              f'{"、".join(label(x) for x in r["reasons"]) or "—"} | {r["note"] or ""} |' for r in rows]
    (args.output / f'{record["id"]}-reasons.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(dict(rejected=len(rejected), liked=len(liked),
                          top=[(r['name'], r['weighted']) for r in report['reasons'][:8]]), ensure_ascii=False))


if __name__ == '__main__':
    main()
