"""QA-only causal verifier with scalar arithmetic and shared original weights.

Known code prefixes can be evaluated together, but each normalization, rotary
position, attention prefix and output head retains the serial path's shape.
Only matrix weight reads are shared. This is not an autonomous speech decoder
and never accepts a draft model as speech. Nothing is installed by this tool.
"""
from functools import lru_cache


@lru_cache(maxsize=1)
def kernel():
    import mlx.core as mx
    return mx.fast.metal_kernel(name='voicedock_scalar_causal_verify_v1',
        input_names=['x', 'weights', 'scales'], output_names=['y'],
        source='''
        uint lane=thread_index_in_simdgroup;
        uint row=thread_position_in_grid.y*ROWS;
        float total[VECTORS][ROWS];
        for(uint v=0;v<VECTORS;++v)
            for(uint r=0;r<ROWS;++r)total[v][r]=0;
        for(uint col=lane*8;col<K;col+=256){
            float values[VECTORS][8];
            for(uint v=0;v<VECTORS;++v)
                for(uint i=0;i<8;++i)values[v][i]=float(x[v*K+col+i]);
            for(uint r=0;r<ROWS;++r){
                uint scale_byte=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(scale_byte==0?0x400000u:scale_byte<<23);
                uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                float subtotal[VECTORS];
                for(uint v=0;v<VECTORS;++v)subtotal[v]=0;
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint byte=(packed[i/4]>>((i%4)*8))&255;
                    ushort magnitude=ushort(byte&127);
                    ushort bits=(magnitude<<7)|(((magnitude+1)>>7)<<14)|((byte&128)<<8);
                    float weight=float(as_type<half>(bits)*half(256.0f));
                    for(uint v=0;v<VECTORS;++v)subtotal[v]+=values[v][i]*weight;
                }
                for(uint v=0;v<VECTORS;++v)total[v][r]+=scale*subtotal[v];
            }
        }
        for(uint v=0;v<VECTORS;++v){
            for(uint r=0;r<ROWS;++r){
                float result=simd_sum(total[v][r]);
                if(lane==0)y[v*N+row+r]=T(result);
            }
        }
        ''', compile_options={'math_mode':'safe'})


@lru_cache(maxsize=8)
def streamed_kernel(vectors):
    """Keep only accumulators live rather than 8 inputs for every vector."""
    import mlx.core as mx
    totals='\n'.join(f'float total{v}[ROWS]; for(uint r=0;r<ROWS;++r)total{v}[r]=0;' for v in range(vectors))
    subtotals='\n'.join(f'float subtotal{v}=0;' for v in range(vectors))
    products='\n'.join(f'subtotal{v}+=float(x[{v}*K+col+i])*weight;' for v in range(vectors))
    additions='\n'.join(f'total{v}[r]+=scale*subtotal{v};' for v in range(vectors))
    outputs='\n'.join(f'for(uint r=0;r<ROWS;++r){{float result=simd_sum(total{v}[r]);if(lane==0)y[{v}*N+row+r]=T(result);}}' for v in range(vectors))
    source='''
        uint lane=thread_index_in_simdgroup;
        uint row=thread_position_in_grid.y*ROWS;
        TOTALS
        for(uint col=lane*8;col<K;col+=256){
            for(uint r=0;r<ROWS;++r){
                uint scale_byte=uint(scales[(row+r)*(K/32)+col/32]);
                float scale=as_type<float>(scale_byte==0?0x400000u:scale_byte<<23);
                uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                SUBTOTALS
                #pragma unroll
                for(uint i=0;i<8;++i){
                    uint byte=(packed[i/4]>>((i%4)*8))&255;
                    ushort magnitude=ushort(byte&127);
                    ushort bits=(magnitude<<7)|(((magnitude+1)>>7)<<14)|((byte&128)<<8);
                    float weight=float(as_type<half>(bits)*half(256.0f));
                    PRODUCTS
                }
                ADDITIONS
            }
        }
        OUTPUTS
    '''
    for name,value in [('SUBTOTALS',subtotals),('TOTALS',totals),('PRODUCTS',products),('ADDITIONS',additions),('OUTPUTS',outputs)]:
        source=source.replace(name,value)
    return mx.fast.metal_kernel(name=f'voicedock_scalar_stream_verify_v1_{vectors}',
        input_names=['x','weights','scales'],output_names=['y'],source=source,
        compile_options={'math_mode':'safe'})


