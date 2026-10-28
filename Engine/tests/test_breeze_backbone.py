from types import SimpleNamespace
import threading

import numpy as np
import pytest


def tiny_model():
    import mlx.core as mx
    from mlx_audio.tts.models.breeze_tts.breeze_tts import _Backbone
    from mlx_audio.tts.models.breeze_tts.config import ModelConfig
    config=ModelConfig(hidden_size=64,audio_embed_size=64,num_codebooks=16,vocab_size=67,
        backbone_config=dict(hidden_size=64,num_hidden_layers=2,intermediate_size=128,
            num_attention_heads=2,num_key_value_heads=1,head_dim=32,rms_norm_eps=1e-6,
            vocab_size=67,max_position_embeddings=1024,rope_theta=1000000.,
            tie_word_embeddings=False))
    class Tiny:
        def __init__(self):
            self.backbone_model=_Backbone(config)
            self.backbone_model.set_dtype(mx.bfloat16)
            self.backbone_model.eval()
    return Tiny()


def copied_cache(model, original):
    import mlx.core as mx
    result=model.backbone_model.make_cache()
    for source,target in zip(original,result):
        target.keys=mx.array(source.keys)
        target.values=mx.array(source.values)
        target.offset=source.offset
    return result


def test_compiled_decode_preserves_prefix_and_handles_capacity_growth():
    import mlx.core as mx
    from voicedock.breeze_backbone import Backbone
    mx.random.seed(2401)
    model=tiny_model()
    ordinary=model.backbone_model.make_cache()
    model.backbone_model(input_embeddings=mx.random.normal((1,250,64)).astype(mx.bfloat16),cache=ordinary)
    compiled_cache=copied_cache(model,ordinary)
    runtime=Backbone(model)
    for _ in range(10):
        embeddings=mx.random.normal((1,1,64)).astype(mx.bfloat16)
        expected=model.backbone_model(input_embeddings=embeddings,cache=ordinary)
        actual=runtime(embeddings,compiled_cache)
        mx.eval(expected,actual)
        np.testing.assert_allclose(np.asarray(actual.astype(mx.float32)),
            np.asarray(expected.astype(mx.float32)),rtol=.015,atol=.015)
        assert compiled_cache[0].offset==ordinary[0].offset
        for left,right in zip(ordinary,compiled_cache):
            np.testing.assert_allclose(np.asarray(left.state[0].astype(mx.float32)),
                np.asarray(right.state[0].astype(mx.float32)),rtol=.015,atol=.015)
    assert len(runtime.kernels)==2


@pytest.mark.parametrize('lengths',[(6,20),(245,259),(254,199)])
def test_guidance_batch_keeps_independent_prefix_positions_padding_and_growth(lengths):
    import mlx.core as mx
    from voicedock.breeze_backbone import Backbone
    mx.random.seed(2407)
    model=tiny_model();ordinary=[];paired=[]
    for length in lengths:
        cache=model.backbone_model.make_cache()
        model.backbone_model(input_embeddings=mx.random.normal((1,length,64)).astype(mx.bfloat16),cache=cache)
        # Padding must be masked even when it carries a dominating value.
        for item in cache:
            future=mx.arange(item.keys.shape[2])[None,None,:,None]>=item.offset
            item.keys=mx.where(future,mx.full(item.keys.shape,100,mx.bfloat16),item.keys)
            item.values=mx.where(future,mx.full(item.values.shape,100,mx.bfloat16),item.values)
        ordinary.append(cache);paired.append(copied_cache(model,cache))
    runtime=Backbone(model)
    for _ in range(6):
        embeds=mx.random.normal((1,1,64)).astype(mx.bfloat16)
        expected=[model.backbone_model(input_embeddings=embeds,cache=cache) for cache in ordinary]
        actual=runtime.pair(embeds,*paired)
        mx.eval(expected,actual)
        for raw,joined,old,new in zip(expected,actual,ordinary,paired):
            np.testing.assert_allclose(np.asarray(joined.astype(mx.float32)),
                np.asarray(raw.astype(mx.float32)),rtol=.015,atol=.015)
            assert old[0].offset==new[0].offset
            for left,right in zip(old,new):
                for a,b in zip(left.state,right.state):
                    np.testing.assert_allclose(np.asarray(a.astype(mx.float32)),
                        np.asarray(b.astype(mx.float32)),rtol=.015,atol=.015)
    assert len(runtime.kernels)<=3


