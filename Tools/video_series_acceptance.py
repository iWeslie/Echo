"""Real 14-record batch acceptance using labelled short generated videos, not real episodes."""
import os,sys,json
from pathlib import Path
r=Path.cwd();resources=r/'Build/VoiceDock.app/Contents/Resources';data=r/'Artifacts/qa/video-studio-series14-data'
os.environ.update(VOICEDOCK_DATA=str(data),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(resources/'Bin/ffmpeg'),VOICEDOCK_FFPROBE=str(resources/'Bin/ffprobe'),VOICEDOCK_OCR=str(resources/'Bin/SubtitleOCR'))
data.mkdir(exist_ok=True)
if not (data/'models').exists():(data/'models').symlink_to(r/'Build/TestData/models',target_is_directory=True)
sys.path.insert(0,str(resources/'Engine'))
from voicedock import store,studio,video_studio as video
from voicedock.server import app,TOKEN
from fastapi.testclient import TestClient
client=TestClient(app,headers={'Authorization':'Bearer '+TOKEN})
project=store.create_project('十四段视频批处理验收 · 重用生成测试素材')
pid=project['id'];items=[]
for index in range(14):items.append(studio.add_media(pid,str(r/f'Artifacts/qa/video-studio-fixtures/episode-{index%2+1:02d}.mp4')))
mids=[item['id'] for item in items]
def execute(options):
    jid,work=studio.start_job('series',video.series,pid,mids,options);work();job=studio.JOBS[jid]
    print(json.dumps(job,ensure_ascii=False),flush=True)
    assert job['state']=='done',job
    return job
prepare=execute(dict(action='prepare'))
seed=client.post(f'/v1/projects/{pid}/media/{mids[0]}/clips',json=dict(start=0,end=5,seed=True))
assert seed.status_code==200,seed.text
analyze=execute(dict(action='analyze',ocr=True,clean_recording=True,single_speaker=True,
    match=dict(threshold=.65,min_snr=0,exclude_overlap=False)))
queue=client.get(f'/v1/projects/{pid}/review-queue').json()
clips=client.get(f'/v1/projects/{pid}/candidates?limit=500').json()
matched=[clip for clip in clips if clip['id'] in queue['clip_ids']]
assert {clip['media_id'] for clip in matched}==set(mids)
assert all(video.status(pid,mid)['subtitle_count']>=1 for mid in mids)
report=dict(runtime=str(resources),engine_module=studio.__file__,project=project,
    files=14,fixture='14 distinct media records reusing two generated 5.2-second videos; not 14 real episodes',
    prepare=prepare,analyze=analyze,matched_clips=len(matched),all_fourteen_media_in_review_queue=True)
(r/'Artifacts/qa/video-studio-series14-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('PASS: 14 short generated-video records, actual OCR/ASR/CAM++, every source collected into durable review queue',flush=True)
