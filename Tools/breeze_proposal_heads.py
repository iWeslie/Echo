"""Private proposal-head error correction. Original voice/model are untouched."""
import argparse,copy,gc,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from breeze_proposal_distill import origin,teacher_scores,feature_name,slot,write_json,save_tensors
    from breeze_draft_calibration import apply_calibration
    from breeze_cdf_calibration import probabilities
    from voicedock.breeze_stream import load_model
    from voicedock.breeze_lora import select
    args.output.mkdir(parents=True,exist_ok=False);began=time.perf_counter()
    manifest,reference,transcript,identity,path=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    model=load_model(path,'training');select(model,reference,transcript)
    draft=copy.deepcopy(model.depth_decoder);apply_calibration(draft,args.calibration,model)
    teacher_norm=model.depth_decoder.model.norm;model=None;gc.collect();mx.clear_cache()
    class Owner:pass
    owner=Owner();owner.depth_decoder=draft
    phases={};rows=json.loads((args.cache/'samples.json').read_text())
    for phase in ('training','validation'):
        values=[];targets=[];scores=[]
        for row in rows:
            if row['phase']!=phase:continue
            slot(warning_minimum=4096)
            data=mx.load(str(args.cache/row['file']));truth=mx.load(str(args.cache/feature_name(row,[2,5,8,11])))['features'][:,-1,1:,:]
            for offset in range(0,data['hidden'].shape[0],8):
                _,trace=teacher_scores(owner,data['hidden'][offset:offset+8],data['codes'][offset:offset+8],[11])
                values.append(draft.model.norm(trace[:,0,1:,:]));targets.append(teacher_norm(truth[offset:offset+8]));scores.append(data['logits'][offset:offset+8]);mx.eval(values[-1],targets[-1])
        phases[phase]=dict(x=mx.concatenate(values),y=mx.concatenate(targets),logits=mx.concatenate(scores));mx.eval(phases[phase])
        print(json.dumps(dict(stage='features',phase=phase,frames=phases[phase]['x'].shape[0])),flush=True)
    original=draft.codebooks_head.weight;chosen=[]
    report=dict(identity=identity,purpose='internal_proposal_only',prohibited_voice_training=True,audio_played=False,production_enabled=False,heads=[])
    def overlap(x,weight,truth):
        _,p=probabilities(truth);_,q=probabilities(x@weight)
        value=mx.mean(mx.sum(mx.minimum(p,q),axis=-1));mx.eval(value);return float(value.item())
    for head in range(15):
        slot(warning_minimum=4096)
        x=phases['training']['x'][:,head,:].astype(mx.float32);y=phases['training']['y'][:,head,:].astype(mx.float32)
        a=(x.T@x)/x.shape[0];b=(x.T@(y-x))/x.shape[0];scale=mx.mean(mx.diag(a));mx.eval(a,b,scale)
        va=phases['validation'];vx=va['x'][:,head,:];truth=va['logits'][:,head,:];baseline=overlap(vx,original[head],truth)
        best=(baseline,None,original[head]);trials=[]
        for strength in (.001,.01,.1,1.,10.,100.):
            with mx.stream(mx.cpu):correction=mx.linalg.solve(a+strength*scale*mx.eye(a.shape[0]),b)
            # This correction is folded into the already-dense private head:
            # no additional matrix is evaluated in the live proposal loop.
            weight=((mx.eye(a.shape[0])+correction)@original[head].astype(mx.float32)).astype(mx.bfloat16)
            score=overlap(vx,weight,truth);trials.append(dict(strength=strength,overlap=score))
            if score>best[0]:best=(score,strength,weight)
        chosen.append(best[2]);mx.eval(chosen[-1]);row=dict(head=head,baseline=baseline,selected=best[0],strength=best[1],trials=trials)
        report['heads'].append(row);write_json(args.output/'acceptance.json',report);print(json.dumps(row),flush=True)
    source=json.loads((args.calibration/'recipe.json').read_text())
    import shutil
    shutil.copyfile(args.calibration/'proposal.safetensors',args.output/'proposal.safetensors')
    save_tensors(args.output/'heads.safetensors',{'weight':mx.stack(chosen)})
    source['heads_sha256']=hashlib.sha256((args.output/'heads.safetensors').read_bytes()).hexdigest()
    write_json(args.output/'recipe.json',source);origin(args)
    report.update(complete=True,elapsed_s=time.perf_counter()-began,peak_mlx_mb=mx.get_peak_memory()/1048576)
    write_json(args.output/'acceptance.json',report)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--calibration',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x11).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
