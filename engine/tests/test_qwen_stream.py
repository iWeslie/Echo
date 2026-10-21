from types import SimpleNamespace
import numpy as np

from voicedock.qwen_stream import QwenStream


class Owner:
    pass


class Cache:
    def __init__(self):
        self.state = (np.ones((1, 1, 3, 2)), np.ones((1, 1, 3, 2))*2)


class Decoder:
    def __init__(self):
        self.conv = SimpleNamespace(_buffer=np.arange(5), _overflow=np.arange(3))
        self._transformer_cache = [Cache()]
        self.pre_transformer = SimpleNamespace(make_cache=lambda: [Cache()])

    def named_modules(self):
        return [('conv', self.conv)]

    def reset_streaming_state(self):
        self.conv._buffer = self.conv._overflow = None
        self._transformer_cache = None


def test_decoder_reference_snapshots_are_immutable_and_reusable():
    owner, decoder = Owner(), Decoder()
    runtime = QwenStream(owner, SimpleNamespace(array=np.array, eval=lambda *a: None))
    snapshot = runtime._snapshot_decoder(decoder)
    runtime.reference = {'decoder': snapshot}
    decoder.conv._buffer[:] = -1
    decoder._transformer_cache[0].state[0][:] = -1
    runtime._restore_decoder(decoder)
    np.testing.assert_array_equal(decoder.conv._buffer, np.arange(5))
    np.testing.assert_array_equal(decoder._transformer_cache[0].state[0], np.ones((1, 1, 3, 2)))
    decoder.conv._overflow[:] = -2
    decoder._transformer_cache[0].state[1][:] = -2
    runtime._restore_decoder(decoder)
    np.testing.assert_array_equal(decoder.conv._overflow, np.arange(3))
    np.testing.assert_array_equal(decoder._transformer_cache[0].state[1], np.ones((1, 1, 3, 2))*2)


def test_model_unload_releases_the_reference_and_compiled_weights(monkeypatch):
    import sys
    from voicedock.models import Models
    core = SimpleNamespace(clear_cache=lambda: None)
    monkeypatch.setitem(sys.modules, 'mlx', SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules, 'mlx.core', core)
    models = Models()
    owner = Owner()
    runtime = QwenStream(owner, None)
    runtime.reference = {'codes': np.ones(3)}
    runtime.compiled = object()
    models.loaded['tts-quality'] = owner
    models.tts_streams['tts-quality'] = runtime
    models.unload('tts-quality')
    assert 'tts-quality' not in models.loaded
    assert not models.tts_streams
    assert runtime.reference is None and runtime.compiled is None
