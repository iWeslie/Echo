"""Silent target-exact feature proposal frame test. No production mutation."""
import argparse,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_scalar_verifier import PrefixVerifier


class TransitionFrame:
    def __init__(self,runtime,folder,options,length=4):
        import mlx.core as mx
        from breeze_transition_proposal import Transition,CausalTransition
        self.runtime,self.model=runtime,runtime.owner()
        self.original=runtime._depth_frame;self.options=options;self.length=length
        binding=json.loads((folder/'recipe.json').read_text())
        assert binding['identity']['adapter_sha256']==self.model._vd_voice_adapter_sha256
        self.conditioned=binding['architecture']=='shifted-feature-causal-v2'
        self.causal=binding['architecture'] in ('shifted-feature-causal-v1','shifted-feature-causal-v2')
        self.proposal=CausalTransition(binding['inner'],self.conditioned) if self.causal else Transition(binding['inner'])
        self.proposal.load_weights(list(mx.load(str(folder/'proposal.safetensors')).items()),strict=True);self.proposal.eval()
        self.verifiers={n:PrefixVerifier(runtime,n,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True) for n in (2,4)}
        def initial(hidden):
            feature,caches=self.verifiers[2].initial_features(hidden)
            return feature,tuple((mx.pad(k,[(0,0),(0,0),(0,32-k.shape[2]),(0,0)]),mx.pad(v,[(0,0),(0,0),(0,32-v.shape[2]),(0,0)])) for k,v in caches)
        self.initial=mx.compile(initial);self.drafts={};self.targets={};self.repairs={};self.stats=[]
        depth=self.model.depth_decoder.model
        for n in (2,4):
            def draft(feature,token,key,start,auxiliary,condition,n=n):
                result=[]
                for index in range(n-1):
                    head=mx.minimum(start+index,14)
                    embeds=depth.inputs_embeds_projector(depth.embed_tokens(token.reshape(1,1)+head*depth.vocab_size).astype(depth.norm.weight.dtype))[:,0,:]
                    if self.causal:
                        from voicedock.breeze_backbone import _DecodeCache
                        state=_DecodeCache(head,*auxiliary)
                        feature=self.proposal(feature[:,None,:],embeds[:,None,:],head,state,condition=condition)[:,0,:]
                        auxiliary=(state.keys,state.values)
                    else:feature=self.proposal(feature,embeds,head)
                    logits=depth.norm(feature)@self.model.depth_decoder.codebooks_head.weight[head]
                    token,key=runtime._sample(logits,options,key);result.append(token.reshape(1))
                return mx.concatenate(result),auxiliary
            def target(tokens,caches,key,start,n=n):
                logits,caches,features=self.verifiers[n].static_block(tokens,caches,start)
                result=[];keys=[]
                for index in range(n):
                    token,key=runtime._sample(logits[index:index+1],options,key)
                    result.append(token.reshape(1));keys.append(key)
                return mx.concatenate(result),mx.stack(keys),caches,features
            self.drafts[n]=mx.compile(draft);self.targets[n]=mx.compile(target)
            if self.causal:
                def repair(previous_feature,previous_token,actual,features,auxiliary,start,condition,n=n):
                    source=mx.concatenate([previous_feature[:,None,:],features[:,:n-1,:]],axis=1)
                    tokens=mx.concatenate([previous_token,actual[:n-1]])
                    heads=mx.minimum(start+mx.arange(n),14)
                    embeds=depth.inputs_embeds_projector(depth.embed_tokens((tokens+heads*depth.vocab_size)[None,:]).astype(depth.norm.weight.dtype))
                    keys,values=self.proposal.cache_vectors(source,embeds,start,condition=condition)
                    return mx.slice_update(auxiliary[0],keys,start.reshape(1),[2]),mx.slice_update(auxiliary[1],values,start.reshape(1),[2])
                self.repairs[n]=mx.compile(repair)

    def frame(self,first,hidden,unconditional,options,key):
        import mlx.core as mx
        if unconditional is not None:return self.original(first,hidden,unconditional,options,key)
        began=time.perf_counter();feature,caches=self.initial(hidden)
        auxiliary=tuple(mx.zeros((1,2,32,128),hidden.dtype) for _ in range(2))
        codes=[first];start=0;blocks=[]
        while start<15:
            remaining=15-start;n=2 if remaining<=2 or self.length==2 else 4
            cursor=mx.array(start,mx.int32);previous=mx.array([codes[-1]],mx.int32)
            proposal=self.drafts[n](feature,previous,key,cursor,auxiliary,hidden)[0] if remaining>1 else mx.zeros((n-1,),mx.int32)
            actual,keys,updated,features=self.targets[n](mx.concatenate([previous,proposal]),caches,key,cursor)
            result,proposed=actual.tolist(),proposal.tolist()
            count=min(n,remaining);mismatch=None
            for index in range(min(n-1,remaining)):
                if result[index]!=proposed[index]:count=index+1;mismatch=index;break
            if self.causal and start+count<15:
                auxiliary=self.repairs[n](feature,previous,actual,features,auxiliary,cursor,hidden)
            codes.extend(result[:count]);caches=updated;feature=features[:,count-1,:];key=keys[count-1]
            blocks.append(dict(start=start,queries=n,accepted=count,mismatch=mismatch));start+=count
        self.stats.append(dict(ms=(time.perf_counter()-began)*1000,blocks=blocks))
        return mx.array(codes,mx.int32),key


