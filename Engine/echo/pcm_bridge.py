"""Bounded PCM handoff without a per-packet event-loop round trip.

The single model owner must be free to start the next acoustic frame as soon
as a packet is produced. Only a genuinely full transport queue applies back
pressure. Reservations include callbacks not yet run by the async loop.
"""
import asyncio
import threading
import time


class PCMBridge:
    def __init__(self, loop, cancelled, capacity=16):
        self.loop, self.cancelled = loop, cancelled
        # PCM reservations still cap data at capacity. One separate terminal
        # slot lets a completed/cancelled producer finish even with no reader;
        # never strand a queue.put task retaining all its waveform packets.
        self.queue = asyncio.Queue(maxsize=capacity + 1)
        self.slots = threading.BoundedSemaphore(capacity)
        self._lock = threading.Lock()
        self._pending = self._peak = self._packets = 0
        self._wait_ms = self._max_wait_ms = 0.0
        self._finished = False

    def metrics(self):
        with self._lock:
            return dict(packets=self._packets, peak_pending=self._peak,
                        producer_wait_ms=round(self._wait_ms, 3),
                        max_producer_wait_ms=round(self._max_wait_ms, 3))

    def _release(self):
        with self._lock:
            self._pending -= 1
        self.slots.release()

    def put(self, value):
        """Called only by the serial model owner; never await an empty queue."""
        began = time.monotonic()
        while not self.cancelled.is_set() and not self.loop.is_closed():
            if not self.slots.acquire(timeout=.05):
                continue
            if self.cancelled.is_set() or self.loop.is_closed():
                self.slots.release()
                return False
            waited = (time.monotonic() - began) * 1000
            with self._lock:
                self._pending += 1
                self._peak = max(self._peak, self._pending)
                self._packets += 1
                self._wait_ms += waited
                self._max_wait_ms = max(self._max_wait_ms, waited)
            try:
                # One reservation covers both a queued callback and its PCM.
                # The consumer releases it, so a busy loop cannot accumulate
                # an unbounded list of pending callbacks or waveform buffers.
                self.loop.call_soon_threadsafe(self.queue.put_nowait, (value, True))
                return True
            except RuntimeError:
                self._release()
                with self._lock:
                    self._packets -= 1
                return False
        return False

    async def get(self):
        value, reserved = await self.queue.get()
        if reserved:
            self._release()
        return value

    def finish(self, error=None):
        """Order the terminal after earlier PCM callbacks on the same loop."""
        with self._lock:
            if self._finished:
                return
            self._finished = True
        def publish():
            self.queue.put_nowait((error, False))

        try:
            self.loop.call_soon_threadsafe(publish)
        except RuntimeError:
            pass  # A closed client/loop has no receiver to wake.
