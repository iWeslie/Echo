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


def rates(reference, hypothesis):
    chars = re.sub(r"[^\u3400-\u9fff]", "", reference)
    recognized = re.sub(r"[^\u3400-\u9fff]", "", hypothesis)
    words = re.findall(r"[a-z]+(?:['’][a-z]+)?", reference.lower())
    predicted = re.findall(r"[a-z]+(?:['’][a-z]+)?", hypothesis.lower())
    char_errors, word_errors = distance(chars, recognized), distance(words, predicted)
    return dict(cer=char_errors/len(chars) if chars else None,
                wer=word_errors/len(words) if words else None,
                char_count=len(chars), word_count=len(words),
                char_errors=char_errors if chars else 0, word_errors=word_errors if words else 0)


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
            source = Path(record["audio"]).expanduser()
            if not source.is_absolute(): source = Path(args.manifest).resolve().parent / source
            text = models.transcribe(str(source))
            reference = record["text"]
            result.append(
                dict(
                    model=mid,
                    audio=record["audio"],
                    reference=reference,
                    hypothesis=text,
                    **rates(reference, text),
                    elapsed_s=time.monotonic() - began,
                    baseline=record.get("baseline"),
                    baseline_rates=rates(reference, record["baseline"]) if isinstance(record.get("baseline"), str) else None,
                )
            )
        models.unload(mid)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(args.output)


if __name__ == "__main__":
    main()
