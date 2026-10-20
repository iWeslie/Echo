"""Streaming must publish words while recording, before optional accuracy passes."""
import asyncio
import numpy as np
import pytest
from voicedock import asr


class Socket:
    def __init__(self): self.queue = asyncio.Queue()
    async def receive(self): return await self.queue.get()


class Events:
    def __init__(self):
        self.items = []
        self.endpoint = asyncio.Event()
    async def send(self, kind, **values):
        self.items.append((kind, values))
        if kind == 'partial' and values['text'].endswith('。'):
            self.endpoint.set()


class Decoder:
    def __init__(self, context): pass
    def feed(self, audio, catch_up=False): return '语音', ''
    def finish(self): return '语音。', {'chunks_processed': 1}


class VAD:
    def __init__(self): self.seen_speech = False; self.silence = 0
    def feed(self, audio):
        voiced = np.flatnonzero(audio)
        if len(voiced):
            self.seen_speech = True
            self.silence = len(audio) - int(voiced[-1]) - 1
        else: self.silence += len(audio)
    @property
    def endpoint(self): return self.seen_speech and self.silence >= 9600


async def direct(fn, *args): return fn(*args)


@pytest.mark.parametrize('enabled',[None,True,False])
def test_disfluencies_are_optional_in_both_live_and_final_results(monkeypatch,enabled):
    install_fakes(monkeypatch)
    raw='呃嗯我想，然后，然后测试 Siri Glass，金额 15000，不是 5000。'
    monkeypatch.setattr(Decoder,'feed',lambda self,a:(raw,raw))
    monkeypatch.setattr(Decoder,'finish',lambda self:(raw,{}))
    async def run():
        ws,events=Socket(),Events()
        await ws.queue.put({'bytes':(np.ones(16000)*4000).astype('<i2').tobytes()})
        await ws.queue.put({'text':'{"type":"stop"}'})
        start=dict(two_pass=False)
        if enabled is not None: start['remove_fillers']=enabled
        await asr.session(ws,events,start,dict(history_enabled=False))
        expected='我想，然后测试 Siri Glass，金额 15000，不是 5000。' if enabled is not False else raw
        assert [d['text'] for kind,d in events.items if kind=='partial']==[expected]
        final=next(d for kind,d in events.items if kind=='final')
        assert final['text']==expected and final['raw_text']==raw
        assert final['filler_cleanup_enabled'] is (enabled is not False)
        assert final['filler_removed_characters']==len(raw)-len(expected)
    asyncio.run(run())


def install_fakes(monkeypatch, fail=False):
    calls, temporary = [], []
    original = asr.tempfile.TemporaryFile
    def open_temporary(*args, **kwargs):
        f = original(*args, **kwargs); temporary.append(f); return f
    def transcribe(audio, context, *args):
        calls.append(len(audio))
        if fail: raise RuntimeError('test refinement failure')
        return '修正。'
    monkeypatch.setattr(asr, 'Decoder', Decoder)
    monkeypatch.setattr(asr, 'StreamingVAD', VAD)
    monkeypatch.setattr(asr, 'compute', direct)
    monkeypatch.setattr(asr.models, 'transcribe', transcribe)
    monkeypatch.setattr(asr.tempfile, 'TemporaryFile', open_temporary)
    monkeypatch.setattr(asr.correction_worker,'check_memory_budget',lambda **kwargs:None)
    class Residency:
        limit=0
        def acquire(self):pass
        def release(self):return None
    monkeypatch.setattr(asr,'speech_memory',Residency())
    return calls, temporary


def test_cancellation_during_residency_acquisition_still_releases_lease(monkeypatch):
    _,temporary=install_fakes(monkeypatch)
    calls=[]
    class Residency:
        limit=0
        def acquire(self):calls.append('acquire')
        def release(self):calls.append('release');return None
    monkeypatch.setattr(asr,'speech_memory',Residency())
    async def cancelled_owner(fn,*args):
        result=fn(*args)
        if fn==asr.speech_memory.acquire:raise asyncio.CancelledError()
        return result
    monkeypatch.setattr(asr,'voice_compute',cancelled_owner)
    async def run():
        with pytest.raises(asyncio.CancelledError):
            await asr.session(Socket(),Events(),{},dict(history_enabled=False))
    asyncio.run(run())
    assert calls==['acquire','release'] and all(f.closed for f in temporary)


