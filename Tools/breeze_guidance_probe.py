"""Silent interleaved scalar/batched CFG comparison on the original voice."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    args.output.mkdir(parents=True,exist_ok=False)
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    models.active_tts='tts-breeze'
    models.load(models.active_tts)
    runtime=models._breeze_runtime()
    if args.same_math:
        from breeze_performance import experiment
        experiment('breeze_cfg_kernel').install(runtime)
    original=runtime.backbone_decode.pair
    report=dict(cases=[],playback='none; local WAVs only')
    for text,emotion in [('别着急，我们一步一步来。','gentle'),('等等，这个结果不对！','serious')]:
        options=validate(dict(mode='direction',emotion=emotion,max_audio_seconds=20))
        models.prepare_tts(reference,ref['text'],(text,),options=options)
        for route in ('scalar','paired','paired','scalar'):
            runtime.backbone_decode.pair=(original if route=='paired' else
                lambda embeds,left,right:(runtime.backbone_decode(embeds,left),runtime.backbone_decode(embeds,right)))
            waves=[];times=[];began=time.perf_counter()
            def output(wave,rate):
                assert rate==24000 and np.all(np.isfinite(wave))
                waves.append(wave.copy());times.append((time.perf_counter()-began)*1000)
            meta=models.synthesize(text,reference,ref['text'],output,threading.Event(),options=options)
            elapsed=time.perf_counter()-began;wave=np.concatenate(waves)
            row=dict(text=text,emotion=emotion,route=route,elapsed_s=elapsed,
                duration_s=len(wave)/24000,rtf=elapsed/(len(wave)/24000),first_ms=times[0],
                synthesis=meta,pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest())
            report['cases'].append(row)
            sf.write(args.output/f'{len(report["cases"]):02}-{route}.wav',wave,24000,subtype='PCM_16')
            (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
            print(json.dumps({k:v for k,v in row.items() if k not in ('synthesis','pcm_sha256')},ensure_ascii=False),flush=True)
    runtime.backbone_decode.pair=original
    report['same_codes_per_emotion']={emotion:len({r['synthesis']['codes_sha256'] for r in report['cases']
        if r['emotion']==emotion})==1 for emotion in ('gentle','serious')}
    (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--same-math',action='store_true')
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=residency.release()
        if generation is not None:residency.restore_if_idle(generation)
