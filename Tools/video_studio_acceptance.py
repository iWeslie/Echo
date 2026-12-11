"""Real offline series acceptance using explicitly labelled generated video and system reference speech."""
import json, os, sys, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BUNDLE=Path(os.environ['VOICEDOCK_ACCEPTANCE_BUNDLE']) if os.environ.get('VOICEDOCK_ACCEPTANCE_BUNDLE') else None
RESOURCES=BUNDLE/'Contents/Resources' if BUNDLE else None
DATA=ROOT/('Artifacts/qa/video-studio-bundled-data' if BUNDLE else 'Artifacts/qa/video-studio-data')
os.environ.update(VOICEDOCK_DATA=str(DATA),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(RESOURCES/'Bin/ffmpeg' if BUNDLE else ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(RESOURCES/'Bin/ffprobe' if BUNDLE else ROOT/'Build/ffmpeg-runtime/bin/ffprobe'),
    VOICEDOCK_OCR=str(RESOURCES/'Bin/SubtitleOCR' if BUNDLE else ROOT/'Build/SubtitleOCR'))
DATA.mkdir(exist_ok=True)
if not (DATA/'models').exists(): (DATA/'models').symlink_to(ROOT/'Build/TestData/models',target_is_directory=True)
sys.path.insert(0,str(RESOURCES/'Engine' if BUNDLE else ROOT/'Engine'))
from voicedock import store, studio, video_studio as video
from voicedock.server import app, TOKEN
from fastapi.testclient import TestClient
fixtures=ROOT/'Artifacts/qa/video-studio-fixtures'
if not (fixtures/'frame-0.jpg').exists():
    subprocess.run(['xcrun','swift',str(ROOT/'Tools/make_video_fixtures.swift'),str(fixtures)],check=True)
for index in range(2):
    target=fixtures/f'episode-{index+1:02d}.mp4'
    if not target.exists() or target.stat().st_size < 1024:
        studio.run([studio.FFMPEG,'-y','-v','error','-loop','1','-i',str(fixtures/f'frame-{index}.jpg'),
          '-i',str(ROOT/'Artifacts/qa/reference.wav'),'-t','5.2','-c:v','h264_videotoolbox','-b:v','1500k',
          '-pix_fmt','yuv420p','-c:a','aac','-shortest',str(target)])
project=store.create_project('视频工作室验收 · 系统测试素材')
pid=project['id'];media=[studio.add_media(pid,str(fixtures/f'episode-{i+1:02d}.mp4')) for i in range(2)]
mids=[item['id'] for item in media]
def execute(options):
    jid,work=studio.start_job('series',video.series,pid,mids,options);work()
    job=studio.JOBS[jid]
    print(json.dumps(job,ensure_ascii=False),flush=True)
    assert job['state']=='done',job
    return job
prepare=execute(dict(action='prepare'))
ocr=execute(dict(action='ocr'))
for index,mid in enumerate(mids):
    status=video.status(pid,mid,True)
    assert status['prepared'] and status['preview_path'] and status['subtitle_count']>=1,status
    expected='welcome' if index==0 else '本地画面字幕'
    assert any(expected in cue['text'] for cue in status['cues']),status
    assert all('TEST FIXTURE' not in cue['text'] for cue in status['cues']),status
analyze=execute(dict(action='analyze',ocr=True,clean_recording=True,single_speaker=True))
client=TestClient(app,headers={'Authorization':'Bearer '+TOKEN})
clips=client.get(f'/v1/projects/{pid}/candidates').json()
assert len(clips)>=2 and all(c['text'] and json.loads(c['embedding']) for c in clips),clips
assert all(c['subtitle_text'] for c in clips),clips
first=next(c for c in clips if c['media_id']==mids[0])
r=client.patch(f"/v1/clips/{first['id']}",json=dict(project_id=pid,seed=1));assert r.status_code==200,r.text
matched=client.post(f'/v1/projects/{pid}/match',json=dict(threshold=.65,min_snr=0,exclude_overlap=False)).json()
assert any(c['media_id']==mids[1] for c in matched),matched
queue=client.get(f'/v1/projects/{pid}/review-queue').json()
assert queue['matched'] and set(queue['clip_ids'])=={c['id'] for c in matched}
automatic=execute(dict(action='analyze',ocr=True,clean_recording=True,single_speaker=True,match=dict(threshold=.65,min_snr=0,exclude_overlap=False)))
assert automatic['matched_count']>=2,automatic
for clip in clips:
    r=client.patch(f"/v1/clips/{clip['id']}",json=dict(project_id=pid,status='accepted',text=clip['text']));assert r.status_code==200
result=client.post(f'/v1/projects/{pid}/dataset/export',json={});assert result.status_code==200,result.text
created=client.post('/v1/voices',json=dict(project_id=pid,clip_id=first['id'],name='视频验收 · 本地零样本音色',third_party_media=False))
assert created.status_code==200,created.text
# A genuine two-batch OCR pause/resume, with first completed frame batch reused.
long_video=fixtures/'episode-resume-31s.mp4'
if not long_video.exists():
    studio.run([studio.FFMPEG,'-y','-v','error','-stream_loop','-1','-i',str(fixtures/'episode-01.mp4'),
                '-t','31','-c','copy',str(long_video)])
resume_media=studio.add_media(pid,str(long_video));resume_mid=resume_media['id']
original_atomic=video.atomic
paused_once=[]
def pause_after_checkpoint(path,value):
    original_atomic(path,value)
    if path.name=='000000.json' and not paused_once:
        paused_once.append(True);studio._LOCAL.job['cancel']=True
video.atomic=pause_after_checkpoint
try:
    paused_id,work=studio.start_job('series',video.series,pid,[resume_mid],dict(action='ocr'));work()
finally: video.atomic=original_atomic
assert studio.JOBS[paused_id]['state']=='paused',studio.JOBS[paused_id]
_,resume_folder=video.media(pid,resume_mid)
checkpoint=next(resume_folder.glob('ocr-*/000000.json'))
checkpoint_time=checkpoint.stat().st_mtime_ns
resumed_id,work=studio.start_job('series',video.series,pid,[resume_mid],dict(action='ocr'));work()
assert studio.JOBS[resumed_id]['state']=='done',studio.JOBS[resumed_id]
assert checkpoint.stat().st_mtime_ns==checkpoint_time
assert video.status(pid,resume_mid)['subtitle_count']>0
resume=dict(paused=studio.JOBS[paused_id],resumed=studio.JOBS[resumed_id],first_batch_reused=True)
report=dict(project=project,media=media,prepare=prepare,ocr=ocr,analyze=analyze,automatic_collection=automatic,clips=clips,matches=matched,
    dataset=result.json(),voice=created.json(),ocr_pause_resume=resume,fixture_note='Generated subtitle pictures and system reference speech; not user video or measured speaker precision')
(ROOT/('Artifacts/qa/video-studio-bundled-acceptance.json' if BUNDLE else 'Artifacts/qa/video-studio-acceptance.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('PASS: actual frames -> local Vision OCR -> two-video pipeline -> learned voice match -> reviewed dataset and local zero-shot voice',flush=True)
