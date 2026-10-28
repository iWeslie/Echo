"""Silent whole-depth/stream check of original-checkpoint SIMD arithmetic."""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from breeze_proposal_distill import slot
    from breeze_scaled_gemv import Accelerator
    args.output.mkdir(parents=True,exist_ok=False)
    report=dict(audio_played=False,production_enabled=False,cases=[],split=args.split,groups=args.groups)
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    def clear(rt):
        rt.compiled_depth=rt.compiled_key=rt.kernels_ready=None
        rt.depth_kernels.clear();rt.ready_kernels.clear();rt.backbone_decode.clear()
    try:
        slot(warning_minimum=4096)
        voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
        options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options,complete_preview=True)
        rt=models._breeze_runtime();model=rt.owner();ordinary=rt._depth_frame
        accelerator=Accelerator(rt,args.split,args.groups);report['eligible_weights']=accelerator.prepare();save()
        hidden,cache,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None);key=mx.random.key(options['seed'])
        for index in range(args.frames):
            slot(warning_minimum=4096)
            first,key=rt._sample(model.lm_head(hidden),options,key,allow_eos=True);first=int(first.item())
            if first==model.vocab_size:break
            times={'ordinary':[],'candidate':[]};outputs={}
            for route in ('ordinary','candidate','candidate','ordinary'):
                clear(rt)
                if route=='candidate':accelerator.__enter__()
                try:
                    mx.eval(ordinary(first,hidden,None,options,key))
                    for repeat in range(4):
                        began=time.perf_counter();codes,new_key=ordinary(first,hidden,None,options,key);mx.eval(codes,new_key);times[route].append((time.perf_counter()-began)*1000)
                    outputs[route]=(codes,new_key)
                finally:
                    if route=='candidate':accelerator.__exit__()
            expected,key=outputs['ordinary'];actual,_=outputs['candidate']
            row=dict(index=index,same_codes=bool(mx.array_equal(expected,actual).item()),different_codes=int(mx.sum(expected!=actual).item()),median_ms={name:float(np.median(values)) for name,values in times.items()},times=times)
            report['cases'].append(row);save();print(json.dumps(row),flush=True)
            clear(rt);embeds=model.backbone_model.embed_tokens(expected[None,None,:]).astype(model.backbone_model.norm.weight.dtype);hidden=rt.backbone_decode(embeds,cache)[:,-1,:];mx.eval(hidden)
        if args.synthesize:
            import soundfile as sf
            report['synthesis']=[]
            for route in ('ordinary','candidate','candidate','ordinary'):
                slot(warning_minimum=4096);clear(rt)
                if route=='candidate':accelerator.__enter__()
                try:
                    models.prepare_tts(reference,ref['text'],(args.text,),options=options,complete_preview=True)
                    waves=[];arrivals=[];began=time.perf_counter()
                    def output(wave,rate):
                        assert rate==24000 and np.isfinite(wave).all();waves.append(wave.copy());arrivals.append((time.perf_counter()-began)*1000)
                    meta=models.synthesize(args.text,reference,ref['text'],output,threading.Event(),options=options)
                    elapsed=time.perf_counter()-began;wave=np.concatenate(waves);durations=[len(w)/24 for w in waves];before=np.concatenate([[0],np.cumsum(durations[:-1])])
                    row=dict(route=route,elapsed_s=elapsed,audio_s=len(wave)/24000,rtf=elapsed/(len(wave)/24000),first_ms=arrivals[0],max_gap_ms=float(max(np.diff(arrivals))),required_initial_buffer_ms=max(0.,float(np.max(np.array(arrivals)-arrivals[0]-before))),pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),packets=arrivals,packet_audio_ms=durations,meta=meta)
                    name=f'{len(report["synthesis"])+1:02}-{route}.wav';sf.write(args.output/name,wave,24000,subtype='PCM_16');row['file']=name
                    report['synthesis'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k not in ('packets','packet_audio_ms','meta')}),flush=True)
                finally:
                    if route=='candidate':accelerator.__exit__()
    except BaseException as exc:report['error']=repr(exc);raise
    finally:
        save()
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--frames',type=int,default=3);parser.add_argument('--split',action='store_true');parser.add_argument('--groups',type=int,default=4);parser.add_argument('--synthesize',action='store_true');parser.add_argument('--text',default='现在先生成草稿，再继续修改。请保持同一个人的声音，每一句都要清楚、自然，持续播放时也不要中途停下来。');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
