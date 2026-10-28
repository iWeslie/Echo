"""QA-only feature transition proposal; never connects directly to a codec.

Inspired by feature-and-shifted-token proposals in Li et al., EAGLE,
https://arxiv.org/abs/2401.15077. This small MLP is an experiment, not the
published EAGLE implementation, and no paper speedup is assumed on this Mac.
"""
import argparse,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
import mlx.core as mx
import mlx.nn as nn
from breeze_proposal_distill import origin,call,save_tensors,write_json,feature_name


class Transition(nn.Module):
    def __init__(self,inner=4096):
        super().__init__()
        self.slot_embedding=nn.Embedding(15,1024)
        self.gate_up=nn.Linear(2048,inner*2,bias=False)
        self.down=nn.Linear(inner,1024,bias=False)
        self.down.weight=mx.zeros_like(self.down.weight)
        self.set_dtype(mx.bfloat16)

    def __call__(self,previous,token,head):
        from mlx_audio.lm.models.activations import swiglu
        scale=mx.sqrt(mx.mean(previous.astype(mx.float32)**2,axis=-1,keepdims=True)+1e-6)
        feature=mx.fast.rms_norm(previous,None,1e-6)+self.slot_embedding(mx.array(head,mx.int32))
        token=mx.fast.rms_norm(token,None,1e-6)
        gate,up=mx.split(self.gate_up(mx.concatenate([feature,token],axis=-1)),2,axis=-1)
        return previous+(scale*self.down(swiglu(gate,up))).astype(previous.dtype)


class CausalTransition(nn.Module):
    """One small causal layer over verified features and shifted codec IDs."""
    def __init__(self,inner=4096,conditioned=False):
        super().__init__()
        self.conditioned=conditioned
        self.slot_embedding=nn.Embedding(15,1024)
        self.merge=nn.Linear(4096 if conditioned else 2048,1024,bias=False)
        self.attention_norm=nn.RMSNorm(1024)
        self.qkv=nn.Linear(1024,1536,bias=False)
        self.attention_out=nn.Linear(1024,1024,bias=False)
        self.mlp_norm=nn.RMSNorm(1024)
        self.gate_up=nn.Linear(1024,inner*2,bias=False)
        self.down=nn.Linear(inner,1024,bias=False)
        self.result_norm=nn.RMSNorm(1024)
        self.result=nn.Linear(1024,1024,bias=False)
        self.result.weight=mx.zeros_like(self.result.weight)
        self.set_dtype(mx.bfloat16)

    def inputs(self,previous,token,start=0,condition=None):
        previous=mx.fast.rms_norm(previous,None,1e-6)
        token=mx.fast.rms_norm(token,None,1e-6)
        positions=mx.minimum(mx.arange(previous.shape[1])+start,14)
        pieces=[previous,token]
        if self.conditioned:
            if condition is None:raise ValueError('Conditioned proposal requires original backbone states')
            condition=mx.fast.rms_norm(condition,None,1e-6)
            pieces.append(mx.broadcast_to(condition[:,None,:],(*previous.shape[:2],condition.shape[-1])))
        return self.merge(mx.concatenate(pieces,axis=-1))+self.slot_embedding(positions)

    def cache_vectors(self,previous,token,start=0,condition=None):
        value=self.inputs(previous,token,start,condition);batch,length,_=value.shape
        q,k,v=mx.split(self.qkv(self.attention_norm(value)),[1024,1280],axis=-1)
        return k.reshape(batch,length,2,128).transpose(0,2,1,3),v.reshape(batch,length,2,128).transpose(0,2,1,3)

    def __call__(self,previous,token,start=0,cache=None,condition=None):
        from mlx_audio.lm.models.activations import swiglu
        value=self.inputs(previous,token,start,condition);batch,length,_=value.shape
        q,k,v=mx.split(self.qkv(self.attention_norm(value)),[1024,1280],axis=-1)
        q=q.reshape(batch,length,8,128).transpose(0,2,1,3)
        k=k.reshape(batch,length,2,128).transpose(0,2,1,3);v=v.reshape(batch,length,2,128).transpose(0,2,1,3)
        if cache is not None:
            k,v=cache.update_and_fetch(k,v);mask=mx.arange(k.shape[2])<=start
        else:mask=mx.tri(length,dtype=mx.bool_)
        attended=mx.fast.scaled_dot_product_attention(q,k,v,scale=128**-.5,mask=mask)
        value=value+self.attention_out(attended.transpose(0,2,1,3).reshape(batch,length,1024))
        gate,up=mx.split(self.gate_up(self.mlp_norm(value)),2,axis=-1)
        value=value+self.down(swiglu(gate,up))
        scale=mx.sqrt(mx.mean(previous.astype(mx.float32)**2,axis=-1,keepdims=True)+1e-6)
        return previous+(scale*self.result(self.result_norm(value))).astype(previous.dtype)


