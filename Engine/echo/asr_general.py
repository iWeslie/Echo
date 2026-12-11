"""Recognition models that load through mlx-audio: Parakeet, Whisper and Granite CTC.

Qwen3-ASR decodes a live stream itself (`asr.Decoder`). These models read a finished
piece of audio, so live dictation reads the current phrase again as it grows and keeps
the words two readings in a row agree on. The last reading, of the whole phrase, is the
result; nothing a partial reading showed is kept unless that reading repeats it.
"""
import time

import numpy as np

SAMPLE_RATE = 16000
# mlx-audio's own name for each family. Passing it avoids guessing from a folder name.
MODEL_TYPES = {"parakeet": "parakeet", "whisper": "whisper", "granite-ctc": "granite_speech5_ctc"}
# Only weights, configuration and tokenizer files are fetched; a repository's scripts are not.
DOWNLOAD_PATTERNS = ["*.json", "*.safetensors", "*.model", "*.vocab", "*.txt"]
# One reading covers at most this much audio. Parakeet and Whisper split longer audio
# themselves; Granite CTC reads in one pass, so it is split here.
WINDOW_SECONDS = 30
# The live phrase is read again after this much new audio, and no more often than the
# previous reading took.
REFRESH_SECONDS = 0.8


def load(path, backend):
    from mlx_audio.stt.utils import load_model

    return GeneralASRModel(load_model(str(path), model_type=MODEL_TYPES[backend]), backend)


class GeneralASRModel:
    """One loaded model with a single way to turn 16 kHz mono samples into text."""

    def __init__(self, model, backend):
        self.model, self.backend = model, backend

    def transcribe(self, audio, hint="", english=True):
        audio = np.ascontiguousarray(np.asarray(audio, dtype=np.float32).reshape(-1))
        if len(audio) < SAMPLE_RATE // 10:
            return ""
        if self.backend == "granite-ctc":
            step = WINDOW_SECONDS * SAMPLE_RATE
            parts = [self._read(audio[start:start + step], hint, english) for start in range(0, len(audio), step)]
            return " ".join(part for part in parts if part)
        return self._read(audio, hint, english)

    def _read(self, audio, hint, english):
        if self.backend == "parakeet":
            import mlx.core as mx

            options = {"chunk_duration": float(WINDOW_SECONDS)} if len(audio) > WINDOW_SECONDS * SAMPLE_RATE else {}
            result = self.model.generate(mx.array(audio), **options)
        elif self.backend == "whisper":
            result = self.model.generate(audio, verbose=False, language="en" if english else None,
                                         initial_prompt=hint or None, word_timestamps=False)
        else:
            result = self.model.generate(audio)
        return " ".join(str(getattr(result, "text", "") or "").split())


def agreed_prefix(previous, current):
    """The whole words both readings start with, as a length of `current`."""
    length = 0
    for old, new in zip(previous.split(), current.split()):
        if old != new:
            break
        length = current.index(new, length) + len(new)
    return length


class WindowDecoder:
    """The live side of a dictation phrase for a model without a streaming decoder.

    It offers the same calls as `asr.Decoder`: `feed` returns the text so far and the part
    that will not change, `finish` returns the final text and its measurements.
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
        text = self._read()
        self.stable = text[:agreed_prefix(self.text, text)]
        self.text = text
        if self.partial_callback:
            self.partial_callback(self.text, len(self.stable))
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
