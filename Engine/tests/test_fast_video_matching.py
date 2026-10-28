import json
from pathlib import Path
import numpy as np
import pytest
import soundfile as sf
from voicedock import store,studio,video_studio as video,video_matching as matching,analysis


def project(monkeypatch):
    pid=store.create_project('two pass search')['id'];mids=['media_one','media_two']
    for mid in mids:
        folder=store.ROOT/'projects'/pid/'media'/mid;folder.mkdir(parents=True)
        sf.write(folder/'analysis.flac',np.ones(160000,dtype='float32')*.1,16000)
        with store.project_db(pid) as db:
            db.execute('INSERT INTO media VALUES(?,?,?)',(mid,'/fixture/'+mid+'.mp4',json.dumps(dict(fingerprint=mid,format=dict(duration='10')))))
        video.timeline(pid,mid,dict(ranges=[dict(id='target',start=0,end=1,selected=True)]))
    monkeypatch.setattr(analysis,'embedding',lambda x:np.array([1.,0.]))
    return pid,mids


def test_windows_overlap_without_discarding_short_turns_or_crossing_gaps():
    assert list(matching.windows([dict(start=0,end=1),dict(start=2,end=7)]))==[
        dict(start=0,end=1),dict(start=2,end=5),dict(start=3.5,end=6.5),dict(start=5,end=7)]
    found=matching.rank([dict(start=0,end=2,embedding=[1,0]),dict(start=1,end=3,embedding=[0,1]),
        dict(start=2,end=4,embedding=[1,0])],[[1,0]],[],{})
    assert [(r['start'],r['end']) for r in found]==[(0,2),(2,4)]


def test_negative_identity_does_not_erase_target_shared_voice_features():
    target=[1,0];negative=[.7,.71414284]
    assert matching.target_score(target,[target],[negative])>.99
    assert matching.target_score(negative,[target],[negative])<.65


def test_coarse_index_checkpoint_reuses_completed_work_and_ignores_threshold(monkeypatch):
    pid,mids=project(monkeypatch);calls=[]
    monkeypatch.setattr(analysis,'voice_activity',lambda *a,**k:[dict(start=1,end=8)])
    monkeypatch.setattr(analysis,'embedding',lambda x:(calls.append(len(x)) or np.array([1.,0.])))
    first=matching.index(pid,mids[0],dict(log=[]))
    monkeypatch.setattr(analysis,'voice_activity',lambda *a,**k:pytest.fail('must reuse original audio index'))
    assert matching.index(pid,mids[0],dict(log=[]))==first and len(calls)==4


def test_current_video_is_published_before_separation_and_pending_is_not_trainable(monkeypatch):
    pid,mids=project(monkeypatch);jid='job_fast';job=dict(id=jid,log=[],state='running')
    monkeypatch.setattr(studio,'JOBS',{jid:job});seen=[]
    monkeypatch.setattr(matching,'index',lambda pid,mid,job:(seen.append(mid) or [dict(start=2,end=4,embedding=[1,0])]))
    def verify(pid,rows,refs,options,job,published,excluded):
        queue=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text())
        assert queue['pending_verification']==2 and len(queue['clip_ids'])==2
        assert all(r['verification_state']=='pending' for r in rows)
        with pytest.raises(ValueError,match='不适合训练'):video.ensure_training_quality(pid,rows)
    monkeypatch.setattr(matching,'verify',verify)
    video.series(pid,mids,dict(action='analyze',timeline_references=True,fast_matching=True,priority_media_id=mids[1]),jid)
    assert seen==mids[::-1] and job['first_candidates_s']<1
    from voicedock.server import update_clip
    with store.project_db(pid) as db:row=dict(db.execute("SELECT * FROM candidates LIMIT 1").fetchone())
    with pytest.raises(ValueError,match='仍在核对'):update_clip(row['id'],dict(project_id=pid,status='accepted'))
    (store.ROOT/'projects'/pid/'review-queue.json').unlink()
    with pytest.raises(ValueError,match='不适合训练'):video.ensure_training_quality(pid,[row])


