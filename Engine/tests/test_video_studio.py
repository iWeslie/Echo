import json
import pytest
from voicedock import store, studio, video_studio as video


def registered(duration=35):
    project=store.create_project('video review test')
    pid=project['id']; mid='media_video'
    folder=store.ROOT/'projects'/pid/'media'/mid;folder.mkdir(parents=True)
    info=dict(fingerprint='fixture',format=dict(duration=str(duration)),streams=[dict(codec_type='video')])
    with store.project_db(pid) as db:
        db.execute('INSERT INTO media VALUES(?,?,?)',(mid,'/fixture/test.mp4',json.dumps(info)))
    return pid,mid,folder


@pytest.mark.parametrize('value',[[0,0,1,1],[0.1,0.7,0.8,0.2]])
def test_valid_region(value): assert video.region(value)==value


@pytest.mark.parametrize('value',[[0,0,1.1,1],[0,-.01,1,1],[0,0,0,1],[0,0,float('nan'),1],['bad',0,1,1],None])
def test_region_cannot_escape_actual_frame(value):
    with pytest.raises(ValueError): video.region(value)


def test_blank_frames_separate_repeated_subtitles_and_clamp_final_time():
    cues=video.coalesce([dict(time=0,text='你好',confidence=.9),dict(time=.5,text='你好',confidence=.8),
        dict(time=1,text=''),dict(time=1.5,text='你好',confidence=.95),dict(time=2,text='Hello',confidence=.9)],end=2.2)
    assert [(c['start'],c['end'],c['text']) for c in cues]==[(0,1,'你好'),(1.5,2,'你好'),(2,2.2,'Hello')]
    assert cues[0]['confidence']==.8 and cues[0]['source']=='frame-ocr'


def test_candidate_ocr_preserves_half_second_grid_and_merges_overlap():
    assert video.ocr_spans(100,[(29.8,31.1),(10.2,11.8),(11.8,12.1)])==[(10,12.5),(29.5,30),(30,31.5)]
    assert video.ocr_spans(35,None)==[(0,30),(30,35)]
    assert video.ocr_spans(35,[])==[]
    with pytest.raises(ValueError):video.ocr_spans(35,[(34,36)])


def test_aac_padding_never_schedules_empty_tail_or_attached_cover_as_movie(monkeypatch,tmp_path):
    pid,mid,folder=registered(duration=30.02)
    with store.project_db(pid) as db:
        info=json.loads(db.execute('SELECT data FROM media WHERE id=?',(mid,)).fetchone()[0])
        info['streams']=[dict(index=0,codec_type='video',disposition=dict(attached_pic=1)),dict(index=2,codec_type='video',duration='30')]
        db.execute('UPDATE media SET data=? WHERE id=?',(json.dumps(info),mid))
    helper=tmp_path/'worker';helper.write_text('fixture');monkeypatch.setenv('VOICEDOCK_OCR',str(helper))
    calls=[]
    def run(args):
        calls.append(args)
        if args[0]==str(helper):return json.dumps([dict(text='字幕',confidence=.9)])
        assert args[args.index('-map')+1]=='0:2'
        assert float(args[args.index('-ss')+1])==0 and float(args[args.index('-t')+1])==30
        assert 'out_range=full' in args[args.index('-vf')+1]
        (__import__('pathlib').Path(args[-1]).parent/'0001.jpg').write_bytes(b'fixture')
        return ''
    monkeypatch.setattr(studio,'run',run)
    video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]))
    assert len(calls)==2


def test_candidate_ocr_accumulates_only_checked_spans_and_resumes(monkeypatch,tmp_path):
    pid,mid,folder=registered(duration=35)
    helper=tmp_path/'worker';helper.write_text('fixture');monkeypatch.setenv('VOICEDOCK_OCR',str(helper))
    calls=[]
    def run(args):
        calls.append(args)
        if args[0]==str(helper):
            request=json.loads(__import__('pathlib').Path(args[1]).read_text())
            return json.dumps([dict(text='真实字幕',confidence=.9) for _ in request['images']])
        target=__import__('pathlib').Path(args[-1]).parent
        count=round(float(args[args.index('-t')+1])*2)
        for i in range(count): (target/f'{i:04d}.jpg').write_bytes(b'fixture')
        return ''
    monkeypatch.setattr(studio,'run',run)
    first=video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]),windows=[(10.1,11.2)])
    assert [(c['start'],c['end']) for c in first]==[(10,11.5)]
    second=video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]),windows=[(20.1,21.2)])
    assert [(c['start'],c['end']) for c in second]==[(10,11.5),(20,21.5)]
    assert not json.loads((folder/'ocr-subtitles.json').read_text())['complete']
    assert len(calls)==4
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('completed spans must be reused'))
    assert video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]),windows=[(20.1,21.2)])==second