@pytest.mark.parametrize('auto_endpoint',[False,True])
def test_pressure_catchup_retains_every_sample_and_stop_marker_without_changing_auto_endpoint(monkeypatch,auto_endpoint):
    install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',True)
    received=[];modes=[]
    def feed(self,audio,catch_up=False):
        received.append(audio.copy());modes.append(catch_up)
        return '完整语音',''
    monkeypatch.setattr(Decoder,'feed',feed)
    async def run():
        ws,events=Socket(),Events()
        audio=(np.arange(48*320)%4000+1000).astype('<i2')
        for offset in range(0,len(audio),320):
            await ws.queue.put({'bytes':audio[offset:offset+320].tobytes()})
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,dict(two_pass=False,auto_endpoint=auto_endpoint),dict(history_enabled=False))
        np.testing.assert_array_equal(np.concatenate(received),audio.astype(np.float32)/32768)
        assert len(modes)==(3 if auto_endpoint else 1)
        assert modes==([False]*3 if auto_endpoint else [True])
        final=next(v for k,v in events.items if k=='final')
        assert final['performance']['coalesced_audio_packets']==(0 if auto_endpoint else 47)
    asyncio.run(run())


@pytest.mark.parametrize('packet_samples', [320, 3200, 8000])
def test_catchup_uses_audio_duration_with_batched_native_packets(monkeypatch, packet_samples):
    install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker, 'memory_pressure', True)
    received, modes = [], []
    def feed(self, audio, catch_up=False):
        received.append(audio.copy()); modes.append(catch_up)
        return '完整语音', ''
    monkeypatch.setattr(Decoder, 'feed', feed)
    async def run():
        ws, events = Socket(), Events()
        audio = (np.arange(24000) % 4000 + 1000).astype('<i2')
        for offset in range(0, len(audio), packet_samples):
            await ws.queue.put({'bytes': audio[offset:offset+packet_samples].tobytes()})
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asr.session(ws, events, dict(two_pass=False), dict(history_enabled=False))
        np.testing.assert_array_equal(np.concatenate(received), audio.astype(np.float32)/32768)
        assert modes[0] is True  # Even just three 500 ms transport packets.
        assert next(v for k, v in events.items if k == 'final')['text'] == '语音。'
    asyncio.run(run())


def test_decoder_catchup_encodes_all_buffered_audio_in_one_refresh(monkeypatch):
    import sys
    from types import SimpleNamespace
    decoded=[]
    def initialize(**kwargs):
        return SimpleNamespace(chunk_id=8,chunk_size_samples=10240,buffer=np.zeros(5120),text='',stable_text='')
    def feed(audio,state,model):
        state.buffer=np.concatenate([state.buffer,audio])
        while len(state.buffer)>=state.chunk_size_samples:
            decoded.append(state.chunk_size_samples)
            state.buffer=state.buffer[state.chunk_size_samples:];state.chunk_id+=1
        return state
    monkeypatch.setitem(sys.modules,'mlx_qwen3_asr.streaming',SimpleNamespace(init_streaming=initialize,feed_audio=feed))
    monkeypatch.setattr(asr.models,'load',lambda mid:None)
    monkeypatch.setitem(asr.models.paths,asr.models.active_asr,'cached-test-model')
    monkeypatch.setitem(asr.models.loaded,asr.models.active_asr,object())
    decoder=asr.Decoder({});decoder.feed(np.zeros(16000),catch_up=True)
    assert decoded==[21120] and len(decoder.state.buffer)==0


def test_pressure_skips_optional_passes_but_keeps_every_word_and_final(monkeypatch):
    calls, temporary=install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',True)
    async def forbidden_cleanup(*args):raise AssertionError('Cleanup cannot compete with pressured ASR')
    from voicedock import llm
    monkeypatch.setattr(llm,'tidy',forbidden_cleanup)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await utterance(ws)
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True},dict(history_enabled=False,cleanup_enabled=True))
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。语音。' and not calls
        assert final['realtime_priority_active'] and final['refinement_skipped_for_latency']
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_pressure_arriving_in_final_decoder_flush_cannot_start_cleanup(monkeypatch):
    calls,temporary=install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',False)
    def finish(self):
        asr.correction_worker.memory_pressure=True
        return '这一段已经完整识别。',{}
    monkeypatch.setattr(Decoder,'finish',finish)
    from voicedock import llm
    async def forbidden_cleanup(*args):raise AssertionError('Late pressure must win over optional cleanup')
    monkeypatch.setattr(llm,'tidy',forbidden_cleanup)
    async def run():
        ws,events=Socket(),Events()
        await ws.queue.put({'bytes':(np.ones(8000)*4000).astype('<i2').tobytes()})
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True},dict(history_enabled=False,cleanup_enabled=True))
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='这一段已经完整识别。' and not calls
        assert final['realtime_priority_active'] and not final['cleanup_failed']
        assert all(f.closed for f in temporary)
    asyncio.run(run())

