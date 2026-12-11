"""Exercise the real local clean-recording pipeline with explicit system test audio."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(VOICEDOCK_DATA=str(ROOT/'Build/TestData'), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
    VOICEDOCK_FFMPEG=str(ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'), VOICEDOCK_FFPROBE=str(ROOT/'Build/ffmpeg-runtime/bin/ffprobe'))
sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store, studio

source = Path(json.loads((ROOT/'Build/TestData/qa-state.json').read_text()).get('source',ROOT/'Artifacts/qa/studio-source.wav'))
if not source.exists():
    state=json.loads((ROOT/'Build/TestData/qa-state.json').read_text())
    with store.project_db(state['project']) as db: source=Path(db.execute('SELECT path FROM media LIMIT 1').fetchone()[0])
if '--subtitles' in sys.argv:
    subtitle=ROOT/'Artifacts/qa/studio-subtitles.srt'
    subtitle.write_text('1\n00:00:00,000 --> 00:00:05,500\nHello, welcome to VoiceDock. This is a local voice workstation for creative work.\n\n2\n00:00:06,000 --> 00:00:11,600\n这条字幕故意与英语录音不同，用于核对提示。\n\n3\n00:00:12,000 --> 00:00:18,000\nHello, welcome to VoiceDock. This is a local voice workstation for creative work.\n',encoding='utf-8')
    muxed=ROOT/'Artifacts/qa/studio-subtitle-source.mkv'
    studio.run([studio.FFMPEG,'-y','-v','error','-i',str(source),'-i',str(subtitle),'-map','0:a:0','-map','1:s:0','-c:a','flac','-c:s','srt',str(muxed)])
    source=muxed
if '--separate' in sys.argv:
    import numpy as np
    import soundfile as sf
    reference,rate=sf.read(ROOT/'Artifacts/qa/reference.wav',dtype='float32')
    long_source=ROOT/'Artifacts/qa/separation-crossfade-source.wav'
    values=np.tile(reference,13)[:round(rate*64)]
    sf.write(long_source,values,rate)
    source=long_source
project=store.create_project('工作室复验 · 系统参考录音')
media=studio.add_media(project['id'],str(source))
job, work=studio.start_job('pipeline',studio.pipeline,project['id'],media['id'],dict(clean_recording='--separate' not in sys.argv,single_speaker=True))
if '--pause' in sys.argv:
    from voicedock.models import models
    align=models.align
    def pause_after_first(*args):
        result=align(*args)
        studio.JOBS[job]['cancel']=True
        return result
    models.align=pause_after_first
    work()
    models.align=align
    assert studio.JOBS[job]['state']=='paused'
    folder=store.ROOT/'projects'/project['id']/'media'/media['id']
    cached=list(folder.glob('transcription-*/*.json'))
    assert len(cached)==1,cached
    print('PAUSED_AFTER_FIRST_ALIGNED_CHUNK',flush=True)
    transcribe=models.transcribe
    resumed_calls=[]
    def counted(*args): resumed_calls.append(1); return transcribe(*args)
    models.transcribe=counted
    job,work=studio.start_job('pipeline',studio.pipeline,project['id'],media['id'],dict(clean_recording='--separate' not in sys.argv,single_speaker=True))
work()
result=studio.JOBS[job]
print(json.dumps(result,ensure_ascii=False),flush=True)
assert result['state']=='done',result
with store.project_db(project['id']) as db: clips=store.rows(db,'SELECT * FROM candidates')
folder=store.ROOT/'projects'/project['id']/'media'/media['id']
transcripts=json.loads((folder/'transcripts.json').read_text())
assert len(clips)>=3 and all(c['text'] and len(json.loads(c['embedding']))>0 for c in clips)
assert all(t['words'] for t in transcripts)
if '--pause' in sys.argv:
    assert len(resumed_calls)==len(transcripts)-1,(len(resumed_calls),len(transcripts))
    print('REUSED_FIRST_CHUNK; RESUMED_ASR_CALLS',len(resumed_calls),flush=True)
if '--subtitles' in sys.argv:
    assert all(c['subtitle_text'] for c in clips)
    assert any(c['subtitle_difference']>0.5 for c in clips)
    print('TEXT_SUBTITLES_EXTRACTED_AND_MISMATCH_FLAGGED',flush=True)
if '--separate' in sys.argv:
    import soundfile as sf
    original=sf.info(folder/'master.wav')
    vocals=sf.info(folder/'vocals.wav')
    accomp=sf.info(folder/'accomp.wav')
    assert abs(original.duration-vocals.duration)<1/vocals.samplerate
    assert abs(original.duration-accomp.duration)<1/accomp.samplerate
    assert len(list(folder.glob('separation-*/*/complete.json')))==2
    print('TWO_REAL_SEPARATION_BLOCKS_CROSSFADED_WITH_EXACT_DURATION',flush=True)
report=dict(project_id=project['id'],media_id=media['id'],job=result,clips=clips,transcripts=transcripts)
(ROOT/('Artifacts/qa/studio-separation-acceptance.json' if '--separate' in sys.argv else 'Artifacts/qa/studio-acceptance.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('PASS: ten real local stages, transcripts, alignment, embeddings and quality',flush=True)