def test_candidate_ocr_reuses_full_scan_without_erasing_other_subtitles(monkeypatch,tmp_path):
    pid,mid,folder=registered(duration=35)
    helper=tmp_path/'worker';helper.write_text('fixture');monkeypatch.setenv('VOICEDOCK_OCR',str(helper))
    cues=[dict(start=0,end=1,text='先前完整扫描'),dict(start=30,end=31,text='保持')]
    video.atomic(folder/'ocr-subtitles.json',dict(roi=video.DEFAULT_ROI,source='frame-ocr',cues=cues))
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('complete OCR must be reused'))
    assert video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]),windows=[(30,31)])==cues
    assert json.loads((folder/'ocr-subtitles.json').read_text())['cues']==cues


def test_ocr_resume_reuses_completed_chunks_and_preserves_asr(monkeypatch,tmp_path):
    pid,mid,folder=registered()
    helper=tmp_path/'worker';helper.write_text('fixture');monkeypatch.setenv('VOICEDOCK_OCR',str(helper))
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES('clip_test',?,0,3500,'真实的语音文字',3.5)",(mid,))
    calls=[];job=dict(cancel=False,log=[])
    def run(args):
        calls.append(args)
        if args[0]==str(helper):
            request=json.loads(__import__('pathlib').Path(args[1]).read_text())
            return json.dumps([dict(text='字幕不同',confidence=.9) for _ in request['images']])
        target=__import__('pathlib').Path(args[-1]).parent
        for i in range(60 if args[args.index('-ss')+1]=='0' else 10): (target/f'{i:04d}.jpg').write_bytes(b'fixture')
        return ''
    monkeypatch.setattr(studio,'run',run)
    first=video.ocr(pid,mid,video.DEFAULT_ROI,job)
    assert len(calls)==4 and first[-1]['end']==35
    assert not list(folder.glob('ocr-*/frames-*'))
    with store.project_db(pid) as db:
        row=db.execute('SELECT * FROM candidates').fetchone()
        assert row['text']=='真实的语音文字' and row['subtitle_text']=='字幕不同' and row['subtitle_difference']>0
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('completed OCR frames must not run again'))
    assert video.ocr(pid,mid,video.DEFAULT_ROI,dict(log=[]))==first
    with pytest.raises(InterruptedError): video.ocr(pid,mid,video.DEFAULT_ROI,dict(cancel=True,log=[]))


def test_series_rejects_duplicates_and_foreign_media():
    pid,mid,_=registered()
    assert video.validate_series(pid,{})==[mid]
    for ids in [[mid,mid],['media_other'],[]]:
        with pytest.raises(ValueError):video.validate_series(pid,dict(media_ids=ids))


def test_one_failed_episode_does_not_skip_the_remaining_series(monkeypatch):
    pid,mid,_=registered()
    seen=[]
    def prepare(pid,mid,job):
        seen.append(mid)
        if mid=='bad':raise ValueError('broken video')
    monkeypatch.setattr(video,'prepare',prepare)
    studio.JOBS['test_series']=dict(log=[])
    video.series(pid,['bad',mid],dict(action='prepare'),'test_series')
    result=studio.JOBS['test_series']
    assert seen==['bad',mid] and result['state']=='error' and result['progress']==1
    assert result['failures'][0]['media_id']=='bad'


def test_series_restarts_are_recovered_as_paused():
    pid,mid,_=registered()
    jid,work=studio.start_job('series',lambda *args:None,pid,[mid],dict(action='prepare'))
    del studio.JOBS[jid]
    result=studio.project_jobs(pid)[0]
    assert result['id']==jid and result['state']=='paused' and result['options']['action']=='prepare'