async def utterance(ws):
    for pcm in [(np.ones(8000) * 4000).astype('<i2').tobytes(), bytes(19200)]:
        await ws.queue.put({'bytes': pcm})


@pytest.mark.parametrize('two_pass', [False, True])
def test_endpoint_words_are_published_before_recording_stops(monkeypatch, two_pass):
    calls, temporary = install_fakes(monkeypatch)
    async def run():
        ws, events = Socket(), Events()
        task = asyncio.create_task(asr.session(ws, events, {'two_pass': two_pass}, {'history_enabled': False}))
        await utterance(ws)
        await asyncio.wait_for(events.endpoint.wait(), 2)
        assert not calls, 'Second pass must not block words during recording'
        assert not task.done()
        await utterance(ws)
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asyncio.wait_for(task, 2)
        final = next(v for k, v in events.items if k == 'final')
        assert final['text'] == ('修正。修正。' if two_pass else '语音。语音。')
        assert len(calls) == (2 if two_pass else 0)
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_pressure_during_second_pass_preserves_complete_streaming_text(monkeypatch):
    calls,temporary=install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',False)
    def pressured_transcribe(audio,context,deadline,cancelled):
        asr.correction_worker.memory_pressure=True
        assert cancelled.is_set()
        return '未完成的后台重算不得替换实时整句'
    monkeypatch.setattr(asr.models,'transcribe',pressured_transcribe)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True},dict(history_enabled=False))
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。' and final['realtime_priority_active']
        assert final['refinement_skipped_for_latency'] and all(f.closed for f in temporary)
    asyncio.run(run())


def test_pressure_during_hot_cleanup_keeps_original_final_and_cancels_work(monkeypatch):
    install_fakes(monkeypatch)
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',False)
    monkeypatch.setitem(asr.models.loaded,asr.models.active_llm,object())
    from voicedock import llm
    async def pressured_cleanup(text,cancelled):
        asr.correction_worker.memory_pressure=True
        assert cancelled.is_set()
        return '不得采用已经被取消的后台文本'
    monkeypatch.setattr(llm,'tidy',pressured_cleanup)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':False},dict(history_enabled=False,cleanup_enabled=True))
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。' and final['realtime_priority_active']
        assert final['cleanup_deferred'] and not final['cleanup_failed']
    asyncio.run(run())


def test_optional_cleanup_cannot_cold_load_a_large_model_between_holds(monkeypatch):
    install_fakes(monkeypatch)
    monkeypatch.setattr(asr.models,'loaded',{})
    from voicedock import llm
    async def forbidden_cleanup(*args):raise AssertionError('Cold cleanup would block the next Fn')
    monkeypatch.setattr(llm,'tidy',forbidden_cleanup)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':False},dict(history_enabled=False,cleanup_enabled=True))
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。' and final['cleanup_deferred'] and not final['cleanup_failed']
    asyncio.run(run())

