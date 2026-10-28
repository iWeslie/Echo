import numpy as np
from voicedock.qwen_codec import overlap_add, compile_streaming_wave


def test_overlap_add_matches_whole_transpose_convolution_for_arbitrary_packet_sizes():
    rng = np.random.default_rng(32)
    inputs, kernel = rng.normal(size=15), rng.normal(size=6)
    stride, bias = 3, np.array([.7])
    def convolution(x):
        result = np.zeros(len(x)*stride+3)
        for i, value in enumerate(x): result[i*stride:i*stride+6] += value*kernel
        return (result+bias)[None, :, None]
    expected = convolution(inputs)[:, :-3, :]
    for sizes in ([1]*15, [3]*5, [1, 2, 3, 2, 1, 3, 3]):
        offset, tail, chunks = 0, None, []
        for size in sizes:
            y = convolution(inputs[offset:offset+size])
            if tail is not None: y = overlap_add(np, y, tail, bias)
            tail = y[:, -3:, :]
            chunks.append(y[:, :-3, :])
            offset += size
        np.testing.assert_allclose(np.concatenate(chunks, axis=1), expected, rtol=1e-12, atol=1e-12)


def test_compiled_convolution_restores_explicit_state_across_cancel_and_reset(monkeypatch):
    import gc
    import sys
    import types
    import weakref

    traced = []
    def compile(function):
        def run(hidden, buffers):
            traced.append(hidden.shape[1])
            return function(hidden, buffers)
        return run
    core = types.ModuleType('mlx.core')
    core.compile, core.transpose, core.clip = compile, np.transpose, np.clip
    package = types.ModuleType('mlx'); package.core = core
    monkeypatch.setitem(sys.modules, 'mlx', package)
    monkeypatch.setitem(sys.modules, 'mlx.core', core)

    class Buffer:
        def __init__(self): self._buffer = None
        def step(self, value):
            result = value + (0 if self._buffer is None else self._buffer)
            self._buffer = value[:, -1:, :] * .1
            return result
    class Decoder:
        def __init__(self):
            self.pre_conv = Buffer()
            self.decoder = [Buffer(), lambda x: x, Buffer()]
            self.quantizer = types.SimpleNamespace(decode=lambda x: x)
            self.pre_transformer = lambda x, cache: x
            self.upsample = []
            self._transformer_cache = None
            self.original_calls = 0
        def named_modules(self):
            return [('pre_conv', self.pre_conv), ('decoder.0', self.decoder[0]),
                    ('decoder.2', self.decoder[2])]
        def reset(self):
            self._transformer_cache = None
            for _, module in self.named_modules(): module._buffer = None
        def streaming_step(self, codes):
            self.original_calls += 1
            self._transformer_cache = []
            value = self.pre_conv.step(np.transpose(codes, (0, 2, 1)))
            value = self.decoder[0].step(value)
            value = self.decoder[2].step(value)
            return np.clip(np.transpose(value, (0, 2, 1)), -1., 1.)

    baseline, optimized = Decoder(), Decoder()
    compile_streaming_wave(optimized)
    rng = np.random.default_rng(15)
    for packets in ((4, 1, 2, 3), (4, 1), (4, 3, 2, 1)):
        baseline.reset(); optimized.reset()
        for count in packets:
            codes = rng.uniform(-.5, .5, size=(1, 1, count))
            np.testing.assert_array_equal(
                baseline.streaming_step(codes), optimized.streaming_step(codes))
    assert traced == [1, 2, 3, 1, 3, 2, 1]
    assert optimized.original_calls == 3  # Reference prefill bypasses compilation.
    reference = weakref.ref(optimized)
    del optimized
    gc.collect()
    assert reference() is None
