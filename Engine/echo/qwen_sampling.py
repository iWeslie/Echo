"""Seeded main-codebook sampling without process-global random state.

Keep all sixteen codebooks and the existing reference/repetition policy. A
moderate first-codebook temperature restores alternatives to an argmax-only
prosodic path. The residual predictor retains its original 0.9 temperature.
"""


def first_codebook(mx, logits, generated, suppress, key):
    values = logits[:, -1, :]
    values = mx.put_along_axis(values, mx.array(suppress, mx.int32)[None, :],
                               mx.array(-float('inf'), values.dtype), axis=-1)
    if generated:
        ids = mx.array(list(set(generated[-64:])), mx.int32)
        selected = mx.take(values, ids, axis=-1)
        penalty = mx.where(selected < 0, selected * 1.5, selected / 1.5)
        values = mx.put_along_axis(values, ids[None, :], penalty, axis=-1)
    values = values / .5
    mask = mx.argpartition(-values, kth=49, axis=-1)[..., 50:]
    values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
    pair = mx.random.split(key)
    return mx.random.categorical(values, key=pair[1])[:, None], pair[0]