def test_frame_workers_count_in_memory_history_and_disappear_after_exit(tmp_path,monkeypatch):
    from voicedock import memory_usage as memory
    monkeypatch.setenv('VOICEDOCK_PARENT_PID','0')
    monkeypatch.setattr(memory,'process_memory',lambda pid:dict(pid=pid,footprint_mb=10,peak_mb=20))
    memory.track_background(123456,'ocr')
    try:
        point=memory.MemoryHistory(tmp_path/'memory.sqlite').record()
        assert [p['role'] for p in point['processes']]==['engine','ocr']
        assert point['total_mb']==20
    finally: memory.forget_background(123456)
    assert not memory.background_processes()


def test_saved_region_is_independent_from_last_recognized_subtitles():
    pid,mid,folder=registered()
    video.atomic(folder/'ocr-subtitles.json',dict(roi=video.DEFAULT_ROI,cues=[dict(start=0,end=1,text='字幕')]))
    selected=[0.1,0.5,0.8,0.3]
    video.atomic(folder/'subtitle-region.json',dict(roi=selected))
    assert video.status(pid,mid)['roi']==selected
    assert video.status(pid,mid)['cues']==[]
    assert video.status(pid,mid,True)['cues'][0]['text']=='字幕'


def test_analyzed_series_automatically_collects_to_durable_review_queue(monkeypatch):
    pid,mid,_=registered()
    with store.project_db(pid) as db:
        for cid,seed in [('clip_seed',1),('clip_other',0)]:
            db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,seed,embedding) VALUES(?,?,0,4000,'test',4,?,'[1,0]')",(cid,mid,seed))
    monkeypatch.setattr(studio,'pipeline',lambda *args:None)
    studio.JOBS['auto_collect']=dict(log=[],kind='series')
    video.series(pid,[mid],dict(action='analyze',ocr=False),'auto_collect')
    job=studio.JOBS['auto_collect']
    assert job['state']=='done' and job['matched_count']==2
    saved=json.loads((store.ROOT/'projects'/pid/'review-queue.json').read_text())
    assert saved['matched'] and set(saved['clip_ids'])=={'clip_seed','clip_other'}


def test_matching_and_ocr_changes_reuse_acoustic_cache_but_audio_options_do_not():
    info=dict(fingerprint='same-source',audio_stream=0)
    base=studio.pipeline_signature(info,{},'asr-standard')
    assert studio.pipeline_signature(info,dict(roi=[0,0,1,1],match=dict(threshold=.9),action='analyze',ocr=True),'asr-standard')==base
    assert studio.pipeline_signature(info,dict(single_speaker=True),'asr-standard')!=base
    assert studio.pipeline_signature(info,{},'asr-quality')!=base


def test_timeline_is_durable_and_selection_never_loads_models(monkeypatch):
    pid,mid,folder=registered()
    monkeypatch.setattr(studio.models,'transcribe',lambda *_:pytest.fail('selection must not transcribe'))
    value=dict(ranges=[dict(id='a',start=1,end=5,selected=True),dict(id='b',start=10,end=16,selected=False)])
    assert video.timeline(pid,mid,value)==value
    assert video.timeline(pid,mid)==value
    assert video.validate_references(pid,[mid])==[(mid,value['ranges'][0])]
    assert (folder/'timeline.json').is_file()


@pytest.mark.parametrize('ranges',[
    [dict(id='a',start=-1,end=5,selected=True)],
    [dict(id='a',start=30,end=40,selected=True)],
    [dict(id='a',start=float('nan'),end=5)],
    [dict(id='a',start=1,end=5),dict(id='a',start=7,end=10)],
    [dict(id='a',start=1,end=5),dict(id='b',start=4,end=10)],
    [dict(id='../bad',start=1,end=5)],
    [dict(id='a',start=1,end=5,selected='true')],
])
def test_timeline_rejects_invalid_edits_without_overwriting_saved_state(ranges):
    pid,mid,_=registered()
    saved=video.timeline(pid,mid,dict(ranges=[dict(id='good',start=1,end=5,selected=True)]))
    with pytest.raises(ValueError): video.timeline(pid,mid,dict(ranges=ranges))
    assert video.timeline(pid,mid)==saved


