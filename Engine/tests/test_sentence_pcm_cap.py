"""SilenceCap: long quiet stretches inside a Breeze sentence are capped, speech never changes."""
import numpy as np

from voicedock.sentence_pcm import SilenceCap, SentenceBoundaryPCM

RATE = 24000


def tone(seconds, amplitude=.2):
    t = np.arange(round(seconds * RATE)) / RATE
    return (amplitude * np.sin(2 * np.pi * 220 * t) * 32767).astype('<i2').tobytes()


def quiet(seconds):
    return b'\0' * (round(seconds * RATE) * 2)


def run(cap, pcm, packet=3840):
    out = []
    for offset in range(0, len(pcm), packet):
        out += cap.feed(pcm[offset:offset + packet])
    out += cap.finish()
    return b''.join(out)


def test_speech_and_short_pauses_pass_bit_exact():
    pcm = tone(.5) + quiet(.3) + tone(.4) + quiet(.2)
    assert run(SilenceCap(), pcm) == pcm


def test_long_tail_is_cut_to_keep():
    pcm = tone(.6) + quiet(2.5)
    out = run(SilenceCap(keep_ms=350), pcm)
    assert out == pcm[:len(tone(.6)) + len(quiet(.35))]


def test_long_internal_pause_is_capped_and_speech_kept_in_order():
    first, second = tone(.5), tone(.5, .3)
    out = run(SilenceCap(keep_ms=350, pause_ms=1000), first + quiet(2.0) + second)
    assert out == first + quiet(1.0) + second


def test_low_noise_counts_as_quiet_but_audible_words_do_not():
    noise = (np.random.default_rng(1).normal(0, 0.0005, RATE * 2) * 32767).astype('<i2').tobytes()
    out = run(SilenceCap(keep_ms=350), tone(.3) + noise)
    assert len(out) == len(tone(.3)) + len(quiet(.35))


def test_boundary_with_cap_reports_dropped_samples():
    boundary = SentenceBoundaryPCM(cap=SilenceCap())
    out = b''.join(boundary.feed(tone(.5) + quiet(2.0))) + b''.join(boundary.finish())
    assert len(out) == len(tone(.5)) + len(quiet(.35))
    assert boundary.dropped_samples == round(1.65 * RATE)
    assert boundary.trailing_ms == 250  # tail window is at most 250 ms by design