class ScalarVerifier:
    def __init__(self, runtime, width=4, rows=4, streamed=False, groups=4, batch_norm=False, batch_rope=False, parallel_attention=False, adaptive=False):
        self.runtime, self.model = runtime, runtime.owner()
        self.width, self.rows = width, rows
        self.streamed, self.groups = streamed, groups
        self.batch_norm, self.batch_rope = batch_norm, batch_rope
        self.parallel_attention, self.adaptive = parallel_attention, adaptive

    def matrix(self, value, weight, scales):
        import mlx.core as mx
        length, k, n = value.shape[1], value.shape[-1], weight.shape[0]
        rows=1 if self.adaptive and k>=8192 else self.rows
        streamed=self.streamed or (self.adaptive and k>=8192)
        fn=streamed_kernel(self.width) if streamed else kernel()
        return mx.concatenate([fn(inputs=[value[:,i:i+self.width,:],weight,scales],
            template=[('T',value.dtype),('N',n),('K',k),('ROWS',rows),('VECTORS',self.width)],
            grid=(32,n//rows,1),threadgroup=(32,self.groups,1),
            output_shapes=[(1,self.width,n)],output_dtypes=[value.dtype])[0]
            for i in range(0,length,self.width)],axis=1)

    def projection(self, value, layer):
        import mlx.core as mx
        import mlx.nn as nn
        base = getattr(layer, 'linear', layer)
        eligible = (isinstance(base,nn.QuantizedLinear) and base.mode=='mxfp8'
            and base.bits==8 and base.group_size==32 and value.dtype==mx.bfloat16
            and value.shape[1]%self.width==0 and base.weight.shape[0]%(self.rows*4)==0
            and value.shape[-1]%256==0)
        if not eligible:
            return mx.concatenate([layer(value[:,i:i+1,:]) for i in range(value.shape[1])],axis=1)
        result = self.matrix(value,base.weight,base.scales)
        if 'bias' in base:
            result = result+base.bias
        if hasattr(layer,'lora_a'):
            updates=[]
            for i in range(value.shape[1]):
                one=value[:,i:i+1,:]
                update=(layer.dropout(one)@layer.lora_a)@layer.lora_b
                updates.append((layer.scale*update).astype(value.dtype))
            result=result+mx.concatenate(updates,axis=1)
        return result

    def packed(self, value, projection):
        import mlx.core as mx
        if (projection.packed is None or projection.config!=(32,8,'mxfp8')
                or value.dtype!=mx.bfloat16 or value.shape[1]%self.width
                or value.shape[-1]%256 or projection.packed[0].shape[0]%(self.rows*4)):
            parts=[projection(value[:,i:i+1,:]) for i in range(value.shape[1])]
            return tuple(mx.concatenate(group,axis=1) for group in zip(*parts))
        combined=self.matrix(value,projection.packed[0],projection.packed[1])
        outputs=mx.split(combined,projection.splits,axis=-1)
        result=[]
        for output,layer in zip(outputs,projection.projections):
            base=getattr(layer,'linear',layer)
            if 'bias' in base:
                output=output+base.bias
            if hasattr(layer,'lora_a'):
                updates=[]
                for i in range(value.shape[1]):
                    one=value[:,i:i+1,:]
                    update=(layer.dropout(one)@layer.lora_a)@layer.lora_b
                    updates.append((layer.scale*update).astype(value.dtype))
                output=output+mx.concatenate(updates,axis=1)
            result.append(output)
        return tuple(result)

    def norm(self, value, function):
        import mlx.core as mx
        if self.batch_norm:
            return function(value)
        return mx.concatenate([function(value[:,i:i+1]) for i in range(value.shape[1])],axis=1)

    def heads(self, states, proposal):
        return self.evaluate(states,proposal)[0]

    def evaluate(self, states, proposal):
        import mlx.core as mx
        depth=self.model.depth_decoder.model
        ids=proposal[:-1]+mx.arange(15)*depth.vocab_size
        embeds=depth.embed_tokens(ids[None,:]).astype(depth.norm.weight.dtype)
        if depth.backbone_hidden_state_projector is not None:
            states=depth.backbone_hidden_state_projector(states)
        value=self.projection(mx.concatenate([states[:,None,:],embeds],axis=1),depth.inputs_embeds_projector)
        value,saved=self.transform(value)
        logits=mx.concatenate([depth.norm(value[:,head+1:head+2,:])[:,0,:]
            @self.model.depth_decoder.codebooks_head.weight[head] for head in range(15)],axis=0)
        return logits,saved

    def transform(self,value,cache=(),offset=0,fixed=False,blocks=None):
        import mlx.core as mx
        from mlx_audio.lm.models.base import scaled_dot_product_attention
        from mlx_audio.lm.models.activations import swiglu
        saved=[]
        for index,block in enumerate(self.runtime.packed_depth if blocks is None else blocks):
            layer, attention=block.layer,block.layer.self_attn
            q,k,v=self.packed(self.norm(value,layer.input_layernorm),block.qkv)
            length=value.shape[1]
            q=q.reshape(1,length,attention.n_heads,-1)
            k=k.reshape(1,length,attention.n_kv_heads,-1)
            v=v.reshape(1,length,attention.n_kv_heads,-1).transpose(0,2,1,3)
            if hasattr(attention,'q_norm'):
                q,k=self.norm(q,attention.q_norm),self.norm(k,attention.k_norm)
            q,k=q.transpose(0,2,1,3),k.transpose(0,2,1,3)
            if self.batch_rope:
                q,k=attention.rope(q,offset=offset),attention.rope(k,offset=offset)
            else:
                q=mx.concatenate([attention.rope(q[:,:,i:i+1,:],offset=offset+i) for i in range(length)],axis=2)
                k=mx.concatenate([attention.rope(k[:,:,i:i+1,:],offset=offset+i) for i in range(length)],axis=2)
            if cache:
                if fixed:
                    k=mx.slice_update(cache[index][0],k,offset.reshape(1),[2])
                    v=mx.slice_update(cache[index][1],v,offset.reshape(1),[2])
                else:
                    k=mx.concatenate([cache[index][0],k],axis=2)
                    v=mx.concatenate([cache[index][1],v],axis=2)
            saved.append((k,v))
            if getattr(self,'native_attention',False):
                mask=mx.arange(k.shape[2])[None,:]<=offset+mx.arange(length)[:,None]
                attended=mx.fast.scaled_dot_product_attention(q,k,v,scale=attention.scale,mask=mask)
            elif self.parallel_attention:
                from breeze_causal_attention_probe import attend,fixed_attend
                attended=fixed_attend(q,k,v,attention.scale,offset) if fixed else attend(q,k,v,attention.scale,'safe',offset)
            else:
                attended=[]
                for i in range(length):
                    # The physical prefix layout also matches the serial cache.
                    # Merely masking a larger buffer can select another kernel.
                    keys=mx.contiguous(k[:,:,:offset+i+1,:]);values=mx.contiguous(v[:,:,:offset+i+1,:])
                    attended.append(scaled_dot_product_attention(q[:,:,i:i+1,:],keys,values,
                        cache=None,scale=attention.scale,mask=None))
                attended=mx.concatenate(attended,axis=2)
            attended=attended.transpose(0,2,1,3).reshape(1,length,-1)
            hidden=value+self.projection(attended,attention.o_proj)
            gate,up=self.packed(self.norm(hidden,layer.post_attention_layernorm),block.gate_up)
            value=hidden+self.projection(swiglu(gate,up),layer.mlp.down_proj)
        return value,tuple(saved)


class PrefixVerifier(ScalarVerifier):
    def initial(self,states):
        return self.initial_features(states)[1]

    def initial_features(self,states):
        import mlx.core as mx
        from voicedock.qwen_stream import FrameCache
        from mlx_audio.lm.models.base import create_attention_mask
        depth=self.model.depth_decoder.model
        caches=[FrameCache(mx) for _ in depth.layers]
        if depth.backbone_hidden_state_projector is not None:
            states=depth.backbone_hidden_state_projector(states)
        value=depth.inputs_embeds_projector(states[:,None,:])
        mask=create_attention_mask(value,caches[0])
        for block,cache in zip(self.runtime.packed_depth,caches):value=block(value,mask,cache)
        return value[:,0,:],tuple((cache.keys,cache.values) for cache in caches)

    def block(self,tokens,cache,start,with_features=False):
        import mlx.core as mx
        depth=self.model.depth_decoder.model
        length=tokens.shape[0]
        padded=(length+self.width-1)//self.width*self.width
        tokens=mx.pad(tokens,[(0,padded-length)])
        ids=tokens+mx.minimum(mx.arange(padded)+start,14)*depth.vocab_size
        value=self.projection(depth.embed_tokens(ids[None,:]).astype(depth.norm.weight.dtype),depth.inputs_embeds_projector)
        features,saved=self.transform(value,cache,start+1)
        logits=mx.concatenate([depth.norm(features[:,i:i+1,:])[:,0,:]
            @self.model.depth_decoder.codebooks_head.weight[start+i] for i in range(length)],axis=0)
        count=start+1+length
        result=(logits,tuple((mx.contiguous(k[:,:,:count,:]),mx.contiguous(v[:,:,:count,:])) for k,v in saved))
        return (*result,features[:,:length,:]) if with_features else result

    def static_block(self,tokens,cache,start):
        import mlx.core as mx
        depth=self.model.depth_decoder.model
        length=tokens.shape[0]
        ids=tokens+mx.minimum(mx.arange(length)+start,14)*depth.vocab_size
        value=self.projection(depth.embed_tokens(ids[None,:]).astype(depth.norm.weight.dtype),depth.inputs_embeds_projector)
        features,saved=self.transform(value,cache,start+1,fixed=True)
        logits=mx.concatenate([depth.norm(features[:,i:i+1,:])[:,0,:]
            @self.model.depth_decoder.codebooks_head.weight[mx.minimum(start+i,14)] for i in range(length)],axis=0)
        return logits,saved,features


def main(args):
    import json,time
    from pathlib import Path
    import mlx.core as mx
    import numpy as np
    from mlx_audio.lm.models.base import create_attention_mask
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.qwen_stream import FrameCache
    args.output.mkdir(parents=True,exist_ok=False)
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'))
    report=dict(production_enabled=False,audio_played=False,cases=[])
    try:
        models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze']
        prompt=rt._prompt(args.text,reference,ref['text'],'',None)
        hidden,_,_=rt._prefill(prompt,None)
        first,key=rt._sample(model.lm_head(hidden),options,mx.random.key(options['seed']),allow_eos=True)
        codes,_=rt._depth_frame(int(first.item()),hidden,None,options,key)
        def serial(states,proposal):
            depth=model.depth_decoder.model
            caches=[FrameCache(mx) for _ in depth.layers]
            if depth.backbone_hidden_state_projector is not None:
                states=depth.backbone_hidden_state_projector(states)
            def step(embeds):
                value=depth.inputs_embeds_projector(embeds)
                mask=create_attention_mask(value,caches[0])
                for layer,cache in zip(rt.packed_depth,caches): value=layer(value,mask,cache)
                return depth.norm(value)[:,-1,:]
            step(states[:,None,:])
            scores=[]
            for head in range(15):
                ids=proposal[head:head+1].reshape(1,1)+head*depth.vocab_size
                value=step(depth.embed_tokens(ids).astype(depth.norm.weight.dtype))
                scores.append(value@model.depth_decoder.codebooks_head.weight[head])
            return mx.concatenate(scores,axis=0)
        reference_graph=mx.compile(serial)
        expected=reference_graph(hidden,codes);mx.eval(expected)
        configurations=[dict(width=width,rows=args.rows,streamed=args.streamed,groups=args.groups,batch_norm=args.batch_norm,batch_rope=args.batch_rope,parallel_attention=args.parallel_attention,adaptive=args.adaptive) for width in args.widths]
        if args.sweep:
            common=dict(groups=4,batch_norm=True,batch_rope=True)
            configurations=[dict(common,width=width,rows=rows,streamed=streamed,parallel_attention=attention,adaptive=adaptive) for width,rows,streamed,attention,adaptive in [
                (4,2,False,False,False),(4,2,False,True,False),(4,2,False,True,True),
                (4,1,True,True,False),(4,2,True,True,False),(8,1,True,True,False),(16,1,True,True,False)]]
        for config in configurations:
            verifier=ScalarVerifier(rt,**config)
            graph=mx.compile(verifier.heads)
            began=time.perf_counter();actual=graph(hidden,codes);mx.eval(actual)
            row=dict(config,warm_ms=(time.perf_counter()-began)*1000,
                logits_equal=bool(mx.array_equal(expected,actual).item()),
                max_abs_error=float(mx.max(mx.abs(expected.astype(mx.float32)-actual.astype(mx.float32))).item()),times={})
            for index in range(8):
                for name,fn in ([('serial',reference_graph),('shared',graph)] if index%2==0 else [('shared',graph),('serial',reference_graph)]):
                    began=time.perf_counter();mx.eval(fn(hidden,codes))
                    row['times'].setdefault(name,[]).append((time.perf_counter()-began)*1000)
            row['median_ms']={name:float(np.median(values)) for name,values in row['times'].items()}
            report['cases'].append(row)
            (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps({k:v for k,v in row.items() if k!='times'}),flush=True)
    finally:
        for mid in list(models.loaded): models.unload(mid)


if __name__=='__main__':
    import argparse,os,sys
    from pathlib import Path
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--widths',nargs='+',type=int,choices=(2,4,8,16),default=[2,4,8,16])
    parser.add_argument('--rows',type=int,choices=(1,2,4,8),default=4)
    parser.add_argument('--groups',type=int,choices=(1,2,4,8),default=4)
    parser.add_argument('--streamed',action='store_true')
    parser.add_argument('--batch-norm',action='store_true')
    parser.add_argument('--batch-rope',action='store_true')
    parser.add_argument('--parallel-attention',action='store_true')
    parser.add_argument('--adaptive',action='store_true')
    parser.add_argument('--sweep',action='store_true')
    parser.add_argument('--text',default='现在先生成草稿，再继续修改。')
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity(): SpeechPriority(live_quality=0x21).run(main,(args,))
    finally:
        generation=lease.release()
        if generation is not None: lease.restore_if_idle(generation)
