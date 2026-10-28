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


def test_tiled_prefill_preserves_every_token_and_masks_the_cached_prefix():
    owner = Owner()
    cache = [SimpleNamespace(offset=17, state=())]
    seen = []
    def model(emb, cache, mask):
        offset, length = cache[0].offset, emb.shape[1]
        assert mask.shape == (length, offset+length)
        assert np.isfinite(mask[0, :offset+1]).all()
        assert np.isneginf(mask[0, offset+1:]).all()
        cache[0].offset += length
        seen.append(emb.copy())
        return emb
    owner.talker = SimpleNamespace(model=model, codec_head=lambda h: h)
    evaluated = []
    runtime = QwenStream(owner, SimpleNamespace(arange=np.arange, where=np.where, eval=lambda *a: evaluated.append(True)))
    for length in (66, 96, 97, 146, 257):
        cache[0].offset = 17
        seen.clear()
        evaluated.clear()
        source = np.arange(length*4, dtype=np.float32).reshape(1, length, 4)
        logits, hidden = runtime._prefill(source, cache)
        np.testing.assert_array_equal(np.concatenate(seen, axis=1), source)
        np.testing.assert_array_equal(hidden, source[:, -1:, :])
        assert logits is hidden and cache[0].offset == 17 + length
        assert max(part.shape[1] for part in seen) <= 64
        if length == 66:
            assert [part.shape[1] for part in seen] == [2, 64]
            assert not evaluated, 'Tiny overflow must not add an intermediate GPU wait'
        if length >= 97:
            assert evaluated, 'Bulk prefill must still flush bounded working graphs'


def first_frame_runtime(monkeypatch, eos_first=False, decoder_failure=False):
    events = []

    class Raw:
        def streaming_step(self, codes):
            events.append(('decode', codes.shape))
            assert np.all(codes < 8), 'Never gather an EOS token from the audio codebook'
            if decoder_failure:
                raise ValueError('decoder failed')
            return np.ones((1, 1, 1920), dtype=np.float32)

        def reset_streaming_state(self):
            events.append(('reset',))

    class Talker:
        text_projection = staticmethod(lambda value: value)

        def get_input_embeddings(self):
            return lambda ids: np.zeros((*ids.shape, 4), dtype=np.float32)

        get_text_embeddings = get_input_embeddings

        def make_cache(self):
            return []

        def __call__(self, emb, cache):
            return np.zeros((1, 1, 128)), np.zeros((1, 1, 4))

    owner = Owner()
    owner.talker = Talker()
    owner.sample_rate = 24000
    owner.tokenizer = SimpleNamespace(encode=lambda text: list(range(20)))
    owner.config = SimpleNamespace(talker_config=SimpleNamespace(
        codec_pad_id=0, codec_eos_token_id=99, vocab_size=2048))
    owner.speech_tokenizer = SimpleNamespace(decoder=Raw())
    calls = []

    def sample(*args, **kwargs):
        calls.append(True)
        return np.array([[99 if eos_first or len(calls) > 1 else 1]])

    owner._sample_token = sample
    monkeypatch.setattr('voicedock.qwen_sampling.first_codebook',
        lambda mx, logits, generated, suppress, key: (sample(logits), key))
    core = SimpleNamespace(array=np.array, concatenate=np.concatenate,
        where=np.where, zeros_like=np.zeros_like,
        eval=lambda *args: events.append(('eval', len(args))),
        random=SimpleNamespace(key=lambda seed: np.array(seed)), uint16=np.uint16)
    runtime = QwenStream(owner, core)
    runtime.reference = {name: np.zeros((1, 1, 4))
                         for name in ('text', 'eos', 'pad', 'codec', 'prefix')}
    runtime.prepare = lambda *args: None
    runtime._restore_decoder = lambda decoder: None
    runtime._residual = lambda: lambda h, first, key: (
        np.full((1, 16), int(first[0, 0]), dtype=np.int32), np.zeros((1, 1, 4)), key)
    return owner, runtime, events


