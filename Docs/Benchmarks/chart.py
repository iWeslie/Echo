"""Recompute the CSV summary and the two README charts with the Python standard library."""
from collections import defaultdict
from pathlib import Path
import csv
import math
import statistics

HERE = Path(__file__).resolve().parent
MODELS = {
    "asr-parakeet-en": "Parakeet TDT 0.6B v2",
    "asr-whisper-turbo": "Whisper Large v3 Turbo",
    "asr-whisper-large": "Whisper Large v3",
}


def summarize():
    rows = defaultdict(list)
    with (HERE / "english.csv").open(encoding="utf-8") as file:
        for record in csv.DictReader(file):
            rows[record["model"]].append(record)
    assert rows.keys() == MODELS.keys()
    reference = [(row["clip_id"], row["audio_s"], row["normalized_reference_words"])
                 for row in rows["asr-parakeet-en"]]
    assert len(set(r[0] for r in reference)) == len(reference) == 73
    result = []
    for model, name in MODELS.items():
        clips = rows[model]
        assert [(r["clip_id"], r["audio_s"], r["normalized_reference_words"]) for r in clips] == reference
        times = sorted(int(r["decode_ms"]) for r in clips)
        assert times[0] >= 0
        edits = sum(int(r["normalized_edits"]) for r in clips)
        words = sum(int(r["normalized_reference_words"]) for r in clips)
        p95 = times[math.ceil(0.95 * len(times)) - 1]
        result.append((name, statistics.median(times), p95, 100 * edits / words))
    return result


def chart(rows, zh=False):
    heading, metric, errors, note = (
        ("英文语音识别", "每段解码耗时中位数", "归一化词错率", "同一位朗读者的 73 段录音   ·   已预热   ·   不含录音与文字写入")
        if zh else
        ("English speech recognition", "Median decode time", "Normalized WER",
         "73 clips from one reader   ·   Warm model   ·   Capture and text insertion excluded")
    )
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="418" viewBox="0 0 1200 418" role="img">',
        f'<title>{heading} · {metric}</title>',
        '<rect x="1" y="1" width="1198" height="416" rx="28" fill="#ffffff" stroke="#dce5ef" stroke-width="2"/>',
        '<g font-family="Inter, -apple-system, system-ui, sans-serif" fill="#18212e">',
        f'<text x="44" y="66" font-size="35" font-weight="650">{heading}</text>',
        f'<text x="44" y="108" font-size="22" fill="#506176">{note}</text>',
        '<path d="M44 140 H1156" stroke="#dce5ef"/>',
        f'<text x="388" y="184" font-size="21" fill="#506176">{metric}</text>',
        f'<text x="1156" y="184" font-size="21" fill="#506176" text-anchor="end">{errors}</text>',
    ]
    for i, (name, median, _, wer) in enumerate(rows):
        y = 234 + i * 65
        length = 472 * median / max(item[1] for item in rows)
        svg.extend([
            f'<text x="44" y="{y}" font-size="24" font-weight="550">{name}</text>',
            f'<rect x="388" y="{y-19}" width="472" height="18" rx="9" fill="#eaf0f6"/>',
            f'<rect x="388" y="{y-19}" width="{length:.2f}" height="18" rx="9" fill="#2875ee"/>',
            f'<text x="990" y="{y}" text-anchor="end" font-size="24">{median:,} ms</text>',
            f'<text x="1156" y="{y}" text-anchor="end" font-size="24">{wer:.2f}%</text>',
        ])
    svg.append("</g></svg>")
    output = "english.zh-CN.svg" if zh else "english.svg"
    (HERE / output).write_text("\n".join(svg)+"\n", encoding="utf-8")


if __name__ == "__main__":
    data = summarize()
    for name, median, p95, wer in data:
        print(f"{name}   p50 {median} ms   p95 {p95} ms   normalized WER {wer:.2f}%")
    chart(data)
    chart(data, zh=True)