def test_cancel_discards_deferred_accuracy_work_and_closes_audio(monkeypatch):
    calls, temporary = install_fakes(monkeypatch)
    async def run():
        ws, events = Socket(), Events()
        task = asyncio.create_task(asr.session(ws, events, {'two_pass': True}, {'history_enabled': False}))
        await utterance(ws)
        await asyncio.wait_for(events.endpoint.wait(), 2)
        await ws.queue.put({'text': '{"type":"cancel"}'})
        await asyncio.wait_for(task, 2)
        assert not calls
        assert not any(k == 'final' for k, _ in events.items)
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_refinement_error_keeps_completed_stream_and_closes_private_audio(monkeypatch):
    calls, temporary = install_fakes(monkeypatch, fail=True)
    async def run():
        ws, events = Socket(), Events()
        await utterance(ws)
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asr.session(ws, events, {'two_pass': True}, {'history_enabled': False})
        final = next(v for k, v in events.items if k == 'final')
        assert final['text'] == '语音。'
        assert final['refinement_failures'] == 1
        assert calls
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_optional_cleanup_failure_preserves_all_completed_segments(monkeypatch):
    from voicedock import llm
    install_fakes(monkeypatch)
    monkeypatch.setitem(asr.models.loaded,asr.models.active_llm,object())
    async def unavailable(*args): raise RuntimeError('optional cleanup unavailable')
    monkeypatch.setattr(llm, 'tidy', unavailable)
    async def run():
        ws, events = Socket(), Events()
        await utterance(ws); await utterance(ws)
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asr.session(ws, events, {'two_pass': False},
                          {'history_enabled': False, 'cleanup_enabled': True})
        final = next(v for k, v in events.items if k == 'final')
        assert final['text'] == '语音。语音。'
        assert final['cleanup_failed'] is True
    asyncio.run(run())


def test_one_failed_accuracy_segment_does_not_skip_later_segments(monkeypatch):
    calls, temporary = install_fakes(monkeypatch)
    def transcribe(*args):
        calls.append(True)
        if len(calls) == 1: raise RuntimeError('first chunk failed')
        return '后句修正。'
    monkeypatch.setattr(asr.models, 'transcribe', transcribe)
    async def run():
        ws, events = Socket(), Events()
        await utterance(ws); await utterance(ws)
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws, events, {'two_pass':True}, {'history_enabled':False})
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。后句修正。'
        assert final['refinement_failures']==1 and len(calls)==2
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_token_limited_second_pass_cannot_replace_the_complete_live_transcript(monkeypatch):
    import sys
    from types import SimpleNamespace
    from voicedock.models import Models
    model = Models()
    monkeypatch.setattr(model, 'load', lambda *args: None)
    model.loaded[model.active_asr] = object()
    monkeypatch.setitem(sys.modules, 'mlx_qwen3_asr', SimpleNamespace(
        transcribe=lambda *args, **kwargs: SimpleNamespace(text='只有开头',truncated=True)))
    with pytest.raises(ValueError, match='未完整结束'):
        model.transcribe(np.zeros(16000, dtype='float32'))


def test_refinement_time_budget_preserves_the_complete_paragraph(monkeypatch):
    from voicedock.asr_language import DecodeBudgetExceeded
    calls, temporary=install_fakes(monkeypatch)
    def limited(*args):
        calls.append(True)
        raise DecodeBudgetExceeded()
    monkeypatch.setattr(asr.models,'transcribe',limited)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await utterance(ws)
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True},{'history_enabled':False})
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。语音。'
        assert final['refinement_budget_exhausted'] and final['refinement_failures']==0
        assert len(calls)==1 and all(f.closed for f in temporary)
    asyncio.run(run())


def test_explicit_complete_review_preserves_the_original_unlimited_second_pass(monkeypatch):
    install_fakes(monkeypatch)
    deadlines=[]
    def complete(audio, context, deadline, cancelled):
        deadlines.append(deadline)
        return '完整复核。'
    monkeypatch.setattr(asr.models,'transcribe',complete)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await utterance(ws)
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True,'bounded_refinement':False},{'history_enabled':False})
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='完整复核。完整复核。'
        assert deadlines==[None,None] and not final['refinement_budget_exhausted']
    asyncio.run(run())


def test_invalid_refinement_option_is_rejected_before_receiving_audio():
    async def run():
        with pytest.raises(ValueError, match='bounded_refinement'):
            await asr.session(Socket(),Events(),{'bounded_refinement':'false'},{'history_enabled':False})
    asyncio.run(run())


def test_invalid_context_does_not_leave_a_websocket_receiver_waiting(monkeypatch):
    install_fakes(monkeypatch)
    async def run():
        ws, events = Socket(), Events()
        before = asyncio.all_tasks()
        with pytest.raises(ValueError, match='context'):
            await asr.session(ws, events, {'context': []}, {'history_enabled': False})
        await asyncio.sleep(0)
        leaked = asyncio.all_tasks() - before
        try:
            assert not leaked
        finally:
            for task in leaked: task.cancel()
            await asyncio.gather(*leaked, return_exceptions=True)
    asyncio.run(run())