def run(args):
    import mlx.core as mx
    import numpy as np
    import threading
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from breeze_proposal_distill import slot as training_slot
    # Ready-model, bounded inference needs the same 4 GiB reserve as the
    # production ready-TTS policy, rather than optional gradient work's 6 GiB.
    def slot():training_slot(warning_minimum=4096)
    args.output.mkdir(parents=True,exist_ok=False)
    report=dict(audio_played=False,production_enabled=False,cases=[],synthesis=[])
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    try:
        slot();voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
        options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze'];ordinary=rt._depth_frame
        hidden,cache,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None)
        recipe=json.loads((args.proposal/'recipe.json').read_text())
        if recipe['architecture']=='early-ridge-feature-v1':
            from breeze_early_frame import EarlyFrame
            candidate=EarlyFrame(rt,args.proposal,options,args.block_length)
        else:candidate=TransitionFrame(rt,args.proposal,options,args.block_length)
        key=mx.random.key(options['seed'])
        for index in range(args.frames):
            slot();first,start_key=rt._sample(model.lm_head(hidden),options,key,allow_eos=True);first=int(first.item())
            if first==model.vocab_size:break
            expected,end_key=ordinary(first,hidden,None,options,start_key);mx.eval(expected,end_key)
            actual,new_key=candidate.frame(first,hidden,None,options,start_key);mx.eval(actual,new_key)
            row=dict(index=index,warm_ms=candidate.stats[-1]['ms'],same_codes=bool(mx.array_equal(expected,actual).item()),same_key=bool(mx.array_equal(end_key,new_key).item()),blocks=candidate.stats[-1]['blocks'],times={})
            if not row['same_codes'] or not row['same_key']:
                row.update(expected=expected.tolist(),actual=actual.tolist());report['cases'].append(row);save();raise AssertionError('Target-exact frame changed')
            for repeat in range(4):
                order=[('ordinary',ordinary),('candidate',candidate.frame)]
                if repeat%2:order.reverse()
                for name,fn in order:
                    began=time.perf_counter();mx.eval(fn(first,hidden,None,options,start_key));row['times'].setdefault(name,[]).append((time.perf_counter()-began)*1000)
            row['median_ms']={name:float(np.median(values)) for name,values in row['times'].items()}
            report['cases'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k!='times'}),flush=True)
            key=end_key;embeds=model.backbone_model.embed_tokens(expected[None,None,:]).astype(model.backbone_model.norm.weight.dtype);hidden=rt.backbone_decode(embeds,cache)[:,-1,:];mx.eval(hidden)
        if args.synthesize:
            for name in ('ordinary','candidate','candidate','ordinary'):
                slot();rt._depth_frame=ordinary if name=='ordinary' else candidate.frame
                waves=[];arrivals=[];began=time.perf_counter()
                def output(wave,rate):waves.append(wave.copy());arrivals.append((time.perf_counter()-began)*1000)
                meta=models.synthesize(args.text,reference,ref['text'],output,threading.Event(),options=options)
                elapsed=time.perf_counter()-began;wave=np.concatenate(waves)
                row=dict(route=name,elapsed_s=elapsed,audio_s=wave.size/24000,rtf=elapsed/(wave.size/24000),pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),first_ms=arrivals[0],meta=meta)
                report['synthesis'].append(row);save();print(json.dumps(row,ensure_ascii=False),flush=True)
            assert len({row['pcm_sha256'] for row in report['synthesis']})==1,'Complete original PCM changed'
    finally:
        if 'rt' in locals():rt._depth_frame=ordinary
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--proposal',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--frames',type=int,default=4);parser.add_argument('--block-length',type=int,choices=(2,4),default=4);parser.add_argument('--text',default='现在先生成草稿，再继续修改。');parser.add_argument('--synthesize',action='store_true');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    except InterruptedError as exc:
        print(json.dumps({'deferred':str(exc)}),flush=True);sys.exit(75)
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
