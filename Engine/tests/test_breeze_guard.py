"""Breeze hold guard: repetition-aware redraw and length-aware end bias."""
import pytest

from voicedock import breeze_guard
from voicedock.breeze_guard import HoldGuard, syllables, end_bias


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ('VOICEDOCK_BREEZE_HOLD_GUARD', 'VOICEDOCK_BREEZE_EOS_RATIO', 'VOICEDOCK_BREEZE_EOS_SLACK_S', 'VOICEDOCK_BREEZE_EOS_STEP'):
        monkeypatch.delenv(name, raising=False)


def test_syllables_count_han_digits_and_words():
    assert syllables('原来是这样！') == 5
    assert syllables('我们下午三点在 Zoom 上开会。') == 11
    assert syllables('PDF') == 3
    assert syllables('[笑]') == 1


def test_guard_is_on_by_default_and_env_turns_it_off(monkeypatch):
    assert HoldGuard('原来是这样').on
    monkeypatch.setenv('VOICEDOCK_BREEZE_HOLD_GUARD', '0')
    guard = HoldGuard('原来是这样')
    assert not guard.on
    assert guard.bias(10_000) == 0


def test_end_bias_starts_after_budget_and_grows():
    guard = HoldGuard('原来是这样')  # 5 syllables
    expected = 5 * breeze_guard.SECONDS_PER_SYLLABLE * breeze_guard.FRAME_RATE
    assert guard.budget == round(1.5 * expected + 1.5 * 12.5)
    assert guard.bias(guard.budget - 1) == 0
    assert guard.bias(guard.budget) == pytest.approx(0.5)
    assert guard.bias(guard.budget + 3) == pytest.approx(2.0)
    assert guard.metrics()['eos_biased_frames'] == 2


def test_env_tunes_budget(monkeypatch):
    monkeypatch.setenv('VOICEDOCK_BREEZE_EOS_RATIO', '3')
    monkeypatch.setenv('VOICEDOCK_BREEZE_EOS_SLACK_S', '0')
    guard = HoldGuard('好')
    assert guard.budget == round(3 * .21 * 12.5)


def test_end_bias_touches_only_the_end_token():
    mx = pytest.importorskip('mlx.core')
    logits = mx.zeros((1, 6))
    biased = end_bias(logits, 5, 2.5).tolist()[0]
    assert biased == [0, 0, 0, 0, 0, 2.5]
    assert end_bias(logits, 5, 0) is logits



def test_normal_sentences_of_the_baseline_stay_under_budget():
    """Real weslie2 sentences (frames incl. their tail) from the 2026-11 baseline."""
    for text, frames in [('你刚才说的那件事，后来到底怎么样了？', 71), ('我沿着河边慢慢走，看着水面上的雾一点一点散开。', 92),
                         ('我们下午三点在 Zoom 上开会。', 50), ('嗯，我知道了。', 31), ('什么？', 21)]:
        assert frames < HoldGuard(text).budget, text


def test_runaway_sentence_is_over_budget():
    # 151 frames (12 s) for a ~3 s sentence: voiced loops and silence after the words.
    guard = HoldGuard('请先生成年度报告，再生成长期计划。')
    assert guard.budget < 90 < 151