def test_prepare_never_downloads_missing_models(monkeypatch):
    monkeypatch.setattr(asr.models, 'catalog', lambda: [{'id': asr.models.active_asr, 'state': 'missing'}])
    monkeypatch.setattr(asr.models, 'load', lambda mid: pytest.fail('Missing weights must never be downloaded'))
    assert asr.prepare() == {'prepared': False, 'reason': 'model_not_installed'}


def test_long_uninterrupted_speech_uses_internal_rolling_decoder(monkeypatch):
    install_fakes(monkeypatch)
    created = []
    class CountedDecoder(Decoder):
        def __init__(self, context): created.append(True)
    monkeypatch.setattr(asr, 'Decoder', CountedDecoder)
    async def run():
        ws, events = Socket(), Events()
        packet = (np.ones(16000) * 4000).astype('<i2').tobytes()
        for _ in range(65): await ws.queue.put({'bytes': packet})
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asyncio.wait_for(asr.session(ws, events, {'two_pass': False}, {'history_enabled': False}), 3)
        assert len(created) == 1, 'Long speech must not restart ASR at the old 28 s boundaries'
        final = next(v for k, v in events.items if k == 'final')
        assert len(final['cache_metrics']) == 1
    asyncio.run(run())


@pytest.mark.parametrize('pressure',[False,True])
def test_long_decode_pacing_preserves_partial_batches_and_fast_session_start(monkeypatch,pressure):
    import sys
    from types import SimpleNamespace
    monkeypatch.setattr(asr.correction_worker,'memory_pressure',pressure)
    monkeypatch.setattr(asr.correction_worker,'memory_budget_limited',False)
    monkeypatch.setattr(asr.correction_worker,'latency_limited',False)
    monkeypatch.setattr(asr.correction_worker,'cooldown_until',0)
    decoded = []
    def initialize(**kwargs):
        return SimpleNamespace(chunk_id=0, chunk_size_samples=5120,
                               buffered=0, text='', stable_text='', unfixed_token_num=2)
    def feed(audio, state, model):
        state.buffered += len(audio)
        while state.buffered >= state.chunk_size_samples:
            state.buffered -= state.chunk_size_samples
            state.chunk_id += 1
            decoded.append(state.chunk_size_samples)
        return state
    monkeypatch.setitem(sys.modules, 'mlx_qwen3_asr.streaming',
                        SimpleNamespace(init_streaming=initialize, feed_audio=feed))
    monkeypatch.setattr(asr.models, 'load', lambda mid: None)
    monkeypatch.setitem(asr.models.paths, asr.models.active_asr, 'cached-test-model')
    monkeypatch.setitem(asr.models.loaded, asr.models.active_asr, object())
    decoder = asr.Decoder({})
    for _ in range(13): decoder.feed(np.zeros(5120, dtype=np.float32))
    fast = 1 if pressure else 8
    assert decoded[:fast] == [5120] * fast
    assert decoded[fast:] == [10240] * (6 if pressure else 2)
    assert sum(decoded) + decoder.state.buffered == 13 * 5120
    assert decoder.state.buffered == (0 if pressure else 5120), 'Finalization must still receive every pending sample'
    assert asr.Decoder({}).state.chunk_size_samples == 5120, 'New utterances retain fast first words'



