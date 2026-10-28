import pytest
from voicedock import scheduling


@pytest.mark.parametrize('status',[0,3])
def test_thread_qos_reads_both_output_pointers_and_handles_kernel_failure(monkeypatch,status):
    import ctypes
    # Exercise the actual C calling convention. Omitting the third argument is
    # an unsafe ABI mismatch, even when a two-argument Python mock passes.
    signature=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_int))
    @signature
    def read(thread,quality,relative):
        assert thread==42
        quality[0]=0x19;relative[0]=-2
        return status
    class API:
        pthread_get_qos_class_np=read
        def pthread_self(self):return 42
    monkeypatch.setattr(scheduling,'_api',lambda:API())
    assert scheduling.current_thread_qos()==(dict(base_class=0x19,relative_priority=-2) if not status else None)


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


@pytest.mark.parametrize('physical_gib,expected_mib',[(8,1365+1/3),(24,4096),(32,4096)])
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
    assert mx.limit==int(expected_mib*1048576) and len(calls)==1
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


@pytest.mark.parametrize('physical_gib,expected_gib', [(8,2), (16,4), (32,6)])
def test_tts_promotes_shared_budget_and_critical_pressure_releases_it(monkeypatch, physical_gib, expected_gib):
    calls=[]
    class MLX:
        limit=17
        def device_info(self):
            return dict(memory_size=physical_gib*1024**3,
                        max_recommended_working_set_size=24*1024**3)
        def set_wired_limit(self,value):
            old=self.limit;self.limit=value;calls.append(value);return old
    mx=MLX();monkeypatch.setattr(scheduling,'_mlx',lambda:mx)
    lease=scheduling.SpeechResidency()
    lease.acquire()  # An existing held-dictation session shares the same pool.
    lease.acquire(6144)
    assert mx.limit==expected_gib*1024**3
    lease.set_critical(True)
    assert mx.limit==expected_gib*1024**3  # Never unpin in-flight owner work.
    assert lease.release() is None
    generation=lease.release()
    assert mx.limit==17 and lease.sessions==0
    lease.set_critical(False);lease.acquire()
    assert not lease.restore_if_idle(generation)
    latest=lease.release()
    assert mx.limit!=17  # Ordinary input retains its short idle lease again.
    assert lease.restore_if_idle(latest) and mx.limit==17


class PriorityAPI:
    def __init__(self): self.calls=[]; self.next=100
    def pthread_self(self): return 42
    def pthread_override_qos_class_start_np(self,thread,level,relative):
        self.next+=1;self.calls.append(('start',thread,level,relative,self.next));return self.next
    def pthread_override_qos_class_end_np(self,token):
        self.calls.append(('end',token));return 0


@pytest.mark.parametrize('fails',[False,True])
def test_stop_donates_to_the_inflight_owner_and_releases_both_overrides(monkeypatch,fails):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    api=PriorityAPI();monkeypatch.setattr(scheduling,'_api',lambda:api)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    priority=scheduling.SpeechPriority();entered=threading.Event();resume=threading.Event()
    def work():
        entered.set();assert resume.wait(2)
        if fails:raise RuntimeError('decode failed')
        return 'complete'
    with ThreadPoolExecutor(max_workers=1) as owner:
        future=owner.submit(scheduling.speech_call,work,(),priority)
        try:
            assert entered.wait(2)
            priority.begin_finishing();priority.begin_finishing()
        finally:resume.set()
        if fails:
            with pytest.raises(RuntimeError,match='decode failed'):future.result(timeout=2)
        else:assert future.result(timeout=2)=='complete'
    assert api.calls==[('start',42,0x19,0,101),('start',42,0x21,0,102),('end',102),('end',101)]
    assert priority._active is None


def test_received_stop_also_prioritizes_subsequent_final_calls(monkeypatch):
    api=PriorityAPI();monkeypatch.setattr(scheduling,'_api',lambda:api)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    priority=scheduling.SpeechPriority()
    assert scheduling.speech_call(lambda:1,(),priority)==1
    priority.begin_finishing()
    assert scheduling.speech_call(lambda:2,(),priority)==2
    assert api.calls==[('start',42,0x19,0,101),('end',101),('start',42,0x21,0,102),('end',102)]


def test_unavailable_priority_api_still_finishes_speech(monkeypatch):
    monkeypatch.setattr(scheduling,'_api',lambda:None)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    priority=scheduling.SpeechPriority()
    def work():priority.begin_finishing();return 'no audio discarded'
    assert scheduling.speech_call(work,(),priority)=='no audio discarded'
    assert scheduling.speech_call(lambda:3,(),priority)==3
    assert priority._active is None


def test_failed_boost_does_not_drop_work_or_leak_the_live_override(monkeypatch):
    api=PriorityAPI();original=api.pthread_override_qos_class_start_np
    def begin(thread,level,relative):return None if level==0x21 else original(thread,level,relative)
    api.pthread_override_qos_class_start_np=begin
    monkeypatch.setattr(scheduling,'_api',lambda:api)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    priority=scheduling.SpeechPriority()
    assert scheduling.speech_call(lambda:priority.begin_finishing() or 7,(),priority)==7
    assert api.calls==[('start',42,0x19,0,101),('end',101)]


def test_finishing_one_session_does_not_boost_another_session(monkeypatch):
    api=PriorityAPI();monkeypatch.setattr(scheduling,'_api',lambda:api)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    first=scheduling.SpeechPriority();second=scheduling.SpeechPriority()
    assert scheduling.speech_call(lambda:second.begin_finishing() or 1,(),first)==1
    assert scheduling.speech_call(lambda:2,(),second)==2
    assert [c[2] for c in api.calls if c[0]=='start']==[0x19,0x21]
    assert first._active is None and second._active is None


def test_reentrant_priority_use_fails_without_leaking_the_outer_override(monkeypatch):
    api=PriorityAPI();monkeypatch.setattr(scheduling,'_api',lambda:api)
    monkeypatch.setattr(scheduling,'apply_cache_budget',lambda:None)
    priority=scheduling.SpeechPriority()
    with pytest.raises(RuntimeError,match='serial model owner'):
        scheduling.speech_call(lambda:scheduling.speech_call(lambda:1,(),priority),(),priority)
    assert api.calls==[('start',42,0x19,0,101),('end',101)]
    assert priority._active is None
