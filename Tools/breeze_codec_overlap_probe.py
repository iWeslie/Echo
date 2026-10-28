"""Silent single-owner, independent-codec-stream feasibility test."""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
from types import MethodType
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store,breeze_stream
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.qwen_codec import compile_streaming_wave
    args.output.mkdir(parents=True,exist_ok=False)
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    target='现在先生成草稿，再继续修改。';options=validate(dict(mode='clone'))
    models.active_tts='tts-breeze';models.prepare_tts(reference,ref['text'],(target,),options=options)
    rt=models._breeze_runtime();decoder=rt.owner().audio_tokenizer.decoder
    stream=mx.new_stream(mx.gpu);rt._codec_overlap_stream=stream
    source=Path('Artifacts/qa/breeze-performance-2026-10-26/experiments/breeze_codec_overlap.py').read_text()
    namespace=dict(vars(breeze_stream));exec(compile(source,'<codec-overlap>','exec'),namespace)
    overlap=namespace['generate'];ordinary=type(rt).generate
    report={'scope':'One Metal owner; only two independent GPU streams; no playback','cases':[]}
    for route in ('legacy','overlap','overlap','legacy','cancel-overlap','after-cancel'):
        asynchronous=route in ('overlap','cancel-overlap','after-cancel')
        rt.generate=MethodType(overlap if asynchronous else ordinary,rt)
        decoder.reset_streaming_state();compile_streaming_wave(decoder)
        with mx.stream(stream if asynchronous else mx.default_stream(mx.gpu)):
            for count in (1,2,3):
                decoder.reset_streaming_state()
                for _ in range(2):mx.eval(decoder.streaming_step(mx.ones((1,16,count),mx.int32)))
        decoder.reset_streaming_state()
        stop=threading.Event();waves=[];arrivals=[];begun=time.perf_counter()
        def output(wave,rate):
            assert rate==24000 and np.isfinite(wave).all()
            waves.append(wave.copy());arrivals.append((time.perf_counter()-begun)*1000)
            if route=='cancel-overlap' and len(waves)==10:stop.set()
        meta=models.synthesize(target,reference,ref['text'],output,stop,options=options)
        elapsed=time.perf_counter()-begun;wave=np.concatenate(waves)
        row=dict(route=route,elapsed_s=elapsed,audio_s=len(wave)/24000,rtf=elapsed/(len(wave)/24000),
            first_ms=arrivals[0],max_gap_ms=max(np.diff(arrivals)),packet_ms=arrivals,
            pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),synthesis=meta)
        report['cases'].append(row)
        sf.write(args.output/f'{len(report["cases"]):02}-{route}.wav',wave,24000,subtype='PCM_16')
        (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({k:row[k] for k in ('route','rtf','first_ms','max_gap_ms','pcm_sha256')}),flush=True)
    rt.generate=MethodType(ordinary,rt)
    report['same_complete_pcm']=len({r['pcm_sha256'] for r in report['cases'] if r['route']!='cancel-overlap'})==1
    report['same_complete_codes']=len({r['synthesis']['codes_sha256'] for r in report['cases'] if r['route']!='cancel-overlap'})==1
    (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x19).run(run,(args,))
    finally:
        g=residency.release()
        if g is not None:residency.restore_if_idle(g)
