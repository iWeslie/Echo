"""Offline, generated-media acceptance for the timeline workflow. Never records a microphone."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
sys.dont_write_bytecode=True
import time

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--bundle',type=Path)
parser.add_argument('--reuse',action='store_true')
args=parser.parse_args()
resources=args.bundle/'Contents/Resources' if args.bundle else None
DATA=ROOT/'Artifacts/qa/studio-timeline-data'
DATA.mkdir(parents=True,exist_ok=True)
if not (DATA/'models').exists():
    (DATA/'models').symlink_to(Path(os.environ.get('VOICEDOCK_ACCEPTANCE_MODELS',str((Path(__file__).resolve().parents[1]/'Build/TestData')/'models'))),target_is_directory=True)
os.environ.update(VOICEDOCK_DATA=str(DATA),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(resources/'Bin/ffmpeg' if resources else ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(resources/'Bin/ffprobe' if resources else ROOT/'Build/ffmpeg-runtime/bin/ffprobe'),
    VOICEDOCK_OCR=str(resources/'Bin/SubtitleOCR' if resources else ROOT/'Build/SubtitleOCR'))
sys.path.insert(0,str(resources/'Engine' if resources else ROOT/'Engine'))
from voicedock import store,studio,video_studio as video
from voicedock.models import models
from voicedock.server import app,TOKEN
from fastapi.testclient import TestClient

# Give the real foreground Fn session priority even though this acceptance uses an isolated data root.
stop=threading.Event()
def yield_to_dictation():
    status=Path(os.environ.get('VOICEDOCK_FOREGROUND_STATUS',str((Path(__file__).resolve().parents[1]/'Assets')/'dictation-status.json')))
    while not stop.wait(.2):
        try:
            item=json.loads(status.read_text())
            active=item.get('stage') not in ['finished','cancelled','error','idle',None] and time.time()-status.stat().st_mtime<30
            if active: studio.INTERACTIVE.set()
            else: studio.INTERACTIVE.clear()
        except (OSError,ValueError): pass
threading.Thread(target=yield_to_dictation,daemon=True).start()
client=TestClient(app,headers={'Authorization':'Bearer '+TOKEN})
fixtures=ROOT/'Artifacts/qa/video-studio-fixtures'
report_path=ROOT/'Artifacts/qa/studio-timeline-acceptance.json'
if args.reuse and report_path.exists():
    previous=json.loads(report_path.read_text())
    project=previous['project'];pid=project['id'];media=previous['media']
    with store.project_db(pid) as db: db.execute("UPDATE candidates SET status='pending'")
else:
    project=store.create_project('时间线全流程验收 · 生成测试视频')
    pid=project['id']
    media=[]
    for index,duration in enumerate([15.6,10.4]):
        target=fixtures/f'timeline-{index+1:02d}.mp4'
        studio.run([studio.FFMPEG,'-y','-v','error','-stream_loop','-1','-i',str(fixtures/f'episode-{index+1:02d}.mp4'),
            '-t',str(duration),'-c','copy',str(target)])
        media.append(studio.add_media(pid,str(target),subtitle_stream=-1))
mids=[item['id'] for item in media]
selections=[dict(id=f'example-{i}',start=a,end=a+4,selected=True) for i,a in enumerate([.2,5.4,10.6])]
saved=client.post(f'/v1/projects/{pid}/media/{mids[0]}/timeline',json=dict(ranges=selections))
assert saved.status_code==200,saved.text
assert client.get(f'/v1/projects/{pid}/media/{mids[0]}/timeline').json()['ranges']==selections
options=dict(action='analyze',timeline_references=True,ocr=True,frame_subtitles_only=True,
             clean_recording=False,single_speaker=False,word_alignment=False,
             match=dict(threshold=.65,min_snr=10,max_accomp=.2,max_clip=.01,exclude_overlap=True,reference_only=True))
jid,work=studio.start_job('series',video.series,pid,mids,options)
print('RUNNING_GENERATED_VIDEO_PIPELINE',pid,flush=True)
work()
job=studio.JOBS[jid]
print(json.dumps(job,ensure_ascii=False),flush=True)
assert job['state']=='done',job
rows=client.get(f'/v1/projects/{pid}/candidates?limit=500').json()
references=[r for r in rows if r['id'].startswith('reference_') and r['seed']]
assert len(references)==3,references
assert all(r['text'] and json.loads(r['embedding']) for r in references),references
assert all(video.status(pid,mid,True)['subtitle_source']=='frame-ocr' for mid in mids)
assert all((DATA/'projects'/pid/'media'/mid/'accomp.wav').is_file() for mid in mids)
queue=client.get(f'/v1/projects/{pid}/review-queue').json()
assert queue['clip_ids'],queue
assert all(not cid.startswith('reference_') for cid in queue['clip_ids'])
assert any(r['media_id']==mids[1] and r['id'] in queue['clip_ids'] for r in rows),rows
usable=[r for r in rows if r['id'] in queue['clip_ids']]
assert len(usable)>=2,usable
for row in usable:
    reply=client.patch('/v1/clips/'+row['id'],json=dict(project_id=pid,status='accepted',text=row['text']))
    assert reply.status_code==200,reply.text
result=client.post(f'/v1/projects/{pid}/dataset/export',json={})
assert result.status_code==200,result.text
reference=next(r for r in usable if 3<=r['dur_s']<=12.1)
voice=client.post('/v1/voices',json=dict(project_id=pid,clip_id=reference['id'],name='时间线验收 · 本地音色',third_party_media=False))
assert voice.status_code==200,voice.text
report=dict(project=project,media=media,selections=selections,job=job,clips=rows,review_queue=queue,
            dataset=result.json(),voice=voice.json(),note='Generated video and system test speech. Learned speaker matching, source separation, frame OCR and local ASR actually executed; not a user-series precision benchmark.')
(ROOT/'Artifacts/qa/studio-timeline-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
stop.set()
print('PASS timeline references -> two videos -> local source separation/OCR/ASR -> learned voice match -> quality gates -> reviewed dataset -> local voice',flush=True)
