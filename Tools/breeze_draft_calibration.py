"""Private activation-calibrated proposals; never voice training or playback.

Only feed-forward proposal weights change. Complete original Breeze remains
the verifier; this artifact must not be connected directly to an audio codec.
Human-reviewed training frames are isolated from held-out validation frames.
"""
import argparse,gc,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def apply_calibration(draft,folder,model):
    """Load only into a private proposal copy; keep original voice attention."""
    import hashlib
    import mlx.core as mx
    import mlx.nn as nn
    recipe=json.loads((folder/'recipe.json').read_text());acceptance=json.loads((folder/'acceptance.json').read_text())
    assert recipe['purpose']=='internal_proposal_only' and recipe['prohibited_voice_training'] and not recipe['production_enabled'] and acceptance['complete']
    assert recipe['identity']['adapter_sha256']==getattr(model,'_vd_voice_adapter_sha256',None)
    assert recipe['identity']['voice_id']==getattr(model,'_vd_voice_adapter_voice_id',None)
    file=folder/'proposal.safetensors'
    assert hashlib.sha256(file.read_bytes()).hexdigest()==recipe['artifact_sha256']
    data=mx.load(str(file));gate_scales=[]
    if recipe.get('heads_sha256'):
        heads=folder/'heads.safetensors'
        assert hashlib.sha256(heads.read_bytes()).hexdigest()==recipe['heads_sha256']
        weight=mx.load(str(heads))['weight'];assert weight.shape==draft.codebooks_head.weight.shape
        draft.codebooks_head.weight=weight
    class CalibratedLinear(nn.QuantizedLinear):
        def __call__(self,x):return super().__call__((x/self.input_scale).astype(x.dtype))
    for index,layer in enumerate(draft.model.layers):
        for name in ('gate_proj','up_proj','down_proj'):
            prefix=f'model.layers.{index}.mlp.{name}.'
            base=getattr(layer.mlp,name);linear=CalibratedLinear.__new__(CalibratedLinear);nn.Module.__init__(linear)
            linear.group_size=32;linear.bits=recipe['bits'];linear.mode='affine'
            for field in ('weight','scales','biases','input_scale'):setattr(linear,field,data[prefix+field])
            if 'bias' in base:linear.bias=base.bias
            linear.freeze();setattr(layer.mlp,name,linear)
        assert mx.array_equal(layer.mlp.gate_proj.input_scale,layer.mlp.up_proj.input_scale).item()
        gate_scales.append(layer.mlp.gate_proj.input_scale)
    mx.eval(draft.parameters());return gate_scales


class ScaledPacked:
    def __init__(self,projection,scale):
        assert projection.packed is not None
        self.projection,self.scale=projection,scale
    def __call__(self,x):return self.projection((x/self.scale).astype(x.dtype))


