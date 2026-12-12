"""Recompute the median and nearest-rank p95 for two independently sorted timing columns."""
import csv
import math
from pathlib import Path
from statistics import median

from plot import chart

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
        summary.append((name, median(times), times[math.ceil(0.95 * len(times)) - 1], None, sum(times) / 1000))
    return summary


if __name__ == "__main__":
    data = summarize()
    for model, p50, p95, _, total in data:
        print(f"{model}   p50 {p50:,.1f} ms   p95 {p95:,.1f} ms   total {total:.1f} s")
    for zh in (False, True):
        chart(data, chinese_audio=True, zh=zh)
