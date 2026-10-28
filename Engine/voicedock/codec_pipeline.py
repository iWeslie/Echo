"""Bounded, ordered CPU decoding alongside the serial acoustic GPU owner."""
import queue
import threading
import time


class CodecPipeline:
    def __init__(self, codec, output, cancelled):
        self.codec, self.output, self.cancelled = codec, output, cancelled
        self.pending = queue.Queue(maxsize=2)
        self.aborted = threading.Event()
        self.failure = None
        self.decode_seconds = 0.
        self.thread = threading.Thread(target=self._consume, name='VoiceDock-CPU-codec', daemon=True)
        self.thread.start()

    def _consume(self):
        from .scheduling import SpeechPriority
        def consume():
            try:
                self.codec.reset()
                while True:
                    packet = self.pending.get()
                    if packet is None:
                        return
                    if self.cancelled.is_set() or self.aborted.is_set():
                        continue
                    began = time.perf_counter()
                    audio = self.codec(packet)[0, 0, :]
                    self.decode_seconds += time.perf_counter() - began
                    if not self.cancelled.is_set() and not self.aborted.is_set():
                        self.output(audio)
            except BaseException as error:
                self.failure = error
            finally:
                try:
                    self.codec.reset()
                except BaseException as error:
                    if self.failure is None:
                        self.failure = error
        try:
            SpeechPriority(live_quality=0x21).run(consume, ())
        except BaseException as error:
            if self.failure is None:
                self.failure = error

    def submit(self, packet):
        while not self.cancelled.is_set() and not self.aborted.is_set():
            if self.failure is not None:
                raise self.failure
            if not self.thread.is_alive():
                raise RuntimeError('CPU codec worker stopped before completion')
            try:
                self.pending.put(packet, timeout=.02)
                return
            except queue.Full:
                continue

    def finish(self, abort=False):
        if abort:
            self.aborted.set()
        while self.thread.is_alive():
            try:
                self.pending.put(None, timeout=.02)
                break
            except queue.Full:
                continue
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            raise RuntimeError('CPU codec worker did not finish')
        if self.failure is not None:
            raise self.failure
