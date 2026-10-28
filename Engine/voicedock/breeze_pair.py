"""Original Breeze sentences sharing immutable weight reads.

Follows the MIT mlx-audio Breeze decoder (Prince Canuma and contributors).
All layers, sixteen codebooks, independent random keys and causal contexts
remain original. No candidate voice or draft decoder is used.
"""
import hashlib
from collections import OrderedDict
import threading
import time
import numpy as np

def packed(value,projection):
    import mlx.core as mx
    from .breeze_guidance import kernel
    if projection.packed is None or projection.config!=(32,8,'mxfp8'):
        rows=[projection(value[index:index+1]) for index in range(2)]
        return tuple(mx.concatenate(parts,axis=0) for parts in zip(*rows))
    w,s,_=projection.packed;n=w.shape[0];k=value.shape[-1]
    output=kernel()(inputs=[value,w,s],template=[('T',value.dtype),('N',n),('K',k),('ROWS',4)],grid=(32,n//4,1),threadgroup=(32,4,1),output_shapes=[(2,1,n)],output_dtypes=[value.dtype])[0]
    result=[]
    for output,layer in zip(mx.split(output,projection.splits,axis=-1),projection.projections):
        base=getattr(layer,'linear',layer)
        if 'bias' in base:output=output+base.bias
        if hasattr(layer,'lora_a'):
            updates=[]
            for index in range(2):
                item=value[index:index+1];update=(layer.dropout(item)@layer.lora_a)@layer.lora_b
                updates.append((layer.scale*update).astype(value.dtype))
            output=output+mx.concatenate(updates,axis=0)
        result.append(output)
    return tuple(result)


def norm(value,fn):
    import mlx.core as mx
    return mx.concatenate([fn(value[index:index+1]) for index in range(2)],axis=0)


class Block:
    def __init__(self,raw,existing=None):
        from .breeze_depth import DepthBlock
        self.raw,self.packed=raw,existing or DepthBlock(raw)
    def __call__(self,value,mask,cache,positions):
        import mlx.core as mx
        from mlx_audio.lm.models.base import scaled_dot_product_attention
        from mlx_audio.lm.models.activations import swiglu
        from .breeze_guidance import projection
        raw,attn=self.raw,self.raw.self_attn
        q,k,v=packed(norm(value,raw.input_layernorm),self.packed.qkv)
        q=q.reshape(2,1,attn.n_heads,-1);k=k.reshape(2,1,attn.n_kv_heads,-1)
        if hasattr(attn,'q_norm'):q,k=norm(q,attn.q_norm),norm(k,attn.k_norm)
        q,k=q.transpose(0,2,1,3),k.transpose(0,2,1,3);v=v.reshape(2,1,attn.n_kv_heads,-1).transpose(0,2,1,3)
        q=mx.concatenate([attn.rope(q[index:index+1],offset=positions[index]) for index in range(2)],axis=0)
        k=mx.concatenate([attn.rope(k[index:index+1],offset=positions[index]) for index in range(2)],axis=0)
        k,v=cache.update_and_fetch(k,v)
        attended=mx.concatenate([scaled_dot_product_attention(q[index:index+1],k[index:index+1],v[index:index+1],cache=cache,scale=attn.scale,mask=mask[index]) for index in range(2)],axis=0)
        hidden=value+projection(attended.transpose(0,2,1,3).reshape(2,1,-1),attn.o_proj)
        gate,up=packed(norm(hidden,raw.post_attention_layernorm),self.packed.gate_up)
        return hidden+projection(swiglu(gate,up),raw.mlp.down_proj)


class Batch:
    def __init__(self,rt,options):
        import mlx.core as mx
        from .qwen_stream import FrameCache
        self.rt,self.model,self.options=rt,rt.owner(),options
        depth=self.model.depth_decoder.model;blocks=tuple(Block(layer,existing) for layer,existing in zip(depth.layers,rt.packed_depth))
        def frame(states,tokens,keys):
            caches=[FrameCache(mx) for _ in depth.layers]
            if depth.backbone_hidden_state_projector is not None:
                states=mx.concatenate([depth.backbone_hidden_state_projector(states[i:i+1]) for i in range(2)],axis=0)
            def step(embeds,position):
                value=mx.concatenate([depth.inputs_embeds_projector(embeds[i:i+1]) for i in range(2)],axis=0)
                masks=[None,None]
                for block,cache in zip(blocks,caches):value=block(value,masks,cache,[position,position])
                return norm(value,depth.norm)[:,-1,:]
            step(states[:,None,:],0);result=[tokens]
            for head in range(15):
                ids=tokens.reshape(2,1)+head*depth.vocab_size
                features=step(depth.embed_tokens(ids).astype(depth.norm.weight.dtype),head+1)
                row_tokens=[];row_keys=[]
                for index in range(2):
                    logits=features[index:index+1]@self.model.depth_decoder.codebooks_head.weight[head]
                    token,key=rt._sample(logits,options,keys[index]);row_tokens.append(token.reshape(1));row_keys.append(key)
                tokens=mx.concatenate(row_tokens);keys=mx.stack(row_keys);result.append(tokens)
            return mx.stack(result,axis=1),keys
        self.depth=mx.compile(frame);self.backbones=OrderedDict()
        from .breeze_guidance import PairBlock
        self.backbone_blocks=tuple(PairBlock(layer) for layer in self.model.backbone_model.layers)
    def backbone(self,codes,caches):
        import mlx.core as mx
        from .breeze_backbone import _BatchDecodeCache
        raw=self.model.backbone_model
        capacities=[cache[0].keys.shape[2] for cache in caches]
        positions=[cache[0].offset for cache in caches]
        if len(set(capacities))!=1 or any(position>=capacity for position,capacity in zip(positions,capacities)):
            result=[]
            for index,cache in enumerate(caches):
                embeds=raw.embed_tokens(codes[index:index+1,None,:]).astype(raw.norm.weight.dtype)
                result.append(self.rt.backbone_decode(embeds,cache)[:,-1,:])
            return mx.concatenate(result,axis=0)
        capacity=capacities[0]
        if capacity not in self.backbones:
            blocks=self.backbone_blocks
            def decode(codes,buffers,offsets):
                value=mx.concatenate([raw.embed_tokens(codes[index:index+1,None,:]).astype(raw.norm.weight.dtype) for index in range(2)],axis=0)
                mask=mx.arange(capacity)[None,None,None,:]<=offsets[:,None,None,None]
                states=[_BatchDecodeCache(offsets,k,v) for k,v in buffers]
                for block,state in zip(blocks,states):value=block(value,mask,state)
                return norm(value,raw.norm)[:,-1,:],tuple((state.keys,state.values) for state in states)
            self.backbones[capacity]=mx.compile(decode)
            while len(self.backbones)>3:self.backbones.popitem(last=False)
        self.backbones.move_to_end(capacity)
        buffers=tuple((mx.concatenate([cache[index].keys for cache in caches],axis=0),mx.concatenate([cache[index].values for cache in caches],axis=0)) for index in range(len(caches[0])))
        hidden,updated=self.backbones[capacity](codes,buffers,mx.array(positions,mx.int32))
        for index,(k,v) in enumerate(updated):
            for row,cache in enumerate(caches):cache[index].keys,cache[index].values,cache[index].offset=k[row:row+1],v[row:row+1],positions[row]+1
        return hidden


class _OrderedOutput:
    def __init__(self, output, cancelled, maximum):
        self.output, self.cancelled, self.maximum = output, cancelled, maximum
        self.lock = threading.Lock()
        self.current = 0
        self.held = []
        self.held_samples = self.peak_samples = 0
        self.aborted = False

    def feed(self, lane, audio):
        with self.lock:
            if self.cancelled.is_set() or self.aborted:
                return
            if lane == 1 and self.current == 0:
                if self.held_samples + audio.size > self.maximum:
                    raise RuntimeError('Breeze lookahead exceeded its audio budget')
                self.held.append(audio)
                self.held_samples += audio.size
                self.peak_samples = max(self.peak_samples, self.held_samples)
            else:
                self.output(lane, audio, 24000)

    def advance(self):
        with self.lock:
            if self.current == 1:
                return
            self.current = 1
            if not self.cancelled.is_set() and not self.aborted:
                for audio in self.held:
                    self.output(1, audio, 24000)
            self.held.clear()
            self.held_samples = 0

    def abort(self):
        with self.lock:
            self.aborted = True
            self.held.clear()
            self.held_samples = 0


class BreezePair:
    """Two independent sentences, ordered PCM and bounded lookahead."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.batch = None
        self.settings = None

    def prepare(self, texts, reference, transcript, cancelled=None, options=None):
        import mlx.core as mx
        from .breeze_options import validate, instruction, text as visible, model_text
        from .qwen_pair import PairUnavailable
        rt = self.runtime
        options = validate(options)
        if len(texts) != 2 or instruction(options) or options['mode'] == 'design':
            raise PairUnavailable('当前声音导演设置保留原逐帧路径')
        adapted = rt._select_adapter(reference, transcript, options)
        targets = [visible(text) if adapted else model_text(text) for text in texts]
        if not all(targets):
            raise PairUnavailable('双句须包含两句有效文字')
        prepared = rt.prepare(reference, transcript, options, cancelled, prompts=texts)
        if not prepared.get('prepared') or rt.cpu_codec is None:
            raise PairUnavailable('并行声音解码尚未准备')
        rt._check(cancelled)
        settings = (getattr(rt.owner(), '_vd_voice_adapter_sha256', None),
                    tuple((key, options[key]) for key in sorted(options)))
        if self.batch is None or settings != self.settings:
            self.batch = Batch(rt, options)
            hidden = mx.zeros((2, rt.owner().config.backbone_hidden_size),
                              rt.owner().backbone_model.norm.weight.dtype)
            mx.eval(self.batch.depth(hidden, mx.ones((2,), mx.int32),
                                    mx.stack([mx.random.key(options['seed'])] * 2)))
            self.settings = settings
        # Warm on disposable prefix copies; synthetic codes never enter a
        # live sentence, the saved immutable prompt or a playback queue.
        shadow = [rt._prefill(rt._prompt(target, reference, transcript, '', cancelled), cancelled)[1]
                  for target in targets]
        rt._check(cancelled)
        capacities = [cache[0].keys.shape[2] for cache in shadow]
        if len(set(capacities)) != 1 or capacities[0] not in self.batch.backbones:
            mx.eval(self.batch.backbone(mx.ones((2, 16), mx.int32), shadow))
        rt._check(cancelled)
        return dict(prepared=True, targets=targets, options=options)

    def generate(self, texts, reference, transcript, output, cancelled=None, options=None):
        import mlx.core as mx
        from .codec_pipeline import CodecPipeline
        from .breeze_stream import _Cancelled
        rt = self.runtime
        cancelled = cancelled or threading.Event()
        begun = time.perf_counter()
        prepared = self.prepare(texts, reference, transcript, cancelled, options)
        targets, options = prepared['targets'], prepared['options']
        prefills = [rt._prefill(rt._prompt(target, reference, transcript, '', cancelled), cancelled)
                    for target in targets]
        hidden = mx.concatenate([value[0] for value in prefills], axis=0)
        caches = [value[1] for value in prefills]
        keys = mx.stack([mx.random.key(options['seed'])] * 2)
        frames, ended = [[], []], [False, False]
        limits = round(options['max_audio_seconds'] * 12.5)
        order = _OrderedOutput(output, cancelled, round(options['max_audio_seconds'] * 24000))
        codecs = [rt.cpu_codec.fork(), rt.cpu_codec.fork()]
        pipelines = [CodecPipeline(codec, lambda audio, lane=lane: order.feed(lane, audio), cancelled)
                     for lane, codec in enumerate(codecs)]
        failed = True
        try:
            for _ in range(limits * 2 + 2):
                rt._check(cancelled)
                first = [mx.array([rt.owner().vocab_size], mx.int32)] * 2
                next_keys = [keys[index] for index in range(2)]
                for index in range(2):
                    if ended[index]:
                        continue
                    if len(frames[index]) >= limits:
                        raise ValueError('已达到单段时长上限，文字可能尚未读完')
                    logits = rt.owner().lm_head(hidden[index:index+1])
                    logits = rt.owner()._apply_repetition_penalty(logits,
                        [frame[0] for frame in frames[index]], options['repetition_penalty'])
                    token, key = rt._sample(logits, options, keys[index], allow_eos=True)
                    first[index], next_keys[index] = token.reshape(1), key
                first = mx.concatenate(first)
                values, keys = first.tolist(), mx.stack(next_keys)
                for lane, value in enumerate(values):
                    if not ended[lane] and value == rt.owner().vocab_size:
                        if not frames[lane]:
                            raise ValueError('Breeze 未生成有效声音，请核对参考与原文')
                        ended[lane] = True
                        pipelines[lane].finish()
                        if lane == 0:
                            order.advance()
                if all(ended):
                    break
                active = [lane for lane in range(2) if not ended[lane]]
                if len(active) == 1:
                    lane = active[0]
                    codes, key = rt._depth_frame(values[lane], hidden[lane:lane+1],
                                                 None, options, keys[lane])
                    packet = codes.tolist()
                    frames[lane].append(packet)
                    pipelines[lane].submit(np.asarray(packet, np.int64).reshape(1, 16, 1))
                    keys = mx.stack([key if index == lane else keys[index] for index in range(2)])
                    embeds = rt.owner().backbone_model.embed_tokens(codes[None, None, :]).astype(
                        rt.owner().backbone_model.norm.weight.dtype)
                    following = rt.backbone_decode(embeds, caches[lane])[:, -1, :]
                    hidden = mx.concatenate([following if index == lane else hidden[index:index+1]
                                             for index in range(2)], axis=0)
                else:
                    codes, keys = self.batch.depth(hidden, first, keys)
                    packets = codes.tolist()
                    for lane in active:
                        frames[lane].append(packets[lane])
                        pipelines[lane].submit(np.asarray(packets[lane], np.int64).reshape(1, 16, 1))
                    hidden = self.batch.backbone(codes, caches)
            else:
                raise RuntimeError('Breeze 双句没有正常结束')
            failed = False
        except _Cancelled:
            failed = False
        finally:
            if failed or cancelled.is_set():
                order.abort()
            error=None
            for pipeline in pipelines:
                try:pipeline.finish(abort=failed or cancelled.is_set())
                except BaseException as failure:
                    if error is None:error=failure
            if error is not None:raise error
        lanes = [dict(frames=len(lane), samples=len(lane)*1920,
                      codes_sha256=hashlib.sha256(np.asarray(lane, dtype='<i4').reshape(1, -1, 16).tobytes()).hexdigest())
                 for lane in frames]
        duration = sum(lane['samples'] for lane in lanes) / 24000
        return dict(policy='breeze-original-8bit-ordered-pair-v1', model='tts-breeze',
                    cancelled=cancelled.is_set(), generation_ms=round((time.perf_counter()-begun)*1000, 2),
                    audio_s=duration, rtf=(time.perf_counter()-begun)/max(duration, .001),
                    voice_adapter_sha256=getattr(rt.owner(), '_vd_voice_adapter_sha256', None),
                    seed=options['seed'], codec_route='cpu-float32-parallel', lanes=lanes,
                    maximum_lookahead_bytes=order.peak_samples*4)

