from types import SimpleNamespace
import threading
import numpy as np
from voicedock.qwen_pair import QwenPair, PairUnavailable
from voicedock.qwen_stream import QwenStream
import pytest


class Runtime:
    mx = np
    def __init__(self):
        self.owner = lambda: SimpleNamespace(talker=SimpleNamespace(
            make_cache=lambda: [SimpleNamespace(state=None)]))


def test_padding_does_not_change_logical_positions_or_expose_gap():
    runtime = Runtime()
    pair = QwenPair(runtime)
    positions, mask = pair._position([3, 6], 2, np.float32)
    assert positions.tolist() == [[4], [7]]
    assert np.isneginf(mask[0, 0, 0, 3:6]).all()
    assert (mask[0, 0, 0, :3] == 0).all()
    assert (mask[:, 0, 0, 6:] == 0).all()
    plans = [dict(states=[(np.full((1, 1, n, 2), v), np.full((1, 1, n, 2), v+1))]) for n,v in [(3, 4), (6, 8)]]
    state = pair._cache(plans)[0].state
    assert state[0].shape == (2, 1, 6, 2)
    assert (state[0][0, :, :3] == 4).all()
    assert (state[0][0, :, 3:] == 0).all()
    assert (state[0][1] == 8).all()


def test_cancel_before_pair_planning_does_not_touch_model():
    runtime = Runtime()
    runtime.prepare_prompt = lambda *_: pytest.fail('Cancelled before planning')
    pair = QwenPair(runtime)
    stop = threading.Event(); stop.set()
    assert pair._plans(['完整第一句。', '完整第二句。'], None, '', stop) is None


@pytest.mark.parametrize('texts', [[], ['one'], ['one', ''], ['one', 'two', 'three']])
def test_invalid_pair_fails_before_any_prefill(texts):
    runtime = Runtime()
    pair = QwenPair(runtime)
    with pytest.raises(PairUnavailable):
        pair._plans(texts, None, '', threading.Event())


def test_unloading_owner_clears_pair_compilation_and_shape_history():
    owner = Runtime()
    runtime = QwenStream(owner, None)
    pair = QwenPair(runtime)
    runtime.pair_runtime = pair
    pair.compiled = object()
    pair.warmed.add(('shape',))
    pair.base_key = 'reference'
    runtime.clear()
    assert pair.compiled is None and not pair.warmed and pair.base_key is None
    assert runtime.pair_runtime is None
