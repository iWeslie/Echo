import sys
from types import SimpleNamespace, ModuleType
import numpy as np
import pytest
from echo.asr_acceleration import DecodePacing, VerifiedStreamingModel, ExactConvStemCache


class Cache:
    max_seq_len = None
    def __init__(self):
        self.offset = 0
        self.keys = [np.empty((1, 1, 0, 1), dtype=np.int32)]
        self.values = [self.keys[0].copy()]
    def fork(self):
        result = Cache(); result.offset = self.offset
        result.keys = list(self.keys); result.values = list(self.values)
        return result


class Target:
    def __init__(self): self.normal_steps = 0; self.bulk = 0
    def evaluate(self, ids, cache):
        logits = []
        for token in ids[0]:
            value = np.array([[[[token]]]])
            cache.keys[0] = np.concatenate([cache.keys[0], value], axis=2)
            cache.values[0] = cache.keys[0].copy(); cache.offset += 1
            next_token = {100: 4, 4: 2, 2: 5, 5: 1, 7: 8, 8: 9}.get(int(token), 4)
            row = np.full(12, -10.); row[next_token] = 10.; logits.append(row)
        return np.array([logits])
    def prefill(self, input_ids, audio_features, position_ids, cache):
        return self.evaluate(input_ids, cache)[:, -1:, :]
    def prefill_tail(self, input_ids, audio_features, position_ids, cache, *, output_tail):
        self.bulk += 1
        assert position_ids.shape[2] == input_ids.shape[1]
        return self.evaluate(input_ids, cache)[:, -output_tail:, :]
    def step(self, input_ids, position_ids, cache, **kwargs):
        self.normal_steps += 1
        return self.evaluate(input_ids, cache)


class State:
    _window_chunk_id = 0
    unfixed_chunk_num = 2


@pytest.fixture
def metal(monkeypatch):
    core = SimpleNamespace(
        array=np.array, arange=np.arange, stack=np.stack, concatenate=np.concatenate,
        eval=lambda *args: None, where=np.where)
    parent = sys.modules.get('mlx')
    if parent is None:
        parent = ModuleType('mlx')
        monkeypatch.setitem(sys.modules, 'mlx', parent)
    monkeypatch.setattr(parent, 'core', core, raising=False)
    monkeypatch.setitem(sys.modules, 'mlx.core', core)


def positions(offset, count=1):
    row = np.arange(offset, offset + count)[None, :]
    return np.stack([row] * 3, axis=1)


@pytest.mark.parametrize('draft,verified', [([4, 2, 5], 3), ([4, 7, 8], 1), ([7, 8], 0), ([], 0), ([4], 0)])
def test_replay_never_commits_an_unverified_token_or_future_kv(metal, draft, verified):
    state = State(); state._window_raw_ids = draft
    target, cache = Target(), Cache()
    model = VerifiedStreamingModel(target, state)
    logits = model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    assert cache.offset == 2
    output = []
    for _ in range(10):
        token = int(logits.argmax())
        if token == 1: break
        output.append(token)
        logits = model.step(np.array([[token]]), positions(cache.offset), cache, validate_input_ids=False)
    assert output == [4, 2, 5]
    assert cache.keys[0].reshape(-1).tolist() == [99, 100, 4, 2, 5]
    assert model.verified == verified
    model.clear_replay()
    assert model._prepared is None and model._logits is None


def test_preallocated_cache_bypasses_replay_instead_of_modifying_shared_buffers(metal):
    state = State(); state._window_raw_ids = [4, 2, 5]
    target, cache = Target(), Cache(); cache.max_seq_len = 256
    model = VerifiedStreamingModel(target, state)
    model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    assert target.bulk == 0 and cache.offset == 2


def test_a_new_prefill_cannot_reuse_an_older_cache(metal):
    state = State(); state._window_raw_ids = [4, 2, 5]
    target = Target(); model = VerifiedStreamingModel(target, state)
    old, new = Cache(), Cache()
    for cache in [old, new]: model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    model.step(np.array([[4]]), positions(old.offset), old)
    assert target.normal_steps == 1 and old.offset == 3 and new.offset == 2


