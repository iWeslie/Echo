"""Silent CPU waveform feasibility test with identical Float32 codec weights.

QA adapters execute the existing MIT mlx-audio waveform structure on CPU;
they never load a different voice, change acoustic codes or open an output.
"""
import argparse,copy,json,os,sys,time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


class CPUWave:
    def __init__(self,raw,full=False,manual_norm=False):
        import torch
        import mlx.core as mx
        import mlx.nn as nn
        import numpy as np
        import torch.nn.functional as F
        from mlx_audio.tts.models.qwen3_tts import speech_tokenizer as source
        self.torch,self.source=torch,source
        self.full=full
        self.ops=SimpleNamespace(transpose=lambda x,axes:x.permute(*axes),exp=torch.exp,sin=torch.sin,power=torch.pow,concatenate=lambda items,axis=0:torch.cat(items,dim=axis),pad=lambda x,pairs:F.pad(x,tuple(value for pair in reversed(pairs) for value in pair)),clip=torch.clamp)
        self.ops.permute=self.ops.transpose
        self.ops.zeros=torch.zeros;self.ops.float32=torch.float32;self.ops.mean=lambda x,axis=None,keepdims=False:torch.mean(x,dim=axis,keepdim=keepdims)
        self.ops.rsqrt=torch.rsqrt;self.ops.arange=torch.arange;self.ops.broadcast_to=torch.broadcast_to;self.ops.cos=torch.cos;self.ops.expand_dims=lambda x,axis:torch.unsqueeze(x,axis)
        self.ops.fast=SimpleNamespace(scaled_dot_product_attention=lambda q,k,v,scale,mask=None:F.scaled_dot_product_attention(q,k,v,attn_mask=mask,scale=scale,enable_gqa=q.shape[1]!=k.shape[1]))
        causal=lambda n:(torch.arange(n)[:,None]<torch.arange(n)[None,:]).to(torch.float32)*torch.finfo(torch.float32).min
        self.nn_ops=SimpleNamespace(gelu=lambda x:x*(1+torch.erf(x/(2**.5)))/2,silu=lambda x:x*torch.sigmoid(x),MultiHeadAttention=SimpleNamespace(create_additive_causal_mask=causal))
        # Clone Python method namespaces, so a concurrent GPU quantizer never
        # observes a temporary torch alias in the original codec module.
        from types import FunctionType
        class Cache:
            def __init__(self):self.offset=0;self.keys=self.values=None
            def update_and_fetch(self,k,v):
                self.keys=k if self.keys is None else torch.cat([self.keys,k],dim=2)
                self.values=v if self.values is None else torch.cat([self.values,v],dim=2)
                self.offset+=k.shape[2];return self.keys,self.values
        classes={};namespace=dict(vars(source),mx=self.ops,nn=self.nn_ops,KVCache=Cache)
        def clone_function(value):
            return FunctionType(value.__code__.replace(co_names=tuple({'transpose':'permute','astype':'to'}.get(name,name) for name in value.__code__.co_names)),namespace,value.__name__,value.__defaults__,value.__closure__)
        namespace.update({key:clone_function(value) for key,value in vars(source).items() if isinstance(value,FunctionType) and value.__module__==source.__name__})
        def private_class(original):
            if original not in classes:
                methods={key:clone_function(value) for key,value in vars(original).items() if isinstance(value,FunctionType)}
                classes[original]=type('CPU'+original.__name__,(original,),methods)
            return classes[original]
        def tensor(value):return torch.from_numpy(np.asarray(value.astype(mx.float32)).copy())
        class Layer(nn.Module):
            def __init__(self,original,kind):
                super().__init__();self.kind=kind;self.weight=tensor(original.weight);self.bias=tensor(original.bias) if 'bias' in original else None
                for key in ('stride','padding','dilation','groups','output_padding','eps'):
                    if hasattr(original,key):setattr(self,key,getattr(original,key))
                if kind=='conv':self.weight=self.weight.permute(0,2,1).contiguous()
                if kind=='transpose':self.weight=self.weight.permute(2,0,1).contiguous()
            def __call__(self,x):
                if self.kind=='embedding':return F.embedding(x.to(torch.int64),self.weight)
                if self.kind=='linear':return F.linear(x,self.weight,self.bias)
                if self.kind=='norm':
                    if manual_norm:
                        centered=x-x.mean(dim=-1,keepdim=True)
                        normalized=centered*torch.rsqrt((centered*centered).mean(dim=-1,keepdim=True)+self.eps)
                        return normalized*self.weight+self.bias
                    return F.layer_norm(x,(self.weight.numel(),),self.weight,self.bias,self.eps)
                if self.kind=='conv':return F.conv1d(x.permute(0,2,1).contiguous(),self.weight,self.bias,stride=self.stride,padding=self.padding,dilation=self.dilation,groups=self.groups).permute(0,2,1)
                return F.conv_transpose1d(x.permute(0,2,1).contiguous(),self.weight,self.bias,stride=self.stride,padding=self.padding,output_padding=self.output_padding,dilation=self.dilation).permute(0,2,1)
        class Upsample(nn.Module):
            def __init__(self,original):
                super().__init__();self.conv=convert(original.conv);self.trim_right=original.trim_right;self._overflow=None
            def step(self,x):
                y=self.conv(x)
                if self._overflow is not None:
                    size=self._overflow.shape[1];overlap=y[:,:size,:]+self._overflow
                    if self.conv.bias is not None:overlap=overlap-self.conv.bias
                    y=torch.cat([overlap,y[:,size:,:]],dim=1)
                if self.trim_right:self._overflow=y[:,-self.trim_right:,:];y=y[:,:-self.trim_right,:]
                return y
            def reset_state(self):self._overflow=None
        def convert(module):
            if isinstance(module,list):return [convert(item) for item in module]
            if isinstance(module,nn.ConvTranspose1d):return Layer(module,'transpose')
            if isinstance(module,nn.Conv1d):return Layer(module,'conv')
            if isinstance(module,nn.Linear):return Layer(module,'linear')
            if isinstance(module,nn.LayerNorm):return Layer(module,'norm')
            if isinstance(module,nn.Embedding):return Layer(module,'embedding')
            if type(module).__name__=='Upsample':return Upsample(module)
            if isinstance(module,nn.Module):
                if 'streaming_step' in vars(module):object.__delattr__(module,'streaming_step')
                if hasattr(module,'reset_state'):module.reset_state()
                for key,value in list(module.items()):
                    if isinstance(value,nn.Module):module[key]=convert(value)
                    elif isinstance(value,list):module[key]=convert(value)
                    elif isinstance(value,mx.array):module[key]=tensor(value)
                if type(module).__module__==source.__name__:
                    object.__setattr__(module,'__class__',private_class(type(module)))
                return module
            return module
        if full:
            copied=copy.deepcopy(raw);copied.reset_streaming_state();self.raw=convert(copied)
        else:
            self.groups=[[convert(item) for item in group] for group in copy.deepcopy(raw.upsample)]
            self.layers=[convert(item) for item in copy.deepcopy(raw.decoder)]
    def reset(self):
        if self.full:self.raw.reset_streaming_state();return
        for root in [*sum(self.groups,[]),*self.layers]:
            for _,module in root.named_modules():
                if hasattr(module,'reset_state'):module.reset_state()
    def __call__(self,hidden):
        import torch
        with torch.inference_mode():
            if self.full:return self.raw.streaming_step(hidden)
            for group in self.groups:hidden=group[1].step(group[0](hidden))
            wave=self.layers[0].step(hidden)
            for layer in self.layers[1:-2]:wave=layer.step(wave)
            return torch.clamp(self.layers[-1].step(self.layers[-2](wave)).permute(0,2,1),-1,1)


