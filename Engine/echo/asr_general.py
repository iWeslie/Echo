"""Recognition models that load through mlx-audio: Parakeet and Whisper.

Qwen3-ASR decodes a live stream itself (`asr.Decoder`). These models read a finished
piece of audio, so live dictation reads the current phrase again as it grows and shows
each reading. None of that text is reported as settled: every reading starts from the
beginning and may change an earlier word, capital or comma, and the app types settled
text where it cannot take it back. The last reading, of the whole phrase, is the result.
(On real speech, a prefix two readings agreed on was changed by a later one in about
one phrase in three.)
"""
import time

import numpy as np

SAMPLE_RATE = 16000
# mlx-audio's own name for each family. Passing it avoids guessing from a folder name.
MODEL_TYPES = {"parakeet": "parakeet", "whisper": "whisper"}
# Only weights, configuration and tokenizer files are fetched; a repository's scripts are not.
DOWNLOAD_PATTERNS = ["*.json", "*.safetensors", "*.model", "*.vocab", "*.txt"]
# Whisper writes in the style of the text before it. With nothing before it, it wrote 20 of
# 73 read sentences in lower case with no punctuation; after this sentence, 1 of 73.
WHISPER_ENGLISH_STYLE = "Hello. This is a dictated note, written with capital letters and punctuation."
# One reading covers at most this much audio. Longer audio is cut at pauses first: left to
# split it themselves, Parakeet and Whisper Large v3 each lost most of a window of a
# 200 s recording (26% and 20% of its words wrong, against 3% to 5% for single sentences).
WINDOW_SECONDS = 30
# The live phrase is read again after this much new audio, and no more often than the
# previous reading took.
REFRESH_SECONDS = 0.8


def load(path, backend):
    from mlx_audio.stt.utils import load_model

    return GeneralASRModel(load_model(str(path), model_type=MODEL_TYPES[backend]), backend)


def split_at_pauses(audio, limit=None, search=10):
    """Pieces no longer than `limit` seconds, each cut at the quietest 0.3 s of its last
    `search` seconds, so that a cut falls between words."""
    limit = limit or WINDOW_SECONDS
    full, frame, width = limit * SAMPLE_RATE, SAMPLE_RATE // 50, 15
    pieces, start = [], 0
    while len(audio) - start > full:
        low = start + (limit - search) * SAMPLE_RATE
        frames = audio[low:start + full]
        frames = frames[:len(frames) // frame * frame].reshape(-1, frame)
        quiet = np.convolve((frames ** 2).mean(axis=1), np.ones(width) / width, mode="valid")
        cut = low + (int(np.argmin(quiet)) + width // 2) * frame
        pieces.append(audio[start:cut])
        start = cut
    pieces.append(audio[start:])
    return pieces


class GeneralASRModel:
    """One loaded model with a single way to turn 16 kHz mono samples into text."""

    def __init__(self, model, backend):
        self.model, self.backend = model, backend

    def transcribe(self, audio, hint="", english=True):
        audio = np.ascontiguousarray(np.asarray(audio, dtype=np.float32).reshape(-1))
        if len(audio) < SAMPLE_RATE // 10:
            return ""
        parts = [self._read(piece, hint, english) for piece in split_at_pauses(audio)]
        return " ".join(part for part in parts if part)

    def _read(self, audio, hint, english):
        if self.backend == "parakeet":
            import mlx.core as mx

            result = self.model.generate(mx.array(audio))
        else:
            # Without timestamps: with them Large v3 Turbo sometimes writes a sentence in
            # lower case with no punctuation. `verbose=None` is the only silent setting;
            # False still draws a progress bar.
            prompt = " ".join(part for part in (WHISPER_ENGLISH_STYLE if english else "", hint) if part)
            result = self.model.generate(audio, verbose=None, language="en" if english else None,
                                         initial_prompt=prompt or None, return_timestamps=False)
        return " ".join(str(getattr(result, "text", "") or "").split())


class WindowDecoder:
    """The live side of a dictation phrase for a model without a streaming decoder.

    It offers the same calls as `asr.Decoder`: `feed` returns the text so far and the part
    that will not change, which stays empty here; `finish` returns the final text and its
    measurements.
    """

    def __init__(self, model, hint="", english=True):
        self.model, self.hint, self.english = model, hint, english
        self.audio = np.empty(0, dtype=np.float32)
        self.read_samples = 0
        self.text = self.stable = ""
        self.partial_callback = None
        self.finalizing = False
        self.readings = 0
        self.reading_ms = 0.0
        self.last_ms = 0.0

    def _refresh_samples(self):
        return int(max(REFRESH_SECONDS, self.last_ms / 1000 * 1.5) * SAMPLE_RATE)

    @property
    def pending_samples(self):
        return len(self.audio) - self.read_samples

    @property
    def next_feed_samples(self):
        return max(1, self._refresh_samples() - self.pending_samples)

    def _read(self):
        began = time.monotonic()
        # Past the window only the newest audio is read live; `finish` reads all of it.
        text = self.model.transcribe(self.audio[-WINDOW_SECONDS * SAMPLE_RATE:], self.hint, self.english)
        self.last_ms = (time.monotonic() - began) * 1000
        self.reading_ms += self.last_ms
        self.readings += 1
        self.read_samples = len(self.audio)
        return text

    def feed(self, audio, catch_up=False):
        self.audio = np.concatenate([self.audio, np.asarray(audio, dtype=np.float32).reshape(-1)])
        if not (catch_up or self.finalizing) and self.pending_samples < self._refresh_samples():
            return self.text, self.stable
        if len(self.audio) > WINDOW_SECONDS * SAMPLE_RATE:
            # A phrase longer than one window keeps what is already on screen until the
            # final reading replaces it.
            self.read_samples = len(self.audio)
            return self.text, self.stable
        self.text = self._read()
        if self.partial_callback:
            self.partial_callback(self.text, 0)
        return self.text, self.stable

    def finish(self):
        began = time.monotonic()
        text = self.model.transcribe(self.audio, self.hint, self.english)
        self.reading_ms += (time.monotonic() - began) * 1000
        self.readings += 1
        self.text = self.stable = text
        return text, dict(backend=self.model.backend, window_readings=self.readings,
                          window_reading_ms=round(self.reading_ms, 2),
                          audio_ms=round(len(self.audio) / SAMPLE_RATE * 1000, 2))
