"""QA-only calibration for MLX 0.32.4's single-row inverse-CDF sampler.

The installed target sampler is unchanged. Every proposal is still checked by
all original target layers with the original random key. Batch Gumbel agreement
is deliberately not used as the optimization or acceptance metric here.
"""
import argparse,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_proposal_distill import origin,call,slot,write_json,save_tensors,feature_name
from breeze_early_calibration import load_depth,design,predict


def intervals(raw):
    import mlx.core as mx
    import mlx.nn as nn
    values=nn.log_softmax(mx.where(mx.arange(raw.shape[-1])<2048,raw,mx.array(-float('inf'),raw.dtype)),axis=-1)
    reject=mx.argpartition(mx.stop_gradient(-values),kth=49,axis=-1)[...,50:]
    values=mx.put_along_axis(values,reject,mx.array(-float('inf'),values.dtype),axis=-1)/.9
    values=values.astype(mx.float32);weights=mx.exp(values-mx.max(values,axis=-1,keepdims=True));total=mx.sum(weights,axis=-1,keepdims=True)
    lo=mx.cumsum(weights,axis=-1,inclusive=False)/total
    return lo,lo+weights/total


def agreement(p,q):
    import mlx.core as mx
    return mx.mean(mx.sum(mx.maximum(mx.minimum(p[1],q[1])-mx.maximum(p[0],q[0]),0),axis=-1))


def probabilities(raw):
    import mlx.core as mx
    import mlx.nn as nn
    values=nn.log_softmax(mx.where(mx.arange(raw.shape[-1])<2048,raw,mx.array(-float('inf'),raw.dtype)),axis=-1)
    all_log=nn.log_softmax(values.astype(mx.float32)/.9,axis=-1)
    reject=mx.argpartition(mx.stop_gradient(-values),kth=49,axis=-1)[...,50:]
    selected=mx.put_along_axis(values,reject,mx.array(-float('inf'),values.dtype),axis=-1)/.9
    return all_log,mx.softmax(selected.astype(mx.float32),axis=-1)


def probability_agreement(p,q):
    import mlx.core as mx
    return mx.mean(mx.sum(mx.minimum(p[1],q[1]),axis=-1))


