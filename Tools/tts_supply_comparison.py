"""Silent interleaved Qwen/Breeze supply benchmark using existing local voices.

Loads one model at a time in this disposable process. It never changes the
app's selected model, adapters, draft, timeline or output volume. Preparation
cost and streaming synthesis are recorded independently.
"""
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
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.memory_usage import process_memory,available_memory_mb,system_memory_pressure_level
    args.output.mkdir(parents=True,exist_ok=False)
    voice=store.voice(args.voice_id);ref=voice['references'][0]
    folder=store.ROOT/'voices'/voice['id'];reference=folder/ref['audio']
    paths=[reference,folder/'adapter/adapter.safetensors']
    paths+=list((folder/'breeze/adapters').glob('*/adapter.safetensors'))
    def hashes():return {str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
    report=dict(audio_played=False,installed_model_changed=False,scope='disposable process; synthesis throughput, not native playback',voice_id=voice['id'],original_files_before=hashes(),runs=[])
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    try:
        for trial,mid in enumerate(args.order):
            for loaded in list(models.loaded):models.unload(loaded)
            mx.clear_cache()
            models.active_tts=mid
            options=validate(dict(mode='clone')) if mid=='tts-breeze' else None
            before=dict(available_mb=available_memory_mb(),pressure=system_memory_pressure_level())
            prepared=models.prepare_tts(reference,ref['text'],args.texts,options=options)
            row=dict(model=mid,before=before,prepared=prepared,cases=[])
            report['runs'].append(row);save()
            for text in args.texts:
                waves=[];arrivals=[];began=time.perf_counter()
                def output(wave,rate):
                    if rate!=24000 or not np.isfinite(wave).all():raise ValueError('Invalid PCM')
                    waves.append(wave.copy());arrivals.append(time.perf_counter()-began)
                meta=models.synthesize(text,reference,ref['text'],output,threading.Event(),options=options)
                elapsed=time.perf_counter()-began;wave=np.concatenate(waves)
                available_ms=0.;maximum_gap=0.;total_gap=0.
                for audio,at in zip(waves,arrivals):
                    at*=1000
                    if available_ms:
                        gap=max(0,at-available_ms);maximum_gap=max(maximum_gap,gap);total_gap+=gap
                    available_ms=max(at,available_ms)+audio.size/24
                case=dict(text=text,first_pcm_ms=arrivals[0]*1000,elapsed_s=elapsed,audio_s=wave.size/24000,
                    rtf=elapsed/(wave.size/24000),packets=len(waves),maximum_unbuffered_gap_ms=maximum_gap,
                    total_unbuffered_gap_ms=total_gap,pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),
                    process_memory=process_memory(os.getpid()),available_mb=available_memory_mb(),
                    pressure=system_memory_pressure_level(),synthesis=meta)
                row['cases'].append(case);save()
                sf.write(args.output/f'{trial+1:02}-{mid}-{len(row["cases"]):02}.wav',wave,24000,subtype='PCM_16')
                print(json.dumps(dict(model=mid,**{k:case[k] for k in ['audio_s','rtf','first_pcm_ms','maximum_unbuffered_gap_ms']}),ensure_ascii=False),flush=True)
        report['original_files_after']=hashes()
        report['original_files_preserved']=report['original_files_before']==report['original_files_after']
        save()
    finally:
        for loaded in list(models.loaded):models.unload(loaded)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--voice-id',default='voice_8aac2ca47ee940c0')
    parser.add_argument('--texts',nargs='+',default=['现在先生成草稿，再继续修改。','完成后，请检查断句是否自然，读音是否连贯，并保持同一个声音持续播放。'])
    parser.add_argument('--order',nargs='+',choices=['tts-quality','tts-breeze'],default=['tts-quality','tts-breeze','tts-breeze','tts-quality'])
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
