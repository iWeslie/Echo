"""QA-only speculative rejection sampling with the unmodified target model.

Unlike the same-key diagnostic, this uses min(1,p/q) acceptance followed by
normalized positive (p-q) on rejection. Thus it preserves the target sampling
distribution, rather than a particular seed's waveform. It is not installed.
"""
import json,time
from breeze_early_frame import EarlyFrame
from breeze_early_calibration import predict
from breeze_reused_layers import ReusedLayers
from breeze_transition_frame_probe import TransitionFrame


def filtered(runtime,logits,options):
    import mlx.core as mx
    import mlx.nn as nn
    model=runtime.owner();valid=model.vocab_size
    values=nn.log_softmax(model._mask_reserved_codec_logits(logits)[...,:valid],axis=-1)
    if 0<options['top_p']<1:
        probabilities=mx.exp(values);indices=mx.argsort(values,axis=-1)
        cumulative=mx.cumsum(mx.take_along_axis(probabilities,indices,axis=-1),axis=-1)
        inverse=mx.put_along_axis(mx.zeros_like(indices),indices,mx.arange(indices.shape[-1],dtype=indices.dtype),axis=-1)
        cumulative=mx.take_along_axis(cumulative,inverse,axis=-1)
        values=mx.where(cumulative>1-options['top_p'],values,-float('inf'))
    count=min(options['top_k'],valid)
    if 0<count<valid:
        mask=mx.argpartition(-values,kth=count-1,axis=-1)[...,count:]
        values=mx.put_along_axis(values,mask,mx.array(-float('inf'),values.dtype),axis=-1)
    values=(values/options['temperature']).astype(mx.float32)
    return values,mx.softmax(values,axis=-1)


class RejectionFrame(EarlyFrame):
    def __init__(self,runtime,folder,options,length=4):
        import mlx.core as mx
        super().__init__(runtime,folder,options,length)
        for n in (1,2,4):
            reused=ReusedLayers(runtime,self.early,n)
            def block(previous_feature,token,caches,key,start,condition,n=n,reused=reused):
                depth=self.model.depth_decoder.model;lower=caches[:self.early]
                values=[];proposals=[];qprob=[];draws=[];keys=[];feature=previous_feature
                for index in range(n):
                    head=mx.minimum(start+index,14)
                    value,lower=reused.lower_step(token,lower,start+index);values.append(value)
                    split=mx.random.split(key,num=4);key=split[0];keys.append(key);draws.append(split)
                    if index<n-1:
                        feature=predict(value[:,0,:],feature,condition,self.weights[head],self.kind)
                        logits=depth.norm(feature)@self.model.depth_decoder.codebooks_head.weight[head]
                        logq,q=filtered(runtime,logits,options)
                        token=mx.random.categorical(logq,key=split[1]);proposals.append(token.reshape(1));qprob.append(q)
                logits,upper,features=reused.upper_block(mx.concatenate(values,axis=1),caches[self.early:],start)
                logp,p=filtered(runtime,logits,options);result=[];accepted=[]
                for index in range(n):
                    if index==n-1:
                        result.append(mx.random.categorical(logp[index:index+1],key=draws[index][1]).reshape(1))
                    else:
                        proposed=proposals[index];q=qprob[index];target=p[index:index+1]
                        ratio=mx.take_along_axis(target,proposed[None,:],axis=-1)/mx.take_along_axis(q,proposed[None,:],axis=-1)
                        accept=mx.random.uniform(shape=(1,),key=draws[index][2])<mx.minimum(ratio.reshape(1),1)
                        residual=mx.maximum(target-q,0);mass=mx.sum(residual,axis=-1,keepdims=True)
                        residual=mx.where(mass>0,residual/mx.maximum(mass,1e-30),target)
                        replacement=mx.random.categorical(mx.log(residual),key=draws[index][3]).reshape(1)
                        result.append(mx.where(accept,proposed,replacement));accepted.append(accept)
                return mx.concatenate(result),mx.concatenate(accepted) if accepted else mx.zeros((0,),mx.bool_),mx.stack(keys),lower+upper,features
            self.blocks[n]=mx.compile(block)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None or options['temperature']==0:
            return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();feature,caches=self.initial(hidden);codes=[first];start=0;blocks=[]
        while start<15:
            remaining=15-start;n=1 if remaining==1 else (2 if remaining<=2 or self.length==2 else 4)
            actual,accepted,keys,updated,features=self.blocks[n](feature,mx.array([codes[-1]],mx.int32),caches,key,mx.array(start,mx.int32),hidden)
            result,allows=actual.tolist(),accepted.tolist();count=min(n,remaining);rejection=None
            for index,accept in enumerate(allows):
                if not accept:count=index+1;rejection=index;break
            codes.extend(result[:count]);caches=updated;feature=features[:,count-1,:];key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,rejection=rejection));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks))
        return mx.array(codes,mx.int32),key


