import asyncio
import json
import threading
import pytest
from voicedock import context_correction as c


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
        assert [x['id'] for x in worker.process.stdin.writes]==[1,2]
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
