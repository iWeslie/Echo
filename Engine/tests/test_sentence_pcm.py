import numpy as np
import pytest
from voicedock.sentence_pcm import SentenceBoundaryPCM, pause_after


def pcm(values):
    return np.asarray(values, dtype='<i2').tobytes()


def test_period_is_stronger_than_comma_and_closing_quotes_do_not_hide_it():
    assert pause_after('构建十三。') == 220
    assert pause_after('他说：“完成了。”') == 220
    assert pause_after('然后，') == 80
    assert pause_after('VoiceDock') == 0


def test_first_sentence_starts_without_lookahead_or_sample_change():
    edge = SentenceBoundaryPCM()
    original = pcm(np.arange(1920))
    assert edge.feed(original) == [original]
    assert edge.finish() == [] and edge.added_samples == 0


def test_period_fills_only_missing_quiet_from_both_sides():
    edge = SentenceBoundaryPCM(previous=(220, 80))
    source = pcm(np.concatenate([np.zeros(960), np.full(1920, 5000)]))
    output = b''.join(edge.feed(source)+edge.finish())
    assert edge.added_samples == 2400  # 220 - 80 - 40 = 100ms.
    assert output == b'\0'*4800+source


def test_existing_model_pause_is_preserved_without_double_padding():
    edge = SentenceBoundaryPCM(previous=(220, 80))
    source = pcm(np.concatenate([np.zeros(4800), np.full(1920, 5000)]))
    output = []
    for start in range(0, len(source), 3840):
        output.extend(edge.feed(source[start:start+3840]))
        assert len(edge.pending) <= 220*48
    output.extend(edge.finish())
    assert b''.join(output) == source and edge.added_samples == 0


def test_short_unvoiced_boundary_flushes_without_loss_and_tail_is_bounded():
    edge = SentenceBoundaryPCM(previous=(220, 0))
    assert edge.feed(b'\0'*2400) == []
    assert b''.join(edge.finish()) == b'\0'*(220*48)
    for _ in range(100):
        edge.feed(b'\0'*3840)
        assert len(edge.tail) <= 12000
    assert edge.trailing_ms == 250


def test_trailing_quiet_covers_fragmented_packets_and_invalid_pcm_is_rejected():
    edge = SentenceBoundaryPCM()
    edge.feed(pcm(np.full(480, 5000)))
    edge.feed(b'\0'*480)
    edge.feed(b'\0'*960)
    assert edge.trailing_ms == 30
    with pytest.raises(ValueError):
        edge.feed(b'x')
