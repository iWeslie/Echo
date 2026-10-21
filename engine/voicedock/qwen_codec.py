"""Correct overlap-add for the pinned Qwen speech decoder.

Adapted from mlx-audio's DecoderBlockUpsample (Copyright 2025 Prince Canuma
and contributors, MIT). ConvTranspose adds bias to both the current block and
its stored tail. An overlapping sample must receive that bias exactly once.
"""


def overlap_add(mx, current, previous, bias):
    length = previous.shape[1]
    overlap = current[:, :length, :] + previous
    if bias is not None:
        overlap = overlap - bias
    return mx.concatenate([overlap, current[:, length:, :]], axis=1)


def repair_streaming_upsamples(decoder):
    import mlx.core as mx
    import mlx.nn as nn

    class Upsample(nn.Module):
        def __init__(self, original):
            super().__init__()
            self.conv = original.conv
            self.trim_right = original.trim_right
            self._overflow = None

        def __call__(self, x):
            y = self.conv(x)
            return y[:, :-self.trim_right, :] if self.trim_right else y

        def step(self, x):
            y = self.conv(x)
            if self._overflow is not None:
                y = overlap_add(mx, y, self._overflow, self.conv.get("bias"))
            if self.trim_right:
                self._overflow = y[:, -self.trim_right:, :]
                y = y[:, :-self.trim_right, :]
            return y

        def reset_state(self):
            self._overflow = None

    for block in decoder.decoder[1:-2]:
        block.block[1] = Upsample(block.block[1])


def compile_streaming_wave(decoder):
    """Fuse the stateless arithmetic around explicit convolution buffers.

    Attention and its growing KV positions keep their original arithmetic.
    Only the three bounded live packet shapes are compiled. Reference prefill
    keeps the original path, and reset still clears every buffer normally.
    Weak references avoid retaining a discarded model through its callable.
    """
    import weakref
    from types import MethodType
    import mlx.core as mx

    original = type(decoder).streaming_step
    owner = weakref.ref(decoder)
    compiled, slots = None, []

    def wave(hidden, buffers):
        raw = owner()
        for (module, field), value in zip(slots, buffers):
            setattr(module(), field, value)
        for layers in raw.upsample:
            hidden = layers[0](hidden)
            hidden = layers[1].step(hidden)
        value = raw.decoder[0].step(hidden)
        for block in raw.decoder[1:-2]:
            value = block.step(value)
        value = raw.decoder[-2](value)
        value = raw.decoder[-1].step(value)
        return mx.clip(mx.transpose(value, (0, 2, 1)), -1., 1.), tuple(
            getattr(module(), field) for module, field in slots)

    def streaming_step(raw, codes):
        nonlocal compiled
        if raw._transformer_cache is None or not 1 <= codes.shape[-1] <= 3:
            return original(raw, codes)
        if compiled is None:
            slots.extend((weakref.ref(module), field)
                for name, module in raw.named_modules()
                if name.startswith(('upsample.', 'decoder.'))
                for field in ('_buffer', '_overflow')
                if getattr(module, field, None) is not None)
            if not slots:
                return original(raw, codes)
            compiled = mx.compile(wave)
        buffers = tuple(getattr(module(), field) for module, field in slots)
        if any(value is None for value in buffers):
            return original(raw, codes)
        hidden = mx.transpose(raw.quantizer.decode(codes), (0, 2, 1))
        hidden = raw.pre_conv.step(hidden)
        hidden = raw.pre_transformer(hidden, cache=raw._transformer_cache)
        result, values = compiled(hidden, buffers)
        for (module, field), value in zip(slots, values):
            setattr(module(), field, value)
        return result

    decoder.streaming_step = MethodType(streaming_step, decoder)