def filtered_proxy(teacher,predicted):
    """Training proxy for default clone sampling, not a target-equivalence test."""
    def values(logits):
        logits=nn.log_softmax(logits.astype(mx.bfloat16),axis=-1)
        rejected=mx.argpartition(-logits,kth=49,axis=-1)[...,50:]
        return mx.put_along_axis(logits,rejected,mx.array(-float('inf'),logits.dtype),axis=-1)/.9
    p,q=values(teacher),values(predicted)
    overlap=mx.mean(mx.sum(mx.minimum(nn.softmax(p.astype(mx.float32),axis=-1),nn.softmax(q.astype(mx.float32),axis=-1)),axis=-1))
    draws=[]
    for seed in range(4):
        key=mx.random.key(17291+seed)
        draws.append(mx.mean((mx.random.categorical(p,key=key)==mx.random.categorical(q,key=key)).astype(mx.float32)))
    agreement=mx.mean(mx.stack(draws));mx.eval(overlap,agreement)
    return float(overlap),float(agreement)


def train_causal(args,depth,phases,vocab):
    import numpy as np
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten,tree_map
    mx.random.seed(17291);proposal=CausalTransition(args.inner,args.conditioned)
    checkpoint=args.output/'proposal.safetensors'
    if checkpoint.exists():proposal.load_weights(list(mx.load(str(checkpoint)).items()),strict=True)
    elif args.initial_checkpoint:proposal.load_weights(list(mx.load(str(args.initial_checkpoint)).items()),strict=True)
    if args.fp32_master:proposal.set_dtype(mx.float32)
    trainset,validset=phases['training'],phases['validation'];began=time.perf_counter()
    report=dict(history=[],parameters=sum(x.size for _,x in tree_flatten(proposal.parameters())))
    def scores(feature):return mx.matmul(depth.model.norm(feature).transpose(1,0,2),depth.codebooks_head.weight).transpose(1,0,2)[...,:vocab].astype(mx.float32)
    def measures(predicted,truth,teacher):
        teacher=teacher[...,:vocab].astype(mx.float32)
        if args.overlap_objective:
            from breeze_cdf_calibration import probabilities
            _,p=probabilities(teacher.astype(mx.bfloat16));logq,q=probabilities(scores(predicted).astype(mx.bfloat16))
            ce=-mx.mean(mx.sum(mx.where(p>0,p*logq,0),axis=-1))+.1*(1-mx.mean(mx.sum(mx.minimum(p,q),axis=-1)))
        else:ce=-mx.mean(mx.sum(nn.softmax(teacher,axis=-1)*nn.log_softmax(scores(predicted),axis=-1),axis=-1))
        scale=mx.maximum(mx.mean(truth.astype(mx.float32)**2,axis=-1,keepdims=True),1e-6)
        return ce+args.feature_weight*mx.mean((predicted.astype(mx.float32)-truth.astype(mx.float32))**2/scale)
    def loss(previous,tokens,truth,teacher,condition):
        predicted=proposal(previous,tokens,condition=condition);value=measures(predicted,truth,teacher)
        if args.rollout>1:
            noisy=mx.concatenate([previous[:,:1,:],predicted[:,:-1,:]],axis=1)
            value=(value+measures(proposal(noisy,tokens,condition=condition),truth,teacher))/2
        return value
    def evaluate_inner():
        aggregates=[]
        for offset in range(0,validset['previous'].shape[0],args.batch):
            def one():
                original=validset['previous'][offset:offset+args.batch];previous=original;rows=[]
                p=nn.softmax(validset['logits'][offset:offset+args.batch,...,:vocab].astype(mx.float32)/.7,axis=-1)
                for step in range(args.rollout):
                    predicted=proposal(previous,validset['tokens'][offset:offset+args.batch],condition=validset['condition'][offset:offset+args.batch])
                    logits=scores(predicted);q=nn.softmax(logits/.7,axis=-1);value=mx.mean(mx.sum(mx.minimum(p,q),axis=-1));mx.eval(value)
                    if args.overlap_objective:
                        from breeze_cdf_calibration import probabilities,intervals,agreement
                        teacher=validset['logits'][offset:offset+args.batch,...,:vocab].astype(mx.bfloat16);current=logits.astype(mx.bfloat16)
                        _,pp=probabilities(teacher);_,qq=probabilities(current)
                        f=mx.mean(mx.sum(mx.minimum(pp,qq),axis=-1));c=agreement(intervals(teacher),intervals(current));mx.eval(f,c);filtered,coupled=float(f),float(c)
                    else:filtered,coupled=filtered_proxy(validset['logits'][offset:offset+args.batch,...,:vocab],logits)
                    rows.append(dict(step=step,overlap=float(value),filtered=filtered,coupled=coupled,count=original.shape[0]));previous=mx.concatenate([original[:,:1,:],predicted[:,:-1,:]],axis=1)
                return rows
            aggregates.extend(call(one))
        return {f'{metric}_{step+1}':sum(row[metric]*row['count'] for row in aggregates if row['step']==step)/sum(row['count'] for row in aggregates if row['step']==step) for step in range(args.rollout) for metric in ('overlap','filtered','coupled')}
    def evaluate():
        if not args.fp32_master:return evaluate_inner()
        master=list(tree_flatten(proposal.parameters()))
        try:
            proposal.set_dtype(mx.bfloat16);return evaluate_inner()
        finally:proposal.load_weights(master,strict=True)
    selection_metric='filtered' if args.overlap_objective else 'coupled'
    report['baseline']=evaluate();best=sum(report['baseline'][f'{selection_metric}_{step+1}'] for step in range(args.rollout))/args.rollout
    print(json.dumps({'stage':'causal_training','baseline':report['baseline'],'parameters':report['parameters']}),flush=True)
    optimizer=optim.Adam(learning_rate=args.learning_rate);gradient=nn.value_and_grad(proposal,loss)
    def step(indices):
        value,grads=gradient(trainset['previous'][indices],trainset['tokens'][indices],trainset['following'][indices],trainset['logits'][indices],trainset['condition'][indices])
        norm=mx.sqrt(mx.sum(mx.stack([mx.sum(x.astype(mx.float32)**2) for _,x in tree_flatten(grads)])));mx.eval(value,norm)
        if not np.isfinite(float(value)) or not np.isfinite(float(norm)):raise ValueError('Nonfinite causal transition gradient')
        factor=mx.minimum(mx.array(1.),1/mx.maximum(norm,1e-8));optimizer.update(proposal,tree_map(lambda x:x*factor,grads));mx.eval(proposal.parameters(),optimizer.state);return float(value)
    rng=np.random.default_rng(17291)
    for index in range(args.steps):
        indices=mx.array(rng.integers(0,trainset['previous'].shape[0],size=args.batch),mx.int32);value=call(step,indices)
        if (index+1)%50==0:
            entry=dict(step=index+1,loss=value,elapsed_s=time.perf_counter()-began)
            if (index+1)%args.evaluate_every==0:
                entry['validation']=evaluate();score=sum(entry['validation'][f'{selection_metric}_{step+1}'] for step in range(args.rollout))/args.rollout
                if score>best:
                    best=score;save_tensors(checkpoint,{key:value.astype(mx.bfloat16) if args.fp32_master else value for key,value in tree_flatten(proposal.parameters())})
            report['history'].append(entry);write_json(args.output/'progress.json',report);print(json.dumps(entry),flush=True)
    report['final']=evaluate();report['selected_overlap']=best
    return report


