"""Verify a real matching slice in the isolated benchmark project, offline."""
import json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'Artifacts/qa/video-match-v2/current-video'
DATA=(Path(__file__).resolve().parents[1]/'Build/TestData')
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),HF_HOME=str(DATA/'models/huggingface'),HF_HUB_OFFLINE='1',
    TRANSFORMERS_OFFLINE='1',VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'),
    VOICEDOCK_FFPROBE=str(ROOT/'Build/ffmpeg-runtime/bin/ffprobe'),VOICEDOCK_OCR=str(ROOT/'Build/SubtitleOCR'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store,studio,video_studio as video,video_matching as matching
from voicedock.separation import MODEL
import soundfile as sf
model=store.ROOT/'models/separation';model.mkdir(exist_ok=True)
if not (model/MODEL).exists():(model/MODEL).symlink_to(DATA/'models/separation'/MODEL)
pid=next((store.ROOT/'projects').iterdir()).name
mid='media_5dc222079e1f435a';job=dict(log=[]);studio._LOCAL.job=job
refs=matching.references(pid,[mid],job)
with store.project_db(pid) as db:
    rows=[dict(db.execute("SELECT * FROM candidates WHERE verification_state='pending' ORDER BY score DESC LIMIT 1").fetchone())]
queue=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text());began=time.perf_counter()
matching.verify(pid,rows,refs,dict(ocr=True,match=dict(threshold=.65,min_snr=10,max_accomp=.2,max_clip=.01,exclude_overlap=True)),job,queue['clip_ids'],{})
with store.project_db(pid) as db:result=dict(db.execute('SELECT * FROM candidates WHERE id=?',(rows[0]['id'],)).fetchone())
path,_=studio.export_clip(pid,result['id'])
duration=sf.info(path).duration
assert result['verification_state']=='verified' and abs(duration-result['dur_s'])<1/24000+.0001
report=dict(elapsed_s=time.perf_counter()-began,clip={k:v for k,v in result.items() if k!='embedding'},
    audio=str(path),audio_duration_s=duration,log=job['log'],queue=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text()))
(OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False),flush=True)