def test_pacing_returns_to_fast_updates_after_a_slow_boundary():
    pacing = DecodePacing()
    assert pacing.chunk_samples == 5120
    pacing.observe(1200)
    assert pacing.chunk_samples == 7680
    for _ in range(8): pacing.observe(100)
    assert pacing.chunk_samples == 5120
    for _ in range(8): pacing.observe(900)
    assert pacing.chunk_samples == 10240
    for _ in range(12): pacing.observe(100)
    assert pacing.chunk_samples == 5120


def test_one_slow_window_cannot_keep_fast_following_audio_on_large_batches():
    pacing = DecodePacing()
    for _ in range(8): pacing.observe(900)
    assert pacing.chunk_samples == 10240
    pacing.observe(100); pacing.observe(100)
    assert pacing.chunk_samples == 5120


def test_optional_accelerator_failure_preserves_the_original_cache_and_recovers(metal):
    state = State(); state._window_raw_ids = [4, 2, 5]
    target, cache = Target(), Cache()
    def fail_after_mutation(input_ids, audio_features, position_ids, fork, **kwargs):
        target.evaluate(input_ids, fork)
        raise RuntimeError('optional fused kernel unavailable')
    target.prefill_tail = fail_after_mutation
    model = VerifiedStreamingModel(target, state)
    logits = model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    assert int(logits.argmax()) == 4 and cache.offset == 2
    assert cache.keys[0].reshape(-1).tolist() == [99, 100]
    assert model.fallbacks == 1 and model.disabled
    other = Cache(); model.prefill(np.array([[99, 100]]), None, positions(0, 2), other)
    assert other.offset == 2 and model.fallbacks == 1


def test_normal_model_failure_is_not_retried_after_mutating_its_cache(metal):
    state = State(); state._window_raw_ids = []
    target, cache = Target(), Cache(); calls = []
    def fail(input_ids, audio_features, position_ids, active):
        calls.append(True); target.evaluate(input_ids, active)
        raise RuntimeError('ordinary model failure')
    target.prefill = fail
    model = VerifiedStreamingModel(target, state)
    with pytest.raises(RuntimeError, match='ordinary model failure'):
        model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    assert calls == [True] and cache.offset == 2 and model.fallbacks == 0


def test_live_publication_contains_only_actual_greedy_tokens_not_replay_guesses(metal,monkeypatch):
    monkeypatch.setitem(sys.modules,'mlx_qwen3_asr.streaming',SimpleNamespace(
        _rollback_prefix_ids=lambda *args: [],
        parse_asr_output=lambda text,**kwargs: ('Chinese',text),
        _join_texts=lambda first,second,language: first+second))
    state = State(); state._window_raw_ids = [4, 7, 8]
    state._tokenizer = SimpleNamespace(decode=lambda ids: ''.join({4:'新',2:'语',5:'音',7:'错',8:'误'}[i] for i in ids))
    state.committed_text = '前文。'; state.text = '前文。旧'
    state._window_language = state.language = 'Chinese'
    target, cache = Target(), Cache(); model = VerifiedStreamingModel(target, state)
    published = []; model.on_partial = lambda *args: published.append(args)
    logits = model.prefill(np.array([[99,100]]),None,positions(0,2),cache)
    while (token := int(logits.argmax())) != 1:
        logits = model.step(np.array([[token]]),positions(cache.offset),cache)
    assert [text for text,stable in published] == ['前文。新','前文。新语','前文。新语音']
    assert all(stable == 3 for text,stable in published)
    assert model.verified == 1 and model.mismatches == 1


