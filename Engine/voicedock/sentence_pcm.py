"""Punctuation-aware minimum pauses without editing generated speech samples.

Consider both the preceding trailing quiet and the next leading quiet. Keep
at most 250ms of boundary lookahead; the first sentence is never buffered.
Only missing silence is added, so model-provided pauses are not doubled.
"""
import numpy as np
from .text import CLOSERS


def pause_after(text):
    text = text.rstrip()
    while text and text[-1] in CLOSERS:
        text = text[:-1].rstrip()
    if not text:
        return 0
    return {'。': 220, '.': 220, '？': 220, '?': 220, '！': 180, '!': 180,
            '；': 160, ';': 160, '：': 100, ':': 100, '，': 80, ',': 80,
            '…': 250}.get(text[-1], 0)


class SilenceCap:
    """Caps quiet stretches inside one Breeze sentence without touching speech.

    Breeze ends a sentence only when it samples its end token; in about one
    sentence in eight it first idles on its silence codes for 1-3 s (a long
    silent tail, heard as the sentence "hanging"), and sometimes pauses over
    a second mid-sentence. Audible 10 ms windows always pass unchanged and in
    order. Quiet windows pass immediately up to `keep_ms`; further quiet is
    held back. If speech resumes, held quiet is released up to `pause_ms` in
    total and the rest dropped; at the end of the sentence held quiet is
    dropped (SentenceBoundaryPCM then adds any missing punctuation pause).
    Only whole quiet windows (RMS below -50 dBFS) are ever removed.
    """
    window = 240
    threshold_squared = .003**2

    def __init__(self, keep_ms=350, pause_ms=1000):
        self.keep = max(0, round(keep_ms/10))
        self.pause = max(self.keep, round(pause_ms/10))
        self.carry = b''
        self.quiet = 0
        self.held = []
        self.dropped_samples = 0
        self.tail_dropped_samples = 0

    def _window(self, chunk, out):
        wave = np.frombuffer(chunk, dtype='<i2').astype(np.float64)/32768
        if np.mean(wave**2) >= self.threshold_squared:
            if self.held:
                release = self.pause-self.keep
                out.extend(self.held[:release])
                self.dropped_samples += sum(len(x) for x in self.held[release:])//2
                self.held = []
            self.quiet = 0
            out.append(chunk)
            return
        self.quiet += 1
        if self.quiet <= self.keep:
            out.append(chunk)
        else:
            self.held.append(chunk)

    def feed(self, pcm):
        if len(pcm) % 2:
            raise ValueError('PCM16 packet must contain complete samples')
        data = self.carry+pcm
        size = self.window*2
        whole = len(data)//size*size
        out = []
        for offset in range(0, whole, size):
            self._window(data[offset:offset+size], out)
        self.carry = data[whole:]
        return [b''.join(out)] if out else []

    def finish(self):
        dropped = sum(len(x) for x in self.held)//2
        if self.held and self.carry:
            dropped += len(self.carry)//2  # a partial quiet window after held quiet
            self.carry = b''
        self.dropped_samples += dropped
        self.tail_dropped_samples = dropped
        self.held = []
        out, self.carry = self.carry, b''
        return [out] if out else []


class SentenceBoundaryPCM:
    rate = 24000
    window = 240
    threshold_squared = .003**2
    def __init__(self, previous=None, cap=None):
        self.cap = cap
        target, trailing = previous or (0, 0)
        self.needed_ms = max(0, min(250, target)-trailing)
        self.limit = round(self.needed_ms*24)*2
        self.pending = bytearray()
        self.tail = b''
        self.resolved = not self.limit
        self.added_samples = 0
        self.source_samples = 0

    def _leading_ms(self):
        wave = np.frombuffer(self.pending, dtype='<i2').astype(np.float64)/32768
        count = len(wave)//self.window
        if not count:
            return len(wave)/24, False
        rms_squared = np.mean(wave[:count*self.window].reshape(-1, self.window)**2, axis=1)
        audible = np.flatnonzero(rms_squared >= self.threshold_squared)
        if audible.size:
            return int(audible[0])*10, True
        return len(wave)/24, False

    def _release(self):
        leading, _ = self._leading_ms()
        self.added_samples = max(0, round((self.needed_ms-leading)*24))
        result = []
        if self.added_samples:
            result.append(b'\0'*(self.added_samples*2))
        if self.pending:
            result.append(bytes(self.pending))
        self.pending.clear()
        self.resolved = True
        return result

    def feed(self, pcm):
        if self.cap is not None:
            result = []
            for part in self.cap.feed(pcm):
                result += self._feed(part)
            return result
        return self._feed(pcm)

    def _feed(self, pcm):
        if len(pcm)%2:
            raise ValueError('PCM16 packet must contain complete samples')
        self.source_samples += len(pcm)//2
        self.tail = (self.tail+pcm)[-12000:]  # At most 250ms, never a sentence.
        if self.resolved:
            return [pcm] if pcm else []
        count = min(self.limit-len(self.pending), len(pcm))
        self.pending.extend(pcm[:count])
        _, audible = self._leading_ms()
        if audible or len(self.pending) >= self.limit:
            result = self._release()
            if count < len(pcm):
                result.append(pcm[count:])
            return result
        return []

    def finish(self):
        result = []
        if self.cap is not None:
            for part in self.cap.finish():
                result += self._feed(part)
        return result+self._finish()

    @property
    def dropped_samples(self):
        return self.cap.dropped_samples if self.cap is not None else 0

    def _finish(self):
        if not self.pending:
            self.resolved = True
            return []
        return self._release() if not self.resolved else []

    @property
    def trailing_ms(self):
        wave = np.frombuffer(self.tail, dtype='<i2').astype(np.float64)/32768
        count = len(wave)//self.window
        if not count:
            return 0
        windows = wave[-count*self.window:].reshape(-1, self.window)
        audible = np.flatnonzero(np.mean(windows**2, axis=1) >= self.threshold_squared)
        return (count-int(audible[-1])-1)*10 if audible.size else count*10
