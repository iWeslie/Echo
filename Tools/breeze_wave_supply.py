"""Silent ABBA continuous supply of the original model and CPU wave pipeline."""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.memory_usage import process_memory,available_memory_mb,system_memory_pressure_level
    from breeze_proposal_distill import slot
    from breeze_wave_pipeline import Pipeline
    args.output.mkdir(parents=True,exist_ok=False);voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
    if args.clean:os.environ['VOICEDOCK_BREEZE_CPU_CODEC']='1'
    try:models.prepare_tts(reference,ref['text'],(args.text,),options=options,complete_preview=True)
    finally:
        if args.clean:os.environ.pop('VOICEDOCK_BREEZE_CPU_CODEC',None)
    rt=models._breeze_runtime();cpu=rt.cpu_codec;pipeline=None if args.clean else Pipeline(rt,args.full,args.fused);ordinary=rt._depth_frame;candidate=None
    if args.clean:assert args.full and not args.fused and cpu is not None
    if args.proposal:
        assert not args.fused
        from breeze_quantized_rejection import QuantizedRejection,CompiledRejection
        candidate=CompiledRejection(rt,options,4,args.calibration) if args.compiled else QuantizedRejection(rt,options,4,args.block_length,True,True,calibration=args.calibration,skip_layers=args.skip_layers,shared_target=args.shared_target)
        hidden,_,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None)
        first,key=rt._sample(rt.owner().lm_head(hidden),options,mx.random.key(options['seed']),allow_eos=True)
        mx.eval(candidate.frame(int(first.item()),hidden,None,options,key))
        if args.sweep:
            for length in range(1,args.block_length+1):
                candidate.length=length
                mx.eval(candidate.frame(int(first.item()),hidden,None,options,key))
            candidate.length=args.block_length
        if args.compiled:
            expected,expected_key=QuantizedRejection.frame(candidate,int(first.item()),hidden,None,options,key)
            actual,actual_key=candidate.frame(int(first.item()),hidden,None,options,key)
            assert mx.array_equal(expected,actual).item() and mx.array_equal(expected_key,actual_key).item()
    report=dict(audio_played=False,production_enabled=False,text=args.text,proposal=args.proposal,full_codec=args.full,block_length=args.block_length,skip_layers=args.skip_layers,cases=[]);waves=[]
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    try:
        routes=('ordinary',*[f'candidate-{n}' for n in range(2,args.block_length+1)],*[f'candidate-{n}' for n in range(args.block_length,1,-1)],'ordinary') if args.sweep else ('ordinary','candidate','candidate','ordinary')
        for route in routes:
            is_candidate=route.startswith('candidate')
            if is_candidate and args.sweep:candidate.length=int(route.split('-')[-1])
            slot(warning_minimum=4096);rt._depth_frame=candidate.frame if is_candidate and candidate else ordinary
            if args.clean:rt.cpu_codec=cpu if is_candidate else None
            elif is_candidate:pipeline.__enter__()
            try:
                chunks=[];arrivals=[];began=time.perf_counter()
                def output(wave,rate):
                    assert rate==24000 and np.isfinite(wave).all();chunks.append(wave.copy());arrivals.append((time.perf_counter()-began)*1000)
                meta=models.synthesize(args.text,reference,ref['text'],output,threading.Event(),options=options)
                elapsed=time.perf_counter()-began;wave=np.concatenate(chunks);waves.append(wave);durations=[len(w)/24 for w in chunks];before=np.concatenate([[0],np.cumsum(durations[:-1])])
                row=dict(route=route,elapsed_s=elapsed,audio_s=len(wave)/24000,rtf=elapsed/(len(wave)/24000),first_ms=arrivals[0],max_gap_ms=float(max(np.diff(arrivals))),required_initial_buffer_ms=max(0.,float(np.max(np.array(arrivals)-arrivals[0]-before))),pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),packets=arrivals,packet_audio_ms=durations,meta=meta,memory=process_memory(os.getpid()),available_mb=available_memory_mb(),pressure=system_memory_pressure_level())
                if is_candidate:row['cpu_wave_ms']=[] if args.clean else pipeline.times
                name=f'{len(report["cases"])+1:02}-{route}.wav';sf.write(args.output/name,wave,24000,subtype='PCM_16');row['file']=name
                report['cases'].append(row);save();print(json.dumps({k:v for k,v in row.items() if k not in ('packets','packet_audio_ms','meta','cpu_wave_ms')}),flush=True)
            finally:
                if is_candidate and not args.clean:pipeline.__exit__()
        by_route={}
        for row,wave in zip(report['cases'],waves):
            if row['route'] in by_route:assert np.array_equal(wave,by_route[row['route']])
            else:by_route[row['route']]=wave
        if not candidate:
            assert len(waves[0])==len(waves[1]);a,b=waves[:2];error=a.astype(np.float64)-b.astype(np.float64)
            report['wave_error']=dict(max_error=float(abs(error).max()),snr_db=float(10*np.log10(np.sum(a.astype(np.float64)**2)/max(np.sum(error**2),1e-30))))
            assert len({row['meta']['codes_sha256'] for row in report['cases']})==1
        report['complete']=True;save()
    except BaseException as exc:report['error']=repr(exc);save();raise
    finally:
        rt._depth_frame=ordinary
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--proposal',action='store_true');parser.add_argument('--compiled',action='store_true');parser.add_argument('--calibration',type=Path);parser.add_argument('--skip-layers',type=int,nargs='*',default=[]);parser.add_argument('--full',action='store_true');parser.add_argument('--clean',action='store_true');parser.add_argument('--fused',action='store_true');parser.add_argument('--sweep',action='store_true');parser.add_argument('--shared-target',action='store_true');parser.add_argument('--block-length',type=int,default=2);parser.add_argument('--text',default='现在先生成草稿，再继续修改。请保持同一个人的声音，每一句都要清楚、自然，持续播放时也不要中途停下来。');args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