@pytest.mark.parametrize('revised',[False,True])
def test_new_window_verifies_carried_audio_without_forcing_previous_text(metal,monkeypatch,revised):
    monkeypatch.setitem(sys.modules,'mlx_qwen3_asr.streaming',SimpleNamespace(_rollback_prefix_ids=lambda *args:[100]))
    class CarryTarget(Target):
        def evaluate(self,ids,cache):
            rows=[]
            for token in ids[0]:
                value=np.array([[[[token]]]])
                cache.keys[0]=np.concatenate([cache.keys[0],value],axis=2)
                cache.values[0]=cache.keys[0].copy();cache.offset+=1
                following=(4 if token==100 else (80 if revised else 70) if token==101
                    else int(token)+1 if 4<=token<20 or 70<=token<75 else 1)
                row=np.full(128,-10.);row[following]=10.;rows.append(row)
            return np.array([rows])
    state=State();state._window_chunk_id=3;state.unfixed_token_num=4
    state._commit_extra_rollback=32;state._tokenizer=SimpleNamespace(decode=lambda ids:'word')
    state._window_raw_ids=[100]+list(range(4,21))+list(range(70,76))
    target,old=CarryTarget(),Cache();model=VerifiedStreamingModel(target,state)
    def generate(ids,cache):
        logits=model.prefill(np.array([ids]),None,positions(0,len(ids)),cache);result=[]
        while (token:=int(logits.argmax()))!=1:
            result.append(token);logits=model.step(np.array([[token]]),positions(cache.offset),cache)
        return result
    assert generate([99,100],old)==list(range(4,21))
    state._window_chunk_id=0;state._window_raw_ids=[];state._commit_extra_rollback=0
    new=Cache();expected=[80] if revised else list(range(70,76))
    assert generate([99,101],new)==expected
    assert model.carry_prefills==1 and model.carry_verified==(0 if revised else 6)
    assert new.keys[0].reshape(-1).tolist()==[99,101]+expected


def test_carried_suffix_allows_changed_boundary_punctuation_but_requires_exact_body():
    pieces={1:'前',2:'文',3:'，',4:'后',5:'面',6:'。',7:'错'}
    tokenizer=SimpleNamespace(decode=lambda ids:''.join(pieces[i] for i in ids))
    assert VerifiedStreamingModel.retained_suffix([1,2,3,4,5],[1,2,6],tokenizer)==[4,5]
    assert VerifiedStreamingModel.retained_suffix([1,2,3,4,5],[1,7],tokenizer)==[]


def test_carried_suffix_can_follow_an_earlier_correction_using_a_unique_exact_anchor():
    tokenizer=SimpleNamespace(decode=lambda ids:'文字')
    assert VerifiedStreamingModel.retained_suffix(list(range(1,11)),[1,99,3,4,5,6,7],tokenizer)==[8,9,10]


def test_ambiguous_carried_suffix_anchor_cannot_guess_a_location():
    tokenizer=SimpleNamespace(decode=lambda ids:'文字')
    assert VerifiedStreamingModel.retained_suffix([1,2,3,4,1,2,3,4,9,10],[99,1,2,3,4],tokenizer)==[]


def test_conv_cache_requires_identical_content_shape_and_precision_and_is_bounded(metal):
    calls = []
    class Stem:
        def _apply_conv_stem(self, x):
            calls.append(x.copy()); return x[:,::2,::2,:]*7
    stem = Stem(); cache = ExactConvStemCache(stem)
    a = np.arange(2*4*8,dtype=np.float16).reshape(2,4,8,1)
    expected = stem._apply_conv_stem(a); calls.clear()
    np.testing.assert_array_equal(cache._apply_conv_stem(a),expected)
    np.testing.assert_array_equal(cache._apply_conv_stem(a),expected)
    assert len(calls)==1 and cache.hits==2 and cache.misses==2
    b=a.copy(); b[1,1,1,0]+=1
    np.testing.assert_array_equal(cache._apply_conv_stem(b),b[:,::2,::2,:]*7)
    assert calls[-1].shape[0]==1 and cache.hits==3
    cache._apply_conv_stem(a.astype(np.float32))
    assert calls[-1].dtype==np.float32 and calls[-1].shape[0]==2
    for value in range(40): cache._apply_conv_stem(np.full((1,4,4,1),value,dtype=np.float16))
    assert len(cache.entries)==cache.MAX_CHUNKS


