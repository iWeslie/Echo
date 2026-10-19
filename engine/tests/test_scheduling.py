import pytest
from voicedock import scheduling


@pytest.mark.parametrize('fails',[False,True])
def test_speech_qos_is_released_after_success_and_failure(monkeypatch,fails):
    calls=[]
    class API:
        def pthread_self(self):return 42
        def pthread_override_qos_class_start_np(self,thread,level,relative):
            calls.append(('start',thread,level,relative));return 99
        def pthread_override_qos_class_end_np(self,token):
            calls.append(('end',token));return 0
    monkeypatch.setattr(scheduling,'_api',lambda:API())
    def work(value):
        calls.append(('work',value))
        if fails:raise RuntimeError('speech failed')
        return value+1
    if fails:
        with pytest.raises(RuntimeError,match='speech failed'):scheduling.speech_call(work,(7,))
    else:assert scheduling.speech_call(work,(7,))==8
    assert calls==[('start',42,0x21,0),('work',7),('end',99)]


def test_unavailable_qos_does_not_drop_speech_work(monkeypatch):
    monkeypatch.setattr(scheduling,'_api',lambda:None)
    assert scheduling.speech_call(lambda value:value*2,(8,))==16


@pytest.mark.parametrize('physical_gib,expected_mib',[(8,1024),(32,3072)])
def test_speech_residency_is_bounded_and_stale_idle_restore_cannot_unpin_new_session(monkeypatch,physical_gib,expected_mib):
    calls=[]
    class MLX:
        limit=17
        def device_info(self):return dict(memory_size=physical_gib*1024**3,max_recommended_working_set_size=6*1024**3)
        def set_wired_limit(self,value):
            previous=self.limit;self.limit=value;calls.append(value);return previous
    mx=MLX();monkeypatch.setattr(scheduling,'_mlx',lambda:mx)
    residency=scheduling.SpeechResidency()
    residency.acquire();residency.acquire()
    assert mx.limit==expected_mib*1048576 and len(calls)==1
    assert residency.release() is None
    old_generation=residency.release()
    residency.acquire()
    assert not residency.restore_if_idle(old_generation) and len(calls)==1
    latest=residency.release()
    assert residency.restore_if_idle(latest) and mx.limit==17
    assert residency.metrics()['wired_budget_mb']==0
    assert residency.release() is None


def test_unavailable_residency_never_prevents_speech(monkeypatch):
    def unsupported():raise ImportError('No supported Metal runtime')
    monkeypatch.setattr(scheduling,'_mlx',unsupported)
    residency=scheduling.SpeechResidency();residency.acquire()
    generation=residency.release()
    assert residency.restore_if_idle(generation)
    assert residency.metrics()==dict(sessions=0,wired_budget_mb=0,restorations=0,unavailable=1)
