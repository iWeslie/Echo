"""Numeric PCM onset diagnostics, never an audio gate or silence trimmer.

A first packet can contain only silence. Report a fixed 10ms RMS threshold
separately from transport latency, preserving every sample and its ordering.
"""
import numpy as np


class SpeechOnset:
    def __init__(self, sample_rate=24000, threshold=.003):
        self.sample_rate = sample_rate
        self.window = round(sample_rate*.01)
        self.threshold = threshold
        self.threshold_squared = threshold**2
        self.samples = 0
        self.detected_sample = None
        self.ready_ms = None
        self._pending = np.empty(0, dtype=np.float32)

    def feed(self, audio, elapsed_ms):
        if self.detected_sample is not None:
            return
        audio = np.asarray(audio, dtype=np.float32)
        prior = self.samples-len(self._pending)
        self.samples += audio.size
        wave = np.concatenate((self._pending, audio)) if self._pending.size else audio
        complete = wave.size//self.window*self.window
        if complete:
            windows = wave[:complete].reshape(-1, self.window)
            energy = np.mean(windows.astype(np.float64)**2, axis=1)
            audible = np.flatnonzero(energy >= self.threshold_squared)
            if audible.size:
                self.detected_sample = prior+int(audible[0])*self.window
                self.ready_ms = elapsed_ms
                self._pending = np.empty(0, dtype=np.float32)
                return
        # Retain less than 10ms; diagnostics cannot accumulate the utterance.
        self._pending = wave[complete:].copy()

    def metrics(self):
        return dict(
            pcm_signal_leading_ms=(round(self.detected_sample/self.sample_rate*1000, 2)
                                   if self.detected_sample is not None else None),
            pcm_signal_ready_ms=round(self.ready_ms, 2) if self.ready_ms is not None else None,
            pcm_signal_threshold_rms=self.threshold,
            pcm_signal_window_ms=self.window/self.sample_rate*1000,
        )