@pytest.mark.parametrize('adapted',[False,True])
def test_guidance_kernel_matches_two_scalar_products_without_changing_weights(adapted):
    import mlx.core as mx
    import mlx.nn as nn
    from mlx_lm.tuner.lora import LoRALinear
    from voicedock.breeze_guidance import projection
    mx.random.seed(2413)
    base=nn.QuantizedLinear.from_linear(nn.Linear(256,512,bias=False),
        group_size=32,bits=8,mode='mxfp8')
    layer=LoRALinear.from_base(base,r=4,scale=2) if adapted else base
    if adapted:layer.lora_b=mx.random.normal(layer.lora_b.shape)*.2
    layer.eval()
    before=mx.array(base.weight)
    inputs=mx.random.normal((2,1,256)).astype(mx.bfloat16)
    expected=mx.concatenate([layer(inputs[index:index+1]) for index in range(2)],axis=0)
    actual=projection(inputs,layer)
    mx.eval(expected,actual)
    np.testing.assert_array_equal(np.asarray(actual.astype(mx.float32)),
        np.asarray(expected.astype(mx.float32)))
    assert mx.array_equal(base.weight,before).item()


def test_prefill_snapshot_reuse_does_not_append_audio_or_mutate_previous_context(tmp_path):
    import mlx.core as mx
    from voicedock.breeze_stream import BreezeStream
    model=tiny_model()
    runtime=BreezeStream(model,tmp_path,'test')
    prompt=mx.random.normal((1,20,64)).astype(mx.bfloat16)
    hidden,first,hit=runtime._prefill(prompt,None)
    assert not hit
    before=[np.asarray(item.state[0].astype(mx.float32)).copy() for item in first]
    runtime.backbone_decode(mx.ones((1,1,64),mx.bfloat16),first)
    hidden2,second,hit=runtime._prefill(prompt,None)
    assert hit and second[0].offset==20
    assert mx.array_equal(hidden,hidden2).item()
    for expected,item in zip(before,second):
        np.testing.assert_array_equal(expected,np.asarray(item.state[0].astype(mx.float32)))
    assert 0<runtime.prefill_bytes<=64*1048576


def test_prefill_retention_is_bounded_and_cancelled_work_is_not_cached(tmp_path):
    import mlx.core as mx
    from voicedock.breeze_stream import BreezeStream,_Cancelled
    model=tiny_model()
    runtime=BreezeStream(model,tmp_path,'test')
    prompts=[mx.full((1,20,64),index,mx.bfloat16) for index in range(7)]
    for prompt in prompts:runtime._prefill(prompt,None)
    assert len(runtime.prefills)==4
    assert id(prompts[0]) not in runtime.prefills
    stopped=threading.Event();stopped.set()
    count=len(runtime.prefills)
    with pytest.raises(_Cancelled):runtime._prefill(mx.zeros((1,3,64),mx.bfloat16),stopped)
    assert len(runtime.prefills)==count


def test_prepared_later_phrases_retain_original_context_and_contract_at_pressure(tmp_path,monkeypatch):
    import mlx.core as mx
    from voicedock import memory_usage
    from voicedock.breeze_stream import BreezeStream
    model=tiny_model()
    runtime=BreezeStream(model,tmp_path,'test')
    monkeypatch.setattr(memory_usage,'available_memory_mb',lambda:8192)
    monkeypatch.setattr(memory_usage,'system_memory_pressure_level',lambda:1)
    assert runtime._plan_prefills(False)==8
    prompts=[mx.full((1,20,64),index,mx.bfloat16) for index in range(8)]
    expected={}
    for prompt in reversed(prompts):
        value,_,hit=runtime._prefill(prompt,None)
        expected[id(prompt)]=np.asarray(value.astype(mx.float32)).copy()
        assert not hit
    assert len(runtime.prefills)==8
    assert runtime.prefill_bytes<=128*1048576
    for prompt in prompts:
        value,_,hit=runtime._prefill(prompt,None)
        assert hit
        np.testing.assert_array_equal(np.asarray(value.astype(mx.float32)),expected[id(prompt)])
    # A warning withdraws only cached conditions, without an active decode or
    # any change to model weights, random keys, audio chunks or playback speed.
    monkeypatch.setattr(memory_usage,'system_memory_pressure_level',lambda:2)
    assert runtime._plan_prefills(False)==4
    assert len(runtime.prefills)==4 and runtime.prefill_bytes<=64*1048576
    assert runtime.prefill_entry_limit==4
    # A complete preview has already returned a much larger encoder allocation;
    # its small snapshot allowance must not be denied by the stale warning.
    model._vd_text_encoder_deferred=True
    assert runtime._plan_prefills(False)==8
    assert runtime.prefill_byte_limit==192*1048576


