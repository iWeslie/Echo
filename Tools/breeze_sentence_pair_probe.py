"""Silent scalar versus independent sentence batching feasibility check."""
import argparse,hashlib,json,os,sys,threading,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')

def run(args):
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from breeze_performance import experiment
    args.output.mkdir(parents=True,exist_ok=False)
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    texts=args.texts
    options=validate(dict(mode='clone',max_audio_seconds=20))
    models.active_tts='tts-breeze';models.prepare_tts(reference,ref['text'],texts,options=options)
    module=experiment('breeze_sentence_pair')
    if args.fast:module.install_fast_blocks()
    candidate=module.SentencePair(models._breeze_runtime()) if not args.production else None
    report={'playback':'none; WAV files only','cases':[]}
    for route in args.routes:
        waves=[[] for _ in texts];times=[[] for _ in texts];begun=time.perf_counter()
        def output(b,wave,rate):
            assert rate==24000 and np.isfinite(wave).all()
            waves[b].append(wave.copy());times[b].append((time.perf_counter()-begun)*1000)
        if route=='scalar':
            metas=[models.synthesize(text,reference,ref['text'],lambda wave,rate,b=b:output(b,wave,rate),threading.Event(),options=options) for b,text in enumerate(texts)]
            meta={'codes_sha256':[row['codes_sha256'] for row in metas]}
        elif args.production:
            meta=models.synthesize_pair(texts,reference,ref['text'],output,threading.Event(),options=options)
            meta['codes_sha256']=[lane['codes_sha256'] for lane in meta['lanes']]
        else:
            meta=candidate.generate(texts,reference,ref['text'],output,threading.Event(),options)
        elapsed=time.perf_counter()-begun
        audio=[np.concatenate(lane) for lane in waves]
        row=dict(route=route,elapsed_s=elapsed,audio_s=[len(wave)/24000 for wave in audio],
            rtf=elapsed/(sum(len(wave) for wave in audio)/24000),meta=meta,
            pcm_sha256=[hashlib.sha256(wave.tobytes()).hexdigest() for wave in audio],packets_ms=times)
        report['cases'].append(row)
        for b,wave in enumerate(audio):sf.write(args.output/f'{len(report["cases"]):02}-{route}-{b}.wav',wave,24000,subtype='PCM_16')
        (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({k:row[k] for k in ('route','elapsed_s','audio_s','rtf','meta')},ensure_ascii=False),flush=True)
    report['same_codes']=all(row['meta']['codes_sha256']==report['cases'][0]['meta']['codes_sha256'] for row in report['cases'])
    report['same_pcm']=all(row['pcm_sha256']==report['cases'][0]['pcm_sha256'] for row in report['cases'])
    (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    for mid in list(models.loaded):models.unload(mid)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--fast',action='store_true')
    parser.add_argument('--production',action='store_true')
    parser.add_argument('--routes',nargs='+',choices=('scalar','pair'),default=['scalar','pair','pair','scalar'])
    parser.add_argument('--texts',nargs='+',default=['现在先生成草稿，再继续修改。','请检查断句是否自然，读音是否连贯。'])
    args=parser.parse_args()
    if args.production and not (Path(__file__).resolve().parents[1]/'Engine/voicedock/breeze_pair.py').exists():
        parser.error('多句候选未通过连续播放验收，正式路径未启用；先阅读 outputs/qa/breeze-performance-2026-10-26/phrase-batch-candidate/README.md')
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=residency.release()
        if generation is not None:residency.restore_if_idle(generation)
