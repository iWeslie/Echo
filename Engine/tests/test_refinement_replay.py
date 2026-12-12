"""Whole-clip replay against the same CPU-only causal model as live replay."""
from contextlib import contextmanager
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from echo.asr_acceleration import VerifiedRefinementModel
from echo.asr_language import DecodeBudgetExceeded
from echo.models import Models
from test_asr_acceleration import Cache, Target, metal, positions


class ReviewTarget(Target):
    supports_verified_replay = True
    audio_token_id = 10
    _allowed = [False] + [True] * 11
    expired = False

    def _check_budget(self):
        if self.expired:
            raise DecodeBudgetExceeded()

    def create_cache(self, max_seq_len=None):
        cache = Cache()
        cache.max_seq_len = max_seq_len
        return cache


@pytest.mark.parametrize('draft,verified', [
    ((4, 2, 5), 3), ((4, 2), 2), ((4, 7, 8), 1), ((7, 8), 0), ((4, 2, 5, 7), 3),
])
def test_second_pass_chooses_every_token_and_its_own_eos(metal, draft, verified):
    target = ReviewTarget()
    model = VerifiedRefinementModel.wrap(target, draft)
    cache = model.create_cache(max_seq_len=514)
    assert cache.max_seq_len is None
    logits = model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    assert cache.offset == 2
    output = []
    for _ in range(10):
        token = int(logits.argmax())
        if token == 1:
            break
        output.append(token)
        logits = model.step(np.array([[token]]), positions(cache.offset), cache, validate_input_ids=False)
    assert output == [4, 2, 5]
    assert cache.keys[0].reshape(-1).tolist() == [99, 100, 4, 2, 5]
    assert model.verified == verified and target.normal_steps == 3 - verified
    # A second audio chunk must not inherit the first chunk's candidates.
    second = model.create_cache(max_seq_len=514)
    assert second.max_seq_len == 514
    model.prefill(np.array([[99, 100]]), None, positions(0, 2), second)
    assert target.bulk == 1


@pytest.mark.parametrize('draft', [None, (), (4,), (0, 2), (-1, 2), (2, 12), (True, 2),
                                   (4, 10), (4,) * 33, '42'])
def test_bad_proposals_leave_normal_decode_untouched(draft):
    target = ReviewTarget()
    assert VerifiedRefinementModel.wrap(target, draft) is target


def test_replay_observes_cancellation_before_using_a_matching_token(metal):
    target = ReviewTarget()
    model = VerifiedRefinementModel.wrap(target, (4, 2, 5))
    cache = model.create_cache(max_seq_len=514)
    model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    target.expired = True
    with pytest.raises(DecodeBudgetExceeded):
        model.step(np.array([[4]]), positions(2), cache)
    assert cache.offset == 2 and model.verified == 0


@pytest.mark.parametrize('failure', [RuntimeError, DecodeBudgetExceeded])
def test_prefill_failure_recovers_only_for_optional_acceleration(metal, failure):
    target = ReviewTarget()
    model = VerifiedRefinementModel.wrap(target, (4, 2, 5))
    cache = model.create_cache(max_seq_len=514)

    def fail(ids, audio, pos, fork, **kwargs):
        target.evaluate(ids, fork)
        raise failure()

    target.prefill_tail = fail
    if failure is DecodeBudgetExceeded:
        with pytest.raises(DecodeBudgetExceeded):
            model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
        assert cache.offset == 0
    else:
        logits = model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
        assert int(logits.argmax()) == 4 and model.fallbacks == 1
        assert cache.keys[0].reshape(-1).tolist() == [99, 100]


def test_transcribe_preserves_full_audio_context_budget_and_truncation_guard(monkeypatch):
    models = Models()
    target = ReviewTarget()
    models.loaded[models.active_asr] = target
    monkeypatch.setattr(models, 'load', lambda *args: None)
    audio = np.zeros(16000, dtype=np.float32)
    cancellation = object()
    active = []

    @contextmanager
    def budget(deadline, cancelled):
        active.append((deadline, cancelled))
        try:
            yield
        finally:
            active.pop()

    target.decode_budget = budget

    def transcribe(samples, *, model, context, language, max_new_tokens):
        assert active == [(1234, cancellation)]
        assert samples is audio and context == 'Echo' and max_new_tokens == 512
        assert isinstance(model, VerifiedRefinementModel) and model.base is target
        return SimpleNamespace(text='incomplete', truncated=True)

    monkeypatch.setitem(sys.modules, 'mlx_qwen3_asr', SimpleNamespace(transcribe=transcribe))
    with pytest.raises(ValueError, match='未完整结束'):
        models.transcribe(audio, {'hotwords': ['Echo']}, 1234, cancellation, draft_ids=(4, 2))
    assert not active and models.loaded[models.active_asr] is target