@pytest.mark.parametrize('precision', ['float32','float16'])
def test_cached_encoder_preserves_padding_attention_and_changed_mel_normalization(precision):
    import mlx.core as mx
    from mlx_qwen3_asr.config import AudioEncoderConfig
    from mlx_qwen3_asr.encoder import AudioEncoder
    mx.random.seed(37)
    encoder=AudioEncoder(AudioEncoderConfig(num_mel_bins=16,encoder_layers=1,
        encoder_attention_heads=2,encoder_ffn_dim=32,d_model=16,output_dim=16,
        downsample_hidden_size=4,max_source_positions=64))
    encoder.set_dtype(getattr(mx,precision))
    cached=ExactConvStemCache(encoder)
    mel=mx.array(np.random.default_rng(37).normal(size=(16,950)).astype(np.float32)).astype(getattr(mx,precision))
    # Below a full chunk, padded tail, several full chunks, and a second
    # attention window all keep upstream semantics. Mutating normalization or
    # a former STFT-edge frame must invalidate its cached convolution input.
    for value in [mel[:,:49],mel[:,:150],mel[:,:250],mel[:,:850],
                  mel[:,:850],mel[:,:850]*.99,mel[:,:950]]:
        original,accelerated=encoder.encode_frames(value),cached.encode_frames(value)
        mx.eval(original,accelerated)
        np.testing.assert_allclose(np.asarray(accelerated),np.asarray(original),
            atol=1e-5 if precision=='float32' else 3e-3,rtol=1e-5 if precision=='float32' else 3e-3)
    assert cached.hits>0 and len(cached.entries)<=cached.MAX_CHUNKS


@pytest.mark.parametrize('prefix',[0,37])
@pytest.mark.parametrize('precision',['float32','float16'])
def test_actual_model_fused_prefill_matches_original_scores_and_cache(prefix,precision):
    import mlx.core as mx
    from mlx_qwen3_asr.config import AudioEncoderConfig,TextDecoderConfig,Qwen3ASRConfig
    from mlx_qwen3_asr.model import Qwen3ASRModel
    from echo.asr_language import BilingualASRModel
    mx.random.seed(17)
    base=Qwen3ASRModel(Qwen3ASRConfig(audio_config=AudioEncoderConfig(
        num_mel_bins=16,encoder_layers=1,encoder_attention_heads=2,encoder_ffn_dim=32,
        d_model=16,output_dim=256,downsample_hidden_size=4,max_source_positions=64),
        text_config=TextDecoderConfig(vocab_size=128,hidden_size=256,intermediate_size=512,
            num_hidden_layers=2,num_attention_heads=2,num_key_value_heads=1,head_dim=128),audio_token_id=7))
    dtype=getattr(mx,precision);base.set_dtype(dtype)
    original=base.create_cache()
    if prefix:
        original.keys=[mx.zeros((1,1,prefix,128),dtype=dtype) for _ in range(2)]
        original.values=list(original.keys);original.offset=prefix
    accelerated=original.fork()
    model=BilingualASRModel.__new__(BilingualASRModel);model._base=base
    model._allowed=[True]*128;model._score_masks={};model._decode_deadline=model._decode_cancelled=None
    ids=mx.array([[1,7,7,3,5]]);pos=mx.array(positions(prefix,5))
    features=mx.random.normal((1,2,256)).astype(dtype)
    expected=base.prefill(ids,features,pos,original)
    actual=model.prefill(ids,features,pos,accelerated)
    mx.eval(expected,actual)
    tolerance=1e-5 if precision=='float32' else 5e-3
    np.testing.assert_allclose(np.asarray(actual),np.asarray(expected),atol=tolerance,rtol=tolerance)
    assert int(mx.argmax(actual))==int(mx.argmax(expected))
    assert accelerated.offset==original.offset==prefix+5
    for first,second in zip(accelerated.keys,original.keys):
        np.testing.assert_allclose(np.asarray(first),np.asarray(second),atol=tolerance,rtol=tolerance)

    # A two-token text continuation at a nonzero offset must match two
    # individual autoregressive steps, even if the second guess is wrong.
    pos = prefix + 5
    pair = mx.array([[9, 5]])
    first = model.step(pair[:, :1], mx.array(positions(pos)), original)
    second = model.step(pair[:, 1:], mx.array(positions(pos + 1)), original)
    fused = model.prefill_tail(pair, None, mx.array(positions(pos, 2)), accelerated, output_tail=2)
    for i, reference in enumerate((first, second)):
        np.testing.assert_allclose(np.asarray(fused[:, i:i+1, :]), np.asarray(reference),
                                   atol=tolerance, rtol=tolerance)
    assert accelerated.offset == original.offset == pos + 2
    for bad in (7, -1, 128):
        with pytest.raises(ValueError):
            model.prefill_tail(mx.array([[9, bad]]), None, mx.array(positions(pos + 2, 2)),
                               accelerated, output_tail=2)
    assert accelerated.offset == pos + 2


