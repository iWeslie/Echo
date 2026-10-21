import numpy as np
from voicedock.qwen_codec import overlap_add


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