def test_first_packet_uses_one_gpu_wait_and_is_not_emitted_twice(monkeypatch):
    owner, runtime, events = first_frame_runtime(monkeypatch)
    packets = list(runtime.generate('测试', 'reference.wav', '参考', 'Chinese'))
    assert len(packets) == 1 and packets[0].audio.size == 1920
    assert events[:2] == [('decode', (1, 16, 1)), ('eval', 5)]
    assert events[-1] == ('reset',)
    assert runtime.codes_digest
    assert runtime.timings['first_pipeline_ms'] > 0


def test_first_eos_never_publishes_the_speculatively_decoded_frame(monkeypatch):
    owner, runtime, events = first_frame_runtime(monkeypatch, eos_first=True)
    assert list(runtime.generate('测试', 'reference.wav', '参考', 'Chinese')) == []
    assert events[-1] == ('reset',)
    assert runtime.codes_digest is None


def test_cancelling_after_first_packet_releases_streaming_state(monkeypatch):
    owner, runtime, events = first_frame_runtime(monkeypatch)
    stream = runtime.generate('测试', 'reference.wav', '参考', 'Chinese')
    assert next(stream).audio.size == 1920
    stream.close()
    assert events[-1] == ('reset',)


def test_first_decode_failure_releases_streaming_state(monkeypatch):
    import pytest
    owner, runtime, events = first_frame_runtime(monkeypatch, decoder_failure=True)
    with pytest.raises(ValueError, match='decoder failed'):
        list(runtime.generate('测试', 'reference.wav', '参考', 'Chinese'))
    assert events[-1] == ('reset',)


def prompt_planner_runtime(bytes_per_tensor=16):
    owner = Owner()
    runtime = QwenStream(owner, SimpleNamespace(contiguous=lambda value: value, eval=lambda *a: None,
        arange=np.arange, take=lambda value, indices, axis: value))
    runtime.prepare = lambda *args: None
    runtime.prefix_states = [True]
    value = SimpleNamespace(nbytes=bytes_per_tensor, shape=(1,))
    runtime._prompt = lambda text: (np.zeros((1, 4, 4)), [SimpleNamespace(state=(value, value), keys=value, values=value)])
    calls = []
    runtime._prefill = lambda emb, cache: (calls.append(True) or value, value)
    return owner, runtime, calls


def test_text_planning_is_reused_but_never_generates_or_decodes_speech():
    owner, runtime, calls = prompt_planner_runtime()
    # Owner intentionally has no sampler, residual predictor or decoder.
    assert runtime.prepare_prompt('同一句话', 'ref', '参考', 'Chinese')
    assert runtime.prepare_prompt('同一句话', 'ref', '参考', 'Chinese')
    assert len(calls) == 1 and len(runtime.prompt_cache) == 1
    assert runtime.prompt_bytes == 64
    runtime.clear()
    assert not runtime.prompt_cache and runtime.prompt_bytes == 0


def test_text_planning_retains_at_most_sixteen_entries_and_uses_lru():
    owner, runtime, calls = prompt_planner_runtime()
    for index in range(16):
        runtime.prepare_prompt(str(index), 'ref', '参考', 'Chinese')
    first = runtime._prompt_key('0', 'Chinese')
    second = runtime._prompt_key('1', 'Chinese')
    runtime.prepare_prompt('0', 'ref', '参考', 'Chinese')
    runtime.prepare_prompt('16', 'ref', '参考', 'Chinese')
    assert len(runtime.prompt_cache) == 16
    assert first in runtime.prompt_cache and second not in runtime.prompt_cache


def test_text_planning_enforces_its_byte_bound_and_rejects_oversized_entries():
    owner, runtime, calls = prompt_planner_runtime(10*1048576)
    for text in ('第一句', '第二句', '第三句'):
        assert runtime.prepare_prompt(text, 'ref', '参考', 'Chinese')
    assert len(runtime.prompt_cache) == 2 and runtime.prompt_bytes == 80*1048576
    owner, runtime, calls = prompt_planner_runtime(25*1048576)
    assert not runtime.prepare_prompt('超大内容', 'ref', '参考', 'Chinese')
    assert not runtime.prompt_cache and runtime.prompt_bytes == 0


