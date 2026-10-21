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
