from types import SimpleNamespace

import numpy as np

from voicedock.qwen_sampling import first_codebook


def core(observed):
    def put(value, indices, replacement, axis):
        result = value.copy()
        np.put_along_axis(result, indices, replacement, axis)
        return result

    def sample(logits, key):
        observed.append((logits.copy(), key))
        probabilities = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
        probabilities /= probabilities.sum(axis=-1, keepdims=True)
        return np.array([np.random.default_rng(int(key)).choice(logits.shape[-1], p=probabilities[0])])

    return SimpleNamespace(
        array=np.array, int32=np.int32, take=np.take, where=np.where,
        argpartition=np.argpartition, put_along_axis=put,
        random=SimpleNamespace(split=lambda key: np.array([key + 1, key + 2]),
                               categorical=sample),
    )


def test_main_sampler_keeps_eos_eligible_and_bounds_top_k_without_mutating_logits():
    observed = []
    original = np.linspace(-1, 1, 128, dtype=np.float32).reshape(1, 1, 128)
    snapshot = original.copy()
    tokens, key = first_codebook(core(observed), original, [100, 100], [127, 126], 21)
    logits, sample_key = observed[0]
    assert key == 22 and sample_key == 23
    assert np.isfinite(logits).sum() == 50
    assert np.isneginf(logits[0, [127, 126]]).all()
    assert np.isfinite(logits[0, 125])  # An eligible EOS is not suppressed.
    assert tokens.shape == (1, 1) and int(tokens[0, 0]) not in (127, 126)
    assert np.array_equal(original, snapshot)
    assert np.isclose(logits[0, 100], original[0, 0, 100] / 1.5 / .5)


def test_equal_seed_repeats_but_different_seeds_are_not_an_argmax_only_path():
    observed = []
    api = core(observed)
    logits = np.zeros((1, 1, 128), dtype=np.float32)
    a = first_codebook(api, logits, [], [127], 91)
    b = first_codebook(api, logits, [], [127], 91)
    assert np.array_equal(a[0], b[0]) and a[1] == b[1]
    assert len({int(first_codebook(api, logits, [], [127], seed)[0][0, 0])
                for seed in range(16)}) > 1
