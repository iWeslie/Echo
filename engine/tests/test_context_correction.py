import asyncio
import json
import threading
import pytest
from voicedock import context_correction as c


@pytest.fixture(autouse=True)
def stable_test_memory_headroom(monkeypatch):
    from voicedock import context_worker_client
    monkeypatch.setattr(context_worker_client,'available_memory_mb',lambda:8192)


def test_live_system_pressure_without_native_notification_pauses_review_and_recovers_after_cooldown(monkeypatch):
    from voicedock import context_worker_client as client
    clock=[100.0];level=[2];closed=[]
    monkeypatch.setattr(client.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(client,'system_memory_pressure_level',lambda:level[0])
    async def run():
        worker=client.CorrectionWorker()
        async def close():closed.append(True)
        monkeypatch.setattr(worker,'close',close)
        worker.check_memory_budget(force=True)
        await asyncio.sleep(0)
        assert worker.realtime_limited and closed and not worker.memory_pressure
        assert not await worker.prepare()
        level[0]=None;clock[0]+=2;worker.check_memory_budget(force=True)
        assert worker.realtime_limited, 'Failed reads cannot signal recovery'
        level[0]=1;clock[0]+=2;worker.check_memory_budget(force=True)
        assert worker.realtime_limited and not worker.system_pressure_limited
        clock[0]+=16;worker.check_memory_budget(force=True)
        assert not worker.realtime_limited
    asyncio.run(run())


def test_cold_review_model_is_not_loaded_with_insufficient_working_memory(monkeypatch):
    from voicedock import context_worker_client
    worker=context_worker_client.CorrectionWorker()
    monkeypatch.setattr(context_worker_client,'available_memory_mb',lambda:512)
    monkeypatch.setattr(c.models,'loaded',{})
    async def forbidden_start():raise AssertionError('Cold load would force other working pages into swap')
    monkeypatch.setattr(worker,'start',forbidden_start)
    assert not asyncio.run(worker.prepare())
    assert worker.process is None and worker.realtime_limited


def test_pressure_arriving_during_main_model_warmup_stops_waiting(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker()
        monkeypatch.setattr(c.models,'main_llm_loading',True)
        task=asyncio.create_task(worker.prepare())
        await asyncio.sleep(.02)
        await worker.set_memory_pressure(True)
        try:
            assert not await asyncio.wait_for(task,.1)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_pressure_cancels_correction_using_an_already_loaded_main_model(monkeypatch):
    from voicedock import llm
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker();started=asyncio.Event();tokens=[]
        monkeypatch.setattr(c.models,'loaded',{c.models.active_llm:object()})
        async def generation(messages,system,cancelled,*args):
            tokens.append(cancelled);started.set()
            while not cancelled.is_set():await asyncio.sleep(.005)
            yield ''
        monkeypatch.setattr(llm,'stream_reply',generation)
        task=asyncio.create_task(worker.request('已有主模型中的可选纠错'))
        await started.wait();await worker.set_memory_pressure(True)
        try:
            assert tokens[0].is_set(), 'Pressure must cancel actual main-process generation too'
            await asyncio.wait_for(task,.1)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_low_working_memory_releases_ready_review_without_os_warning(monkeypatch):
    from voicedock import context_worker_client
    async def run():
        worker=context_worker_client.CorrectionWorker();closed=[]
        monkeypatch.setattr(context_worker_client,'available_memory_mb',lambda:2048)
        async def close():closed.append(True)
        monkeypatch.setattr(worker,'close',close)
        worker.note_decode(80,320,0)
        await asyncio.sleep(0)
        assert worker.realtime_limited and closed==[True]
        worker.cooldown_until=0
        monkeypatch.setattr(context_worker_client,'available_memory_mb',lambda:4096)
        worker.last_memory_check=0
        worker.note_decode(80,320,0)
        assert worker.realtime_limited, 'Do not reload a large model as soon as its own memory is freed'
        monkeypatch.setattr(context_worker_client,'available_memory_mb',lambda:8192)
        worker.last_memory_check=0
        worker.note_decode(80,320,0)
        assert not worker.realtime_limited
    asyncio.run(run())

def response(before,after):
    return json.dumps({'edits':[{'before':before,'after':after}]},ensure_ascii=False)


@pytest.mark.parametrize('before,after',[
    ('VoiceDog','VoiceDock'),('classfication','classification'),
    ('余音识别','语音识别'),('神经网洛','神经网络'),
])
def test_similar_pronunciation_is_allowed(before,after):
    assert c.valid_spelling_edit(before,after)


@pytest.mark.parametrize('before,after',[
    ('语音识别','speech recognition'),('VoiceDock','语音软件'),
    ('15元','50元'),('十五元','五十元'),('不能付款','能够付款'),
    ('can pay','cannot pay'),('one dollar','two dollars'),
    ('hello.','hello!'),('classification','translation'),('hello','yes'),
    ('VoiceDock','Voice Dock!'),('一项技术','乙项技术'),
])
def test_meaning_language_numbers_and_punctuation_are_protected(before,after):
    assert not c.valid_spelling_edit(before,after)


def test_patch_requires_unambiguous_source_and_later_context():
    text='这里讨论 classfication 的词汇，后面明确说了 classification，意思是分类。'
    patches=c.parse_patches(text,response('classfication','classification'))
    assert len(patches)==1
    patch=patches[0]
    assert patch.locate(text+' 后面继续说话。')==text.index('classfication')
    assert patch.locate('前缀。'+text)==len('前缀。')+text.index('classfication')
    assert patch.locate(text.replace('这里讨论','外部编辑')) is None
    assert not c.parse_patches(text+' classfication',response('classfication','classification'))
    assert not c.parse_patches('最后 classfication',response('classfication','classification'))
    assert not c.parse_patches(text,'some commentary '+response('classfication','classification'))
    assert not c.parse_patches(text,json.dumps({'edits':[],'answer':'x'}))


class Events:
    def __init__(self):self.items=[]
    async def send(self,kind,**data):self.items.append((kind,data))


def test_background_correction_rebases_on_newer_text_and_survives_following_updates(monkeypatch):
    monkeypatch.setattr(c,'cached_model_available',lambda:True)
    async def run():
        started,release=asyncio.Event(),asyncio.Event()
        async def request(text):
            started.set();await release.wait()
            return response('classfication','classification')
        monkeypatch.setattr(c.worker,'request',request)
        events=Events();corrector=c.ContextCorrector(events,threading.Event())
        text='这里讨论 classfication 的词汇，后面明确说了 classification，意思是分类。'
        await corrector.update(text,64000)
        await started.wait()
        newer=text+' 现在仍然在连续说话。'
        await corrector.update(newer,80000)
        assert events.items[-1][1]['text']==newer
        release.set();await corrector.task
        assert corrector.accepted==1
        assert events.items[-1][1]['contextual_review']
        assert events.items[-1][1]['text']==newer.replace('classfication','classification')
        await corrector.update(newer+'继续。',81000)
        assert events.items[-1][1]['text'].startswith('这里讨论 classification')
        await corrector.stop()
    asyncio.run(run())


def test_stopping_never_waits_for_model_or_applies_late_edits(monkeypatch):
    monkeypatch.setattr(c,'cached_model_available',lambda:True)
    async def run():
        started=asyncio.Event()
        async def request(text):
            started.set();await asyncio.Event().wait()
        monkeypatch.setattr(c.worker,'request',request)
        events=Events();corrector=c.ContextCorrector(events,threading.Event())
        await corrector.update('请打开 VoiceDog 这个软件，后面确认它的名字拼作 VoiceDock。',64000)
        await started.wait();await asyncio.wait_for(corrector.stop(),.2)
        assert corrector.task.done() and corrector.accepted==0 and len(events.items)==1
    asyncio.run(run())


def test_missing_model_leaves_recognition_unchanged_and_never_downloads(monkeypatch):
    monkeypatch.setattr(c,'cached_model_available',lambda:False)
    async def unexpected(text):raise AssertionError('No model request allowed')
    monkeypatch.setattr(c.worker,'request',unexpected)
    async def run():
        events=Events();corrector=c.ContextCorrector(events,threading.Event())
        await corrector.update('这里是一段足够长的听写，当前并没有安装语言模型，也必须正常出字。',64000)
        assert corrector.task is None and corrector.attempts==0
        assert events.items[0][1]['text']==corrector.raw
        await corrector.stop()
    asyncio.run(run())


def test_cancelled_pipe_reply_cannot_be_used_by_next_session(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    class Writer:
        def __init__(self):self.writes=[]
        def write(self,line):self.writes.append(json.loads(line))
        async def drain(self):pass
    class Process:
        returncode=None
        def __init__(self):self.stdin=Writer();self.stdout=asyncio.StreamReader()
    async def run():
        worker=CorrectionWorker();worker.process=Process();worker.ready=True;worker.model_id=c.models.active_llm
        first=asyncio.create_task(worker.request('first'))
        await asyncio.sleep(0)
        first.cancel();await asyncio.gather(first,return_exceptions=True)
        second=asyncio.create_task(worker.request('second'))
        await asyncio.sleep(0)
        worker.process.stdout.feed_data(b'{"id":1,"response":"STALE"}\n{"id":2,"response":"CURRENT","memory_mb":12}\n')
        assert await second=='CURRENT' and worker.memory_mb==12
        assert [x['id'] for x in worker.process.stdin.writes if 'id' in x]==[1,2]
        assert {'cancel':1} in worker.process.stdin.writes
    asyncio.run(run())


def test_cancel_interrupts_worker_generation_and_next_request_still_runs():
    from voicedock.context_worker import serve_requests
    async def run():
        incoming = asyncio.Queue()
        started, stopped, second = asyncio.Event(), asyncio.Event(), asyncio.Event()
        output = []
        async def generate(text, cancelled):
            if text == 'first':
                started.set()
                while not cancelled.is_set():
                    await asyncio.sleep(.001)
                stopped.set()
                return {'response':'{"edits":[]}'}
            second.set()
            return {'response':'CURRENT'}
        task = asyncio.create_task(serve_requests(incoming.get,generate,output.append))
        await incoming.put(b'{"id":1,"text":"first"}\n')
        await asyncio.wait_for(started.wait(),.2)
        await incoming.put(b'{"cancel":1}\n')
        await asyncio.wait_for(stopped.wait(),.2)
        await incoming.put(b'{"id":2,"text":"second"}\n')
        await asyncio.wait_for(second.wait(),.2)
        await incoming.put(b'')
        await asyncio.wait_for(task,.2)
        assert [row['id'] for row in output]==[1,2]
        assert output[-1]['response']=='CURRENT'
    asyncio.run(run())


def test_memory_pressure_does_not_reload_review_after_old_timeout_expires():
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker()
        await worker.set_memory_pressure(True)
        worker.cooldown_until=0
        assert worker.realtime_limited and not await worker.prepare()
        for _ in range(20):worker.note_decode(80,320,0)
        assert worker.realtime_limited
        await worker.set_memory_pressure(False)
        assert worker.realtime_limited, 'Recovery has hysteresis before review can restart'
    asyncio.run(run())


def test_normal_notification_on_fresh_engine_does_not_pause_healthy_review():
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker()
        await worker.set_memory_pressure(False)
        assert not worker.realtime_limited
    asyncio.run(run())


def test_asr_backlog_releases_review_and_requires_sustained_recovery(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker();closed=[]
        async def close():closed.append(True)
        monkeypatch.setattr(worker,'close',close)
        assert worker.note_decode(950,320,64)
        await asyncio.sleep(0)
        assert closed==[True] and not await worker.prepare()
        worker.cooldown_until=0
        for _ in range(7):assert worker.note_decode(90,320,0)
        assert not worker.note_decode(90,320,0)
        assert not worker.latency_limited
    asyncio.run(run())


@pytest.mark.parametrize('elapsed,audio,backlog,paused',[(280,320,14,True),(130,320,6,False),(300,1280,16,False)])
def test_review_yields_before_the_speech_lane_exhausts_its_latency_budget(monkeypatch,elapsed,audio,backlog,paused):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker();closed=[]
        monkeypatch.setattr(worker,'check_memory_budget',lambda **kwargs:None)
        async def close(): closed.append(True)
        monkeypatch.setattr(worker,'close',close)
        assert worker.note_decode(elapsed,audio,backlog) is paused
        await asyncio.sleep(0)
        assert bool(closed) is paused
    asyncio.run(run())


def test_changing_selected_local_model_replaces_the_old_worker(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker=CorrectionWorker();worker.process=object();worker.ready=True;worker.model_id='previous-model'
        calls=[]
        async def close():
            calls.append('close');worker.process=None;worker.ready=False
        async def start():
            calls.append('start');worker.model_id=c.models.active_llm;worker.ready=True
            return True
        monkeypatch.setattr(worker,'close',close);monkeypatch.setattr(worker,'start',start)
        assert await worker.prepare()
        assert calls==['close','start'] and worker.model_id==c.models.active_llm
    asyncio.run(run())


def test_parallel_warmup_does_not_delay_raw_text_or_wait_on_release(monkeypatch):
    monkeypatch.setattr(c,'cached_model_available',lambda:True)
    async def run():
        started=asyncio.Event()
        async def prepare():
            started.set();await asyncio.Event().wait()
        monkeypatch.setattr(c.worker,'prepare',prepare)
        events=Events();corrector=c.ContextCorrector(events,threading.Event())
        await asyncio.wait_for(corrector.begin(),.1);await started.wait()
        await asyncio.wait_for(corrector.update('正在开始说话，当前的语音识别必须照常出字。',16000),.1)
        assert events.items[-1][1]['text']==corrector.raw
        assert corrector.warm_started and not corrector.warm_ready
        await asyncio.wait_for(corrector.stop(),.1)
        assert corrector.warm_task.done()
    asyncio.run(run())


def test_same_length_replaced_hypothesis_can_trigger_another_review(monkeypatch):
    monkeypatch.setattr(c,'cached_model_available',lambda:True)
    async def run():
        calls=[]
        async def request(text):calls.append(text);return '{"edits":[]}'
        monkeypatch.setattr(c.worker,'request',request)
        events=Events();corrector=c.ContextCorrector(events,threading.Event())
        first='今天讨论 classfication 的词汇，后面有更多内容来判断这个词的拼写。'
        await corrector.update(first,64000);await corrector.task
        revised=first.replace('今天','昨天')
        assert len(revised)==len(first)
        await corrector.update(revised,128000);await corrector.task
        await corrector.update(revised,192000)
        assert calls==[first,revised]
        assert corrector.metrics()['deferred_unchanged']==1
        await corrector.stop()
    asyncio.run(run())


def test_adjacent_english_spelling_swap_is_one_edit_without_widening_chinese_matching():
    assert c.distance('swfitui','swiftui')==2
    assert c.distance('swfitui','swiftui',allow_transposition=True)==1
    assert c.valid_spelling_edit('SwfitUI','SwiftUI')
    assert not c.valid_spelling_edit('classification','translation')


@pytest.mark.parametrize('text',[
    '代码中的变量名就是 classfication，这是已有字段的原始拼写，不能把这个字段改名。',
    'Keep the original field classfication exactly as it is. This is a literal identifier in existing data.',
    '这里引用 `classfication` 这个字段，后面继续说明这个词在文档中的原始含义。',
])
def test_literal_identifiers_are_preserved_even_when_the_model_proposes_a_fix(text):
    assert not c.parse_patches(text,response('classfication','classification'))


def test_prewarming_refreshes_idle_time_so_maintenance_does_not_close_a_newly_warmed_worker(monkeypatch):
    from voicedock import context_worker_client as client
    async def run():
        worker=client.CorrectionWorker();worker.ready=True;worker.process=type('P',(),{'returncode':None})();worker.model_id=c.models.active_llm
        worker.last_request=1
        monkeypatch.setattr(client.time,'monotonic',lambda:1000)
        assert await worker.prepare()
        assert worker.last_request==1000
    asyncio.run(run())


def test_foreground_speech_yields_optional_review_without_changing_user_preference(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker = CorrectionWorker()
        closed = []
        async def close(): closed.append(True)
        monkeypatch.setattr(worker, 'close', close)
        async with worker.speech_scope():
            assert worker.enabled and worker.realtime_limited
            assert not await worker.prepare()
            async with worker.speech_scope():
                assert worker.speech_sessions == 2
                assert closed == [True]
            assert worker.realtime_limited
        assert worker.enabled and not worker.realtime_limited
        assert worker.speech_sessions == 0
    asyncio.run(run())


def test_cancelled_background_shutdown_cannot_leave_speech_reservation_stuck(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker = CorrectionWorker()
        entered = asyncio.Event()
        async def close():
            entered.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(worker, 'close', close)
        async def speak():
            async with worker.speech_scope():
                raise AssertionError('Shutdown has not completed')
        task = asyncio.create_task(speak())
        await entered.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert worker.speech_sessions == 0 and worker.enabled
    asyncio.run(run())


def test_synthesis_failure_releases_optional_review_reservation(monkeypatch):
    from voicedock.context_worker_client import CorrectionWorker
    async def run():
        worker = CorrectionWorker()
        async def close(): pass
        monkeypatch.setattr(worker, 'close', close)
        with pytest.raises(ValueError):
            async with worker.speech_scope():
                raise ValueError('Synthesis failed')
        assert worker.speech_sessions == 0 and not worker.realtime_limited
    asyncio.run(run())


def test_first_packet_clock_includes_optional_worker_shutdown(monkeypatch):
    from voicedock import server
    async def run():
        async def close(): await asyncio.sleep(.03)
        async def synthesize(*args):
            return (server.time.monotonic() - args[-1]) * 1000
        monkeypatch.setattr(server.correction_worker, 'close', close)
        monkeypatch.setattr(server, '_synthesize_segment', synthesize)
        assert await server.synthesize_segment(None, '测试', 'voice', 0, None) >= 30
        assert server.correction_worker.speech_sessions == 0
    asyncio.run(run())