def run(args):
    import mlx.core as mx
    import numpy as np
    from breeze_proposal_distill import origin,slot
    from voicedock.qwen_codec import repair_streaming_upsamples,compile_streaming_wave
    args.output.mkdir(parents=True,exist_ok=False);_,_,_,identity,path=origin(args)
    from mlx_audio.tts.models.breeze_tts.breeze_tts import Model
    tokenizer=Model._load_audio_tokenizer(path/'audio_tokenizer');raw=tokenizer.decoder;mx.eval(raw.parameters());repair_streaming_upsamples(raw);compile_streaming_wave(raw)
    entries=json.loads((args.cache/'samples.json').read_text());codes=None
    for row in entries:
        values=mx.load(str(args.cache/row['file']))['codes']
        if values.shape[0]>=args.frames:codes=values[:args.frames].T[None,:,:];break
    assert codes is not None;mx.eval(codes);report=dict(identity=identity,audio_played=False,production_enabled=False,cases=[])
    expected=[];times=[];raw.reset_streaming_state()
    for index in range(args.frames):
        slot(warning_minimum=4096);began=time.perf_counter();wave=raw.streaming_step(codes[:,:,index:index+1]);mx.eval(wave);times.append((time.perf_counter()-began)*1000);expected.append(np.asarray(wave).copy())
    report['gpu_ms']=times;reference=np.concatenate(expected,axis=-1)
    hidden=[];raw.reset_streaming_state();raw._transformer_cache=raw.pre_transformer.make_cache()
    for index in range(args.frames):
        if args.full:hidden.append(np.asarray(codes[:,:,index:index+1]).copy());continue
        value=mx.transpose(raw.quantizer.decode(codes[:,:,index:index+1]),(0,2,1));value=raw.pre_conv.step(value);value=raw.pre_transformer(value,cache=raw._transformer_cache);mx.eval(value);hidden.append(np.asarray(value).copy())
    raw.reset_streaming_state()
    import torch
    torch.set_num_interop_threads(1)
    if args.production:
        from voicedock.breeze_cpu_codec import CPUCodec
        assert args.full
        cpu=CPUCodec(raw)
    else:cpu=CPUWave(raw,args.full)
    for threads in (1,2,4):
        torch.set_num_threads(threads);cpu.reset();waves=[];timings=[]
        for value in hidden:
            slot(warning_minimum=4096);began=time.perf_counter();wave=cpu(value if args.production else torch.from_numpy(value));timings.append((time.perf_counter()-began)*1000);waves.append(wave.copy() if args.production else wave.numpy().copy())
        result=np.concatenate(waves,axis=-1);error=result.astype(np.float64)-reference.astype(np.float64)
        row=dict(threads=threads,ms=timings,median_ms=float(np.median(timings[2:])),max_ms=max(timings[2:]),max_error=float(abs(error).max()),snr_db=float(10*np.log10(np.sum(reference.astype(np.float64)**2)/max(np.sum(error**2),1e-30))))
        report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(row),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--frames',type=int,default=24);parser.add_argument('--full',action='store_true');parser.add_argument('--production',action='store_true');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
