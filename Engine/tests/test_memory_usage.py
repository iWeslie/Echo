import asyncio
import json
import os
import sys
import pytest
from types import SimpleNamespace
from voicedock import memory_usage as m


@pytest.mark.parametrize('raw,size,result,expected',[(1,4,0,1),(2,4,0,2),(4,4,0,4),(3,4,0,None),(2,2,0,None),(2,4,1,None)])
def test_system_pressure_reads_exported_flags_without_modifying_system(monkeypatch,raw,size,result,expected):
    class API:
        def sysctlbyname(self,name,value,length,new,new_length):
            assert name==b'kern.memorystatus_vm_pressure_level' and new is None and new_length==0
            value._obj.value=raw;length._obj.value=size
            return result
    monkeypatch.setattr(m.sys,'platform','darwin')
    monkeypatch.setattr(m,'_pressure_kernel',lambda:API())
    assert m.system_memory_pressure_level()==expected

def test_memory_history_is_bounded_persistent_and_uses_only_own_processes(tmp_path,monkeypatch):
    clock=[100000.0]
    monkeypatch.setattr(m.time,'time',lambda:clock[0])
    monkeypatch.setenv('VOICEDOCK_PARENT_PID',str(os.getppid()))
    seen=[]
    def stats(pid):
        seen.append(pid)
        return dict(pid=pid,footprint_mb=100,resident_mb=20,started=1,peak_mb=150)
    monkeypatch.setattr(m,'process_memory',stats)
    monkeypatch.setattr(m,'mlx_memory',lambda:dict(active_mb=80,cache_mb=20,peak_mb=100))
    path=tmp_path/'memory.sqlite';history=m.MemoryHistory(path,limit=3)
    worker=SimpleNamespace(process=SimpleNamespace(pid=4321,returncode=None))
    for _ in range(8):
        history.record(worker,['asr-standard']);clock[0]+=10
    report=m.MemoryHistory(path,limit=3).summary(10000)
    assert len(report['points'])==3 and report['current']['total_mb']==300
    assert set(seen)=={os.getpid(),os.getppid(),4321}
    assert set(report['current'])=={'time','total_mb','processes','mlx','loaded_models','activity'}
    clock[0]+=86401
    assert history.summary()['points']==[]

def test_terminated_child_and_invalid_parent_are_never_counted(tmp_path,monkeypatch):
    monkeypatch.setenv('VOICEDOCK_PARENT_PID','1')
    monkeypatch.setattr(m,'process_memory',lambda pid:dict(pid=pid,footprint_mb=12,peak_mb=12))
    monkeypatch.setattr(m,'mlx_memory',lambda:{})
    worker=SimpleNamespace(process=SimpleNamespace(pid=4321,returncode=0))
    point=m.MemoryHistory(tmp_path/'memory.sqlite').record(worker)
    assert [x['role'] for x in point['processes']]==['engine']
    assert point['total_mb']==12

def test_allocator_limit_and_trim_keep_model_arrays_alive(monkeypatch):
    calls=[]
    fake=SimpleNamespace(set_cache_limit=lambda size:calls.append(('limit',size)),
                         clear_cache=lambda:calls.append(('clear',None)))
    monkeypatch.setitem(sys.modules,'mlx.core',fake)
    monkeypatch.setattr(m,'available_memory_mb',lambda:None)
    monkeypatch.setattr(m,'system_memory_pressure_level',lambda:None)
    if 'mlx' in sys.modules:
        monkeypatch.setattr(sys.modules['mlx'],'core',fake,raising=False)
    monkeypatch.delenv('VOICEDOCK_CORRECTION_MODEL',raising=False)
    m.configure_cache();m.trim_cache()
    monkeypatch.setenv('VOICEDOCK_CORRECTION_MODEL','llm-local');m.configure_cache()
    assert calls==[('limit',256*m.MIB),('clear',None),('limit',128*m.MIB)]


