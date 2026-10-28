import json
import numpy as np
import pytest
import soundfile as sf
from voicedock import store,studio,video_studio as video


def project(monkeypatch,reference_media=('media_one',)):
    pid=store.create_project('incremental review')['id']
    mids=['media_one','media_two','media_three']
    for mid in mids:
        folder=store.ROOT/'projects'/pid/'media'/mid;folder.mkdir(parents=True)
        sf.write(folder/'analysis.flac',np.zeros(64000,dtype='float32'),16000)
        info=dict(fingerprint=mid,format=dict(duration='4'),streams=[dict(codec_type='video')])
        with store.project_db(pid) as db:
            db.execute('INSERT INTO media VALUES(?,?,?)',(mid,'/fixture/'+mid+'.mp4',json.dumps(info)))
        video.timeline(pid,mid,dict(ranges=[dict(id='target',start=0,end=1,selected=True)] if mid in reference_media else []))
    monkeypatch.setattr(studio.models,'transcribe',lambda _: 'reference speech')
    monkeypatch.setattr(studio,'measure_clip',lambda *args:dict(embedding='[1,0]',snr_db=30,overlap=0,accomp_ratio=0,clip_ratio=0,lufs=-20))
    jid='job_incremental';job=dict(id=jid,log=[],state='running',kind='series')
    monkeypatch.setattr(studio,'JOBS',{jid:job})
    return pid,mids,jid,job


def populate(pid,mid):
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,embedding,snr_db) VALUES(?,?,1000,3000,'speech',2,'[1,0]',30)",('clip_'+mid,mid))
    (video.media(pid,mid)[1]/'stage-10.done').write_text('complete acoustic signature')


def test_completed_clips_are_reviewable_before_other_videos_and_ocr_stays_scoped(monkeypatch):
    pid,mids,jid,job=project(monkeypatch)
    queue_path=store.ROOT/'projects'/pid/'review-queue.json'
    timelines={mid:(video.media(pid,mid)[1]/'timeline.json').read_bytes() for mid in mids}
    seen=[];ocr_windows=[]
    def pipeline(pid,mid,options,jid):
        if mid==mids[1]:
            queue=json.loads(queue_path.read_text())
            assert queue['partial'] and queue['clip_ids']==['clip_'+mids[0]]
            assert job['review_revision']==1 and job['matched_count']==1
            # Human review while the next video runs must survive later batches.
            with store.project_db(pid) as db: db.execute("UPDATE candidates SET status='accepted' WHERE id=?",('clip_'+mids[0],))
        populate(pid,mid);seen.append(mid)
    def ocr(pid,mid,roi,job,windows=None):
        assert windows is not None
        ocr_windows.append((mid,windows))
        video.atomic(video.media(pid,mid)[1]/'ocr-subtitles.json',dict(cues=[dict(start=0,end=4,text='speech')]))
        video.refresh_comparisons(pid,mid)
    monkeypatch.setattr(studio,'pipeline',pipeline);monkeypatch.setattr(video,'ocr',ocr)
    video.series(pid,mids,dict(action='analyze',timeline_references=True,ocr=True,match=dict(reference_only=True,min_snr=10)),jid)
    assert seen==mids and job['state']=='done' and job['review_revision']==3
    queue=json.loads(queue_path.read_text())
    assert not queue['partial'] and set(queue['clip_ids'])=={'clip_'+mids[1],'clip_'+mids[2]}
    assert all(b-a<=2 for _,windows in ocr_windows for a,b in windows)
    with store.project_db(pid) as db:
        assert db.execute('SELECT status FROM candidates WHERE id=?',('clip_'+mids[0],)).fetchone()[0]=='accepted'
        assert all(row[0]=='speech' for row in db.execute("SELECT subtitle_text FROM candidates WHERE id IN (?,?)",('clip_'+mids[1],'clip_'+mids[2])))
    assert all((video.media(pid,mid)[1]/'timeline.json').read_bytes()==timelines[mid] for mid in mids)


def test_all_reference_media_finish_before_first_publish_and_are_prioritized(monkeypatch):
    pid,mids,jid,job=project(monkeypatch,reference_media=('media_two','media_three'))
    seen=[];path=store.ROOT/'projects'/pid/'review-queue.json'
    def pipeline(pid,mid,options,jid):
        if mid in ('media_two','media_three'): assert not path.exists()
        else:
            assert len(json.loads(path.read_text())['clip_ids'])==2
            with store.project_db(pid) as db: assert db.execute('SELECT count(*) FROM candidates WHERE seed=1').fetchone()[0]==2
        seen.append(mid);populate(pid,mid)
    monkeypatch.setattr(studio,'pipeline',pipeline)
    video.series(pid,mids,dict(action='analyze',timeline_references=True,ocr=False,match=dict(reference_only=True)),jid)
    assert seen==['media_two','media_three','media_one'] and job['state']=='done'


def test_partial_matching_ignores_unfinished_embeddings_and_never_publishes_preview(monkeypatch):
    pid,mids,_,job=project(monkeypatch)
    populate(pid,mids[0])
    video.create_references(pid,mids,job,only_media=[mids[0]])
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES('unfinished',?,0,1000,'speech',1)",(mids[1],))
    result=video.match_candidates(pid,dict(media_ids=[mids[0]],reference_only=True),publish=False)
    assert [r['id'] for r in result]==['clip_'+mids[0]]
    assert not (store.ROOT/'projects'/pid/'review-queue.json').exists()
    with pytest.raises(Exception,match='声纹后端'): video.match_candidates(pid,dict(reference_only=True))


def test_failed_subtitle_check_does_not_publish_unchecked_clip(monkeypatch):
    pid,mids,jid,job=project(monkeypatch)
    monkeypatch.setattr(studio,'pipeline',lambda pid,mid,options,jid:populate(pid,mid))
    monkeypatch.setattr(video,'ocr',lambda *args,**kwargs:(_ for _ in ()).throw(ValueError('OCR failed')))
    video.series(pid,mids[:1],dict(action='analyze',timeline_references=True,ocr=True),jid)
    assert job['state']=='error' and not (store.ROOT/'projects'/pid/'review-queue.json').exists()


def test_new_batch_never_resurrects_an_explicitly_removed_reference(monkeypatch):
    pid,mids,_,job=project(monkeypatch)
    populate(pid,mids[0])
    video.create_references(pid,mids,job,only_media=[mids[0]])
    cid='reference_'+mids[0]+'_target'
    with store.project_db(pid) as db:db.execute('UPDATE candidates SET deleted=1 WHERE id=?',(cid,))
    monkeypatch.setattr(studio.models,'transcribe',lambda _:pytest.fail('removed source must stay removed'))
    video.create_references(pid,mids,job,only_media=[mids[0]])
    with store.project_db(pid) as db:assert db.execute('SELECT deleted FROM candidates WHERE id=?',(cid,)).fetchone()[0]==1
