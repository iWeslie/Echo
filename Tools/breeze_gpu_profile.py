"""Silent original-model worker gated for a process-specific Instruments trace."""
import argparse,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from breeze_proposal_distill import slot
    args.output.mkdir(parents=True,exist_ok=False)
    try:
        slot(warning_minimum=4096);voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio']
        text='现在先生成草稿，再继续修改。请保持同一个人的声音，每一句都要清楚、自然，持续播放时也不要中途停下来。'
        options=validate(dict(mode='clone'));models.active_tts='tts-breeze';models.prepare_tts(reference,ref['text'],(text,),options=options,complete_preview=True)
        (args.output/'ready.json').write_text(json.dumps(dict(pid=os.getpid(),audio_played=False)))
        deadline=time.monotonic()+90
        while not (args.output/'go').exists():
            if time.monotonic()>deadline:raise TimeoutError('Profiling start was not received')
            time.sleep(.1)
        slot(warning_minimum=4096);count=0
        def output(wave,rate):
            nonlocal count
            assert rate==24000;count+=wave.size
        began=time.perf_counter();meta=models.synthesize(text,reference,ref['text'],output,threading.Event(),options=options)
        (args.output/'result.json').write_text(json.dumps(dict(profiled_not_speed_baseline=True,audio_played=False,samples=count,elapsed_s=time.perf_counter()-began,meta=meta),indent=2)+'\n')
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
