"""Private quantization-aware proposal correction; never modifies a voice.

Fixed quantization grids, low-rank straight-through optimization, original
attention and output heads. Export contains only folded proposal weights.
The full original Breeze must still verify every proposed audio token.
"""
import argparse,copy,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    import numpy as np
    from mlx.utils import tree_flatten,tree_map
    from breeze_proposal_distill import origin,teacher_scores,feature_name,slot,write_json,save_tensors
    from breeze_cdf_calibration import probabilities
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    args.output.mkdir(parents=True,exist_ok=False);began=time.perf_counter()
    manifest,reference,transcript,identity,path=origin(args)
    parent=json.loads((args.calibration/'recipe.json').read_text());assert parent['identity']==identity and parent['bits']==4
    source=args.calibration/'proposal.safetensors';assert hashlib.sha256(source.read_bytes()).hexdigest()==parent['artifact_sha256']
    calibrated=mx.load(str(source));model=load_model(path,'training');select(model,reference,transcript)
    draft=copy.deepcopy(model.depth_decoder);model=None;gc.collect();mx.clear_cache();draft.freeze();mx.random.seed(29017)
    class QATLinear(nn.Module):
        def __init__(self,base,prefix):
            super().__init__();self.base=base;self.input_scale=calibrated[prefix+'input_scale'];self.scales=calibrated[prefix+'scales'];self.biases=calibrated[prefix+'biases']
            n,k=base.weight.shape[0],base.weight.shape[1]*4
            self.lora_a=(mx.random.normal((k,args.rank))*.01).astype(mx.float32);self.lora_b=mx.zeros((args.rank,n),mx.float32)
            self.freeze();self.unfreeze(keys=['lora_a','lora_b'])
        def weights(self):
            base=mx.dequantize(self.base.weight,self.base.scales,group_size=32,bits=8,mode='mxfp8',dtype=mx.bfloat16).astype(mx.float32)
            return (base*self.input_scale+2*(self.lora_a@self.lora_b).T).astype(mx.bfloat16)
        def quantized(self):
            w=self.weights();n,k=w.shape
            codes=mx.clip(mx.round((w.reshape(n,k//32,32).astype(mx.float32)-self.biases[...,None])/self.scales[...,None]),0,15)
            return codes,(codes*self.scales[...,None]+self.biases[...,None]).reshape(n,k).astype(mx.bfloat16)
        def __call__(self,x):
            w=self.weights();_,deq=self.quantized();effective=mx.stop_gradient(deq)+(w-mx.stop_gradient(w))
            return (x/self.input_scale).astype(x.dtype)@effective.T
    for index,layer in enumerate(draft.model.layers):
        for name in ('gate_proj','up_proj','down_proj'):
            setattr(layer.mlp,name,QATLinear(getattr(layer.mlp,name),f'model.layers.{index}.mlp.{name}.'))
    class Owner:pass
    owner=Owner();owner.depth_decoder=draft
    phases={};rows=json.loads((args.cache/'samples.json').read_text())
    for phase in ('training','validation'):
        selected=[row for row in rows if row['phase']==phase];data=[mx.load(str(args.cache/row['file'])) for row in selected]
        phases[phase]={key:mx.concatenate([item[key] for item in data]) for key in ('hidden','codes','logits')}
        phases[phase]['features']=mx.concatenate([mx.load(str(args.cache/feature_name(row,[2,5,8,11])))['features'][:,-1,1:,:] for row in selected]);mx.eval(phases[phase])
    report=dict(identity=identity,purpose='internal_proposal_only',prohibited_voice_training=True,audio_played=False,production_enabled=False,history=[],rank=args.rank)
    report['trainable_parameters']=sum(value.size for _,value in tree_flatten(draft.trainable_parameters()))
    def loss(hidden,codes,truth,features):
        predicted,trace=teacher_scores(owner,hidden,codes,[11]);logq,q=probabilities(predicted);_,p=probabilities(truth)
        ce=-mx.mean(mx.sum(mx.where(p>0,p*logq,0),axis=-1))
        scale=mx.maximum(mx.mean(features.astype(mx.float32)**2,axis=-1,keepdims=True),1e-6)
        mse=mx.mean((trace[:,0,1:,:].astype(mx.float32)-features.astype(mx.float32))**2/scale)
        return ce+.1*mse+.1*(1-mx.mean(mx.sum(mx.minimum(p,q),axis=-1)))
    def evaluate():
        data=phases['validation'];values=[]
        for offset in range(0,data['hidden'].shape[0],args.batch):
            slot(warning_minimum=4096);logits=teacher_scores(owner,data['hidden'][offset:offset+args.batch],data['codes'][offset:offset+args.batch]);_,p=probabilities(data['logits'][offset:offset+args.batch]);_,q=probabilities(logits)
            score=mx.mean(mx.sum(mx.minimum(p,q),axis=-1));mx.eval(score);values.append((float(score.item()),q.shape[0]))
        return sum(value*n for value,n in values)/sum(n for _,n in values)
    def export():
        state={}
        for index,layer in enumerate(draft.model.layers):
            for name in ('gate_proj','up_proj','down_proj'):
                module=getattr(layer.mlp,name);codes,_=module.quantized();n=module.base.weight.shape[0]
                packed=mx.sum(codes.astype(mx.uint32).reshape(n,-1,8)<<(mx.arange(8,dtype=mx.uint32)*4),axis=-1)
                prefix=f'model.layers.{index}.mlp.{name}.'
                state.update({prefix+key:value for key,value in [('weight',packed),('scales',module.scales),('biases',module.biases),('input_scale',module.input_scale)]});mx.eval(state)
        save_tensors(args.output/'proposal.safetensors',state)
        recipe=dict(parent,quantization_aware=True,artifact_sha256=hashlib.sha256((args.output/'proposal.safetensors').read_bytes()).hexdigest())
        write_json(args.output/'recipe.json',recipe);save_tensors(args.output/'qat.safetensors',dict(tree_flatten(draft.trainable_parameters())))
    baseline=evaluate();report['baseline']=baseline;best=baseline;export();write_json(args.output/'acceptance.json',dict(report,complete=True))
    print(json.dumps(dict(stage='qat',baseline=baseline,parameters=report['trainable_parameters'])),flush=True)
    optimizer=optim.Adam(learning_rate=args.learning_rate);optimizer.init(draft.trainable_parameters());gradient=nn.value_and_grad(draft,loss);training=phases['training']
    def step(indices):
        value,grads=gradient(training['hidden'][indices],training['codes'][indices],training['logits'][indices],training['features'][indices])
        norm=mx.sqrt(mx.sum(mx.stack([mx.sum(g.astype(mx.float32)**2) for _,g in tree_flatten(grads)])))
        factor=mx.minimum(mx.array(1.),1/mx.maximum(norm,1e-8));optimizer.update(draft,tree_map(lambda g:g*factor,grads));return value,norm
    step=mx.compile(step,inputs=[draft.state,optimizer.state],outputs=[draft.state,optimizer.state]);rng=np.random.default_rng(29017)
    for index in range(args.steps):
        slot(warning_minimum=4096);indices=mx.array(rng.integers(training['hidden'].shape[0],size=args.batch),mx.int32)
        value,norm=step(indices);mx.eval(value,norm,draft.trainable_parameters(),optimizer.state)
        if not np.isfinite(float(value.item())) or not np.isfinite(float(norm.item())):raise ValueError('Nonfinite proposal correction')
        if (index+1)%10==0:
            row=dict(step=index+1,loss=float(value.item()),elapsed_s=time.perf_counter()-began)
            if (index+1)%args.evaluate_every==0:
                row['validation']=evaluate()
                if row['validation']>best:best=row['validation'];export()
            report['history'].append(row);write_json(args.output/'acceptance.json',dict(report,complete=True,selected_overlap=best));print(json.dumps(row),flush=True)
    origin(args);report.update(complete=True,selected_overlap=best,elapsed_s=time.perf_counter()-began,peak_mlx_mb=mx.get_peak_memory()/1048576);write_json(args.output/'acceptance.json',report)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--calibration',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--rank',type=int,default=32);parser.add_argument('--steps',type=int,default=1000);parser.add_argument('--batch',type=int,default=4);parser.add_argument('--evaluate-every',type=int,default=100);parser.add_argument('--learning-rate',type=float,default=3e-4);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x11).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
