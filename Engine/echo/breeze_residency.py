"""Release an idle preview text encoder on the serial Metal owner.

Prepared audio conditions are already evaluated. Replacing only the encoder's
parameters with lazy reads of the same checkpoint releases its 1.2 GiB while
those conditions play. A new, unprepared text evaluates the original weights
normally. Open-ended language-model streams never request this preview policy.
"""
import gc
from pathlib import Path


def defer_text_encoder(model):
    if getattr(model, '_vd_text_encoder_deferred', False):
        return False
    path = getattr(model, '_vd_checkpoint_path', None)
    if path is None or not hasattr(model, 'text_encoder'):
        return False
    import mlx.core as mx
    from mlx.utils import tree_flatten
    from mlx_audio.utils import load_weights
    previous = dict(tree_flatten(model.text_encoder.parameters()))
    replaced = False
    try:
        # mx.load creates lazy source reads, not another evaluated GPU copy.
        weights = load_weights(Path(path))
        pending = {name.removeprefix('text_encoder.'): value
                   for name, value in weights.items()
                   if name.startswith('text_encoder.')
                   and not name.endswith('.initialized') and 'rotary_emb.inv_freq' not in name}
        if (set(pending) != set(previous) or any(pending[name].shape != value.shape
                or pending[name].dtype != value.dtype for name, value in previous.items())):
            return False
        replaced = True
        model.text_encoder.load_weights(list(pending.items()), strict=True)
    except (OSError, ValueError, KeyError, RuntimeError):
        if replaced:
            model.text_encoder.load_weights(list(previous.items()), strict=True)
        return False  # Optional residency tuning must never discard speech.
    # Release old references before clearing the allocator, after all context
    # work is evaluated. This is never run between PCM packets.
    del previous, weights, pending
    gc.collect()
    mx.clear_cache()
    model._vd_text_encoder_deferred = True
    return True
