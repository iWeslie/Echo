"""Real-model, two-chunk comparison; isolated output and foreground Fn priority."""
import hashlib
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--duration',type=float,default=64)
parser.add_argument('--second-offset',type=float,default=60)
parser.add_argument('--name',default='separation')
args=parser.parse_args()
OUT=ROOT/'Artifacts/qa/video-import-v1'/args.name
OUT.mkdir(parents=True,exist_ok=False)
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import studio
import numpy as np
import soundfile as sf

stop=threading.Event()
def foreground():
    status=(Path(__file__).resolve().parents[1]/'Assets')/'dictation-status.json'
    while not stop.wait(.15):
        try:
            value=json.loads(status.read_text())
            active=value.get('stage') not in ('finished','cancelled','error','idle',None) and time.time()-status.stat().st_mtime<30
            studio.INTERACTIVE.set() if active else studio.INTERACTIVE.clear()
        except (OSError,ValueError): pass
threading.Thread(target=foreground,daemon=True).start()
studio._LOCAL.job=dict(cancel=False,log=[])
baseline=json.loads((OUT.parent/'legacy-full-authorized/report.json').read_text())
source=OUT/'source.wav'
studio.run([studio.FFMPEG,'-y','-v','error','-i',str(Path(baseline['folder'])/'master.wav'),'-t',str(args.duration),str(source)])
total=sf.info(source).duration
models=(Path(__file__).resolve().parents[1]/'Build/TestData')/'models/separation'
worker=ROOT/'Engine/voicedock/separation_worker.py'
report=dict(duration_s=total,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),legacy_parts=[])
def save(): (OUT/'comparison.json').write_text(json.dumps(report,indent=2))

began=time.perf_counter()
for index,offset in enumerate((0,args.second_offset)):
    folder=OUT/'legacy'/str(index);folder.mkdir(parents=True)
    before=max(0,offset-1);length=min(total,offset+61)-before
    audio=folder/'source.wav'
    studio.run([studio.FFMPEG,'-y','-v','error','-ss',str(before),'-i',str(source),'-t',str(length),str(audio)])
    start=time.perf_counter()
    studio.run([sys.executable,str(worker),'--input',str(audio),'--output',str(folder),'--models',str(models),'--report',str(folder/'stems.json')])
    report['legacy_parts'].append(time.perf_counter()-start);save()
    print('legacy',index,report['legacy_parts'][-1],flush=True)
report['legacy_s']=time.perf_counter()-began;save()
batch=OUT/'batch';batch.mkdir()
request=dict(source=str(source),ffmpeg=studio.FFMPEG,total=total,
    parts=[dict(offset=offset,folder=str(batch/str(index))) for index,offset in enumerate((0,args.second_offset))],progress=str(batch/'progress.json'))
(batch/'request.json').write_text(json.dumps(request))
began=time.perf_counter()
studio.run([sys.executable,str(worker),'--manifest',str(batch/'request.json'),'--models',str(models),'--report',str(batch/'worker-report.json')])
report['batch_s']=time.perf_counter()-began
report['worker']=json.loads((batch/'worker-report.json').read_text())
report['speedup']=report['legacy_s']/report['batch_s']
comparisons=[]
for index,offset in enumerate((0,args.second_offset)):
    folder=OUT/'legacy'/str(index)
    files=json.loads((folder/'stems.json').read_text())
    for key in ('vocals','accomp'):
        original=next(f for f in files if 'vocal' in f.lower()) if key=='vocals' else next(f for f in files if 'instrumental' in f.lower() or 'accomp' in f.lower())
        before=max(0,offset-1);rate=sf.info(folder/original).samplerate
        a,_=sf.read(folder/original,start=round((max(0,offset-.5)-before)*rate),frames=round((min(total,offset+60.5)-max(0,offset-.5))*rate),dtype='float32',always_2d=True)
        b,_=sf.read(batch/str(index)/(key+'.wav'),dtype='float32',always_2d=True)
        assert a.shape==b.shape,(a.shape,b.shape)
        difference=float(np.max(np.abs(a-b)))
        comparisons.append(dict(part=index,stem=key,frames=len(a),max_absolute_difference=difference))
        assert difference<1e-5,comparisons
report['comparisons']=comparisons;report['passed']=True;save()
stop.set();studio.INTERACTIVE.clear()
print(json.dumps(report),flush=True)
