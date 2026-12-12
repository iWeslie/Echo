"""Silent real-model acceptance for the ordered production pair path."""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def check_pair_budget():
    """Keep live dictation ahead of this probe, with 4 GiB free in either allowed state."""
    from echo import store
    from echo.memory_usage import available_memory_mb, system_memory_pressure_level

    status = store.ROOT / 'dictation-status.json'
    if status.exists() and json.loads(status.read_text()).get('stage') not in (
        'idle', 'finished', 'cancelled', 'error'
    ):
        raise InterruptedError('Actual Fn dictation takes priority; pair probe deferred')
    available, pressure = available_memory_mb(), system_memory_pressure_level()
    if pressure not in (1, 2) or available is None or available < 4096:
        raise InterruptedError(f'Pair probe deferred at pressure={pressure}, available_mb={available}')


def run(args):
    import numpy as np
    import soundfile as sf
    from echo import store
    from echo.models import models
    from echo.breeze_options import validate
    from echo.memory_usage import process_memory,available_memory_mb,system_memory_pressure_level
    args.output.mkdir(parents=True,exist_ok=False);voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'));models.active_tts='tts-breeze'
    models.prepare_tts(reference,ref['text'],args.text,options=options,complete_preview=True)
    rt=models._breeze_runtime();cpu=rt.cpu_codec
    assert cpu is not None
    report=dict(audio_played=False,texts=args.text,cases=[]);ordinary=[]
    try:
        for index,text in enumerate(args.text):
            check_pair_budget();rt.cpu_codec=None;chunks=[]
            meta=models.synthesize(text,reference,ref['text'],lambda audio,rate:chunks.append(audio.copy()),threading.Event(),options=options)
            ordinary.append((meta,np.concatenate(chunks)));rt.cpu_codec=cpu
        models.prepare_tts_pair(reference,ref['text'],args.text,options=options)
        for trial in range(args.repeats):
            check_pair_budget();waves=[[],[]];arrivals=[];lengths=[];lanes=[];began=time.perf_counter()
            def output(lane,audio,rate):
                assert rate==24000 and np.isfinite(audio).all();assert not lanes or lane>=lanes[-1]
                waves[lane].append(audio.copy());arrivals.append((time.perf_counter()-began)*1000);lengths.append(audio.size/24);lanes.append(lane)
            result=models.synthesize_pair(args.text,reference,ref['text'],output,threading.Event(),options=options)
            elapsed=time.perf_counter()-began;wave=[np.concatenate(chunks) for chunks in waves];duration=sum(len(x) for x in wave)/24000
            required=max(0.,float(np.max(np.asarray(arrivals)-arrivals[0]-np.concatenate([[0],np.cumsum(lengths[:-1])]))))
            quality=[]
            for lane,value in enumerate(wave):
                expected=ordinary[lane][1];assert value.shape==expected.shape
                assert result['lanes'][lane]['codes_sha256']==ordinary[lane][0]['codes_sha256']
                difference=value.astype(np.float64)-expected.astype(np.float64)
                quality.append(dict(same_codes=True,max_error=float(abs(difference).max()),snr_db=float(10*np.log10(np.sum(expected.astype(np.float64)**2)/max(np.sum(difference**2),1e-30)))))
                sf.write(args.output/f'{trial+1:02}-{lane+1:02}.wav',value,24000,subtype='PCM_16')
            row=dict(trial=trial,elapsed_s=elapsed,audio_s=duration,rtf=elapsed/duration,first_ms=arrivals[0],required_initial_buffer_ms=required,result=result,quality=quality,arrivals_ms=arrivals,packet_audio_ms=lengths,lanes=lanes,memory=process_memory(os.getpid()),available_mb=available_memory_mb(),pressure=system_memory_pressure_level())
            report['cases'].append(row);(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({key:value for key,value in row.items() if key not in ('arrivals_ms','packet_audio_ms','lanes')}),flush=True)
        report['complete']=True;(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--text',nargs=2,default=['现在先生成草稿，再继续修改。','请保持同一个人的声音，每一句都要清楚、自然。']);parser.add_argument('--repeats',type=int,default=2);args=parser.parse_args()
    from echo.scheduling import SpeechPriority,SpeechResidency
    from echo.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
