"""Recompute the median and nearest-rank p95 for two independently sorted timing columns."""
import csv
import math
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
MODELS = {"qwen3_0.6b_ms": "Qwen3 ASR 0.6B", "qwen3_1.7b_ms": "Qwen3 ASR 1.7B"}


def summarize():
    with (HERE / "mandarin.csv").open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != list(MODELS):
            raise ValueError("Unexpected timing columns")
        rows = list(reader)
    summary = []
    for key, name in MODELS.items():
        times = sorted(float(row[key]) for row in rows)
        if len(times) != 167 or any(not math.isfinite(t) or t <= 0 for t in times):
            raise ValueError(f"{name} needs 167 positive timings")
        summary.append((name, median(times), times[math.ceil(0.95 * len(times)) - 1]))
    return summary


def chart(rows, zh=False):
    title, note, metric, tail, caption = (
        ("中文语音识别", "同一批 167 段真人录音 · 模型已预热 · 不含录音与文字写入", "每段转写耗时中位数",
         "第 95 百分位", "条形越短，转写越快。每段录音平均约 2.92 秒。")
        if zh else
        ("Chinese speech recognition", "167 recorded clips · Warm model · Capture and text insertion excluded",
         "Median time per clip", "95th percentile", "Shorter bars mean faster transcription. Clips averaged 2.92 seconds.")
    )
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="418" viewBox="0 0 1200 418" role="img">',
        f'<title>{title} · {metric}</title>',
        '<rect x="1" y="1" width="1198" height="416" rx="28" fill="#ffffff" stroke="#dce5ef" stroke-width="2"/>',
        '<g font-family="Inter, -apple-system, system-ui, sans-serif" fill="#18212e">',
        f'<text x="44" y="66" font-size="35" font-weight="650">{title}</text>',
        f'<text x="44" y="108" font-size="22" fill="#506176">{note}</text>',
        '<path d="M44 140 H1156" stroke="#dce5ef"/>',
        f'<text x="328" y="184" font-size="21" fill="#506176">{metric}</text>',
        f'<text x="1156" y="184" font-size="21" fill="#506176" text-anchor="end">{tail}</text>',
    ]
    for i, (name, p50, p95) in enumerate(rows):
        y = 239 + 68 * i
        length = 472 * p50 / max(row[1] for row in rows)
        svg.extend([
            f'<text x="44" y="{y}" font-size="25" font-weight="550">{name}</text>',
            f'<rect x="328" y="{y-19}" width="472" height="18" rx="9" fill="#eaf0f6"/>',
            f'<rect x="328" y="{y-19}" width="{length:.2f}" height="18" rx="9" fill="#2875ee"/>',
            f'<text x="960" y="{y}" text-anchor="end" font-size="25">{p50:,.1f} ms</text>',
            f'<text x="1156" y="{y}" text-anchor="end" font-size="25">{p95:,.1f} ms</text>',
        ])
    svg.extend([
        '<path d="M44 342 H1156" stroke="#dce5ef"/>',
        f'<text x="44" y="386" font-size="21" fill="#506176">{caption}</text>',
        '</g></svg>',
    ])
    path = HERE / ("mandarin.zh-CN.svg" if zh else "mandarin.svg")
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    data = summarize()
    for model, p50, p95 in data:
        print(f"{model}   p50 {p50:,.1f} ms   p95 {p95:,.1f} ms")
    chart(data)
    chart(data, zh=True)
