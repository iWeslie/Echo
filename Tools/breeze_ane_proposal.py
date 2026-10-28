"""QA-only ANE proposal from immutable original depth weights.

Its FP16 feature is only a draft. The original MLX target must verify every
emitted token; this model must never be used as an independent voice backend.
"""
import argparse,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
sys.path.insert(0,str(Path('Artifacts/qa/breeze-performance-2026-10-26/coreml-deps').resolve()))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from breeze_proposal_distill import origin,slot
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from breeze_quantized_rejection import QuantizedRejection
    from breeze_native_prefix import NativePrefix
    from breeze_rejection_frame import filtered
    args.output.mkdir(parents=True,exist_ok=args.reuse)
    _,reference,transcript,identity,_=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
    models.prepare_tts(reference,transcript,('现在测试连续语音。',),options=options,complete_preview=True)
    rt=models._breeze_runtime();depth=rt.owner().depth_decoder.model;layers=depth.layers
    # No torch converter or executable project/model sources are involved.
    sys.modules['torch']=None
    import coremltools as ct
    from coremltools.converters.mil import Builder as mb
    from coremltools.converters.mil.mil import types
    def array(value):return np.asarray(value.astype(mx.float32)).copy()
    def weight(layer):
        base=getattr(layer,'linear',layer)
        value=mx.dequantize(base.weight,base.scales,base.get('biases'),group_size=base.group_size,bits=base.bits,mode=base.mode,dtype=mx.float32) if hasattr(base,'bits') else base.weight.astype(mx.float32)
        if hasattr(layer,'lora_a'):value=value+layer.scale*(layer.lora_a.astype(mx.float32)@layer.lora_b.astype(mx.float32)).T
        result=array(value).astype(np.float16)
        if not np.isfinite(result).all():raise ValueError('Proposal weights exceed FP16 range')
        return result
    def linear(x,layer):
        base=getattr(layer,'linear',layer)
        kw=dict(x=x,weight=weight(layer)[:,:,None,None],strides=[1,1],pad_type='valid')
        if 'bias' in base:kw['bias']=array(base.bias).astype(np.float16)
        return mb.conv(**kw)
    def norm(x,layer,axis):
        scale=array(layer.weight).astype(np.float16)
        shape=[1]*4;shape[axis]=scale.size;scale=scale.reshape(shape)
        variance=mb.reduce_mean(x=mb.mul(x=x,y=x),axes=[axis],keep_dims=True)
        inverse=mb.rsqrt(x=mb.add(x=variance,y=np.float16(layer.eps)))
        return mb.mul(x=mb.mul(x=x,y=inverse),y=scale)
    attention=layers[0].self_attn;heads,kv,dim=attention.n_heads,attention.n_kv_heads,attention.head_dim
    width=depth.norm.weight.size;count=len(layers)
    specs=[mb.TensorSpec(shape=(1,width,1,1),dtype=types.fp16),mb.TensorSpec(shape=(1,1,32,1),dtype=types.fp16),mb.TensorSpec(shape=(1,1,1,32),dtype=types.fp16),mb.TensorSpec(shape=(1,1,1,dim),dtype=types.fp16),mb.TensorSpec(shape=(1,1,1,dim),dtype=types.fp16),*[mb.TensorSpec(shape=(1,kv,32,dim),dtype=types.fp16) for _ in range(2*count)]]
    names=['hidden','position','mask','cosine','sine',*[name+str(index) for index in range(count) for name in ('k','v')]]
    file=args.output/'Proposal.mlpackage'
    if not args.reuse:
        def graph(*inputs):
            x,position,mask,cosine,sine,*buffers=inputs
            def rotary(value):
                left,right=mb.split(x=value,num_splits=2,axis=-1)
                rotated=mb.concat(values=[mb.mul(x=right,y=np.float16(-1)),left],axis=-1)
                return mb.add(x=mb.mul(x=value,y=cosine),y=mb.mul(x=rotated,y=sine))
            for index,layer in enumerate(layers):
                attn=layer.self_attn;normalized=norm(x,layer.input_layernorm,1)
                q=mb.transpose(x=mb.reshape(x=linear(normalized,attn.q_proj),shape=[1,heads,dim,1]),perm=[0,1,3,2])
                k=mb.transpose(x=mb.reshape(x=linear(normalized,attn.k_proj),shape=[1,kv,dim,1]),perm=[0,1,3,2])
                v=mb.transpose(x=mb.reshape(x=linear(normalized,attn.v_proj),shape=[1,kv,dim,1]),perm=[0,1,3,2])
                if hasattr(attn,'q_norm'):q,k=norm(q,attn.q_norm,3),norm(k,attn.k_norm,3)
                q,k=rotary(q),rotary(k)
                keep=mb.sub(x=np.float16(1),y=position)
                k=mb.add(x=mb.mul(x=buffers[2*index],y=keep),y=mb.mul(x=k,y=position))
                v=mb.add(x=mb.mul(x=buffers[2*index+1],y=keep),y=mb.mul(x=v,y=position))
                if heads!=kv:
                    indices=np.repeat(np.arange(kv,dtype=np.int32),heads//kv)
                    k,v=mb.gather(x=k,indices=indices,axis=1),mb.gather(x=v,indices=indices,axis=1)
                scores=mb.add(x=mb.mul(x=mb.matmul(x=q,y=k,transpose_y=True),y=np.float16(attn.scale)),y=mask)
                value=mb.matmul(x=mb.softmax(x=scores,axis=-1),y=v)
                value=mb.reshape(x=mb.transpose(x=value,perm=[0,1,3,2]),shape=[1,heads*dim,1,1])
                x=mb.add(x=x,y=linear(value,attn.o_proj));normalized=norm(x,layer.post_attention_layernorm,1)
                gate,up=linear(normalized,layer.mlp.gate_proj),linear(normalized,layer.mlp.up_proj)
                x=mb.add(x=x,y=linear(mb.mul(x=mb.mul(x=gate,y=mb.sigmoid(x=gate)),y=up),layer.mlp.down_proj))
            return mb.identity(x=norm(x,depth.norm,1),name='feature')
        # Builder functions require explicit input argument names.
        namespace={'mb':mb,'specs':specs,'ct':ct,'graph':graph}
        exec('@mb.program(input_specs=specs,opset_version=ct.target.macOS15)\ndef program('+','.join(names)+'):\n    return graph('+','.join(names)+')',namespace)
        print(json.dumps(dict(stage='graph',layers=count,heads=heads,kv_heads=kv,head_dim=dim)),flush=True)
        converted=ct.convert(namespace['program'],convert_to='mlprogram',minimum_deployment_target=ct.target.macOS15,compute_precision=ct.precision.FLOAT16,skip_model_load=True)
        if args.palette:
            config=ct.optimize.coreml.OptimizationConfig(global_config=ct.optimize.coreml.OpPalettizerConfig(mode='UNIQUE',granularity='per_grouped_channel',group_size=16))
            converted=ct.optimize.coreml.palettize_weights(converted,config)
        converted.save(str(file));print(json.dumps(dict(stage='converted')),flush=True)
    manifest=dict(identity=identity,purpose='internal_proposal_only',independent_voice_backend=False,audio_played=False,production_enabled=False,layers=count,heads=heads,kv_heads=kv,head_dim=dim,width=width,inputs=names,palette=args.palette)
    (args.output/'recipe.json').write_text(json.dumps(manifest,indent=2)+'\n')
    draft=QuantizedRejection(rt,options,4,2,True,True)
    verifier=NativePrefix(rt,1,1,batch_norm=True,batch_rope=True,parallel_attention=True,native_attention=True)
    fn=mx.compile(verifier.static_block);data=None
    for row in json.loads((args.cache/'samples.json').read_text()):
        if row['phase']=='training':data=mx.load(str(args.cache/row['file']));break
    hidden,codes=data['hidden'][:1],data['codes'][0];caches=draft.initial(hidden);head=8
    for index in range(head):_,caches,_=fn(codes[index:index+1],caches,mx.array(index,mx.int32))
    _,_,features=fn(codes[head:head+1],caches,mx.array(head,mx.int32));expected=depth.norm(features)[:,0,:];p=filtered(rt,expected@rt.owner().depth_decoder.codebooks_head.weight[head],options)[1];mx.eval(p,expected,caches)
    embeds=depth.inputs_embeds_projector(depth.embed_tokens((codes[head:head+1]+head*depth.vocab_size).reshape(1,1)).astype(depth.norm.weight.dtype));mx.eval(embeds)
    position=np.zeros((1,1,32,1),np.float16);position[:,:,head+1,:]=1;mask=np.where(np.arange(32)<=head+1,0,-10000).astype(np.float16).reshape(1,1,1,32)
    # MLX RoPE uses nontraditional two-half rotation and the model's own base.
    base=getattr(attention.rope,'base',None) or 10000
    frequencies=(head+1)/(float(base)**(np.arange(0,dim,2,dtype=np.float32)/dim));angles=np.concatenate([frequencies,frequencies]).reshape(1,1,1,dim)
    inputs=dict(hidden=array(embeds).transpose(0,2,1)[:,:,:,None].astype(np.float16),position=position,mask=mask,cosine=np.cos(angles).astype(np.float16),sine=np.sin(angles).astype(np.float16))
    for index,(k,v) in enumerate(caches):inputs['k'+str(index)]=array(k).astype(np.float16);inputs['v'+str(index)]=array(v).astype(np.float16)
    np.savez(args.output/'inputs.npz',**inputs)
    report=dict(manifest,cases=[])
    for unit in (ct.ComputeUnit.CPU_ONLY,ct.ComputeUnit.CPU_AND_NE):
        slot(warning_minimum=4096);mark=time.perf_counter();runtime=ct.models.MLModel(str(file),compute_units=unit);load=time.perf_counter()-mark;times=[]
        for repeat in range(20):
            mark=time.perf_counter();result=runtime.predict(inputs);times.append((time.perf_counter()-mark)*1000)
        feature=mx.array(result['feature'].reshape(1,width)).astype(expected.dtype);q=filtered(rt,feature@rt.owner().depth_decoder.codebooks_head.weight[head],options)[1]
        overlap=float(mx.sum(mx.minimum(p,q)).item());difference=feature.astype(mx.float32)-expected.astype(mx.float32)
        row=dict(unit=str(unit),load_s=load,median_ms=float(np.median(times[4:])),max_ms=max(times[4:]),times=times,probability_overlap=overlap,max_feature_error=float(mx.max(mx.abs(difference)).item()))
        report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True);del runtime;gc.collect()
    origin(args);report['complete']=True;(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--reuse',action='store_true');parser.add_argument('--palette',action='store_true');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
