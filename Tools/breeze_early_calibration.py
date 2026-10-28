"""QA-only early-layer calibration for target-exact proposals, never a voice.

Original early layers are retained and their computation can be reused by the
complete target verifier. A small per-codebook regression only proposes a
later feature. Its output must never be passed directly to an audio codec.
"""
import argparse,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0',VECLIB_MAXIMUM_THREADS='4',OPENBLAS_NUM_THREADS='4')
from breeze_proposal_distill import origin,call,slot,write_json,save_tensors,feature_name,teacher_scores


def load_depth(args):
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    _,reference,transcript,identity,path=origin(args)
    model=load_model(path,'training');select(model,reference,transcript)
    depth=model.depth_decoder;model=None;gc.collect()
    return depth,identity


def prepare(args):
    import mlx.core as mx
    data=json.loads((args.on_policy/'manifest.json').read_text());assert data['complete'] and data['prohibited_voice_training']
    depth=owner=None
    try:
        depth,identity=call(load_depth,args);assert identity==data['identity']
        class Owner:pass
        owner=Owner();owner.depth_decoder=depth
        for index,row in enumerate(data['samples']):
            target=args.on_policy/feature_name(dict(id=Path(row['file']).stem),[2,5,8,11])
            if target.exists():continue
            source=mx.load(str(args.on_policy/row['file']));parts=[]
            for offset in range(0,source['codes'].shape[0],8):
                def one():
                    _,features=teacher_scores(owner,source['hidden'][offset:offset+8],source['codes'][offset:offset+8],[2,5,8,11]);mx.eval(features);return features
                parts.append(call(one))
            save_tensors(target,dict(features=mx.concatenate(parts,axis=0)))
            print(json.dumps({'stage':'early_features','done':index+1,'total':len(data['samples'])}),flush=True)
    finally:
        depth=owner=None;gc.collect();mx.clear_cache()


def design(low,previous,condition,kind):
    import mlx.core as mx
    parts=[mx.fast.rms_norm(low,None,1e-6)]
    if kind in ('previous','condition'):parts.append(mx.fast.rms_norm(previous,None,1e-6))
    if kind=='condition':parts.append(mx.fast.rms_norm(condition,None,1e-6))
    parts.append(mx.ones((*low.shape[:-1],1),low.dtype))
    scale=mx.sqrt(mx.mean(low.astype(mx.float32)**2,axis=-1,keepdims=True)+1e-6)
    return mx.concatenate(parts,axis=-1),scale


def predict(low,previous,condition,weight,kind):
    x,scale=design(low,previous,condition,kind)
    return low+(scale*(x@weight)).astype(low.dtype)


