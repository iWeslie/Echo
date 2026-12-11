#!/usr/bin/env python3
"""Run one English recognition model on real English speech through the engine's own code.

Nothing is played. The model must already be downloaded into the data folder in use
(ECHO_DATA, by default the isolated Build/TestData), for example from Settings > Models
of a source build. The speech is 73 utterances of LibriSpeech validation data (read
English, CC BY 4.0, about 9 MB), fetched once into the folder given.

  Engine/.venv/bin/python Tools/asr_english_check.py fetch Build/EnglishASR/librispeech
  ECHO_DATA=Build/EnglishASR Engine/.venv/bin/python Tools/asr_english_check.py run \\
      asr-parakeet-en Build/EnglishASR/librispeech Build/EnglishASR/parakeet.json

It reports, for each utterance alone, for each chapter joined into one long recording,
and for live dictation fed 100 ms at a time: word error rate (plain, and with both sides
passed through Whisper's English normalizer), speed, memory, and how much of the text
has capitals and punctuation, which a word error rate does not show.
"""
import json
import re
import resource
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Engine"))


def fetch(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    rows = []
    for offset in (0, 40):
        url = ("https://datasets-server.huggingface.co/rows?dataset=hf-internal-testing%2Flibrispeech_asr_dummy"
               f"&config=clean&split=validation&offset={offset}&length=40")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "asr-check"}), timeout=60) as r:
            rows += json.load(r)["rows"]
    index = []
    for item in rows:
        row = item["row"]; audio = row["audio"][0]
        name = row["id"] + ".flac"
        with urllib.request.urlopen(urllib.request.Request(audio["src"], headers={"User-Agent": "asr-check"}), timeout=60) as r:
            (out / name).write_bytes(r.read())
        index.append(dict(id=row["id"], file=name, text=row["text"], speaker=row["speaker_id"], chapter=row["chapter_id"]))
    (out / "index.json").write_text(json.dumps(index, indent=1))
    print(len(index), "utterances in", out)


if len(sys.argv) == 3 and sys.argv[1] == "fetch":
    fetch(sys.argv[2]); sys.exit(0)
if len(sys.argv) != 5 or sys.argv[1] != "run":
    sys.exit(__doc__)

import numpy as np
import soundfile as sf

mid, folder, out = sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
from echo import asr, asr_language
from echo.models import models

NUMBERS = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
           "7": "seven", "8": "eight", "9": "nine", "10": "ten"}


def words(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return [NUMBERS.get(w, w) for w in text.split()]


def errors(reference, hypothesis):
    """Word edit distance."""
    previous = list(range(len(hypothesis) + 1))
    for i, r in enumerate(reference, 1):
        current = [i]
        for j, h in enumerate(hypothesis, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1]


def footprint_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024)


def mlx_mb():
    import mlx.core as mx
    return round(mx.get_active_memory() / 1024 / 1024), round(mx.get_peak_memory() / 1024 / 1024)


report = dict(model=mid, name=models.entry(mid)["name"])
asr_language.select("en")
began = time.monotonic()
models.load(mid)
report["load_s"] = round(time.monotonic() - began, 2)
report["active_asr"] = models.active_asr
report["after_load"] = dict(peak_footprint_mb=footprint_mb(), mlx_active_peak_mb=mlx_mb())
print("loaded", report, flush=True)

index = json.loads((folder / "index.json").read_text())
clips = []
for row in index:
    audio, rate = sf.read(folder / row["file"], dtype="float32")
    assert rate == 16000 and audio.ndim == 1, (rate, audio.shape)
    clips.append((row, audio))

# Warm once, as the engine does before the first phrase.
models.transcribe(clips[0][1])

# 1. Every utterance on its own, through the engine's final-pass path.
rows, total_errors, total_words, total_audio, total_time = [], 0, 0, 0.0, 0.0
for row, audio in clips:
    began = time.monotonic()
    text = models.transcribe(audio)
    took = time.monotonic() - began
    reference, hypothesis = words(row["text"]), words(text)
    wrong = errors(reference, hypothesis)
    total_errors += wrong; total_words += len(reference)
    total_audio += len(audio) / 16000; total_time += took
    rows.append(dict(id=row["id"], seconds=round(len(audio) / 16000, 2), took_s=round(took, 3),
                     errors=wrong, words=len(reference), reference=row["text"], text=text))