def test_later_phrase_corrects_earlier_segment_without_blocking_live_asr(monkeypatch):
    import json
    from voicedock import context_correction
    calls, temporary = install_fakes(monkeypatch)
    created = []
    class ContextDecoder:
        def __init__(self, context):
            self.index=len(created);created.append(self)
        def enable_contextual_revision(self):pass
        def feed(self,audio):
            return ('测试 classfication 一词的识别。' if self.index==0 else '后面明确给出 classification 这个英文单词。'), ''
        def finish(self):return self.feed(None)[0],{}
    monkeypatch.setattr(asr,'Decoder',ContextDecoder)
    monkeypatch.setattr(context_correction,'cached_model_available',lambda:True)
    async def propose(*args,**kwargs):
        return json.dumps({'edits':[{'before':'classfication','after':'classification'}]})
    async def prepared(): return True
    monkeypatch.setattr(context_correction.worker,'prepare',prepared)
    monkeypatch.setattr(context_correction.worker,'request',propose)
    class ContextEvents(Events):
        def __init__(self):super().__init__();self.corrected=asyncio.Event()
        async def send(self,kind,**values):
            await super().send(kind,**values)
            if kind=='partial' and values.get('contextual_review') and '测试 classification' in values['text']:
                self.corrected.set()
    async def run():
        ws,events=Socket(),ContextEvents()
        task=asyncio.create_task(asr.session(ws,events,{'two_pass':False,'contextual_revision':True},{'history_enabled':False}))
        speech=(np.ones(38400)*4000).astype('<i2').tobytes()
        for _ in range(2):
            for i in range(0,len(speech),640):await ws.queue.put({'bytes':speech[i:i+640]})
            await ws.queue.put({'bytes':bytes(19200)})
        await asyncio.wait_for(events.corrected.wait(),2)
        assert not task.done(), 'Earlier word must be corrected before release'
        assert len(created)==2, 'Fast acoustic endpoint segmentation remains intact'
        assert not calls
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asyncio.wait_for(task,2)
        assert '测试 classification' in next(v for k,v in events.items if k=='final')['text']
        assert all(f.closed for f in temporary)
    asyncio.run(run())


def test_conversation_endpoint_is_preserved_when_context_revision_is_requested(monkeypatch):
    install_fakes(monkeypatch)
    async def run():
        ws, events = Socket(), Events()
        await utterance(ws)
        await asyncio.wait_for(asr.session(ws, events,
            {'two_pass': False, 'contextual_revision': True, 'auto_endpoint': True},
            {'history_enabled': False}), 2)
        assert next(v for k,v in events.items if k=='final')['text'] == '语音。'
    asyncio.run(run())


def test_context_layer_keeps_fast_acoustic_batching_unchanged(monkeypatch):
    import sys
    from types import SimpleNamespace
    seen=[]
    def initialize(**kwargs):
        return SimpleNamespace(chunk_id=0, chunk_size_samples=5120, unfixed_token_num=2,
            buffer=np.empty(0), text='', stable_text='', committed_text='', language='Chinese', _window_language=None)
    def feed(audio,state,model):
        state.buffer=np.concatenate([state.buffer,audio])
        while len(state.buffer)>=state.chunk_size_samples:
            seen.append(state.unfixed_token_num)
            state.buffer=state.buffer[state.chunk_size_samples:]
            state.chunk_id+=1
        return state
    monkeypatch.setitem(sys.modules,'mlx_qwen3_asr.streaming',SimpleNamespace(init_streaming=initialize,feed_audio=feed))
    monkeypatch.setattr(asr.models,'load',lambda mid:None)
    monkeypatch.setitem(asr.models.paths,asr.models.active_asr,'cached-test-model')
    monkeypatch.setitem(asr.models.loaded,asr.models.active_asr,object())
    decoder=asr.Decoder({})
    for _ in range(40):decoder.feed(np.zeros(5120))
    assert seen[:8]==[2]*8, 'Fast first words must keep the original token budget'
    assert seen==[2]*24, 'Background spelling review must not increase acoustic token rollback'
    assert decoder.state.unfixed_token_num==2
    assert decoder.state._window_language is None
    assert len(seen)==24, 'Review must reuse an ordinary batch, not decode the audio twice'


def test_foreign_second_pass_and_cleanup_never_reach_final_or_partial(monkeypatch):
    from voicedock import llm
    install_fakes(monkeypatch)
    monkeypatch.setitem(asr.models.loaded,asr.models.active_llm,object())
    monkeypatch.setattr(asr.models,'transcribe',lambda *args:'ภาษาไทย')
    async def tidy(*args):return '语音。こんにちは'
    monkeypatch.setattr(llm,'tidy',tidy)
    async def run():
        ws,events=Socket(),Events()
        await utterance(ws);await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':True},{'history_enabled':False,'cleanup_enabled':True})
        assert all('ภาษาไทย' not in v.get('text','') and 'こんにちは' not in v.get('text','') for _,v in events.items)
        final=next(v for k,v in events.items if k=='final')
        assert final['text']=='语音。'
        assert final['language_policy']['allowed']==['zh','en']
        assert final['language_policy']['rejected_updates']>=2
    asyncio.run(run())