def test_short_references_are_valid_and_empty_selection_still_rejected():
    pid,mid,_=registered()
    with pytest.raises(ValueError,match='至少一段'): video.validate_references(pid,[mid])
    video.timeline(pid,mid,dict(ranges=[dict(id='short',start=0,end=1,selected=True)]))
    assert video.validate_references(pid,[mid])[0][1]['end']==1


def test_unsuitable_material_keeps_reasons_and_cannot_enter_training_dataset():
    pid,mid,_=registered()
    with store.project_db(pid) as db:
        for cid,seed,music in [('seed',1,0),('good',0,0),('music',0,.9)]:
            db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,seed,embedding,snr_db,accomp_ratio) VALUES(?,?,0,4000,'真实转写',4,?,'[1,0]',20,?)",(cid,mid,seed,music))
    matches=video.match_candidates(pid,dict(max_accomp=.2,min_snr=10,reference_only=True))
    assert {r['id'] for r in matches}=={'seed','good'}
    assert video.exclusions(pid)=={'music':['背景音乐偏高']}
    with pytest.raises(ValueError,match='不适合训练'): video.ensure_training_quality(pid,[dict(id='music')])
    video.ensure_training_quality(pid,[dict(id='good')])


def test_frame_only_workflow_never_falls_back_to_sidecar_subtitles():
    from voicedock.subtitles import reference_cues
    pid,mid,folder=registered()
    (folder/'subtitles.json').write_text(json.dumps([dict(start=0,end=3,text='sidecar')]))
    assert reference_cues(folder,frame_only=True)==[]
    (folder/'ocr-subtitles.json').write_text(json.dumps(dict(cues=[dict(start=0,end=3,text='画面字幕')])))
    assert reference_cues(folder,frame_only=True)[0]['text']=='画面字幕'


def test_matching_reference_only_does_not_use_other_accepted_speakers():
    pid,mid,_=registered()
    with store.project_db(pid) as db:
        for cid,seed,status,embedding in [('seed',1,'pending','[1,0]'),('unrelated',0,'accepted','[0,1]'),('target',0,'pending','[0,1]')]:
            db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,seed,status,embedding) VALUES(?,?,0,4000,'voice',4,?,?,?)",(cid,mid,seed,status,embedding))
    assert {r['id'] for r in video.match_candidates(pid,dict(reference_only=True))}=={'seed'}


def test_quality_exclusions_cannot_be_bypassed_by_accept_button_or_voice_api():
    from fastapi.testclient import TestClient
    from voicedock.server import app,TOKEN
    pid,mid,_=registered()
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES('bad_clip',?,0,4000,'speech',4)",(mid,))
    video.atomic(store.ROOT/'projects'/pid/'review-queue.json',dict(clip_ids=[],excluded={'bad_clip':['背景音乐偏高']}))
    client=TestClient(app,headers={'Authorization':'Bearer '+TOKEN})
    assert client.patch('/v1/clips/bad_clip',json=dict(project_id=pid,status='accepted')).status_code==400
    listed=client.get(f'/v1/projects/{pid}/candidates').json()
    assert listed[0]['quality_issues']==['背景音乐偏高']
    assert client.post('/v1/voices',json=dict(project_id=pid,clip_id='bad_clip',name='bad')).status_code==400


def test_measured_accompaniment_energy_excludes_training_material(monkeypatch):
    import numpy as np
    import soundfile as sf
    from voicedock import analysis
    pid,mid,folder=registered(duration=4)
    t=np.arange(64000,dtype=np.float32)/16000
    sf.write(folder/'analysis.flac',.1*np.sin(t*2*np.pi*180),16000)
    sf.write(folder/'accomp.wav',.3*np.sin(t*2*np.pi*440),16000)
    monkeypatch.setattr(analysis,'embedding',lambda *_:np.ones(192,dtype=np.float32))
    monkeypatch.setattr(analysis,'overlap_ratio',lambda *_:0)
    row=dict(media_id=mid,start_ms=0,end_ms=4000,text='voice',dur_s=4)
    metrics=studio.measure_clip(pid,row)
    assert metrics['accomp_ratio']>8
    assert '背景音乐偏高' in video.quality_issues(dict(row,**metrics),dict(max_accomp=.2))


