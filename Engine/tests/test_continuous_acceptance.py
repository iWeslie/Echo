"""Keep the word-latency measurement honest about repeats and corrections."""
import importlib.util
import json
from pathlib import Path

path=Path(__file__).resolve().parents[2]/'Tools/asr_continuous_acceptance.py'
spec=importlib.util.spec_from_file_location('continuous_acceptance',path)
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


def test_partial_alignment_does_not_assign_repeated_words_to_future_audio():
    assert probe.matched_reference_units('你好。你好。','你好')=={0,1}
    assert probe.matched_reference_units('你好。你好。','你好你好')=={0,1,2,3}


def test_later_correct_word_uses_its_real_first_appearance():
    row=dict(reference='正确',text='正确',audio_seconds=.4,final_at_ms=500,
        partial_timing=[dict(at_ms=200,text='政'),dict(at_ms=300,text='正'),dict(at_ms=450,text='正确')])
    alignment=dict(audio_seconds=.4,items=[dict(text='正',end=.1),dict(text='确',end=.2)])
    result=probe.word_latency(row,alignment,1)
    json.dumps(result)
    assert [w['first_seen_ms'] for w in result['words']]==[300,450]
    assert result['max_ms']==250


def test_temporarily_correct_word_is_not_counted_as_final_accuracy():
    row=dict(reference='你好',text='你号',audio_seconds=.4,final_at_ms=500,
        partial_timing=[dict(at_ms=200,text='你好')])
    alignment=dict(audio_seconds=.4,items=[dict(text='你',end=.1),dict(text='好',end=.2)])
    result=probe.word_latency(row,alignment,1)
    json.dumps(result)
    assert result['aligned_words']==2 and result['final_correct_words']==1
    assert result['words'][1]['latency_ms'] is None


def test_later_context_correction_is_separate_from_first_hypothesis_latency():
    row=dict(reference='我爱北京',text='我爱北京',audio_seconds=.5,final_at_ms=2100,
        partial_timing=[dict(at_ms=600,text='我爱背景'),dict(at_ms=2000,text='我爱北京')])
    alignment=dict(audio_seconds=.5,items=[dict(text=c,end=(i+1)*.1) for i,c in enumerate('我爱北京')])
    first=probe.word_latency(row,alignment,1,correct_only=False)
    corrected=probe.word_latency(row,alignment,1)
    assert first['words'][-1]['latency_ms']==200
    assert corrected['words'][-1]['latency_ms']==1600
    assert first['final_correct_words']==corrected['final_correct_words']==4
    json.dumps(first)