from transformers.models.whisper.english_normalizer import EnglishTextNormalizer
normalize = EnglishTextNormalizer({})
normalized = [(normalize(r["reference"]).split(), normalize(r["text"]).split()) for r in rows]
raw = " ".join(r["text"] for r in rows)
report["text_shape"] = dict(capital_letters=sum(c.isupper() for c in raw), punctuation_marks=sum(c in ".,?!;:" for c in raw),
                            apostrophes=raw.count("'") + raw.count("’"), sample=rows[0]["text"])
report["utterances"] = dict(normalized_wer_percent=round(100 * sum(errors(a, b) for a, b in normalized) / sum(len(a) for a, _ in normalized), 2), count=len(rows), audio_s=round(total_audio, 1), took_s=round(total_time, 2),
                            speed_x=round(total_audio / total_time, 1), word_errors=total_errors,
                            words=total_words, wer_percent=round(100 * total_errors / total_words, 2),
                            exact=sum(r["errors"] == 0 for r in rows), empty=sum(not r["text"] for r in rows))
print("text", report["text_shape"], flush=True)
print("utterances", report["utterances"], flush=True)

# 2. Long recordings: each chapter joined into one piece, longer than one 30 s window.
chapters = {}
for row, audio in clips:
    chapters.setdefault((row["speaker"], row["chapter"]), []).append((row, audio))
long_rows = []
for key, items in chapters.items():
    audio = np.concatenate([a for _, a in items])
    if len(audio) < 45 * 16000:
        continue
    reference = words(" ".join(r["text"] for r, _ in items))
    began = time.monotonic()
    text = models.transcribe(audio)
    took = time.monotonic() - began
    wrong = errors(reference, words(text))
    same, heard = normalize(" ".join(r["text"] for r, _ in items)).split(), normalize(text).split()
    long_rows.append(dict(chapter="-".join(map(str, key)), seconds=round(len(audio) / 16000, 1), took_s=round(took, 2),
                          errors=wrong, words=len(reference), wer_percent=round(100 * wrong / len(reference), 2),
                          normalized_errors=errors(same, heard), normalized_words=len(same)))
report["long"] = long_rows
if long_rows:
    report["long_total"] = dict(normalized_wer_percent=round(100 * sum(r["normalized_errors"] for r in long_rows) / sum(r["normalized_words"] for r in long_rows), 2),
                                wer_percent=round(100 * sum(r["errors"] for r in long_rows) / sum(r["words"] for r in long_rows), 2),
                                audio_s=round(sum(r["seconds"] for r in long_rows), 1),
                                took_s=round(sum(r["took_s"] for r in long_rows), 2))
print("long", report.get("long_total"), flush=True)

# 3. Live dictation: the engine's own decoder for a phrase, fed 100 ms at a time.
live_rows = []
retractions = shown_then_lost = 0
for row, audio in clips[:25]:
    decoder = asr.live_decoder({})
    partials, stable_before = [], ""
    began = time.monotonic()
    first_text_at = None
    for start in range(0, len(audio), 1600):
        text, stable = decoder.feed(audio[start:start + 1600])
        if text and first_text_at is None:
            first_text_at = (start + 1600) / 16000
        if not stable.startswith(stable_before):
            retractions += 1
        stable_before = stable
        if not partials or partials[-1] != text:
            partials.append(text)
    final, measured = decoder.finish()
    took = time.monotonic() - began
    if stable_before and not final.lower().startswith(stable_before.lower().rstrip(".,")):
        shown_then_lost += 1
    reference = words(row["text"])
    wrong = errors(reference, words(final))
    live_rows.append(dict(id=row["id"], seconds=round(len(audio) / 16000, 2), compute_s=round(took, 2),
                          readings=measured["window_readings"], first_text_at_s=first_text_at,
                          partials=len(partials), errors=wrong, words=len(reference), final=final))
audio_s = sum(r["seconds"] for r in live_rows); compute = sum(r["compute_s"] for r in live_rows)
report["live"] = dict(phrases=len(live_rows), audio_s=round(audio_s, 1), compute_s=round(compute, 2),
                      compute_share_percent=round(100 * compute / audio_s, 1),
                      readings=sum(r["readings"] for r in live_rows),
                      mean_first_text_at_s=round(float(np.mean([r["first_text_at_s"] for r in live_rows if r["first_text_at_s"]])), 2),
                      wer_percent=round(100 * sum(r["errors"] for r in live_rows) / sum(r["words"] for r in live_rows), 2),
                      stable_text_retracted=retractions, stable_text_not_in_final=shown_then_lost)
print("live", report["live"], flush=True)

report["at_end"] = dict(peak_footprint_mb=footprint_mb(), mlx_active_peak_mb=mlx_mb())
report["rows"], report["live_rows"] = rows, live_rows
out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
print("end", report["at_end"], flush=True)