def test_reference_audio_cache_invalidates_after_pipeline_changes(monkeypatch):
    import numpy as np
    import soundfile as sf
    pid,mid,folder=registered(duration=4)
    sf.write(folder/'analysis.flac',np.ones(64000,dtype=np.float32)*.05,16000)
    video.timeline(pid,mid,dict(ranges=[dict(id='reference',start=0,end=4,selected=True)]))
    (folder/'stage-10.done').write_text('signature-one')
    calls=[]
    def recognize(audio): calls.append(len(audio));return 'recognized '+str(len(calls))
    monkeypatch.setattr(studio.models,'transcribe',recognize)
    monkeypatch.setattr(studio,'measure_clip',lambda *args:dict(embedding='[1,0]',snr_db=30,overlap=0,accomp_ratio=0,clip_ratio=0))
    video.create_references(pid,[mid],dict(log=[]))
    video.create_references(pid,[mid],dict(log=[]))
    assert calls==[64000]
    (folder/'stage-10.done').write_text('signature-two')
    video.create_references(pid,[mid],dict(log=[]))
    assert calls==[64000,64000]
    with store.project_db(pid) as db: assert db.execute('SELECT text FROM candidates').fetchone()[0]=='recognized 2'


def test_trim_refreshes_burned_in_subtitle_comparison(monkeypatch):
    from voicedock.server import update_clip
    pid,mid,folder=registered(duration=8)
    video.atomic(folder/'ocr-subtitles.json',dict(cues=[dict(start=0,end=4,text='第一句'),dict(start=4,end=8,text='第二句')]))
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,subtitle_text) VALUES('trim_ocr',?,0,8000,'第二句',8,'第一句 第二句')",(mid,))
    monkeypatch.setattr(studio,'measure_clip',lambda *args:{})
    row=update_clip('trim_ocr',dict(project_id=pid,start_ms=4000,end_ms=8000))
    assert row['subtitle_text']=='第二句' and row['subtitle_difference']==0


def test_dataset_quality_guard_rechecks_trimmed_audio_even_before_rematching():
    pid,mid,_=registered(duration=8)
    with store.project_db(pid) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,status,accomp_ratio) VALUES('trim_bad',?,0,4000,'speech',4,'accepted',.8)",(mid,))
    video.atomic(store.ROOT/'projects'/pid/'review-queue.json',dict(matched=True,clip_ids=['trim_bad'],excluded={},options=dict(max_accomp=.2)))
    with pytest.raises(ValueError,match='不适合训练'): video.ensure_training_quality(pid,[dict(id='trim_bad')])


def test_media_soft_removal_restores_source_timeline_and_candidate_visibility(tmp_path):
    from fastapi.testclient import TestClient
    from voicedock.server import app,TOKEN
    client=TestClient(app,headers={'Authorization':'Bearer '+TOKEN})
    pid,mid,folder=registered()
    original=tmp_path/'original.mp4';original.write_bytes(b'unchanged original media')
    with store.project_db(pid) as db:
        db.execute('UPDATE media SET path=? WHERE id=?',(str(original),mid))
        for i in range(2):
            db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,status,seed,embedding) VALUES(?,?,0,4000,'verified speech',4,'accepted',1,'[1,0]')",(f'clip_removed_{i}',mid))
    saved=video.timeline(pid,mid,dict(ranges=[dict(id='range',start=1,end=5,selected=True)]))
    video.atomic(store.ROOT/'projects'/pid/'review-queue.json',dict(matched=True,clip_ids=['clip_removed_0'],excluded={}))
    assert client.delete(f'/v1/projects/{pid}/media/{mid}').status_code==200
    assert client.get(f'/v1/projects/{pid}/media').json()==[]
    assert client.get(f'/v1/projects/{pid}/media?removed=true').json()[0]['id']==mid
    assert client.get(f'/v1/projects/{pid}/candidates').json()==[]
    assert client.get(f'/v1/projects/{pid}/review-queue').json()['clip_ids']==[]
    assert original.read_bytes()==b'unchanged original media'
    assert json.loads((folder/'timeline.json').read_text())==saved
    with pytest.raises(ValueError):video.validate_series(pid,{})
    with pytest.raises(ValueError):video.match_candidates(pid,{})
    with pytest.raises(ValueError):studio.export_clip(pid,'clip_removed_0')
    with pytest.raises(ValueError):studio.dataset(pid)
    assert client.post(f'/v1/projects/{pid}/media/{mid}/restore').status_code==200
    assert client.get(f'/v1/projects/{pid}/media').json()[0]['id']==mid
    assert len(client.get(f'/v1/projects/{pid}/candidates').json())==2
    assert client.get(f'/v1/projects/{pid}/review-queue').json()['clip_ids']==['clip_removed_0']
    assert video.timeline(pid,mid)==saved
    assert video.validate_series(pid,{})==[mid]


