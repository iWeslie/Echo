"""Measure private draft layer omission against full original target scores.

This never changes the target voice or exports an independent speech model.
Only previously reviewed local training features are used for ranking.
"""
import argparse,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from breeze_proposal_distill import origin,slot
    from breeze_quantized_rejection import QuantizedRejection
    from breeze_native_prefix import NativePrefix
    from breeze_rejection_frame import filtered
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.breeze_backbone import _DecodeCache
    args.output.mkdir(parents=True,exist_ok=False)
    _,reference,text,identity,_=origin(args)
    assert json.loads((args.cache/'identity.json').read_text())==identity
    options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
    models.prepare_tts(reference,text,('现在测试持续语音。',),options=options,complete_preview=True)
    rt=models._breeze_runtime();draft=QuantizedRejection(rt,options,4,2,True,True)
    target=NativePrefix(rt,1,1,batch_norm=True,batch_rope=True,parallel_attention=True,native_attention=True)
    target_fn=mx.compile(target.static_block)
    rows=json.loads((args.cache/'samples.json').read_text());frames=[]
    for row in rows:
        if row['phase']!='training':continue
        data=mx.load(str(args.cache/row['file']))
        for index in (len(data['hidden'])//3,2*len(data['hidden'])//3):
            frames.append((data['hidden'][index:index+1],data['codes'][index]))
        if len(frames)>=args.frames:break
    functions={};report=dict(identity=identity,audio_played=False,production_enabled=False,purpose='internal_proposal_only',candidates=[])
    def function(skips):
        def step(token,caches,start):
            raw=draft.draft.model;head=mx.minimum(start,14)
            value=raw.inputs_embeds_projector(raw.embed_tokens(token.reshape(1,1)+head*raw.vocab_size).astype(raw.norm.weight.dtype))
            mask=mx.arange(32)<=start+1
            for index,(block,pair) in enumerate(zip(draft.draft_blocks,caches)):
                if index in skips:continue
                state=_DecodeCache(start+1,*pair);value=block(value,mask,state)
            logits=raw.norm(value)[:,0,:]@draft.draft.codebooks_head.weight[head]
            return filtered(rt,logits,options)[1]
        return mx.compile(step)
    targets=[]
    for hidden,codes in frames[:args.frames]:
        caches=draft.initial(hidden)
        for head in range(15):
            previous=codes[head:head+1];cursor=mx.array(head,mx.int32)
            logits,updated,_=target_fn(previous,caches,cursor)
            p=filtered(rt,logits,options)[1];mx.eval(p,updated)
            targets.append((previous,caches,cursor,p));caches=updated
    def assess(skips):
        slot(warning_minimum=4096);fn=function(skips);scores=[];times=[]
        for previous,caches,cursor,p in targets:
            mark=time.perf_counter();q=fn(previous,caches,cursor);overlap=mx.sum(mx.minimum(p,q));mx.eval(overlap)
            times.append((time.perf_counter()-mark)*1000);scores.append(float(overlap.item()))
        row=dict(skip=list(skips),overlap=float(np.mean(scores)),minimum=float(min(scores)),median_ms=float(np.median(times[2:])),scores=scores)
        report['candidates'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in row.items() if k!='scores'}),flush=True)
        return row
    try:
        assess(())
        singles=[assess((index,)) for index in range(len(draft.draft_blocks))]
        best=sorted(singles,key=lambda row:row['overlap'],reverse=True)[:4]
        for i in range(4):
            for j in range(i+1,4):assess(tuple(sorted([best[i]['skip'][0],best[j]['skip'][0]])))
        report['complete']=True;(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
        origin(args)
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--dataset',type=Path,default=Path('Artifacts/qa/breeze-integration-2026-10-25/dataset'));parser.add_argument('--cache',type=Path,default=Path('Artifacts/qa/speech-residency-2026-10-26/proposal-data'));parser.add_argument('--output',type=Path,required=True);parser.add_argument('--frames',type=int,default=2);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