def run(args):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    import numpy as np
    from mlx.utils import tree_flatten
    manifest,_,_,identity,_=origin(args);parent=json.loads((args.parent/'recipe.json').read_text())
    assert parent['identity']==identity and parent['architecture']=='early-ridge-feature-v1'
    generated=json.loads((args.on_policy/'manifest.json').read_text());assert generated['identity']==identity and generated['complete'] and generated['prohibited_voice_training']
    args.output.mkdir(parents=True,exist_ok=True)
    binding=dict(parent,calibration_objective='inverse-cdf-interval-v1' if args.objective=='cdf' else 'probability-overlap-kl-v1',parent_recipe_sha256=hashlib.sha256((args.parent/'recipe.json').read_bytes()).hexdigest())
    measure=intervals if args.objective=='cdf' else probabilities
    similarity=agreement if args.objective=='cdf' else probability_agreement
    recipe=args.output/'recipe.json'
    if recipe.exists():assert json.loads(recipe.read_text())==binding
    else:write_json(recipe,binding)
    report=dict(binding,heads=[]);began=time.perf_counter();depth=None
    def save():write_json(args.output/'acceptance.json',report)
    try:
        depth,_=call(load_depth,args);depth.model.pop('layers');depth.model.pop('embed_tokens');depth.model.pop('inputs_embeds_projector');gc.collect();mx.clear_cache()
        early_index={3:0,6:1,9:2}[parent['early_layers']];kind=parent['kind'];phases={}
        for phase in ('training','validation'):
            rows=[row for row in manifest['samples'] if row['phase']==phase];items=[mx.load(str(args.cache/(row['id']+'-teacher.safetensors'))) for row in rows]
            traces=[mx.load(str(args.cache/feature_name(row,[2,5,8,11])))['features'] for row in rows]
            genrows=[row for row in generated['samples'] if row['phase']==phase];genitems=[mx.load(str(args.on_policy/row['file'])) for row in genrows]
            gentraces=[mx.load(str(args.on_policy/feature_name(dict(id=Path(row['file']).stem),[2,5,8,11])))['features'] for row in genrows]
            phases[phase]=dict(low=mx.concatenate([trace[:,early_index,1:,:] for trace in traces+gentraces],axis=0),previous=mx.concatenate([trace[:,-1,:-1,:] for trace in traces]+[item['features'][:,:-1,:] for item in genitems],axis=0),target=mx.concatenate([trace[:,-1,1:,:] for trace in traces]+[item['features'][:,1:,:] for item in genitems],axis=0),condition=mx.concatenate([item['hidden'] for item in items+genitems],axis=0),logits=mx.concatenate([item['logits'] for item in items+genitems],axis=0));mx.eval(phases[phase]);slot()
        tuned=[]
        for head in range(args.heads):
            slot();file=args.output/f'head-{head:02}.safetensors';meta=args.output/f'head-{head:02}.json'
            if file.exists() and meta.exists():tuned.append(mx.load(str(file))['weight']);report['heads'].append(json.loads(meta.read_text()));continue
            start=mx.load(str(args.parent/f'head-{head:02}.safetensors'))['weight']
            prepared={}
            for phase,data in phases.items():
                low=data['low'][:,head,:];previous=data['previous'][:,head,:]
                approx=previous if head==0 else predict(data['low'][:,head-1,:],data['previous'][:,head-1,:],data['condition'],tuned[-1],kind)
                x,scale=design(low,previous,data['condition'],kind);ax,_=design(low,approx,data['condition'],kind)
                prepared[phase]=dict(x=x,ax=ax,scale=scale,low=low,target=data['target'][:,head,:],cdf=measure(data['logits'][:,head,:]));mx.eval(prepared[phase]);slot()
            training,validation=prepared['training'],prepared['validation']
            class Projection(nn.Module):
                def __init__(self):super().__init__();self.weight=start.astype(mx.float32)
                def __call__(self,x,low,scale):return low+(scale*(x@self.weight.astype(mx.bfloat16))).astype(low.dtype)
            model=Projection()
            def logits(value):return depth.model.norm(value)@depth.codebooks_head.weight[head]
            def loss(x,low,scale,truth,p_lo,p_hi):
                predicted=model(x,low,scale);q=measure(logits(predicted));p=(p_lo,p_hi)
                transport=mx.mean(mx.abs(p_hi-q[1]));coupled=agreement(p,q)
                target_scale=mx.maximum(mx.mean(truth.astype(mx.float32)**2,axis=-1,keepdims=True),1e-6)
                feature=mx.mean((predicted.astype(mx.float32)-truth.astype(mx.float32))**2/target_scale)
                if args.objective=='cdf':return 1-coupled+10*transport+.1*feature
                terms=mx.where(p_hi>0,p_hi*(mx.log(mx.maximum(p_hi,1e-30))-q[0]),0)
                kl=mx.mean(mx.sum(terms,axis=-1))
                return kl+.5*(1-similarity(p,q))+.05*feature
            def evaluate():
                values=[]
                for key in ('x','ax'):
                    current=[]
                    for offset in range(0,validation['x'].shape[0],64):
                        def one():
                            sl=slice(offset,offset+64);predicted=model(validation[key][sl],validation['low'][sl],validation['scale'][sl]);q=measure(logits(predicted));value=similarity((validation['cdf'][0][sl],validation['cdf'][1][sl]),q);distance=mx.mean(mx.abs(validation['cdf'][1][sl]-q[1]));mx.eval(value,distance);return float(value),float(distance),predicted.shape[0]
                        current.append(call(one))
                    values.append(dict(coupled=sum(x*n for x,_,n in current)/sum(n for _,_,n in current),cdf_mae=sum(x*n for _,x,n in current)/sum(n for _,_,n in current)))
                return dict(exact_previous=values[0],predicted_previous=values[1])
            baseline=evaluate();best=baseline;best_score=.6*baseline['exact_previous']['coupled']+.4*baseline['predicted_previous']['coupled'];best_weight=start
            optimizer=optim.Adam(learning_rate=args.learning_rate);gradient=nn.value_and_grad(model,loss);rng=np.random.default_rng(19021+head);history=[]
            def step(indices,mix):
                x=mx.where(mix[:,None],training['ax'][indices],training['x'][indices]);value,grads=gradient(x,training['low'][indices],training['scale'][indices],training['target'][indices],training['cdf'][0][indices],training['cdf'][1][indices]);mx.eval(value,grads)
                if not np.isfinite(float(value)):raise ValueError('Nonfinite inverse-CDF calibration')
                norm=mx.sqrt(mx.sum(grads['weight']**2));grads={'weight':grads['weight']*mx.minimum(1.,1/mx.maximum(norm,1e-8))};optimizer.update(model,grads);mx.eval(model.parameters(),optimizer.state);return float(value)
            for index in range(args.steps):
                indices=mx.array(rng.integers(0,training['x'].shape[0],size=args.batch),mx.int32);mix=mx.array(rng.uniform(size=args.batch)>.5);value=call(step,indices,mix)
                if (index+1)%args.evaluate_every==0:
                    metrics=evaluate();score=.6*metrics['exact_previous']['coupled']+.4*metrics['predicted_previous']['coupled'];history.append(dict(step=index+1,loss=value,validation=metrics))
                    if score>best_score:best_score=score;best=metrics;best_weight=mx.array(model.weight).astype(mx.bfloat16);mx.eval(best_weight)
            save_tensors(file,dict(weight=best_weight));tuned.append(best_weight)
            row=dict(head=head,baseline=baseline,selected=dict(coupled=best['exact_previous']['coupled'],two_step_coupled=best['predicted_previous']['coupled']),metrics=best,history=history,weight_sha256=hashlib.sha256(file.read_bytes()).hexdigest())
            write_json(meta,row);report['heads'].append(row);save();print(json.dumps(row),flush=True)
        report['mean_coupled']=float(np.mean([row['selected']['coupled'] for row in report['heads']]));origin(args)
    except BaseException as exc:report['error']=repr(exc);raise
    finally:report['elapsed_s']=time.perf_counter()-began;save();depth=None;gc.collect();mx.clear_cache()


if __name__=='__main__':
    # CDF matching is for identical-seed verification; overlap/KL is for
    # mathematically corrected rejection sampling. Keep their caches distinct.
    objective_parser=argparse.ArgumentParser(add_help=False);objective_parser.add_argument('--objective',choices=('cdf','overlap'),default='cdf')
    objective,remaining=objective_parser.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--on-policy',type=Path,required=True);parser.add_argument('--parent',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--steps',type=int,default=500);parser.add_argument('--batch',type=int,default=64);parser.add_argument('--heads',type=int,default=15);parser.add_argument('--evaluate-every',type=int,default=100);parser.add_argument('--learning-rate',type=float,default=.0001);args=parser.parse_args()
    import mlx.core as mx
    args.objective=objective.objective
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:run(args)
    except InterruptedError as exc:print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