def fit(args):
    import mlx.core as mx
    import numpy as np
    from breeze_transition_proposal import filtered_proxy
    manifest,_,_,identity,_=origin(args)
    generated=json.loads((args.on_policy/'manifest.json').read_text());assert generated['identity']==identity and generated['complete']
    assert generated['prohibited_voice_training']
    args.output.mkdir(parents=True,exist_ok=True)
    binding=dict(identity=identity,early_layers=args.early,kind=args.kind,architecture='early-ridge-feature-v1',on_policy_sha256=hashlib.sha256((args.on_policy/'manifest.json').read_bytes()).hexdigest(),production_enabled=False,audio_played=False)
    recipe=args.output/'recipe.json'
    if recipe.exists():assert json.loads(recipe.read_text())==binding
    else:write_json(recipe,binding)
    report=dict(binding,heads=[]);began=time.perf_counter();depth=None
    def save():write_json(args.output/'acceptance.json',report)
    try:
        depth,_=call(load_depth,args);depth.model.pop('layers');depth.model.pop('embed_tokens');depth.model.pop('inputs_embeds_projector');gc.collect();mx.clear_cache()
        phases={};early_index={3:0,6:1,9:2}[args.early]
        for phase in ('training','validation'):
            rows=[row for row in manifest['samples'] if row['phase']==phase]
            items=[mx.load(str(args.cache/(row['id']+'-teacher.safetensors'))) for row in rows]
            traces=[mx.load(str(args.cache/feature_name(row,[2,5,8,11])))['features'] for row in rows]
            genrows=[row for row in generated['samples'] if row['phase']==phase]
            genitems=[mx.load(str(args.on_policy/row['file'])) for row in genrows]
            gentraces=[mx.load(str(args.on_policy/feature_name(dict(id=Path(row['file']).stem),[2,5,8,11])))['features'] for row in genrows]
            phases[phase]=dict(low=mx.concatenate([trace[:,early_index,1:,:] for trace in traces+gentraces],axis=0),
                previous=mx.concatenate([trace[:,-1,:-1,:] for trace in traces]+[item['features'][:,:-1,:] for item in genitems],axis=0),
                target=mx.concatenate([trace[:,-1,1:,:] for trace in traces]+[item['features'][:,1:,:] for item in genitems],axis=0),
                condition=mx.concatenate([item['hidden'] for item in items+genitems],axis=0),
                logits=mx.concatenate([item['logits'] for item in items+genitems],axis=0));mx.eval(phases[phase]);slot()
        training,validation=phases['training'],phases['validation']
        report['frames']={phase:data['low'].shape[0] for phase,data in phases.items()};save()
        for head in range(15):
            slot();target=args.output/f'head-{head:02}.safetensors';scorefile=args.output/f'head-{head:02}.json'
            if target.exists() and scorefile.exists():report['heads'].append(json.loads(scorefile.read_text()));continue
            low=training['low'][:,head,:];previous=training['previous'][:,head,:]
            x,scale=design(low,previous,training['condition'],args.kind);y=(training['target'][:,head,:].astype(mx.float32)-low.astype(mx.float32))/scale
            mx.eval(x,y);x=np.asarray(x.astype(mx.float32));y=np.asarray(y.astype(mx.float32))
            dual=x.shape[0]<x.shape[1];gram=x@x.T if dual else x.T@x;rhs=y if dual else x.T@y
            choices=[];best=None;best_weight=None
            for alpha in args.alphas:
                slot();matrix=gram.copy();matrix.flat[::matrix.shape[0]+1]+=alpha*x.shape[0]
                solved=np.linalg.solve(matrix,rhs);weight=x.T@solved if dual else solved
                candidate=mx.array(weight).astype(mx.bfloat16);mx.eval(candidate)
                def evaluate():
                    predicted=predict(validation['low'][:,head,:],validation['previous'][:,head,:],validation['condition'],candidate,args.kind)
                    logits=depth.model.norm(predicted)@depth.codebooks_head.weight[head]
                    return filtered_proxy(validation['logits'][:,head,:2048],logits[:,:2048])
                overlap,coupled=call(evaluate);choice=dict(alpha=alpha,filtered=overlap,coupled=coupled);choices.append(choice)
                if best is None or coupled>best['coupled']:best=choice;best_weight=candidate
            save_tensors(target,dict(weight=best_weight));row=dict(head=head,selected=best,choices=choices,weight_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
            write_json(scorefile,row);report['heads'].append(row);save();print(json.dumps(row),flush=True)
        report['mean_coupled']=float(np.mean([row['selected']['coupled'] for row in report['heads']]))
        report['mean_filtered']=float(np.mean([row['selected']['filtered'] for row in report['heads']]));origin(args)
    except BaseException as exc:report['error']=repr(exc);raise
    finally:
        report['elapsed_s']=time.perf_counter()-began;save();depth=None;gc.collect();mx.clear_cache()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--stage',choices=('prepare','fit'),required=True)
    parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,required=True);parser.add_argument('--on-policy',type=Path,required=True);parser.add_argument('--output',type=Path)
    parser.add_argument('--early',type=int,choices=(3,6,9),default=3);parser.add_argument('--kind',choices=('low','previous','condition'),default='previous');parser.add_argument('--alphas',nargs='+',type=float,default=[.001,.01,.1]);args=parser.parse_args()
    if args.stage=='fit' and args.output is None:parser.error('--output required for fitting')
    import mlx.core as mx
    os.nice(10);mx.set_memory_limit(12*1024**3);mx.set_wired_limit(1024**3);mx.set_cache_limit(128*1024**2)
    try:(prepare if args.stage=='prepare' else fit)(args)
    except InterruptedError as exc:print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
