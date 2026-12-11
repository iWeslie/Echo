"""Compare full-frame and candidate-only Vision OCR on the same original frames."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'Artifacts/qa/video-import-v1/ocr'
OUT.mkdir(parents=True,exist_ok=True)
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(ROOT/'Build/ffmpeg-runtime/bin/ffprobe'),VOICEDOCK_OCR=str(ROOT/'Build/SubtitleOCR'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store,studio,video_studio as video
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
db=sqlite3.connect('file:'+str((Path(__file__).resolve().parents[1]/'Build/TestData')/'projects/project_40b3e8c6ea104c68/project.sqlite')+'?mode=ro',uri=True)
original=db.execute('SELECT path FROM media WHERE id=?',('media_5dc222079e1f435a',)).fetchone()[0]
source=OUT/'source-120s.mp4'
if not source.exists():
    studio.run([studio.FFMPEG,'-y','-v','error','-i',original,'-map','0:v:0','-map','0:a:0','-t','120','-c','copy',str(source)])
pid=store.create_project('Isolated Vision frame comparison')['id']
windows=[(55.71,59.31),(61.04,65.9)]
report=dict(windows=windows,variants=[])
observations=[]
for name,spans in [('full',None),('candidates',windows)]:
    item=studio.add_media(pid,str(source));mid=item['id']
    job=dict(log=[]);studio._LOCAL.job=job
    began=time.perf_counter()
    video.ocr(pid,mid,video.DEFAULT_ROI,job,windows=spans)
    elapsed=time.perf_counter()-began
    _,folder=video.media(pid,mid)
    samples={sample['time']:sample for path in folder.glob('ocr-*/*.json') for sample in json.loads(path.read_text())}
    report['variants'].append(dict(name=name,elapsed_s=elapsed,foreground_wait_s=job.get('background_wait_s',0),frames=len(samples)))
    observations.append(samples)
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(name,elapsed,len(samples),flush=True)
comparisons=[]
for position,sample in observations[1].items():
    expected=observations[0][position]
    comparisons.append(dict(time=position,equal_text=sample['text']==expected['text'],
                            full=expected['text'],candidate=sample['text']))
assert all(point['equal_text'] for point in comparisons),comparisons
report.update(comparisons=comparisons,all_requested_frames_identical_text=True,
    speedup=report['variants'][0]['elapsed_s']/report['variants'][1]['elapsed_s'])
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False),flush=True)
stop.set();studio.INTERACTIVE.clear()