def run(args):
    import mlx.core as mx
    import mlx.nn as nn
    from breeze_proposal_distill import origin,teacher_scores,save_tensors,write_json,slot
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    args.output.mkdir(parents=True,exist_ok=False)
    manifest,reference,transcript,identity,path=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    model=load_model(path,'training');select(model,reference,transcript)
    class Owner:pass
    owner=Owner();owner.depth_decoder=model.depth_decoder;model=None;gc.collect();mx.clear_cache()
    depth=owner.depth_decoder
    modules={name:layer for name,layer in depth.named_modules() if isinstance(layer,nn.QuantizedLinear) and '.mlp.' in name}
    by_id={id(layer.weight):name for name,layer in modules.items()};captured={name:[] for name in modules};ordinary=mx.quantized_matmul
    def capture(x,w,scales,*other,**kw):
        name=by_id.get(id(w))
        if name is not None:captured[name].append(mx.stop_gradient(x.reshape(-1,x.shape[-1])))
        return ordinary(x,w,scales,*other,**kw)
    training=[row for row in json.loads((args.cache/'samples.json').read_text()) if row['phase']=='training'][:args.clips]
    report=dict(identity=identity,purpose='internal_proposal_only',prohibited_voice_training=True,audio_played=False,production_enabled=False,bits=args.bits,calibration_clips=[row['id'] for row in training],layers=[])
    began=time.perf_counter();state={}
    try:
        mx.quantized_matmul=capture
        for row in training:
            slot(warning_minimum=4096);data=mx.load(str(args.cache/row['file']))
            indices=mx.linspace(0,data['hidden'].shape[0]-1,args.frames).astype(mx.int32)
            mx.eval(teacher_scores(owner,data['hidden'][indices],data['codes'][indices]));mx.eval(captured)
        mx.quantized_matmul=ordinary
        for index,layer in enumerate(depth.model.layers):
            for group in ('gate_up','down_proj'):
                slot(warning_minimum=4096)
                names=[f'model.layers.{index}.mlp.{part}' for part in (('gate_proj','up_proj') if group=='gate_up' else ('down_proj',))]
                bases=[modules[name] for name in names]
                x=mx.concatenate(captured[names[0]],axis=0)
                importance=mx.maximum(mx.mean(mx.abs(x.astype(mx.float32)),axis=0),1e-6)
                step=max(1,x.shape[0]//args.samples);sample=x[::step][:args.samples];mx.eval(sample,importance)
                weights=[mx.dequantize(base.weight,base.scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.bfloat16) for base in bases]
                weight=mx.concatenate(weights,axis=0)
                expected=mx.concatenate([ordinary(sample,base.weight,base.scales,transpose=True,group_size=32,bits=8,mode='mxfp8') for base in bases],axis=-1).astype(mx.float32)
                wimportance=mx.maximum(mx.mean(mx.abs(weight.astype(mx.float32)),axis=0),1e-6)
                trials=[];best=None
                for alpha in (0.,.25,.5,.75,1.):
                    scale=mx.ones_like(importance) if alpha==0 else importance**alpha/wimportance**(1-alpha)
                    scale=mx.maximum(scale,1e-4);scale=scale/mx.sqrt(mx.min(scale)*mx.max(scale))
                    transformed=(weight.astype(mx.float32)*scale).astype(mx.bfloat16)
                    if args.mse:
                        from breeze_mse_quantization import quantize
                        variance=mx.mean((x.astype(mx.float32)/scale)**2,axis=0)
                        packed,qscales,biases=quantize(transformed,variance,args.bits)
                    else:packed,qscales,biases=mx.quantize(transformed,group_size=32,bits=args.bits)
                    value=ordinary((sample/scale).astype(sample.dtype),packed,qscales,biases,transpose=True,group_size=32,bits=args.bits)
                    error=mx.mean((value.astype(mx.float32)-expected)**2)/mx.maximum(mx.mean(expected**2),1e-8);mx.eval(error,packed,qscales,biases,scale)
                    loss=float(error.item());trials.append(dict(alpha=alpha,relative_mse=loss))
                    if best is None or loss<best[0]:best=(loss,alpha,packed,qscales,biases,scale)
                _,alpha,packed,qscales,biases,scale=best
                cursor=0
                for name,base in zip(names,bases):
                    count=base.weight.shape[0]
                    for suffix,value in (('weight',packed[cursor:cursor+count]),('scales',qscales[cursor:cursor+count]),('biases',biases[cursor:cursor+count]),('input_scale',scale)):
                        state[name+'.'+suffix]=mx.contiguous(value)
                    cursor+=count
                mx.eval(state)
                row=dict(layer=index,group=group,alpha=alpha,trials=trials)
                report['layers'].append(row);write_json(args.output/'acceptance.json',report);print(json.dumps(row),flush=True)
        save_tensors(args.output/'proposal.safetensors',state)
        origin(args);report.update(complete=True,elapsed_s=time.perf_counter()-began,peak_mlx_mb=mx.get_peak_memory()/1048576)
        import hashlib
        recipe={key:report[key] for key in ('identity','purpose','prohibited_voice_training','audio_played','production_enabled','bits','calibration_clips')}
        recipe['artifact_sha256']=hashlib.sha256((args.output/'proposal.safetensors').read_bytes()).hexdigest();write_json(args.output/'recipe.json',recipe)
    finally:
        mx.quantized_matmul=ordinary;write_json(args.output/'acceptance.json',report)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--bits',type=int,choices=(3,4),default=3);parser.add_argument('--clips',type=int,default=8);parser.add_argument('--frames',type=int,default=8);parser.add_argument('--samples',type=int,default=96);parser.add_argument('--mse',action='store_true');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x11).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
