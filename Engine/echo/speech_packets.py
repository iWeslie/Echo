"""Decode small packets until there is enough real audio to batch safely."""
import math


class PacketSchedule:
    def __init__(self, minimum_frames=1):
        if minimum_frames not in (1, 2, 3):
            raise ValueError('A PCM packet must contain one to three codec frames')
        self.minimum_frames = minimum_frames
        self.started = None
        self.samples = 0
        self.frame_ms = 50.0
        self.decode_ms = 25.0

    def computed(self, milliseconds):
        self.frame_ms = .8 * self.frame_ms + .2 * milliseconds

    def ready(self, pending, now):
        if pending < self.minimum_frames:
            return False
        if self.started is None or pending >= 3:
            return True
        # Repeated one-frame decodes can themselves keep the producer behind.
        # Choose the smallest bounded batch which can replenish its own audio:
        # n * frame_cost + decode_cost <= n * 80ms. Two frames are insufficient
        # on some busy desktops; use three when their measured budget needs it.
        # Never alter or drop acoustic codes, or delay the first 80ms packet.
        if self.frame_ms + self.decode_ms > 80:
            minimum = min(3, max(2, math.ceil(self.decode_ms / max(1.0, 80-self.frame_ms))))
            return pending >= minimum
        lead = self.samples / 24 - (now - self.started) * 1000
        return lead <= self.frame_ms + self.decode_ms + 12

    def sent(self, samples, now, decode_ms):
        if self.started is None:
            self.started = now
        self.samples += samples
        self.decode_ms = .8 * self.decode_ms + .2 * decode_ms
