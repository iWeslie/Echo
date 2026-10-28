"""QA-only Float32 Core ML CPU waveform export, original codec weights."""
import argparse,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
sys.path.insert(0,str(Path('Artifacts/qa/breeze-performance-2026-10-26/coreml-deps').resolve()))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from breeze_proposal_distill import origin
    from voicedock.qwen_codec import repair_streaming_upsamples
    args.output.mkdir(parents=True,exist_ok=args.reuse);_,_,_,identity,path=origin(args)
    from mlx_audio.tts.models.breeze_tts.breeze_tts import Model
    raw=Model._load_audio_tokenizer(path/'audio_tokenizer').decoder;repair_streaming_upsamples(raw);mx.eval(raw.parameters())
    import torch
    torch.set_num_threads(1);torch.set_num_interop_threads(1)
    from breeze_cpu_wave import CPUWave
    cpu=CPUWave(raw,manual_norm=args.manual_norm);example=torch.zeros((1,1,raw.config.latent_dim));cpu(example)
    slots=[(module,field) for root in [*sum(cpu.groups,[]),*cpu.layers] for _,module in root.named_modules() for field in ('_buffer','_overflow') if isinstance(getattr(module,field,None),torch.Tensor)]
    assert len({(id(module),field) for module,field in slots})==len(slots)
    buffers=tuple(getattr(module,field).clone() for module,field in slots)
    class Trace(torch.nn.Module):
        def forward(self,hidden,*state):
            for (module,field),value in zip(slots,state):setattr(module,field,value)
            audio=cpu(hidden)
            return (audio,*tuple(getattr(module,field) for module,field in slots))
    if args.polysin:
        def precise_sin(x):
            periods=torch.round(x*(1/(2*np.pi)))
            y=(x-periods*6.28125)-periods*0.00193530717958647692528
            y=torch.where(y>np.pi/2,(3.140625-y)+0.00096765358979323846,y)
            y=torch.where(y<-np.pi/2,(-3.140625-y)-0.00096765358979323846,y)
            z=y*y
            return y*(1+z*(-1/6+z*(1/120+z*(-1/5040+z*(1/362880+z*(-1/39916800+z/6227020800))))))
        cpu.ops.sin=precise_sin
    traced=torch.jit.trace(Trace().eval(),(example,*buffers),check_trace=False)
    cpu.ops.sin=torch.sin
    (args.output/'traced.txt').write_text(str(traced.graph))
    print(json.dumps(dict(stage='traced',states=len(slots))),flush=True)
    import coremltools as ct
    # coremltools 9 predates NumPy's removal of int(length-one-array).
    # Keep the correction private to this export process and only scalar casts.
    from coremltools.converters.mil.frontend.torch import ops as ct_ops
    original_cast=ct_ops._cast
    def scalar_cast(context,node,dtype,dtype_name):
        value=ct_ops._get_inputs(context,node,expected=1)[0]
        if value.can_be_folded_to_const() and np.asarray(value.val).size==1:
            result=ct_ops.mb.const(val=dtype(np.asarray(value.val).item()),name=node.name)
            context.add(result,node.name)
        else:original_cast(context,node,dtype,dtype_name)
    ct_ops._cast=scalar_cast
    names=['hidden',*[f's{index}' for index in range(len(slots))]]
    outputs=['audio',*[f'o{index}' for index in range(len(slots))]]
    shape=ct.EnumeratedShapes(shapes=[(1,count,raw.config.latent_dim) for count in (1,2,3)],default=tuple(example.shape))
    inputs=[ct.TensorType(name='hidden',shape=shape,dtype=np.float32),*[ct.TensorType(name=name,shape=tuple(value.shape),dtype=np.float32) for name,value in zip(names[1:],buffers)]]
    file=args.output/'Wave.mlpackage'
    if not args.reuse:
        pipeline=ct.PassPipeline.DEFAULT
        if args.strict:pipeline.remove_passes({'common::fuse_gelu_exact','common::fuse_gelu_tanh_approximation','common::fuse_layernorm_or_instancenorm','common::fuse_conv_scale','common::fuse_conv_bias','common::fuse_conv_batchnorm'})
        converted=ct.convert(traced,source='pytorch',convert_to='mlprogram',minimum_deployment_target=ct.target.macOS15,compute_precision=ct.precision.FLOAT32,inputs=inputs,outputs=[ct.TensorType(name=name) for name in outputs],skip_model_load=True,pass_pipeline=pipeline)
        converted.save(str(file));print(json.dumps(dict(stage='converted')),flush=True)
    initial={}
    for name,(module,field),value in zip(names[1:],slots,buffers):
        if field=='_overflow' and module.conv.bias is not None:initial[name]=np.broadcast_to(module.conv.bias.numpy()[None,None,:],tuple(value.shape)).copy()
        else:initial[name]=np.zeros(tuple(value.shape),np.float32)
    np.savez(args.output/'initial.npz',**initial)
    report=dict(identity=identity,audio_played=False,production_enabled=False,precision='float32',inputs=names,outputs=outputs,cases=[])
    runtime=ct.models.MLModel(str(file),compute_units=ct.ComputeUnit.CPU_ONLY)
    entries=json.loads((args.cache/'samples.json').read_text());codes=None
    for row in entries:
        candidate=mx.load(str(args.cache/row['file']))['codes']
        if candidate.shape[0]>=24:codes=candidate[:24].T[None,:,:];break
    assert codes is not None;raw.reset_streaming_state();raw._transformer_cache=raw.pre_transformer.make_cache();hiddens=[]
    for index in range(24):
        hidden=mx.transpose(raw.quantizer.decode(codes[:,:,index:index+1]),(0,2,1));hidden=raw.pre_conv.step(hidden);hidden=raw.pre_transformer(hidden,cache=raw._transformer_cache);mx.eval(hidden);hiddens.append(np.asarray(hidden).copy())
    for count in (1,2,3):
        cpu.reset();state={key:value.copy() for key,value in initial.items()};traced_state=tuple(torch.from_numpy(initial[name]) for name in names[1:]);times=[];expected=[];actual=[];trace_errors=[];chunk_errors=[];trace_times=[]
        for start in range(0,24,count):
            hidden=np.concatenate(hiddens[start:start+count],axis=1);reference=cpu(torch.from_numpy(hidden)).numpy().copy();began=time.perf_counter();result=runtime.predict(dict(hidden=hidden,**state));times.append((time.perf_counter()-began)*1000)
            expected.append(reference);actual.append(result['audio']);state={name:result[out] for name,out in zip(names[1:],outputs[1:])};chunk_errors.append(float(abs(reference-result['audio']).max()))
            mark=time.perf_counter();trace_result=traced(torch.from_numpy(hidden),*traced_state);trace_times.append((time.perf_counter()-mark)*1000);traced_state=trace_result[1:];trace_errors.append(float(abs(reference-trace_result[0].numpy()).max()))
        a,b=np.concatenate(expected,axis=-1),np.concatenate(actual,axis=-1);error=a.astype(np.float64)-b.astype(np.float64)
        row=dict(frames=count,median_ms=float(np.median(times[2:])),max_ms=max(times[2:]),times=times,max_error=float(abs(error).max()),snr_db=float(10*np.log10(np.sum(a.astype(np.float64)**2)/max(np.sum(error**2),1e-30))),chunk_errors=chunk_errors,traced_errors=trace_errors,traced_ms=trace_times)
        report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--reuse',action='store_true');parser.add_argument('--strict',action='store_true');parser.add_argument('--polysin',action='store_true');parser.add_argument('--manual-norm',action='store_true');args=parser.parse_args();run(args)