class RejectionTransition(TransitionFrame):
    """Use the same correction with the smaller, independent feature draft."""
    def __init__(self,runtime,folder,options,length=4):
        import mlx.core as mx
        super().__init__(runtime,folder,options,length)
        depth=self.model.depth_decoder.model
        for n in (2,4):
            def draft(feature,token,key,start,auxiliary,condition,n=n):
                result=[];probabilities=[];draws=[]
                for index in range(n):
                    split=mx.random.split(key,num=4);key=split[0];draws.append(split)
                    if index==n-1:break
                    head=mx.minimum(start+index,14)
                    embeds=depth.inputs_embeds_projector(depth.embed_tokens(token.reshape(1,1)+head*depth.vocab_size).astype(depth.norm.weight.dtype))[:,0,:]
                    if self.causal:
                        from voicedock.breeze_backbone import _DecodeCache
                        state=_DecodeCache(head,*auxiliary)
                        feature=self.proposal(feature[:,None,:],embeds[:,None,:],head,state,condition=condition)[:,0,:]
                        auxiliary=(state.keys,state.values)
                    else:feature=self.proposal(feature,embeds,head)
                    logits=depth.norm(feature)@self.model.depth_decoder.codebooks_head.weight[head]
                    logq,q=filtered(runtime,logits,options);token=mx.random.categorical(logq,key=split[1])
                    result.append(token.reshape(1));probabilities.append(q)
                return mx.concatenate(result),mx.concatenate(probabilities,axis=0),mx.stack(draws)
            def target(tokens,q,draws,caches,start,n=n):
                logits,caches,features=self.verifiers[n].static_block(tokens,caches,start)
                logp,p=filtered(runtime,logits,options);result=[];accepted=[]
                for index in range(n):
                    if index==n-1:
                        result.append(mx.random.categorical(logp[index:index+1],key=draws[index,1]).reshape(1))
                    else:
                        proposed=tokens[index+1:index+2];source=q[index:index+1];truth=p[index:index+1]
                        ratio=mx.take_along_axis(truth,proposed[None,:],axis=-1)/mx.take_along_axis(source,proposed[None,:],axis=-1)
                        accept=mx.random.uniform(shape=(1,),key=draws[index,2])<mx.minimum(ratio.reshape(1),1)
                        residual=mx.maximum(truth-source,0);mass=mx.sum(residual,axis=-1,keepdims=True)
                        residual=mx.where(mass>0,residual/mx.maximum(mass,1e-30),truth)
                        replacement=mx.random.categorical(mx.log(residual),key=draws[index,3]).reshape(1)
                        result.append(mx.where(accept,proposed,replacement));accepted.append(accept)
                return mx.concatenate(result),mx.concatenate(accepted),draws[:,0],caches,features
            self.drafts[n]=mx.compile(draft);self.targets[n]=mx.compile(target)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None or options['temperature']==0:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();feature,caches=self.initial(hidden);auxiliary=tuple(mx.zeros((1,2,32,128),hidden.dtype) for _ in range(2))
        codes=[first];start=0;blocks=[]
        while start<15:
            remaining=15-start;n=2 if remaining<=2 or self.length==2 else 4
            cursor=mx.array(start,mx.int32);previous=mx.array([codes[-1]],mx.int32)
            proposal,q,draws=self.drafts[n](feature,previous,key,cursor,auxiliary,hidden)
            actual,accepted,keys,updated,features=self.targets[n](mx.concatenate([previous,proposal]),q,draws,caches,cursor)
            result,allows=actual.tolist(),accepted.tolist();count=min(n,remaining);rejection=None
            for index,accept in enumerate(allows[:remaining-1]):
                if not accept:count=index+1;rejection=index;break
            if self.causal and start+count<15:auxiliary=self.repairs[n](feature,previous,actual,features,auxiliary,cursor,hidden)
            codes.extend(result[:count]);caches=updated;feature=features[:,count-1,:];key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,rejection=rejection));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks));return mx.array(codes,mx.int32),key


def sampling_identity():
    """Enumerate accepted/rejected mass, including disjoint and zero support."""
    import numpy as np
    rng=np.random.default_rng(17);error=0.;cases=0
    for width in (2,3,17,2051):
        for index in range(100):
            p=rng.dirichlet(np.ones(width)*.4);q=rng.dirichlet(np.ones(width)*.4)
            if index<10:p[index%width]=0;q[(index+1)%width]=0
            p/=p.sum();q/=q.sum();common=np.minimum(p,q);mass=1-common.sum()
            residual=np.maximum(p-q,0)
            output=common+mass*residual/residual.sum() if residual.sum() else common
            error=max(error,float(abs(output-p).max()));cases+=1
    assert error<1e-12
    return dict(cases=cases,max_absolute_error=error)