@pytest.mark.parametrize('mark,fail,expected_hits', [(5, False, 2), (7, False, 1), (5, True, 1)])
def test_end_mark_is_only_used_when_the_next_token_agrees(metal, mark, fail, expected_hits):
    state = State()
    state._window_raw_ids = [4, mark]
    state._tokenizer = SimpleNamespace(decode=lambda ids: "。" if ids == [mark] else "词")

    class TryMark(Target):
        def prefill_tail(self, *args, **kwargs):
            result = super().prefill_tail(*args, **kwargs)
            if fail and self.bulk == 2:
                raise RuntimeError("fail after writing to fork")
            return result

    base, cache = TryMark(), Cache()
    model = VerifiedStreamingModel(base, state)
    logits = model.prefill(np.array([[99, 100]]), None, positions(0, 2), cache)
    for token in [4, 2, 5]:
        assert int(logits.argmax()) == token
        logits = model.step(np.array([[token]]), positions(cache.offset), cache)
    assert int(logits.argmax()) == 1
    assert model.verified == expected_hits and base.bulk == 2
    assert cache.keys[0].reshape(-1).tolist() == [99, 100, 4, 2, 5]


@pytest.mark.parametrize('prefix', [0, 23, 128])
@pytest.mark.parametrize('precision', ['float32', 'float16'])
def test_fused_causal_mask_matches_original_prefix_mask(prefix, precision):
    import mlx.core as mx
    rng = np.random.default_rng(91)
    count, width = 7, 64
    dtype = getattr(mx, precision)
    q = mx.array(rng.normal(size=(1, 4, count, width)).astype(np.float32)).astype(dtype)
    k = mx.array(rng.normal(size=(1, 2, prefix + count, width)).astype(np.float32)).astype(dtype)
    v = mx.array(rng.normal(size=(1, 2, prefix + count, width)).astype(np.float32)).astype(dtype)
    allowed = np.arange(prefix + count)[None, :] <= (prefix + np.arange(count))[:, None]
    original = mx.array(np.where(allowed, 0., -1e9).astype(np.float32))[None, None, :, :].astype(dtype)
    old = mx.fast.scaled_dot_product_attention(q, k, v, scale=width**-.5, mask=original)
    new = mx.fast.scaled_dot_product_attention(q, k, v, scale=width**-.5, mask='causal')
    mx.eval(old, new)
    np.testing.assert_allclose(np.array(old), np.array(new), atol=3e-3 if precision=='float16' else 1e-5, rtol=3e-3 if precision=='float16' else 1e-5)