@pytest.mark.parametrize('pressure,available,guided,phrases',[
    (1,8192,True,4), (1,3000,False,4), (2,8192,True,2), (None,None,False,4)])
def test_context_admission_leaves_room_for_both_guidance_conditions(
        tmp_path,monkeypatch,pressure,available,guided,phrases):
    from voicedock import memory_usage
    from voicedock.breeze_stream import BreezeStream
    model=tiny_model();runtime=BreezeStream(model,tmp_path,'test')
    monkeypatch.setattr(memory_usage,'available_memory_mb',lambda:available)
    monkeypatch.setattr(memory_usage,'system_memory_pressure_level',lambda:pressure)
    assert runtime._plan_prefills(guided)==phrases


@pytest.mark.parametrize('complete,count,deferred',[(True,4,True),(False,4,False),(True,0,False),(True,9,False)])
def test_encoder_release_is_only_for_complete_admitted_previews(tmp_path,monkeypatch,complete,count,deferred):
    import mlx.core as mx
    from voicedock import memory_usage,breeze_residency
    from voicedock.breeze_stream import BreezeStream
    class Decoder:
        def reset_streaming_state(self):pass
        def streaming_step(self,codes):return mx.zeros((1,1,1920),mx.float32)
    model=tiny_model();model.config=SimpleNamespace(backbone_hidden_size=64)
    model.audio_tokenizer=SimpleNamespace(decoder=Decoder())
    runtime=BreezeStream(model,tmp_path,'test')
    texts=[str(index) for index in range(count)]
    prompts={text:mx.full((1,3,64),int(text),mx.bfloat16) for text in texts}
    monkeypatch.setattr(runtime,'_select_adapter',lambda *_:None)
    monkeypatch.setattr(runtime,'_prompt',lambda text,*_:prompts[text])
    monkeypatch.setattr(runtime,'_depth_frame',lambda *_:mx.zeros((16,),mx.int32))
    monkeypatch.setattr(memory_usage,'available_memory_mb',lambda:8192)
    monkeypatch.setattr(memory_usage,'system_memory_pressure_level',lambda:1)
    calls=[]
    monkeypatch.setattr(breeze_residency,'defer_text_encoder',lambda owner:calls.append(owner))
    result=runtime.prepare(None,'',prompts=texts,complete_preview=complete)
    assert result['prepared'] and result['preview_phrases_admitted']==min(count,8)
    assert bool(calls)==deferred


def test_changing_voice_clears_prefill_and_compiled_decode_state(tmp_path,monkeypatch):
    import mlx.core as mx
    from voicedock import breeze_lora
    from voicedock.breeze_stream import BreezeStream
    model=tiny_model()
    runtime=BreezeStream(model,tmp_path,'test')
    runtime._prefill(mx.zeros((1,3,64),mx.bfloat16),None)
    runtime.backbone_decode.kernels['old']=object()
    monkeypatch.setattr(breeze_lora,'select',lambda *args:(True,None))
    runtime._select_adapter(None,'',{'use_adapter':False})
    assert not runtime.prefills and not runtime.backbone_decode.kernels
    assert runtime.prefill_bytes==0


@pytest.mark.parametrize('interrupt',[False,True])
def test_preparation_warms_stateful_codec_branch_and_always_clears_fake_history(tmp_path,monkeypatch,interrupt):
    import mlx.core as mx
    from voicedock.breeze_stream import BreezeStream
    stop=threading.Event();compiled_shapes=set()
    class Decoder:
        state=None
        def reset_streaming_state(self):self.state=None
        def streaming_step(self,codes):
            if self.state is not None:
                compiled_shapes.add(codes.shape[-1])
                if interrupt and codes.shape[-1]==3:stop.set()
            self.state=codes.shape[-1]
            return mx.zeros((1,1,1920),mx.float32)
    model=tiny_model();decoder=Decoder();model.config=SimpleNamespace(backbone_hidden_size=64)
    model.audio_tokenizer=SimpleNamespace(decoder=decoder)
    runtime=BreezeStream(model,tmp_path,'test')
    monkeypatch.setattr(runtime,'_select_adapter',lambda *_:None)
    monkeypatch.setattr(runtime,'_depth_frame',lambda *_:mx.zeros((16,),mx.int32))
    result=runtime.prepare(None,'',cancelled=stop)
    assert decoder.state is None  # No synthetic audio history may reach speech.
    if interrupt:
        assert not result['prepared'] and not runtime.ready_kernels
    else:
        assert result['prepared'] and compiled_shapes=={1,2,3}