def test_media_removal_is_project_scoped_idempotent_and_rejects_active_jobs(monkeypatch):
    pid,mid,_=registered();other=store.create_project('other')['id']
    with pytest.raises(ValueError):studio.set_media_removed(other,mid,True)
    monkeypatch.setattr(studio,'JOBS',{'running':dict(project_id=pid,state='running')})
    with pytest.raises(ValueError,match='暂停'):studio.set_media_removed(pid,mid,True)
    studio.JOBS.clear()
    a=studio.set_media_removed(pid,mid,True)
    assert studio.set_media_removed(pid,mid,True)['data']['removed_at']==a['data']['removed_at']
    assert 'removed_at' not in studio.set_media_removed(pid,mid,False)['data']
    assert 'removed_at' not in studio.set_media_removed(pid,mid,False)['data']


def test_single_frame_ranges_are_valid_but_empty_ranges_are_rejected():
    pid,mid,_=registered()
    value=dict(ranges=[dict(id='one_frame',start=1,end=1.04,selected=True)])
    assert video.timeline(pid,mid,value)==value
    assert video.validate_references(pid,[mid])==[(mid,value['ranges'][0])]
    with pytest.raises(ValueError):video.timeline(pid,mid,dict(ranges=[dict(id='tiny',start=1,end=1.0001,selected=True)]))


def test_multiple_short_and_long_references_keep_every_sample_in_bounded_model_windows():
    pid,mid,_=registered(duration=40)
    ranges=[dict(id='short_a',start=0,end=1,selected=True),dict(id='short_b',start=2,end=4,selected=True),
            dict(id='long',start=5,end=36,selected=True)]
    video.timeline(pid,mid,dict(ranges=ranges))
    refs=video.validate_references(pid,[mid])
    windows=list(video.reference_windows(refs))
    assert [(r['start'],r['end']) for _,r in windows]==[(0,1),(2,4),(5,20),(20,35),(35,36)]
    assert windows[0][1]['id']=='short_a' and windows[1][1]['id']=='short_b'
    assert len({r['id'] for _,r in windows})==5
    assert sum(round((r['end']-r['start'])*16000) for _,r in windows)==34*16000


def test_short_reference_creation_matching_and_dataset_export(monkeypatch,tmp_path):
    import numpy as np
    import soundfile as sf
    pid,mid,folder=registered(duration=5)
    sf.write(folder/'analysis.flac',np.sin(np.arange(80000)*.1).astype('float32')*.1,16000)
    sf.write(folder/'master.wav',np.sin(np.arange(80000)*.1).astype('float32')*.1,16000)
    video.timeline(pid,mid,dict(ranges=[dict(id='a',start=0,end=1,selected=True),dict(id='b',start=2,end=4,selected=True)]))
    seen=[]
    def transcribe(audio):seen.append(len(audio));return '短句'
    monkeypatch.setattr(studio.models,'transcribe',transcribe)
    monkeypatch.setattr(studio,'measure_clip',lambda *args:dict(embedding='[1,0]',snr_db=20,accomp_ratio=0,clip_ratio=0,overlap=0,lufs=-20))
    video.create_references(pid,[mid],dict(log=[]))
    assert seen==[16000,32000]
    with store.project_db(pid) as db:
        for name,start,end in [('one',1000,2000),('two',2000,4000)]:
            db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,status,embedding,snr_db) VALUES(?,?,?,?,?,?,'pending','[1,0]',20)",
                (name,mid,start,end,'短句',(end-start)/1000))
    matches=video.match_candidates(pid,dict(reference_only=True,min_snr=10,max_accomp=.2))
    assert {r['id'] for r in matches}=={'one','two'}
    assert video.exclusions(pid)=={}
    with store.project_db(pid) as db:db.execute("UPDATE candidates SET status='accepted' WHERE id IN ('one','two')")
    result=studio.dataset(pid)
    assert result['train']+result['val']==2


