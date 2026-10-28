import threading
import numpy as np
import pytest
from voicedock.paired_pcm import OrderedPairPCM


def test_current_streams_immediately_future_is_ordered_and_owned():
    seen = []
    pair = OrderedPairPCM(lambda lane, wave, rate: seen.append((lane, wave.copy())), threading.Event())
    future = np.array([3.], dtype=np.float32)
    pair.emit(0, np.array([1.]), 24000)
    assert seen[0][1] == 1
    pair.emit(1, future, 24000)
    future[:] = 99
    pair.emit(0, np.array([2.]), 24000)
    assert len(seen) == 2
    pair.finish(0)
    assert [(lane, float(wave[0])) for lane, wave in seen] == [(0, 1), (0, 2), (1, 3)]
    pair.emit(1, np.array([4.]), 24000)
    assert float(seen[-1][1][0]) == 4
    assert not pair.finished[1]  # Future sentence streams before its EOS.
    assert pair.buffered_bytes == 0


def test_short_future_can_end_before_current_without_losing_its_tail():
    seen = []
    pair = OrderedPairPCM(lambda lane, wave, rate: seen.append((lane, wave[0])), threading.Event())
    pair.emit(1, np.array([2.]), 24000)
    pair.finish(1)
    pair.emit(0, np.array([1.]), 24000)
    pair.finish(0)
    pair.finish(0)
    assert seen == [(0, 1), (1, 2)]


def test_cancel_during_future_drain_releases_all_pending_audio():
    cancelled = threading.Event()
    seen = []
    def sink(lane, wave, rate):
        seen.append(lane)
        cancelled.set()
    pair = OrderedPairPCM(sink, cancelled)
    for _ in range(3):
        pair.emit(1, np.ones(1000), 24000)
    pair.finish(0)
    assert seen == [1]
    assert pair.buffered_bytes == 0
    assert not pair.pending


def test_sink_failure_and_capacity_failure_do_not_retain_future_pcm():
    def failing(*_):
        raise RuntimeError('closed connection')
    pair = OrderedPairPCM(failing, threading.Event())
    pair.emit(1, np.ones(1000), 24000)
    with pytest.raises(RuntimeError):
        pair.finish(0)
    assert pair.buffered_bytes == 0 and not pair.pending
    assert pair.cancelled.is_set()
    cancelled = threading.Event()
    pair = OrderedPairPCM(failing, cancelled, maximum_bytes=8)
    pair.emit(1, np.ones(1), 24000)
    with pytest.raises(BufferError):
        pair.emit(1, np.ones(1), 24000)
    assert cancelled.is_set() and not pair.pending
    assert pair.peak_bytes == 8


def test_current_sink_failure_cancels_future_and_discards_lookahead():
    cancelled = threading.Event()
    def sink(*_):
        raise RuntimeError('client stopped')
    pair = OrderedPairPCM(sink, cancelled)
    pair.emit(1, np.ones(1000), 24000)
    with pytest.raises(RuntimeError):
        pair.emit(0, np.ones(10), 24000)
    assert cancelled.is_set()
    assert not pair.pending and pair.buffered_bytes == 0
    # Stale producer delivery after cancellation cannot reach the dead sink.
    pair.emit(1, np.ones(100), 24000)
