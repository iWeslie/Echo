"""QA-only two independent original utterances sharing immutable weight reads.

No draft, altered voice or omitted codebooks. Each row keeps its own original
seed, prompt, causal cache and output order. Decode is still packet streaming.
"""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def packed(value,projection):
    import mlx.core as mx
    from voicedock.breeze_guidance import kernel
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
    def __init__(self,raw):
        from voicedock.breeze_depth import DepthBlock
        self.raw,self.packed=raw,DepthBlock(raw)
    def __call__(self,value,mask,cache,positions):
        import mlx.core as mx
        from mlx_audio.lm.models.base import scaled_dot_product_attention
        from mlx_audio.lm.models.activations import swiglu
        from voicedock.breeze_guidance import projection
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
        from voicedock.qwen_stream import FrameCache
        self.rt,self.model,self.options=rt,rt.owner(),options
        depth=self.model.depth_decoder.model;blocks=tuple(Block(layer) for layer in depth.layers)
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
        self.depth=mx.compile(frame);self.backbones={}
    def backbone(self,codes,caches):
        import mlx.core as mx
        from voicedock.breeze_backbone import _BatchDecodeCache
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
            blocks=tuple(Block(layer) for layer in raw.layers)
            def decode(codes,buffers,offsets):
                value=mx.concatenate([raw.embed_tokens(codes[index:index+1,None,:]).astype(raw.norm.weight.dtype) for index in range(2)],axis=0)
                masks=[mx.arange(capacity)<=offsets[index] for index in range(2)]
                states=[_BatchDecodeCache(offsets,k,v) for k,v in buffers]
                for block,state in zip(blocks,states):value=block(value,masks,state,offsets)
                return norm(value,raw.norm)[:,-1,:],tuple((state.keys,state.values) for state in states)
            self.backbones[capacity]=mx.compile(decode)
        buffers=tuple((mx.concatenate([cache[index].keys for cache in caches],axis=0),mx.concatenate([cache[index].values for cache in caches],axis=0)) for index in range(len(caches[0])))
        hidden,updated=self.backbones[capacity](codes,buffers,mx.array(positions,mx.int32))
        for index,(k,v) in enumerate(updated):
            for row,cache in enumerate(caches):cache[index].keys,cache[index].values,cache[index].offset=k[row:row+1],v[row:row+1],positions[row]+1
        return hidden


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.codec_pipeline import CodecPipeline
    from voicedock.breeze_cpu_codec import CPUCodec
    from breeze_proposal_distill import slot
    args.output.mkdir(parents=True,exist_ok=False);voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'));models.active_tts='tts-breeze';models.prepare_tts(reference,ref['text'],args.text,options=options,complete_preview=True)
    rt=models._breeze_runtime();batch=Batch(rt,options)
    report=dict(audio_played=False,production_enabled=False,texts=args.text,cases=[]);ordinary=[]
    try:
        for text in args.text:
            wave=[];meta=models.synthesize(text,reference,ref['text'],lambda x,r:wave.append(x.copy()),threading.Event(),options=options)
            ordinary.append(meta['codes_sha256']);report['cases'].append(dict(route='ordinary',text=text,meta=meta))
        # Only compile, no target audition audio is cached or replayed.
        hidden=mx.zeros((2,rt.owner().config.backbone_hidden_size),rt.owner().backbone_model.norm.weight.dtype)
        mx.eval(batch.depth(hidden,mx.ones((2,),mx.int32),mx.stack([mx.random.key(42)]*2)))
        codecs=[CPUCodec(rt.owner().audio_tokenizer.decoder) for _ in range(2)]
        codecs[0].torch.set_num_threads(1)
        for codec in codecs:
            codec(np.ones((1,16,1),np.int64));codec(np.ones((1,16,1),np.int64));codec.reset()
        shadow=[rt._prefill(rt._prompt(text,reference,ref['text'],'',None),None)[1] for text in args.text]
        mx.eval(batch.backbone(mx.ones((2,16),mx.int32),shadow))
        for repeat in range(2):
            slot(warning_minimum=4096);prefills=[rt._prefill(rt._prompt(text,reference,ref['text'],'',None),None) for text in args.text]
            hidden=mx.concatenate([row[0] for row in prefills],axis=0);caches=[row[1] for row in prefills];keys=mx.stack([mx.random.key(options['seed'])]*2)
            codes=[[],[]];ended=[False,False];times=[[],[]];waves=[[],[]];began=time.perf_counter();first_eos=[None,None]
            pipelines=[]
            for row in range(2):
                def output(audio,row=row):waves[row].append(audio.copy());times[row].append((time.perf_counter()-began)*1000)
                pipelines.append(CodecPipeline(codecs[row],output,threading.Event()))
            try:
                for frame in range(750):
                    planned=[row for row in range(2) if not ended[row]]
                    if args.overlap_frames and frame>=args.overlap_frames:planned=planned[:1]
                    first=[mx.array([rt.owner().vocab_size],mx.int32)]*2;next_keys=[keys[index] for index in range(2)]
                    for index in planned:
                        token,key=rt._sample(rt.owner().lm_head(hidden[index:index+1]),options,keys[index],allow_eos=True)
                        first[index]=token.reshape(1);next_keys[index]=key
                    first=mx.concatenate(first);first_cpu=first.tolist();keys=mx.stack(next_keys)
                    for row in planned:
                        value=first_cpu[row]
                        if value==rt.owner().vocab_size and not ended[row]:ended[row]=True;first_eos[row]=frame
                    if all(ended):break
                    active=[row for row in planned if not ended[row]]
                    if not active:continue
                    if len(active)==1:
                        row=active[0]
                        actual,key=rt._depth_frame(first_cpu[row],hidden[row:row+1],None,options,keys[row])
                        values=actual.tolist();codes[row].append(values);pipelines[row].submit(np.asarray(values,np.int64).reshape(1,16,1))
                        keys=mx.stack([key if index==row else keys[index] for index in range(2)])
                        embeds=rt.owner().backbone_model.embed_tokens(actual[None,None,:]).astype(rt.owner().backbone_model.norm.weight.dtype)
                        next_hidden=rt.backbone_decode(embeds,caches[row])[:,-1,:]
                        hidden=mx.concatenate([next_hidden if index==row else hidden[index:index+1] for index in range(2)],axis=0)
                        continue
                    safe=mx.where(first==rt.owner().vocab_size,0,first)
                    actual,keys=batch.depth(hidden,safe,keys);values=actual.tolist()
                    for row in range(2):
                        if not ended[row]:codes[row].append(values[row]);pipelines[row].submit(np.asarray(values[row],np.int64).reshape(1,16,1))
                    hidden=batch.backbone(actual,caches)
                else:raise RuntimeError('Batch failed to end')
            finally:
                for pipeline in pipelines:pipeline.finish()
            elapsed=time.perf_counter()-began;durations=[sum(len(x) for x in wave)/24000 for wave in waves]
            hashes=[hashlib.sha256(np.asarray(stream,dtype='<i4')[None,:,:].tobytes()).hexdigest() for stream in codes]
            ordered=np.concatenate([np.asarray(times[0]),np.maximum(np.asarray(times[1]),times[0][-1])])
            required=max(0,float(np.max(ordered-ordered[0]-np.arange(len(ordered))*80)))
            row=dict(route='batch',repeat=repeat,overlap_frames=args.overlap_frames,elapsed_s=elapsed,audio_s=durations,rtf=elapsed/sum(durations),first_ms=[values[0] for values in times],required_initial_buffer_ms=required,codes_sha256=hashes,original_codes_equal=[a==b for a,b in zip(hashes,ordinary)],eos=first_eos)
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(row),flush=True)
        report['complete']=True;(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--overlap-frames',type=int,default=0);parser.add_argument('--text',nargs=2,default=['现在先生成草稿，再继续修改。','请保持同一个人的声音，每一句都要清楚、自然。']);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
