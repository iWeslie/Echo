import numpy as np
from voicedock.speech_onset import SpeechOnset


def test_first_packet_silence_does_not_count_as_signal():
    meter = SpeechOnset()
    meter.feed(np.zeros(1920, np.float32), 50)
    assert meter.metrics()['pcm_signal_ready_ms'] is None
    meter.feed(np.full(1920, .01, np.float32), 130)
    assert meter.metrics()['pcm_signal_leading_ms'] == 80
    assert meter.metrics()['pcm_signal_ready_ms'] == 130


def test_onset_is_independent_of_packet_boundaries_and_does_not_mutate_audio():
    wave = np.concatenate((np.zeros(960), np.full(960, .02))).astype(np.float32)
    before = wave.copy()
    for chunks in ([wave], [wave[:37], wave[37:953], wave[953:]]):
        meter = SpeechOnset()
        for chunk in chunks:
            meter.feed(chunk, 123.456)
        assert meter.metrics()['pcm_signal_leading_ms'] == 40
        assert meter.metrics()['pcm_signal_ready_ms'] == 123.46
        assert len(meter._pending) == 0
    assert np.array_equal(wave, before)


def test_quiet_tail_and_absent_signal_remain_bounded():
    meter = SpeechOnset()
    for _ in range(200):
        meter.feed(np.full(1001, .001, np.float32), 100)
        assert len(meter._pending) < 240
    assert meter.metrics()['pcm_signal_leading_ms'] is None
    assert meter.metrics()['pcm_signal_ready_ms'] is None


def test_first_detection_is_retained_after_louder_packets():
    meter = SpeechOnset()
    meter.feed(np.full(240, .004, np.float32), 55)
    meter.feed(np.ones(10000, np.float32), 700)
    assert meter.metrics()['pcm_signal_leading_ms'] == 0
    assert meter.metrics()['pcm_signal_ready_ms'] == 55
