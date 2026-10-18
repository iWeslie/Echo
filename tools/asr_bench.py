"""Evaluate an explicit audio/text JSONL set; never invent a Doubao baseline."""

import argparse
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from voicedock.models import models


def distance(reference, hypothesis):
    row = list(range(len(hypothesis) + 1))
    for i, a in enumerate(reference, 1):
        new = [i]
        for j, b in enumerate(hypothesis, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
        row = new
    return row[-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "manifest", help="JSONL with audio,text and optional baseline fields"
    )
    parser.add_argument("--models", nargs="+", default=["asr-light", "asr-standard"])
    parser.add_argument("--output", default="asr-results.json")
    args = parser.parse_args()
    records = [
        json.loads(line)
        for line in Path(args.manifest).read_text().splitlines()
        if line.strip()
    ]
    result = []
    for mid in args.models:
        models.active_asr = mid
        for record in records:
            began = time.monotonic()
            text = models.transcribe(record["audio"])
            reference = record["text"]
            chars = re.sub(r"[^\u3400-\u9fff]", "", reference)
            recognized = re.sub(r"[^\u3400-\u9fff]", "", text)
            words = re.findall(r"[a-z]+", reference.lower())
            predicted = re.findall(r"[a-z]+", text.lower())
            result.append(
                dict(
                    model=mid,
                    audio=record["audio"],
                    reference=reference,
                    hypothesis=text,
                    cer=distance(chars, recognized) / max(1, len(chars)),
                    wer=distance(words, predicted) / max(1, len(words)),
                    elapsed_s=time.monotonic() - began,
                    baseline=record.get("baseline"),
                )
            )
        models.unload(mid)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(args.output)


if __name__ == "__main__":
    main()