def test_adaptive_cache_expands_only_with_large_normal_headroom_and_releases_on_pressure(monkeypatch):
    calls=[]
    fake=SimpleNamespace(set_cache_limit=lambda size:calls.append(size))
    monkeypatch.setitem(sys.modules,'mlx.core',fake)
    if 'mlx' in sys.modules:monkeypatch.setattr(sys.modules['mlx'],'core',fake,raising=False)
    monkeypatch.delenv('VOICEDOCK_CORRECTION_MODEL',raising=False)
    for available,pressure,expected in [(12000,1,1280),(9000,1,1280),(8000,1,256),(16000,2,256),(16000,4,256),(16000,None,256),(12000,1,1280)]:
        assert m.plan_cache_budget(available,pressure)==expected*m.MIB
        m.apply_cache_budget()
    assert calls==[1280*m.MIB,256*m.MIB,1280*m.MIB]
    monkeypatch.setenv('VOICEDOCK_CORRECTION_MODEL','llm-local')
    assert m.plan_cache_budget(24000,1)==128*m.MIB
    m.apply_cache_budget();assert calls[-1]==128*m.MIB


def test_cache_policy_error_does_not_discard_speech_work(monkeypatch):
    from voicedock import scheduling
    def failed(_):raise RuntimeError('Optional allocator update failed')
    fake=SimpleNamespace(set_cache_limit=failed)
    monkeypatch.setitem(sys.modules,'mlx.core',fake)
    if 'mlx' in sys.modules:monkeypatch.setattr(sys.modules['mlx'],'core',fake,raising=False)
    m.plan_cache_budget(1000,2)
    assert scheduling.speech_call(lambda:'speech continues',())=='speech continues'
    assert m._cache_failures==1 and m._cache_applied is None

def test_correction_reuses_foreground_language_model_without_another_process(monkeypatch):
    from voicedock import context_worker_client as client,llm
    monkeypatch.setitem(client.models.loaded,client.models.active_llm,object())
    calls=[]
    async def stream(*args,**kwargs):
        calls.append(args);yield '{"edits":[]}'
    monkeypatch.setattr(llm,'stream_reply',stream)
    async def run():
        worker=client.CorrectionWorker()
        assert await worker.prepare()
        assert await worker.request('测试本次文本')=='{"edits":[]}'
        assert worker.process is None
    asyncio.run(run());assert len(calls)==1

def test_real_process_footprint_includes_system_peak():
    if sys.platform!='darwin':return
    stats=m.process_memory(os.getpid())
    assert stats and stats['footprint_mb']>0 and stats['resident_mb']>0
    assert stats['peak_mb']>=stats['footprint_mb']-1


@pytest.mark.parametrize('during_handoff',[False,True])
def test_cancelled_generation_cannot_start_cold_model_loading(monkeypatch,during_handoff):
    from voicedock import llm
    from voicedock.context_worker_client import worker
    import threading
    cancelled=threading.Event()
    if not during_handoff:cancelled.set()
    monkeypatch.setattr(llm.models,'loaded',{})
    monkeypatch.delenv('VOICEDOCK_CORRECTION_MODEL',raising=False)
    async def close():cancelled.set()
    async def forbidden_compute(*args):raise AssertionError('Cancelled work cannot load model weights')
    monkeypatch.setattr(worker,'close',close)
    monkeypatch.setattr(llm,'compute',forbidden_compute)
    async def run():
        values=[x async for x in llm.stream_reply([],'',cancelled)]
        assert not values and not llm.models.main_llm_loading
    asyncio.run(run())


@pytest.mark.parametrize('fail',[False,True])
def test_foreground_llm_releases_correction_owner_before_loading_and_clears_loading_flag(monkeypatch,fail):
    from voicedock import llm
    from voicedock.context_worker_client import worker
    monkeypatch.setattr(llm.models,'loaded',{})
    monkeypatch.delenv('VOICEDOCK_CORRECTION_MODEL',raising=False)
    calls=[]
    async def close():calls.append('close')
    def begin(*args):
        assert llm.models.main_llm_loading
        calls.append('load')
        if fail:raise RuntimeError('model load failed')
        return iter(['ok'])
    async def compute(fn,*args):return fn(*args)
    monkeypatch.setattr(worker,'close',close)
    monkeypatch.setattr(llm,'_begin',begin)
    monkeypatch.setattr(llm,'_step',lambda iterator:next(iterator,None))
    monkeypatch.setattr(llm,'_end',lambda *args:None)
    monkeypatch.setattr(llm,'compute',compute)
    async def run():
        import threading
        values=[]
        async for value in llm.stream_reply([],'',threading.Event()):values.append(value)
        assert values==['ok']
    if fail:
        with pytest.raises(RuntimeError,match='model load failed'):asyncio.run(run())
    else:asyncio.run(run())
    assert calls==['close','load']
    assert not llm.models.main_llm_loading
