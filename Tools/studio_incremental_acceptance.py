"""Accept partial review publication using a copy of the real-model QA project.

Only previously generated test media/cache are used. User projects, voice
training and original-video analysis are deliberately outside this check.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'Artifacts/qa/video-import-v1/incremental'
OUT.mkdir(parents=True,exist_ok=False)
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(ROOT/'Build/ffmpeg-runtime/bin/ffprobe'),VOICEDOCK_OCR=str(ROOT/'Build/SubtitleOCR'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store,studio,video_studio as video
previous=json.loads((ROOT/'Artifacts/qa/studio-timeline-acceptance.json').read_text())
pid=previous['project']['id'];mids=[r['id'] for r in previous['media']]
shutil.copytree(ROOT/'Artifacts/qa/studio-timeline-data/projects'/pid,store.ROOT/'projects'/pid)
(store.ROOT/'models').rmdir()
(store.ROOT/'models').symlink_to((Path(__file__).resolve().parents[1]/'Build/TestData')/'models',target_is_directory=True)
with store.connect() as db:
    p=previous['project'];db.execute('INSERT INTO projects VALUES(?,?,?)',(p['id'],p['name'],p['created_at']))
with store.project_db(pid) as db:db.execute("UPDATE candidates SET status='pending'")
queue=store.ROOT/'projects'/pid/'review-queue.json';queue.unlink(missing_ok=True)
options=previous['job']['options']
snapshots=[];second_started=[];began=time.perf_counter()
original_atomic=video.atomic;original_pipeline=studio.pipeline
def atomic(path,value):
    original_atomic(path,value)
    if path==queue:
        snapshots.append(dict(elapsed_s=time.perf_counter()-began,**value))
        print('review batch',len(snapshots),len(value['clip_ids']),value['partial'],flush=True)
def pipeline(pid,mid,options,jid):
    if mid==mids[1]:
        value=json.loads(queue.read_text())
        assert value['partial'] and value['clip_ids'],value
        second_started.append(time.perf_counter()-began)
    return original_pipeline(pid,mid,options,jid)
video.atomic=atomic;studio.pipeline=pipeline
jid,work=studio.start_job('series',video.series,pid,mids,options);work()
job=studio.JOBS[jid]
assert job['state']=='done',job
assert len(snapshots)==2 and snapshots[0]['partial'] and not snapshots[-1]['partial'],snapshots
assert snapshots[0]['elapsed_s']<second_started[0]
assert all(not cid.startswith('reference_') for snapshot in snapshots for cid in snapshot['clip_ids'])
assert len(snapshots[-1]['clip_ids'])>=len(snapshots[0]['clip_ids'])
report=dict(passed=True,project=pid,used_generated_media_cache=True,published_before_second_video=True,
            snapshots=snapshots,job=job,elapsed_s=time.perf_counter()-began)
(OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('PASS: reviewed-target candidates published while remaining videos are pending',flush=True)
