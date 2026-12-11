"""Read-only original audio; isolated VAD and speaker-index timing."""
import json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'Artifacts/qa/video-match-v2/acoustic'
OUT.mkdir(parents=True,exist_ok=True)
os.environ['VOICEDOCK_DATA']=str(OUT/'data')
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store, analysis
import soundfile as sf
target=store.ROOT/'models'/'auxiliary'
if not target.exists(): target.symlink_to((Path(__file__).resolve().parents[1]/'Build/TestData')/'models/auxiliary')
source=(Path(__file__).resolve().parents[1]/'Build/TestData')/'projects/project_40b3e8c6ea104c68/media/media_5dc222079e1f435a/analysis.flac'
began=time.perf_counter()
stamps=analysis.voice_activity(source)
report=dict(vad_s=time.perf_counter()-began,segments=len(stamps),duration_s=sf.info(source).duration)
(OUT/'vad.json').write_text(json.dumps(stamps))
print(report,flush=True)
began=time.perf_counter(); vectors=[]
with sf.SoundFile(source) as f:
    for part in stamps:
        for start in __import__('numpy').arange(part['start'],part['end'],3):
            end=min(start+3,part['end'])
            if end-start<.25: continue
            f.seek(round(start*16000));audio=f.read(round((end-start)*16000),dtype='float32')
            vector=analysis.embedding(audio)
            vectors.append(dict(start=float(start),end=float(end),embedding=vector.tolist()))
        if len(vectors)%100==0: print(len(vectors),time.perf_counter()-began,flush=True)
report.update(embedding_s=time.perf_counter()-began,vectors=len(vectors))
(OUT/'index.json').write_text(json.dumps(vectors))
(OUT/'report.json').write_text(json.dumps(report,indent=2))
print(report,flush=True)
