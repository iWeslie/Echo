"""Recompute the CSV summary and the two README charts with the Python standard library."""
from collections import defaultdict
from pathlib import Path
import csv
import math
import statistics

from plot import chart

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
        result.append((name, statistics.median(times), p95, 100 * edits / words, sum(times) / 1000))
    return result


if __name__ == "__main__":
    data = summarize()
    for name, median, p95, wer, total in data:
        print(f"{name}   p50 {median} ms   p95 {p95} ms   normalized WER {wer:.2f}%   total {total:.1f} s")
    for zh in (False, True):
        chart(data, chinese_audio=False, zh=zh)
