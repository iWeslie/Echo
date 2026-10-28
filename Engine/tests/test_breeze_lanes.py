import threading

import numpy as np
import pytest

from voicedock.breeze_pair import _SequencedOutput, expected_frames


def test_sequenced_output_streams_current_and_releases_held_sentences_in_order():
    played = []
    order = _SequencedOutput(lambda seq, audio, rate: played.append((seq, audio.size)), threading.Event(), 10_000)
    order.feed(1, np.zeros(100, np.float32))
    order.feed(0, np.zeros(10, np.float32))
    order.feed(2, np.zeros(200, np.float32))
    assert played == [(0, 10)] and order.backlog() == 300
    order.finish(2)  # A later sentence may finish first; it stays held.
    assert played == [(0, 10)]
    order.finish(0)
    assert played == [(0, 10), (1, 100)]
    order.finish(1)
    assert played == [(0, 10), (1, 100), (2, 200)] and order.backlog() == 0


def test_sequenced_output_skips_silent_sentences_and_bounds_lookahead():
    played = []
    order = _SequencedOutput(lambda seq, audio, rate: played.append(seq), threading.Event(), 150)
    order.finish(0)  # Nothing readable: finishes without audio.
    order.feed(1, np.zeros(10, np.float32))
    assert played == [1]
    order.feed(2, np.zeros(100, np.float32))
    with pytest.raises(RuntimeError):
        order.feed(3, np.zeros(100, np.float32))


def test_sequenced_output_drops_audio_after_cancel_or_abort():
    played, cancelled = [], threading.Event()
    order = _SequencedOutput(lambda seq, audio, rate: played.append(seq), cancelled, 1000)
    order.feed(1, np.zeros(10, np.float32))
    cancelled.set()
    order.finish(0)
    order.feed(1, np.zeros(10, np.float32))
    assert played == [] and order.backlog() == 0


def test_decode_headroom_covers_long_sentences():
    # Roughly 2.3 frames per Han character; the reserve must exceed that.
    text = '这一段会连续输出中文，也会保留 VoiceDock 和 workspace 这些英文词。'
    assert expected_frames(text) > 2.3 * len(text) + 32
