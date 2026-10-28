"""Silent exact-prefix verification and cache-reuse test. QA only."""
import argparse,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_scalar_verifier import PrefixVerifier


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.qwen_stream import FrameCache
    from mlx_audio.lm.models.base import create_attention_mask
    args.output.mkdir(parents=True,exist_ok=False)
    report={'audio_played':False,'production_enabled':False,'reused_early_layers':args.reuse_layers,'cases':[]}
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    def same_cache(a,b):return all(bool(mx.array_equal(x,y).item()) for aa,bb in zip(a,b) for x,y in zip(aa,bb))
    try:
        voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
        options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze'];depth=model.depth_decoder.model
        hidden,_,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None)
        first,key=rt._sample(model.lm_head(hidden),options,mx.random.key(options['seed']),allow_eos=True)
        codes,_=rt._depth_frame(int(first.item()),hidden,None,options,key);mx.eval(codes)
        def serial_block(tokens,saved,start):
            caches=[FrameCache(mx) for _ in depth.layers]
            for cache,(k,v) in zip(caches,saved):cache.keys=k;cache.values=v;cache.offset=start+1
            scores=[];features=[]
            for index in range(tokens.shape[0]):
                value=depth.inputs_embeds_projector(depth.embed_tokens(tokens[index:index+1].reshape(1,1)+(start+index)*depth.vocab_size).astype(depth.norm.weight.dtype))
                mask=create_attention_mask(value,caches[0])
                for block,cache in zip(rt.packed_depth,caches):value=block(value,mask,cache)
                scores.append(depth.norm(value)[:,0,:]@model.depth_decoder.codebooks_head.weight[start+index])
                features.append(value)
            return mx.concatenate(scores,axis=0),tuple((cache.keys,cache.values) for cache in caches),mx.concatenate(features,axis=1)
        seed_verifier=PrefixVerifier(rt,4,2,batch_norm=True,batch_rope=True,parallel_attention=True)
        initial_graph=mx.compile(seed_verifier.initial)
        initial=initial_graph(hidden);mx.eval(initial)
        full_graph=mx.compile(lambda tokens,cache:serial_block(tokens,cache,0))
        for seed in (0,1):
            proposal=codes if not seed else mx.random.randint(0,2048,(16,),key=mx.random.key(1421)).astype(mx.int32)
            _,full,_=full_graph(proposal[:15],initial);mx.eval(full)
            if args.static_only:
                for width in (2,4):
                    if args.reuse_layers:
                        from breeze_reused_layers import ReusedLayers
                        verifier=ReusedLayers(rt,args.reuse_layers,width)
                    else:verifier=PrefixVerifier(rt,width,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
                    fast=mx.compile(verifier.static_block)
                    for start in (0,1,4,7,10,13,14):
                        length=min(width,15-start);prefix=tuple((mx.contiguous(k[:,:,:start+1,:]),mx.contiguous(v[:,:,:start+1,:])) for k,v in full)
                        fixed=tuple(tuple(mx.pad(value,[(0,0),(0,0),(0,32-value.shape[2]),(0,0)])+mx.where(mx.arange(32)[None,None,:,None]>start,mx.random.normal((1,2,32,128)).astype(value.dtype),mx.array(0,value.dtype)) for value in pair) for pair in prefix)
                        tokens=proposal[start:start+length];padded=mx.pad(tokens,[(0,width-length)]);position=mx.array(start,mx.int32)
                        ordinary=mx.compile(lambda tokens,cache:serial_block(tokens,cache,start))
                        expected=ordinary(tokens,prefix);actual=fast(padded,fixed,position);mx.eval(expected,actual)
                        cropped=tuple((k[:,:,:start+1+length,:],v[:,:,:start+1+length,:]) for k,v in actual[1])
                        row={'seed':seed,'width':width,'start':start,'length':length,'same_logits':bool(mx.array_equal(expected[0],actual[0][:length]).item()),'same_caches':same_cache(expected[1],cropped),'same_features':bool(mx.array_equal(expected[2],actual[2][:,:length,:]).item()),'times':{}}
                        for name,fn in [('serial',lambda:ordinary(tokens,prefix)),('parallel',lambda:fast(padded,fixed,position))]:
                            values=[]
                            for _ in range(4):
                                began=time.perf_counter();mx.eval(fn());values.append((time.perf_counter()-began)*1000)
                            row['times'][name]=float(np.median(values))
                        report['cases'].append(row);save();print(json.dumps(row),flush=True)
                        assert row['same_logits'] and row['same_caches'] and row['same_features'],'Static prefix target changed'
                continue
            for width in (2,4):
                verifier=PrefixVerifier(rt,width,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
                for start,length in [(0,2),(0,3),(0,5),(3,2),(4,3),(7,5),(10,3),(13,2),(14,1)]:
                    prefix=tuple((mx.contiguous(k[:,:,:start+1,:]),mx.contiguous(v[:,:,:start+1,:])) for k,v in full)
                    tokens=proposal[start:start+length]
                    ordinary=mx.compile(lambda tokens,cache:serial_block(tokens,cache,start))
                    fast=mx.compile(lambda tokens,cache:verifier.block(tokens,cache,start))
                    expected=ordinary(tokens,prefix);actual=fast(tokens,prefix);mx.eval(expected,actual)
                    row={'seed':seed,'width':width,'start':start,'length':length,'same_logits':bool(mx.array_equal(expected[0],actual[0]).item()),'same_caches':same_cache(expected[1],actual[1]),'times':{}}
                    for name,fn in [('serial',ordinary),('parallel',fast)]:
                        values=[]
                        for _ in range(4):
                            began=time.perf_counter();mx.eval(fn(tokens,prefix));values.append((time.perf_counter()-began)*1000)
                        row['times'][name]=float(np.median(values))
                    report['cases'].append(row);save();print(json.dumps(row),flush=True)
                    assert row['same_logits'] and row['same_caches'],'Prefix target changed'
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--text',default='现在先生成草稿，再继续修改。');parser.add_argument('--static-only',action='store_true');parser.add_argument('--reuse-layers',type=int,choices=(0,3,6,9),default=0);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
