import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture(scope='module')
def training():
    path=Path(__file__).resolve().parents[2]/'Tools/tts_voice_dataset_train.py'
    spec=importlib.util.spec_from_file_location('tts_training_priority_qa',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('stage',['recording','recognizing','finalizing','recovering','unknown'])
def test_realtime_dictation_wins_even_with_plenty_of_memory(training,tmp_path,stage):
    path=tmp_path/'dictation-status.json'
    original=json.dumps(dict(stage=stage)).encode()
    path.write_bytes(original)
    with pytest.raises(training.TrainingDeferred,match='Fn'):
        training.training_slot(tmp_path,lambda:16000,lambda:1)
    assert path.read_bytes()==original


@pytest.mark.parametrize('stage',['idle','finished','cancelled','error'])
def test_terminal_dictation_allows_a_bounded_background_step(training,tmp_path,stage):
    (tmp_path/'dictation-status.json').write_text(json.dumps(dict(stage=stage)))
    assert training.training_slot(tmp_path,lambda:8192,lambda:1,8192)['stage']==stage


@pytest.mark.parametrize('available,pressure',[(4095,1),(16000,2),(16000,4),(None,1)])
def test_background_training_yields_to_memory_pressure(training,tmp_path,available,pressure):
    with pytest.raises(training.TrainingDeferred,match='内存'):
        training.training_slot(tmp_path,lambda:available,lambda:pressure)


def test_cold_admission_keeps_more_headroom_than_a_loaded_step(training,tmp_path):
    with pytest.raises(training.TrainingDeferred):
        training.training_slot(tmp_path,lambda:8191,lambda:1,8192)
    assert training.training_slot(tmp_path,lambda:4096,lambda:1)['available_mb']==4096


@pytest.mark.parametrize('contents',['{broken','[]','{}'])
def test_corrupt_state_cannot_silently_mean_idle(training,tmp_path,contents):
    (tmp_path/'dictation-status.json').write_text(contents)
    with pytest.raises(training.TrainingDeferred):
        training.training_slot(tmp_path,lambda:16000,lambda:1)


def test_offline_training_does_not_require_using_fn_first(training,tmp_path):
    state=training.training_slot(tmp_path,lambda:16000,lambda:None)
    assert state['stage']=='idle' and state['pressure'] is None


def test_transient_warning_waits_for_actual_recovery(training,tmp_path):
    pressures=iter([2,2,1])
    waits=[]
    state=training.recovered_training_slot(tmp_path,lambda:6000,lambda:next(pressures),
        clock=lambda:0,sleep=waits.append)
    assert state['pressure']==1 and waits==[.1,.1]


def test_fn_interrupts_waiting_warning_without_more_memory_work(training,tmp_path):
    state_path=tmp_path/'dictation-status.json'
    state_path.write_text(json.dumps(dict(stage='finished')))
    def sleep(_):state_path.write_text(json.dumps(dict(stage='recording')))
    with pytest.raises(training.TrainingDeferred,match='Fn'):
        training.recovered_training_slot(tmp_path,lambda:6000,lambda:2,clock=lambda:0,sleep=sleep)


def test_continued_warning_cannot_be_relabelled_as_recovered(training,tmp_path):
    times=iter([0,1,4])
    with pytest.raises(training.TrainingDeferred,match='pressure=2'):
        training.recovered_training_slot(tmp_path,lambda:6000,lambda:2,clock=lambda:next(times),sleep=lambda _:None)


@pytest.mark.parametrize('available,pressure',[(6000,4),(3000,2),(None,2)])
def test_dangerous_memory_state_aborts_without_waiting(training,tmp_path,available,pressure):
    waits=[]
    with pytest.raises(training.TrainingDeferred):
        training.recovered_training_slot(tmp_path,lambda:available,lambda:pressure,sleep=waits.append)
    assert waits==[]


def test_fn_suspends_until_released_without_changing_state_file(training,tmp_path):
    state=tmp_path/'dictation-status.json'
    state.write_text(json.dumps(dict(stage='recording')))
    now=[0.];pauses=[]
    def sleep(dt):
        now[0]+=dt
        state.write_text(json.dumps(dict(stage='finished')))
    slot=training.paused_training_slot(tmp_path,lambda:6000,lambda:1,
        clock=lambda:now[0],sleep=sleep,on_pause=lambda:pauses.append(True))
    assert slot['stage']=='finished' and slot['waited_for_dictation_s']==.1 and pauses==[True]


@pytest.mark.parametrize('available,pressure',[(3000,1),(6000,2),(6000,4),(None,1)])
def test_active_fn_with_memory_pressure_unloads_instead_of_retaining_weights(training,tmp_path,available,pressure):
    (tmp_path/'dictation-status.json').write_text(json.dumps(dict(stage='recording')))
    pauses=[]
    with pytest.raises(training.TrainingDeferred,match='释放模型'):
        training.paused_training_slot(tmp_path,lambda:available,lambda:pressure,
            on_pause=lambda:pauses.append(True))
    assert pauses==[]


def test_fn_pause_is_bounded_and_never_runs_through_active_state(training,tmp_path):
    (tmp_path/'dictation-status.json').write_text(json.dumps(dict(stage='recording')))
    now=[0.]
    with pytest.raises(training.TrainingDeferred,match='Fn'):
        training.paused_training_slot(tmp_path,lambda:6000,lambda:1,timeout=.2,
            clock=lambda:now[0],sleep=lambda dt:now.__setitem__(0,now[0]+dt))
    assert now[0]>=.2