if __name__=='__main__':
    import argparse,hashlib,os,sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--proposal',type=Path)
    parser.add_argument('--draft-bits',type=int,choices=(2,3,4,6,8))
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--frames',type=int,default=6)
    parser.add_argument('--block-length',type=int,choices=(2,3,4,5,6,8,15),default=4)
    parser.add_argument('--native-batch',action='store_true')
    parser.add_argument('--native-attention',action='store_true')
    parser.add_argument('--keep-attention',action='store_true')
    parser.add_argument('--calibration',type=Path)
    parser.add_argument('--recycle',action='store_true')
    parser.add_argument('--synthesize',action='store_true')
    parser.add_argument('--text',default='现在先生成草稿，再继续修改。')
    args=parser.parse_args()
    if (args.proposal is None)==(args.draft_bits is None):parser.error('Choose exactly one proposal checkpoint or private quantized draft')
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    from breeze_proposal_distill import slot
    args.output.mkdir(parents=True,exist_ok=False)
    report=dict(production_enabled=False,audio_played=False,same_seed_pcm_required=False,native_matrix_rounding=args.native_batch,sampling_identity=sampling_identity(),cases=[])
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    def run():
        voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio'];options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze'];ordinary=rt._depth_frame
        hidden,cache,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None)
        if args.draft_bits:
            from breeze_quantized_rejection import QuantizedRejection,RecycledRejection
            candidate=RecycledRejection(rt,options,args.draft_bits,args.native_attention) if args.recycle else QuantizedRejection(rt,options,args.draft_bits,args.block_length,args.native_batch,args.native_attention,args.keep_attention,args.calibration)
            report['draft_bits']=args.draft_bits
        else:
            recipe=json.loads((args.proposal/'recipe.json').read_text())
            kind=RejectionFrame if recipe['architecture']=='early-ridge-feature-v1' else RejectionTransition
            candidate=kind(rt,args.proposal,options,args.block_length)
        key=mx.random.key(options['seed'])
        if args.native_batch and not args.draft_bits:
            assert kind is RejectionTransition,'Native rounding diagnostic is only implemented for the independent draft'
            from breeze_native_prefix import NativePrefix
            candidate.verifiers={n:NativePrefix(rt,n,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True) for n in (2,4)}
        for index in range(args.frames):
            slot(warning_minimum=4096);first,start_key=rt._sample(model.lm_head(hidden),options,key,allow_eos=True);first=int(first.item())
            if first==model.vocab_size:break
            expected,end_key=ordinary(first,hidden,None,options,start_key);mx.eval(expected,end_key)
            actual,new_key=candidate.frame(first,hidden,None,options,start_key);mx.eval(actual,new_key)
            assert actual.shape==(16,) and int(mx.max(actual).item())<2048
            row=dict(index=index,blocks=candidate.stats[-1]['blocks'],times={})
            for repeat in range(4):
                order=[('ordinary',ordinary),('candidate',candidate.frame)]
                if repeat%2:order.reverse()
                for name,fn in order:
                    began=time.perf_counter();mx.eval(fn(first,hidden,None,options,start_key));row['times'].setdefault(name,[]).append((time.perf_counter()-began)*1000)
            row['median_ms']={name:float(np.median(values)) for name,values in row['times'].items()};report['cases'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k!='times'}),flush=True)
            key=end_key;embeds=model.backbone_model.embed_tokens(expected[None,None,:]).astype(model.backbone_model.norm.weight.dtype);hidden=rt.backbone_decode(embeds,cache)[:,-1,:];mx.eval(hidden)
        if args.synthesize:
            import threading,soundfile as sf
            report['synthesis']=[];report['text']=args.text
            try:
                for route in ('ordinary','candidate','candidate','ordinary'):
                    slot(warning_minimum=4096);rt._depth_frame=ordinary if route=='ordinary' else candidate.frame
                    waves=[];arrivals=[];began=time.perf_counter()
                    def output(wave,rate):
                        assert rate==24000 and np.isfinite(wave).all()
                        waves.append(wave.copy());arrivals.append((time.perf_counter()-began)*1000)
                    meta=models.synthesize(args.text,reference,ref['text'],output,threading.Event(),options=options)
                    elapsed=time.perf_counter()-began;wave=np.concatenate(waves);durations=[len(w)/24 for w in waves]
                    before=np.concatenate([[0],np.cumsum(durations[:-1])])
                    row=dict(route=route,elapsed_s=elapsed,audio_s=len(wave)/24000,rtf=elapsed/(len(wave)/24000),first_ms=arrivals[0],max_gap_ms=float(max(np.diff(arrivals))),required_initial_buffer_ms=max(0.,float(np.max(np.array(arrivals)-arrivals[0]-before))),pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),packets=arrivals,packet_audio_ms=durations,meta=meta)
                    name=f'{len(report["synthesis"])+1:02}-{route}.wav';sf.write(args.output/name,wave,24000,subtype='PCM_16');row['file']=name
                    report['synthesis'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k not in ('packets','packet_audio_ms','meta')}),flush=True)
            finally:rt._depth_frame=ordinary
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,())
    except BaseException as exc:report['error']=repr(exc);raise
    finally:
        save()
        for mid in list(models.loaded):models.unload(mid)
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
