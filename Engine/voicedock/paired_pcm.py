"""Bounded, ordered delivery for two independently generated sentences.

The current sentence streams immediately. Only the next sentence is retained,
and it is released as soon as the current sentence ends, even if its own
generation is still running. No whole-paragraph or whole-pair playback gate.
The model owner invokes this object serially; the sink may apply backpressure.
"""
from collections import deque


class OrderedPairPCM:
    def __init__(self, output, cancelled, maximum_bytes=32*1024*1024):
        self.output = output
        self.cancelled = cancelled
        self.maximum_bytes = maximum_bytes
        self.pending = deque()
        self.buffered_bytes = self.peak_bytes = 0
        self.finished = [False, False]

    def clear(self):
        self.pending.clear()
        self.buffered_bytes = 0

    def emit(self, lane, wave, sample_rate):
        if lane not in (0, 1) or self.finished[lane]:
            raise ValueError('PCM lane is invalid or already finished')
        if self.cancelled.is_set():
            self.clear()
            return
        if lane == 0 or self.finished[0]:
            try:
                self.output(lane, wave, sample_rate)
            except BaseException:
                self.clear()
                self.cancelled.set()
                raise
            return
        if self.buffered_bytes+wave.nbytes > self.maximum_bytes:
            self.clear()
            self.cancelled.set()
            raise BufferError('Future sentence exceeded bounded PCM storage')
        # Own the future packet: an accelerator/producer may reuse its view.
        wave = wave.copy()
        self.pending.append((wave, sample_rate))
        self.buffered_bytes += wave.nbytes
        self.peak_bytes = max(self.peak_bytes, self.buffered_bytes)

    def finish(self, lane):
        if lane not in (0, 1):
            raise ValueError('Invalid PCM lane')
        if self.finished[lane]:
            return
        self.finished[lane] = True
        if self.cancelled.is_set():
            self.clear()
            return
        if lane == 0:
            try:
                while self.pending and not self.cancelled.is_set():
                    wave, rate = self.pending.popleft()
                    self.buffered_bytes -= wave.nbytes
                    self.output(1, wave, rate)
            except BaseException:
                self.cancelled.set()
                raise
            finally:
                self.clear()
