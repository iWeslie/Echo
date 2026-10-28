import asyncio
import json
from types import SimpleNamespace
import numpy as np
import pytest
from voicedock import asr_language as p


@pytest.mark.parametrize('text',[
    '今天测试 ChatGPT 6.1 Sol，High / Extra High。',
    'English only: classification, VoiceDock, Qwen, MLX.',
    '中文繁體與简体，𠮷，café，e\u0301，👩🏽‍💻，$15，50%，①。',
    '你好\nHello\t2026-10-19',
])
def test_chinese_english_names_unicode_and_symbols_survive(text):
    assert p.supported(text)


@pytest.mark.parametrize('foreign',['สวัสดีครับ','こんにちは','カタカナ','한국어','Привет','مرحبا','ภาษาไทย๑๒','ภาษาไทย\u0e48','\ufffd'])
def test_third_script_is_rejected_even_inside_valid_chinese_english(foreign):
    guard=p.SnapshotGuard()
    assert guard.accept('今天测试 VoiceDock')=='今天测试 VoiceDock'
    assert guard.accept('今天测试 '+foreign+' VoiceDock')=='今天测试 VoiceDock'
    assert guard.rejected==1
    assert guard.accept('今天测试 VoiceDock，继续识别。').endswith('继续识别。')


def test_vocabulary_mask_blocks_thai_but_keeps_eos_and_incomplete_chinese_bytes():
    texts=['English','中文','สวัสดี','カナ','\ufffd','<|im_end|>','<|audio_pad|>','👩🏽‍💻']
    vocab={x:i for i,x in enumerate(texts)}
    mask=p.vocabulary_mask(vocab,lambda ids:texts[ids[0]],{5})
    assert mask==[True,True,False,False,True,True,False,True]


def test_model_proxy_shares_encoder_and_masks_both_decoding_entrypoints(monkeypatch):
    import sys
    base=SimpleNamespace(prefill=lambda **kw:np.array([[1.,99.,2.]]),step=lambda **kw:np.array([[3.,98.,4.]]),audio_tower=object())
    model=p.BilingualASRModel.__new__(p.BilingualASRModel)
    model._base=base;model._allowed=[True,False,True];model._score_masks={}
    model._decode_deadline=None;model._decode_cancelled=None
    monkeypatch.setitem(sys.modules,'mlx.core',SimpleNamespace(array=np.array,where=np.where))
    assert model.audio_tower is base.audio_tower
    assert np.argmax(model.prefill())==2
    assert np.argmax(model.step())==2
    assert np.isneginf(model.step()[0,1])
    assert len(model._score_masks)==1


def test_optional_decode_budget_restores_model_for_the_next_live_session(monkeypatch):
    import sys
    import threading
    model=p.BilingualASRModel.__new__(p.BilingualASRModel)
    calls=[]
    model._base=SimpleNamespace(step=lambda: calls.append(True) or np.array([[1.,2.]]))
    model._allowed=[True,True];model._score_masks={}
    model._decode_deadline=None;model._decode_cancelled=None
    monkeypatch.setitem(sys.modules,'mlx.core',SimpleNamespace(array=np.array,where=np.where))
    with pytest.raises(p.DecodeBudgetExceeded):
        with model.decode_budget(deadline=0): model.step()
    assert not calls and model._decode_deadline is None
    cancelled=threading.Event();cancelled.set()
    with pytest.raises(p.DecodeBudgetExceeded):
        with model.decode_budget(cancelled=cancelled): model.step()
    assert model._decode_cancelled is None
    assert np.argmax(model.step())==1 and calls==[True]


def test_offline_recognition_forces_language_and_rejects_foreign_result(monkeypatch):
    import sys
    from voicedock.models import models
    seen=[]
    def transcribe(audio,**kwargs):
        seen.append(kwargs);return SimpleNamespace(text='ภาษาไทย')
    monkeypatch.setitem(sys.modules,'mlx_qwen3_asr',SimpleNamespace(transcribe=transcribe))
    monkeypatch.setattr(models,'load',lambda mid:None)
    monkeypatch.setitem(models.loaded,models.active_asr,object())
    assert models.transcribe(np.zeros(16000))==''
    assert seen[0]['language']=='Chinese'


def test_rejected_partial_is_withheld_and_does_not_poison_the_next_decoder_prefix():
    from voicedock.asr import Decoder
    decoder=Decoder.__new__(Decoder);decoder.language_guard=p.SnapshotGuard()
    decoder.state=SimpleNamespace(text='前文：Hello Mac',stable_text='前文：',committed_text='前文：',window_text='Hello Mac',_window_raw_ids=[1,2],_window_chunk_id=4,_window_language='Chinese')
    assert decoder._text()[0]=='前文：Hello Mac'
    decoder.state.text='前文：Hello ภาษาไทย'
    decoder.state.window_text='Hello ภาษาไทย'
    assert decoder._text()[0]=='前文：Hello Mac'
    assert decoder.state._window_raw_ids==[] and decoder.state._window_chunk_id==0
    assert decoder.state.window_text=='Hello Mac'
    decoder.state.text='前文：Hello Mac，现在继续。'
    assert decoder._text()[0].endswith('现在继续。')
