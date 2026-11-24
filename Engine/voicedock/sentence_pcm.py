"""Punctuation-aware minimum pauses without editing generated speech samples.

Consider both the preceding trailing quiet and the next leading quiet. Keep
at most 250ms of boundary lookahead; the first sentence is never buffered.
Only missing silence is added, so model-provided pauses are not doubled.
"""
import re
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


def expected_max_islands(text):
    core = re.sub(r'\[[^\]]*\]', ']', (text or '').strip())
    if core:
        core = core[:-1].strip()
    breaks = len(re.findall(r'[，,。！？!?；;：:…—\]\s]+', core))
    return max(2, 1 + breaks)


def decompose_islands(wave, sr=24000, floor_dbfs=-48.0, bridge_ms=110):
    """Decompose a mono waveform into active acoustic islands (20 ms RMS frames, 10 ms hop)."""
    wave = np.asarray(wave, dtype=np.float32)
    hop = max(1, sr // 100)
    win = max(hop, int(sr * 0.020))
    if len(wave) < win:
        return [], -120.0, np.array([-120.0])
    n = 1 + (len(wave) - win) // hop
    frames = np.lib.stride_tricks.sliding_window_view(wave, win)[::hop][:n]
    db = 20.0 * np.log10(np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12))
    peak_db = float(np.max(db))
    thresh = max(floor_dbfs, peak_db - 36.0)
    active = db > thresh
    runs, start = [], None
    for i, a in enumerate(list(active) + [False]):
        if a and start is None:
            start = i
        elif not a and start is not None:
            runs.append([start, i])
            start = None
    bridge_frames = max(1, round(bridge_ms / 10))
    islands = []
    for r in runs:
        if islands and (r[0] - islands[-1][1]) < bridge_frames:
            islands[-1][1] = r[1]
        else:
            islands.append(r)
    out = []
    for a, b in islands:
        out.append(dict(
            start_frame=a, end_frame=b,
            start_s=round(a * 0.01, 3), end_s=round(b * 0.01, 3),
            dur_s=round((b - a) * 0.01, 3),
            peak_db=round(float(np.max(db[a:b])), 2),
            mean_db=round(float(np.mean(db[a:b])), 2),
        ))
    return out, peak_db, db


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

    Inside such a long pause, or right before the end, Breeze sometimes emits a
    brief hum or pop. Sound that follows held quiet is therefore probed first,
    and removed only when it is BOTH short (under `confirm_windows` audible
    windows) and weak (peak at least 16 dB under the sentence's loudest
    window). Anything long (a sigh, a whisper) or loud (a short last word) is
    speech and passes bit-exact; loud speech is confirmed after 30 ms.
    """
    window = 240
    threshold_squared = .003**2
    confirm_windows = 18   # 180 ms of sound is speech whatever its level
    loud_windows = 3       # 30 ms is enough once it is loud (a click is shorter)
    weak_ratio = 0.025     # -16 dB against the loudest speech window so far
    burst_gap_windows = 8  # 80 ms of quiet ends a probed burst

    def __init__(self, keep_ms=350, pause_ms=1000):
        self.keep = max(0, round(keep_ms/10))
        self.pause = max(self.keep, round(pause_ms/10))
        self.carry = b''
        self.quiet = 0
        self.held = []
        self._reset_probe()
        self.speech_peak_sq = 0.0
        self.dropped_samples = 0
        self.tail_dropped_samples = 0

    def _reset_probe(self):
        self.probe = []
        self.probe_audible = 0
        self.probe_quiet = 0
        self.probe_peak_sq = 0.0

    def _probe_is_speech(self):
        if self.probe_audible >= self.confirm_windows:
            return True
        loud = self.probe_peak_sq >= max(self.threshold_squared, self.speech_peak_sq*self.weak_ratio)
        return loud and self.probe_audible >= self.loud_windows

    def _release_probe(self, out):
        """The probed sound is speech: emit the capped pause, then the sound unchanged."""
        release = self.pause-self.keep
        out.extend(self.held[:release])
        self.dropped_samples += sum(len(x) for x in self.held[release:])//2
        out.extend(self.probe)
        self.speech_peak_sq = max(self.speech_peak_sq, self.probe_peak_sq)
        self.held = []
        self.quiet = self.probe_quiet
        self._reset_probe()

    def _window(self, chunk, out):
        wave = np.frombuffer(chunk, dtype='<i2').astype(np.float64)/32768
        msq = float(np.mean(wave**2))
        audible = msq >= self.threshold_squared
        if not self.held:
            if audible:
                self.speech_peak_sq = max(self.speech_peak_sq, msq)
                self.quiet = 0
                out.append(chunk)
                return
            self.quiet += 1
            if self.quiet <= self.keep:
                out.append(chunk)
            else:
                self.held.append(chunk)
            return
        if audible:
            self.probe.append(chunk)
            self.probe_audible += 1
            self.probe_quiet = 0
            self.probe_peak_sq = max(self.probe_peak_sq, msq)
            if self._probe_is_speech():
                self._release_probe(out)
            return
        if not self.probe:
            self.quiet += 1
            self.held.append(chunk)
            return
        self.probe.append(chunk)
        self.probe_quiet += 1
        if self.probe_quiet >= self.burst_gap_windows:
            # A short, weak burst inside a long pause: it becomes part of the pause.
            self.held.extend(b'\0'*len(x) for x in self.probe)
            self.quiet += len(self.probe)
            self._reset_probe()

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
        # An unconfirmed probe here is short and weak (anything else was released).
        dropped = (sum(len(x) for x in self.held)+sum(len(x) for x in self.probe))//2
        if (self.held or self.probe) and self.carry:
            dropped += len(self.carry)//2  # a partial quiet window after held quiet
            self.carry = b''
        self.dropped_samples += dropped
        self.tail_dropped_samples = dropped
        self.held = []
        self._reset_probe()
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