def test_loud_non_speech_cannot_decode_or_echo_the_prompt(monkeypatch):
    install_fakes(monkeypatch)
    class NonSpeech:
        seen_speech = False
        endpoint = False
        def feed(self, audio): pass
    created = []
    class Echo:
        def __init__(self, context):
            from voicedock.models import context_hint
            created.append(True)
            self.text = context_hint(context)
        def feed(self, audio): return self.text, self.text
        def finish(self): return self.text, {}
    monkeypatch.setattr(asr, 'StreamingVAD', NonSpeech)
    monkeypatch.setattr(asr, 'Decoder', Echo)
    async def run():
        ws, events = Socket(), Events()
        noise = np.random.default_rng(19).normal(0, 300, 16000).astype('<i2').tobytes()
        await ws.queue.put({'bytes': noise})
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asr.session(ws, events, {'context': {'app': 'WeChat', 'hotwords': ['Qwen', 'MLX', 'SwiftUI', 'VoiceDock']}}, {'history_enabled': False})
        assert not created, 'RMS alone must not start speech decoding'
        assert not [v for k,v in events.items if k == 'partial' and v['text']]
        assert next(v for k,v in events.items if k == 'final')['text'] == ''
    asyncio.run(run())


def test_delayed_voice_detection_keeps_audio_from_inside_the_hold(monkeypatch):
    install_fakes(monkeypatch)
    received = []
    class DelayedVoice:
        seen_speech = False
        endpoint = False
        def feed(self, audio): self.seen_speech |= bool(np.any(audio > .2))
    class Inspect:
        def __init__(self, context): pass
        def feed(self, audio): received.append(audio.copy()); return '今天测试中文。', ''
        def finish(self): return '今天测试中文。', {}
    monkeypatch.setattr(asr, 'StreamingVAD', DelayedVoice)
    monkeypatch.setattr(asr, 'Decoder', Inspect)
    packets = [np.full(640, 300, dtype='<i2') for _ in range(3)] + [np.full(640, 9000, dtype='<i2') for _ in range(3)]
    async def run():
        ws, events = Socket(), Events()
        for p in packets: await ws.queue.put({'bytes': p.tobytes()})
        await ws.queue.put({'text': '{"type":"stop"}'})
        await asr.session(ws, events, {'two_pass': False}, {'history_enabled': False})
        np.testing.assert_array_equal(np.concatenate(received), np.concatenate(packets).astype(np.float32) / 32768)
        assert next(v for k,v in events.items if k=='final')['text']=='今天测试中文。'
    asyncio.run(run())


def test_onset_buffer_is_bounded_and_does_not_keep_whole_noise_recording(monkeypatch):
    install_fakes(monkeypatch)
    received = []
    class DelayedVoice:
        seen_speech = False
        endpoint = False
        def feed(self, audio): self.seen_speech |= bool(np.any(audio > .2))
    class Inspect:
        def __init__(self, context): pass
        def feed(self, audio): received.append(audio.copy()); return '中文。', ''
        def finish(self): return '中文。', {}
    monkeypatch.setattr(asr, 'StreamingVAD', DelayedVoice)
    monkeypatch.setattr(asr, 'Decoder', Inspect)
    async def run():
        ws, events = Socket(), Events()
        for _ in range(100): await ws.queue.put({'bytes':np.full(640,300,dtype='<i2').tobytes()})
        for _ in range(3): await ws.queue.put({'bytes':np.full(640,9000,dtype='<i2').tobytes()})
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':False},{'history_enabled':False})
        assert sum(len(x) for x in received)==asr.VOICE_ONSET_PREROLL_SAMPLES+3*640
    asyncio.run(run())


def test_actually_spoken_technical_words_are_not_a_keyword_blacklist(monkeypatch):
    install_fakes(monkeypatch)
    spoken='Qwen MLX SwiftUI VoiceDock WeChat'
    monkeypatch.setattr(Decoder,'feed',lambda self,a:(spoken,spoken))
    monkeypatch.setattr(Decoder,'finish',lambda self:(spoken,{}))
    async def run():
        ws, events=Socket(),Events()
        await ws.queue.put({'bytes':np.full(16000,9000,dtype='<i2').tobytes()})
        await ws.queue.put({'text':'{"type":"stop"}'})
        await asr.session(ws,events,{'two_pass':False},{'history_enabled':False})
        assert next(v for k,v in events.items if k=='final')['text']==spoken
    asyncio.run(run())