def test_removed_reference_and_rejected_or_deleted_match_never_resurrect(monkeypatch):
    pid,mids=project(monkeypatch)
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,dur_s,deleted) VALUES(?,?,0,1000,1,1)",('reference_'+mids[0]+'_target',mids[0]))
    refs=matching.references(pid,mids,dict(log=[]));assert len(refs)==1
    records=[dict(start=2,end=4,embedding=[1,0])]
    row=matching.collect(pid,mids[1],records,refs,{})[0]
    with store.project_db(pid) as db:db.execute('UPDATE candidates SET deleted=1 WHERE id=?',(row['id'],))
    assert matching.collect(pid,mids[1],records,refs,{})==[]


def test_range_stems_use_source_time_offset_for_measure_export_and_trim(monkeypatch,tmp_path):
    pid,mids=project(monkeypatch)
    row=dict(id='search_'+mids[0]+'_32000_64000',media_id=mids[0],start_ms=2000,end_ms=4000,
        start_sample=32000,end_sample=64000,dur_s=2)
    target=matching.segment_folder(pid,row);target.mkdir(parents=True)
    sf.write(target/'vocals16.flac',np.ones(32000,dtype='float32')*.2,16000)
    sf.write(target/'vocals.wav',np.ones(88200,dtype='float32')*.2,44100)
    sf.write(target/'accomp.wav',np.ones(88200,dtype='float32')*.02,44100)
    (target/'complete.json').write_text(json.dumps(dict(vocals='vocals.wav',accomp='accomp.wav')))
    monkeypatch.setattr(analysis,'overlap_ratio',lambda _:0.)
    measured=studio.measure_clip(pid,row)
    assert measured['accomp_ratio']==pytest.approx(.01,rel=.01)
    trimmed=dict(row,start_sample=40000,end_sample=56000,start_ms=2500,end_ms=3500)
    assert matching.separated_source(pid,trimmed,'analysis')==(target/'vocals16.flac',2.)
    assert studio.measure_clip(pid,trimmed)['accomp_ratio']==pytest.approx(.01,rel=.01)
    with store.project_db(pid) as db:
        db.execute('INSERT INTO candidates('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
    args=[];monkeypatch.setattr(studio,'run',lambda x:args.extend(x))
    studio.export_clip(pid,row['id'],tmp_path/'out.wav')
    assert args[args.index('-ss')+1]=='0.0' and args[args.index('-i')+1]==str(target/'vocals.wav')


def test_verified_failure_stays_excluded_on_resume(monkeypatch):
    pid,mids=project(monkeypatch)
    refs=matching.references(pid,mids,dict(log=[]))
    row=matching.collect(pid,mids[0],[dict(start=2,end=4,embedding=[1,0])],refs,{})[0]
    with store.project_db(pid) as db:
        db.execute("UPDATE candidates SET verification_state='verified',score=.2,text='test' WHERE id=?",(row['id'],))
    matching.publish(pid,[row['id']],{},dict(threshold=.65),dict())
    queue=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text())
    assert queue['clip_ids']==[] and '精细声纹不匹配' in queue['excluded'][row['id']]


def test_background_quality_cannot_publish_music_as_training_ready(monkeypatch):
    pid,mids=project(monkeypatch);job=dict(log=[])
    refs=matching.references(pid,mids,job)
    rows=matching.collect(pid,mids[0],[dict(start=2,end=4,embedding=[1,0])],refs,{})
    def separate(pid,clips,job):
        for row in clips:
            target=matching.segment_folder(pid,row);target.mkdir(parents=True,exist_ok=True)
            sf.write(target/'vocals16.flac',np.ones(round(row['dur_s']*16000),dtype='float32')*.1,16000)
            (target/'complete.json').write_text('{}')
    monkeypatch.setattr(matching,'separate',separate)
    monkeypatch.setattr(studio,'measure_clip',lambda pid,row:dict(embedding='[1,0]',snr_db=30,overlap=0,
        accomp_ratio=.8 if row['id'].startswith('search_') else 0,clip_ratio=0,lufs=-20))
    monkeypatch.setattr(studio.models,'transcribe',lambda audio:'清楚台词')
    excluded={}
    matching.verify(pid,rows,refs,dict(ocr=False,match=dict(max_accomp=.2)),job,[r['id'] for r in rows],excluded)
    assert excluded[rows[0]['id']]==['背景音乐偏高']
    queue=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text())
    assert queue['clip_ids']==[]
    with pytest.raises(ValueError,match='不适合训练'):video.ensure_training_quality(pid,rows)