def test_live_input_preempts_queued_background_preparation_before_loading(monkeypatch):
    import sys
    import threading
    import pytest
    from voicedock.models import Models
    core = SimpleNamespace()
    monkeypatch.setitem(sys.modules, 'mlx.core', core)
    models = Models()
    monkeypatch.setattr(models, 'load', lambda *a: pytest.fail('Live input must precede background model loading'))
    cancelled = threading.Event()
    cancelled.set()
    assert models.prepare_tts('ref.wav', '参考', prompts=['试听'], cancelled=cancelled) == dict(prepared=False, deferred=True)


def test_preview_larger_than_cache_preserves_the_first_reply_not_the_last(monkeypatch):
    import sys
    from voicedock.models import Models
    # Real bounded prompt LRU, with room for only two of the three plans.
    owner, runtime, calls = prompt_planner_runtime(10*1048576)
    runtime.kernels_ready = True
    runtime.reference = {'codes': np.zeros((1, 16, 91))}
    runtime.reference_source = 'memory'
    models = Models()
    models.loaded[models.active_tts] = owner
    monkeypatch.setitem(sys.modules, 'mlx.core', SimpleNamespace())
    monkeypatch.setattr(models, 'load', lambda *_: None)
    monkeypatch.setattr(models, '_tts_runtime', lambda *_: runtime)
    result = models.prepare_tts('ref.wav', '参考', prompts=['第一句。', '第二句。', '第三句。'])
    assert result['prepared'] and len(calls) == 3
    assert runtime._prompt_key('第一句。', 'Chinese') in runtime.prompt_cache
    assert runtime._prompt_key('第三句。', 'Chinese') not in runtime.prompt_cache
    assert runtime.prompt_bytes <= 96*1048576


def test_reusable_kv_capacity_does_not_mutate_saved_context_or_expose_old_tail():
    class KV:
        keys = values = None
        offset = 0
        @property
        def state(self):
            return self.keys[..., :self.offset, :], self.values[..., :self.offset, :]
        @state.setter
        def state(self, values):
            self.keys, self.values = values
            self.offset = self.keys.shape[2]
    owner = Owner()
    owner.talker = SimpleNamespace(make_cache=lambda: [KV()])
    def update(old, values, start, axes):
        result = old.copy()
        result[..., :values.shape[2], :] = values
        return result
    runtime = QwenStream(owner, SimpleNamespace(array=np.array, int32=np.int32,
        slice_update=update, eval=lambda *a: None))
    keys = np.ones((1, 2, 3, 4), dtype=np.float32)
    values = keys * 2
    runtime.kv_workspace = [(np.full((1, 2, 128, 4), -99, dtype=np.float32),
                             np.full((1, 2, 128, 4), -99, dtype=np.float32))]
    cache = runtime._cache_from_states([(keys, values)], reserve=1)
    assert runtime.workspace_reused and runtime.kv_workspace is None
    assert cache[0].keys.shape[2] == 128 and cache[0].offset == 3
    np.testing.assert_array_equal(cache[0].state[0], keys)
    np.testing.assert_array_equal(cache[0].state[1], values)
    np.testing.assert_array_equal(keys, np.ones_like(keys))
    assert (cache[0].keys[..., 3:, :] == -99).all()
    runtime.keep_workspace(cache)
    assert runtime.workspace_bytes == 8192
    runtime.clear()
    assert runtime.kv_workspace is None and runtime.workspace_bytes == 0


def test_large_lazy_kv_buffers_are_not_retained_or_evaluated_for_reuse():
    owner = Owner()
    runtime = QwenStream(owner, SimpleNamespace(eval=lambda *a: (_ for _ in ()).throw(AssertionError('Do not drain oversized workspace'))))
    value = SimpleNamespace(nbytes=33*1048576)
    runtime.keep_workspace([SimpleNamespace(keys=value, values=value)])
    assert runtime.kv_workspace is None and runtime.workspace_bytes == 0


def test_optional_workspace_failure_does_not_fail_completed_speech():
    owner = Owner()
    def fail(*args): raise RuntimeError('memory pressure')
    runtime = QwenStream(owner, SimpleNamespace(eval=fail))
    runtime.keep_workspace([SimpleNamespace(keys=np.ones(4), values=np.ones(4))])
    assert runtime.kv_workspace is None and runtime.workspace_bytes == 0
