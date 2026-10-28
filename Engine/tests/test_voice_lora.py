import hashlib,json
from pathlib import Path
from types import SimpleNamespace
import pytest
from voicedock import store,voice_lora
from voicedock.voice_training_data import review_digest,source_pcm


def voice(vid=None):
    vid=vid or store.uid('voice')
    folder=store.ROOT/'voices'/vid;(folder/'ref').mkdir(parents=True)
    reference=folder/'ref/calm.wav';reference.write_bytes(b'same original speaker reference')
    target=folder/'adapter';target.mkdir();weights=target/'adapter.safetensors';weights.write_bytes(b'adapter bytes')
    sha=hashlib.sha256(weights.read_bytes()).hexdigest()
    review=dict(schema=1,voice_id=vid,excluded_sources=[],retraining_deferred_pending_new_material=False)
    (folder/'source-review.json').write_text(json.dumps(review))
    manifest=dict(voice_id=vid,model='tts-quality',revision='pinned',reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
        adapter_sha256=sha,lora=voice_lora.RECIPE,validation_improved=True,frozen_adapted_bases_unchanged=True,reference_unchanged=True,
        source_review_sha256=review_digest(review),source_binding=dict(project_id='project_source',anchor_clip_id='clip_anchor',target_correlation=1,reference_correlation=1))
    (target/'manifest.json').write_text(json.dumps(manifest))
    record=dict(id=vid,source=dict(project_id='project_source'),references=[dict(audio='ref/calm.wav',text='原声')],
        fine_tune=dict(enabled=True,status='preview',sha256=sha))
    with store.connect() as db:db.execute('INSERT INTO voices VALUES(?,?)',(vid,json.dumps(record)))
    return folder,reference,manifest


def test_identical_reference_voices_have_distinct_adapter_identities():
    _,a,_=voice('voice_one');_,b,_=voice('voice_two')
    one=voice_lora.configuration(a,'原声','tts-quality','pinned')
    two=voice_lora.configuration(b,'原声','tts-quality','pinned')
    assert one['identity']!=two['identity']
    assert one['voice_id']=='voice_one' and two['voice_id']=='voice_two'


@pytest.mark.parametrize('field,value',[('voice_id','voice_other'),('revision','other'),('validation_improved',False),
    ('adapter_sha256','invalid'),('source_review_sha256','old'),('reference_unchanged',False)])
def test_invalid_or_stale_training_never_silently_falls_back(field,value):
    folder,reference,manifest=voice()
    manifest[field]=value;(folder/'adapter/manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='不匹配'):voice_lora.configuration(reference,'原声','tts-quality','pinned')


def test_later_user_deferral_and_wrong_model_or_transcript_are_enforced():
    folder,reference,_=voice()
    with pytest.raises(ValueError,match='高质量'):voice_lora.configuration(reference,'原声','tts-light','pinned')
    with pytest.raises(ValueError,match='原文'):voice_lora.configuration(reference,'other','tts-quality','pinned')
    p=folder/'source-review.json';review=json.loads(p.read_text());review['retraining_deferred_pending_new_material']=True;p.write_text(json.dumps(review))
    with pytest.raises(ValueError,match='暂不启动'):voice_lora.configuration(reference,'原声','tts-quality','pinned')


def test_unadapted_voice_restores_every_original_projection():
    base=object();parent=SimpleNamespace(q_proj=object())
    model=SimpleNamespace(_vd_voice_adapter_key='preview',_vd_voice_adapter_originals=[(parent,'q_proj',base)])
    changed,key=voice_lora.select(model,Path('/unscoped/reference.wav'),'text','tts-quality','pinned')
    assert changed and key is None and parent.q_proj is base
    assert model._vd_voice_adapter_originals==[] and model._vd_voice_adapter_sha256 is None
    assert voice_lora.select(model,Path('/unscoped/reference.wav'),'text','tts-quality','pinned')==(False,None)


def test_training_source_rejects_unseparated_audio_and_preserves_short_ranges():
    import numpy as np,soundfile as sf
    pid=store.create_project('short reviewed sources')['id'];folder=store.ROOT/'projects'/pid/'media/media_test';folder.mkdir(parents=True)
    sf.write(folder/'analysis.flac',np.ones(32000,dtype='float32'),16000)
    row=dict(id='clip_test',media_id='media_test',start_ms=500,end_ms=1500)
    with pytest.raises(ValueError,match='已完成分离'):source_pcm(store.ROOT,pid,row)
    sf.write(folder/'vocals.wav',np.arange(48000,dtype='float32')/48000,24000,subtype='FLOAT')
    result=source_pcm(store.ROOT,pid,row)
    np.testing.assert_array_equal(result,np.arange(12000,36000,dtype='float32')/48000)
    with pytest.raises(ValueError,match='尚未核对'):source_pcm(store.ROOT,pid,dict(row,verification_state='pending'))


def test_retraining_restores_base_and_cannot_reuse_adapted_prompt(monkeypatch):
    import sys
    from voicedock.models import Models
    from voicedock import qwen_stream,reference_window
    core=SimpleNamespace()
    monkeypatch.setitem(sys.modules,'mlx',SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules,'mlx.core',core)
    monkeypatch.setattr(reference_window,'prepare',lambda *args,**kwargs:None)
    base=object();parent=SimpleNamespace(q_proj=object());cleared=[]
    model=SimpleNamespace(talker=object(),_vd_voice_adapter_key='prior-preview',
        _vd_voice_adapter_sha256='prior-sha',_vd_voice_adapter_originals=[(parent,'q_proj',base)])
    owner=Models();owner.active_tts='tts-quality';owner.loaded['tts-quality']=model
    owner.tts_streams['tts-quality']=SimpleNamespace(clear=lambda:cleared.append(True))
    monkeypatch.setattr(qwen_stream,'QwenStream',lambda model,mx,path,identity,window:
        SimpleNamespace(cache_path=path,identity=identity,window=window))
    monkeypatch.setattr(voice_lora,'select',lambda *args:pytest.fail('Training reselected enabled preview'))
    runtime=owner._tts_runtime(Path('/reference.wav'),'original',base_only=True)
    assert parent.q_proj is base and model._vd_voice_adapter_sha256 is None
    assert cleared==[True] and 'voice-lora' not in runtime.identity
    assert runtime.cache_path.parent.name=='tts-quality'


def test_normal_playback_still_selects_voice_adapter_by_default(monkeypatch):
    import sys
    from voicedock.models import Models
    from voicedock import qwen_stream,reference_window
    core=SimpleNamespace()
    monkeypatch.setitem(sys.modules,'mlx',SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules,'mlx.core',core)
    monkeypatch.setattr(reference_window,'prepare',lambda *args,**kwargs:None)
    selected=[]
    def select(*args):
        selected.append(args)
        return True,'specific-voice-key'
    monkeypatch.setattr(voice_lora,'select',select)
    monkeypatch.setattr(qwen_stream,'QwenStream',lambda model,mx,path,identity,window:
        SimpleNamespace(cache_path=path,identity=identity,window=window))
    owner=Models();owner.active_tts='tts-quality';owner.loaded['tts-quality']=SimpleNamespace(talker=object())
    runtime=owner._tts_runtime(Path('/reference.wav'),'original')
    assert len(selected)==1 and runtime.identity.endswith(':voice-lora:specific-voice-key')
    assert runtime.cache_path.parent.name=='tts-quality-specific-voice-k'
