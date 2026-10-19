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
