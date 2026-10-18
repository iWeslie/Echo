from voicedock.subtitles import parse_srt, compare

def test_subtitle_timing_markup_and_multiline():
    cues=parse_srt('\ufeff1\n00:00:01,250 --> 00:00:04,500\n<i>你好</i> &amp; hello\n第二行\n\n2\n00:00:05.000 --> 00:00:06.000\nNext sentence.\n\n3\n00:00:09,000 --> 00:00:08,000\ninvalid')
    assert len(cues)==2
    assert cues[0]==dict(start=1.25,end=4.5,text='你好 & hello 第二行')
    assert compare(cues,0,4.6,'你好 hello 第二行')['subtitle_difference']==0
    assert compare(cues,4.6,4.9,'not covered')['subtitle_difference'] is None

def test_reference_is_evidence_not_recognition():
    result=compare([dict(start=0,end=5,text='字幕与识别不同')],0,5,'真实转写')
    assert result['subtitle_text']=='字幕与识别不同' and result['subtitle_difference']>0
    assert 'text' not in result

def test_job_progress_survives_engine_restart():
    import json
    from voicedock import store, studio
    project=store.create_project('restart recovery')
    record=dict(id='job_interrupted',state='running',progress=0.7,message='transcribing',created_at=store.now())
    with store.project_db(project['id']) as db: db.execute('INSERT INTO jobs VALUES(?,?)',(record['id'],json.dumps(record)))
    recovered=studio.project_jobs(project['id'])[0]
    assert recovered['state']=='paused' and recovered['progress']==0.7

def test_exact_trim_quality_uses_exported_vocal_source(monkeypatch):
    import numpy as np
    import soundfile as sf
    from voicedock import store, studio, analysis
    project=store.create_project('sample-accurate quality')
    folder=store.ROOT/'projects'/project['id']/'media'/'test_media';folder.mkdir(parents=True)
    x=np.sin(np.arange(19200)*2*np.pi*440/16000).astype('float32')
    sf.write(folder/'analysis.flac',x*0.5,16000)
    sf.write(folder/'vocals16.flac',x*0.2,16000)
    sf.write(folder/'accomp.wav',x*0.1,16000,subtype='FLOAT')
    monkeypatch.setattr(analysis,'embedding',lambda audio:np.array([1.,0.]))
    monkeypatch.setattr(analysis,'overlap_ratio',lambda audio:0.)
    quality=studio.measure_clip(project['id'],dict(media_id='test_media',start_sample=1601,end_sample=17601,start_ms=100,end_ms=1100))
    assert abs(quality['accomp_ratio']-0.25)<0.002
    assert quality['overlap']==0 and quality['clip_ratio']==0