def train(args):
    import numpy as np
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten,tree_map
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    manifest,reference,transcript,identity,path=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    args.output.mkdir(parents=True,exist_ok=True)
    binding=dict(identity=identity,architecture=('shifted-feature-causal-v2' if args.conditioned else 'shifted-feature-causal-v1') if args.causal else 'shifted-feature-mlp-v1',inner=args.inner,production_enabled=False,audio_played=False)
    if args.overlap_objective:binding['objective']='filtered-target-kl-overlap-v1'
    if args.initial_checkpoint:binding['initial_checkpoint_sha256']=hashlib.sha256(args.initial_checkpoint.read_bytes()).hexdigest()
    if args.fp32_master:binding['master_dtype']='float32';binding['validated_inference_dtype']='bfloat16'
    on_policy=None
    if args.on_policy:
        source=args.on_policy/'manifest.json';on_policy=json.loads(source.read_text())
        assert on_policy['identity']==identity and on_policy['purpose']=='internal_proposal_only' and on_policy['prohibited_voice_training'] is True
        assert {row['phase'] for row in on_policy['samples']}=={'training','validation'}
        binding['on_policy_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
    file=args.output/'recipe.json'
    if file.exists():assert json.loads(file.read_text())==binding
    else:write_json(file,binding)
    model=depth=proposal=None;report=dict(binding,history=[]);began=time.perf_counter()
    try:
        model=call(load_model,path,'training');call(select,model,reference,transcript)
        vocab=model.vocab_size;depth=model.depth_decoder;depth.model.pop('layers');model=None;gc.collect();mx.clear_cache()
        phases={}
        for phase in ('training','validation'):
            selected=[row for row in manifest['samples'] if row['phase']==phase]
            items=[mx.load(str(args.cache/(row['id']+'-teacher.safetensors'))) for row in selected]
            traces=[mx.load(str(args.cache/feature_name(row,[2,5,8,11])))['features'][:,-1,:,:] for row in selected]
            codes=mx.concatenate([item['codes'] for item in items],axis=0)
            previous=mx.concatenate([trace[:,:-1,:] for trace in traces],axis=0)
            following=mx.concatenate([trace[:,1:,:] for trace in traces],axis=0)
            logits=mx.concatenate([item['logits'] for item in items],axis=0)
            pieces=[]
            for offset in range(0,codes.shape[0],8):
                def embed():
                    ids=codes[offset:offset+8,:15]+mx.arange(15)*depth.model.vocab_size
                    value=depth.model.inputs_embeds_projector(depth.model.embed_tokens(ids).astype(depth.model.norm.weight.dtype));mx.eval(value);return value
                pieces.append(call(embed))
            phases[phase]=dict(previous=previous,following=following,logits=logits,tokens=mx.concatenate(pieces,axis=0),condition=mx.concatenate([item['hidden'] for item in items],axis=0));mx.eval(phases[phase])
            if on_policy:
                generated=[mx.load(str(args.on_policy/row['file'])) for row in on_policy['samples'] if row['phase']==phase]
                generated_codes=mx.concatenate([item['codes'] for item in generated],axis=0)
                generated_features=mx.concatenate([item['features'] for item in generated],axis=0)
                generated_tokens=[]
                for offset in range(0,generated_codes.shape[0],8):
                    def embed_generated():
                        ids=generated_codes[offset:offset+8,:15]+mx.arange(15)*depth.model.vocab_size
                        value=depth.model.inputs_embeds_projector(depth.model.embed_tokens(ids).astype(depth.model.norm.weight.dtype));mx.eval(value);return value
                    generated_tokens.append(call(embed_generated))
                additional=dict(previous=generated_features[:,:-1,:],following=generated_features[:,1:,:],logits=mx.concatenate([item['logits'] for item in generated],axis=0),tokens=mx.concatenate(generated_tokens,axis=0),condition=mx.concatenate([item['hidden'] for item in generated],axis=0))
                for key,value in additional.items():phases[phase][key]=mx.concatenate([phases[phase][key],value],axis=0)
                mx.eval(phases[phase])
        report['frames']={phase:data['previous'].shape[0] for phase,data in phases.items()}
        if args.causal:
            report.update(train_causal(args,depth,phases,vocab));origin(args);return
        mx.random.seed(17291);proposal=Transition(args.inner)
        checkpoint=args.output/'proposal.safetensors'
        if checkpoint.exists():proposal.load_weights(list(mx.load(str(checkpoint)).items()),strict=True)
        trainset,validset=phases['training'],phases['validation']
        def scores(features,head):return (depth.model.norm(features)@depth.codebooks_head.weight[head])[...,:vocab].astype(mx.float32)
        def one_loss(predicted,truth,teacher,head):
            teacher=teacher[...,:vocab].astype(mx.float32);logits=scores(predicted,head)
            ce=-mx.mean(mx.sum(nn.softmax(teacher,axis=-1)*nn.log_softmax(logits,axis=-1),axis=-1))
            scale=mx.maximum(mx.mean(truth.astype(mx.float32)**2,axis=-1,keepdims=True),1e-6)
            mse=mx.mean((predicted.astype(mx.float32)-truth.astype(mx.float32))**2/scale)
            return ce+args.feature_weight*mse
        def loss(previous,tokens,truth,teacher,head):
            feature=previous;total=mx.array(0.,mx.float32)
            count=min(args.rollout,15-head)
            for index in range(count):
                feature=proposal(feature,tokens[:,index,:],head+index)
                total=total+one_loss(feature,truth[:,index,:],teacher[:,index,:],head+index)
            return total/count
        def evaluate():
            aggregates=[]
            for head in range(15):
                for offset in range(0,validset['previous'].shape[0],32):
                    def one():
                        state=validset['previous'][offset:offset+32,head,:]
                        rows=[]
                        for step in range(min(args.rollout,15-head)):
                            state=proposal(state,validset['tokens'][offset:offset+32,head+step,:],head+step)
                            target=validset['logits'][offset:offset+32,head+step,:vocab].astype(mx.float32)
                            p=nn.softmax(target/.7,axis=-1);q=nn.softmax(scores(state,head+step)/.7,axis=-1)
                            overlap=mx.mean(mx.sum(mx.minimum(p,q),axis=-1));mx.eval(overlap)
                            rows.append((step,float(overlap),state.shape[0]))
                        return rows
                    aggregates.extend(call(one))
            return {f'overlap_{step+1}':sum(x*n for s,x,n in aggregates if s==step)/sum(n for s,_,n in aggregates if s==step) for step in range(args.rollout)}
        report['baseline']=evaluate();best=report['baseline']['overlap_1']
        report['parameters']=sum(x.size for _,x in tree_flatten(proposal.trainable_parameters()))
        print(json.dumps({'stage':'training','baseline':report['baseline'],'parameters':report['parameters']}),flush=True)
        optimizer=optim.Adam(learning_rate=args.learning_rate);gradient=nn.value_and_grad(proposal,loss)
        def step(indices,head):
            count=min(args.rollout,15-head)
            previous=trainset['previous'][indices,head,:]
            value,grads=gradient(previous,trainset['tokens'][indices,head:head+count,:],trainset['following'][indices,head:head+count,:],trainset['logits'][indices,head:head+count,:],head)
            norm=mx.sqrt(mx.sum(mx.stack([mx.sum(x.astype(mx.float32)**2) for _,x in tree_flatten(grads)])));mx.eval(value,norm)
            if not np.isfinite(float(value)) or not np.isfinite(float(norm)):raise ValueError('Nonfinite transition gradient')
            factor=mx.minimum(mx.array(1.),1/mx.maximum(norm,1e-8));optimizer.update(proposal,tree_map(lambda x:x*factor,grads));mx.eval(proposal.parameters(),optimizer.state)
            return float(value)
        rng=np.random.default_rng(17291)
        for index in range(args.steps):
            indices=mx.array(rng.integers(0,trainset['previous'].shape[0],size=args.batch),mx.int32);head=int(rng.integers(0,15))
            value=call(step,indices,head)
            if (index+1)%50==0:
                entry=dict(step=index+1,loss=value,elapsed_s=time.perf_counter()-began)
                if (index+1)%args.evaluate_every==0:
                    entry['validation']=evaluate()
                    if entry['validation']['overlap_1']>best:
                        best=entry['validation']['overlap_1'];save_tensors(checkpoint,dict(tree_flatten(proposal.parameters())))
                report['history'].append(entry);write_json(args.output/'acceptance.json',report);print(json.dumps(entry),flush=True)
        report['final']=evaluate();report['selected_overlap']=best;origin(args)
    except InterruptedError as exc:
        report.update(deferred=True,reason=str(exc));raise
    except BaseException as exc:
        report.update(error=repr(exc));raise
    finally:
        report.update(elapsed_s=time.perf_counter()-began,peak_mlx_mb=mx.get_peak_memory()/1048576);write_json(args.output/'acceptance.json',report)
        proposal=depth=model=None;gc.collect();mx.clear_cache()


if __name__=='__main__':
    extra=argparse.ArgumentParser(add_help=False);extra.add_argument('--overlap-objective',action='store_true');extra.add_argument('--initial-checkpoint',type=Path)
    advanced,remaining=extra.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'))
    parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--on-policy',type=Path)
    parser.add_argument('--inner',type=int,default=4096);parser.add_argument('--batch',type=int,default=32)
    parser.add_argument('--steps',type=int,default=1000);parser.add_argument('--evaluate-every',type=int,default=200)
    parser.add_argument('--learning-rate',type=float,default=5e-4);parser.add_argument('--feature-weight',type=float,default=5)
    parser.add_argument('--rollout',type=int,choices=(1,2,3),default=2);parser.add_argument('--causal',action='store_true');parser.add_argument('--conditioned',action='store_true');parser.add_argument('--fp32-master',action='store_true');args=parser.parse_args()
    args.overlap_objective=advanced.overlap_objective;args.initial_checkpoint=advanced.initial_checkpoint
    if args.conditioned and not args.causal:parser.error('--conditioned requires --causal')
    if (args.overlap_objective or args.initial_checkpoint) and not args.causal:parser.error('Overlap refinement currently requires --causal')
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:train(args)
    except InterruptedError as exc:print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