def test_new_candidate_stage_recovers_short_cached_transcripts_without_repeating_acoustic_work(monkeypatch):
    pid,mid,folder=registered()
    info=dict(fingerprint='fixture',format=dict(duration='35'),streams=[dict(codec_type='video')])
    signature=studio.pipeline_signature(info,{},studio.models.active_asr)
    assert studio.pipeline_signature(info,dict(min_duration=0),studio.models.active_asr)==signature
    markers={}
    for stage in range(1,11):
        marker=folder/f'stage-{stage}.done';marker.write_text(json.dumps(dict(signature=signature,completed_at='previous')))
        markers[stage]=marker.read_bytes()
    (folder/'transcripts.json').write_text(json.dumps([dict(start=0,end=1.2,speaker='a',text='短句'),dict(start=2,end=4,speaker='b',text='另一句'),dict(start=5,end=5,speaker='a',text='empty'),dict(start=5,end=4,speaker='a',text='invalid')]))
    monkeypatch.setattr(studio,'measure_clip',lambda *args:dict(embedding='[1,0]',snr_db=20,overlap=0,lufs=-20))
    monkeypatch.setattr(studio,'probe',lambda *args:pytest.fail('cached source must not be reprocessed'))
    studio.JOBS['short_cached']=dict(log=[])
    studio.pipeline(pid,mid,{},'short_cached')
    with store.project_db(pid) as db:assert sorted(r[0] for r in db.execute('SELECT dur_s FROM candidates'))==[1.2,2]
    assert all((folder/f'stage-{stage}.done').read_bytes()==markers[stage] for stage in range(1,9))
    assert all((folder/f'stage-{stage}.done').read_bytes()!=markers[stage] for stage in [9,10])


def test_duration_quality_is_unrestricted_by_default_but_other_quality_checks_remain():
    row=dict(dur_s=1,text='短句',snr_db=20,overlap=0,accomp_ratio=0,clip_ratio=0)
    for duration in [.04,1,2,16,60]: assert video.quality_issues(dict(row,dur_s=duration),{})==[]
    assert video.quality_issues(dict(row,overlap=1,accomp_ratio=.8),dict(exclude_overlap=True,max_accomp=.2))==['重叠说话','背景音乐偏高']
    assert video.quality_issues(row,dict(min_duration=3,max_duration=15))==['时长不符']


def test_short_voice_references_create_and_append_without_truncating_long_recording(tmp_path):
    import numpy as np
    import soundfile as sf
    source=tmp_path/'short-reference.wav';sf.write(source,np.sin(np.arange(24000)*.1).astype('float32')*.1,24000)
    voice=studio.create_voice(dict(name='短对白测试',audio_path=str(source),text='短句'))
    assert voice['references'][0]['duration_s']==pytest.approx(1,.01)
    updated=studio.add_reference(voice['id'],dict(audio_path=str(source),text='短句',emotion='calm'))
    assert len(updated['references'])==2 and updated['references'][1]['duration_s']==pytest.approx(1,.01)
    long=tmp_path/'long-reference.wav';sf.write(long,np.zeros(24*16000,dtype='float32'),16000)
    longer=studio.create_voice(dict(name='完整参考测试',audio_path=str(long),text='测试参考原文'))
    assert longer['references'][0]['duration_s']==pytest.approx(24,.01)


def test_single_frame_reference_reaches_quality_measurement_without_duration_gate(monkeypatch):
    import numpy as np
    import soundfile as sf
    from voicedock import analysis
    pid,mid,folder=registered(duration=1)
    sf.write(folder/'analysis.flac',np.sin(np.arange(16000)*.1).astype('float32')*.1,16000)
    monkeypatch.setattr(analysis,'overlap_ratio',lambda audio:0)
    metrics=studio.measure_clip(pid,dict(media_id=mid,start_ms=0,end_ms=40))
    assert metrics['lufs']>-70
