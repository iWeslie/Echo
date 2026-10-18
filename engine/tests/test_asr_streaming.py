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
    def feed(self, audio): return '语音', ''
    def finish(self): return '语音。', {'chunks_processed': 1}


class VAD:
    def __init__(self): self.seen_speech = False; self.silence = 0
    def feed(self, audio):
        if np.any(audio): self.seen_speech = True; self.silence = 0
        else: self.silence += len(audio)
    @property
    def endpoint(self): return self.seen_speech and self.silence >= 9600


async def direct(fn, *args): return fn(*args)


def install_fakes(monkeypatch, fail=False):
    calls, temporary = [], []
    original = asr.tempfile.TemporaryFile
    def open_temporary(*args, **kwargs):
        f = original(*args, **kwargs); temporary.append(f); return f
    def transcribe(audio, context):
        calls.append(len(audio))
        if fail: raise RuntimeError('test refinement failure')
        return '修正。'
    monkeypatch.setattr(asr, 'Decoder', Decoder)
    monkeypatch.setattr(asr, 'StreamingVAD', VAD)
    monkeypatch.setattr(asr, 'compute', direct)
    monkeypatch.setattr(asr.models, 'transcribe', transcribe)
    monkeypatch.setattr(asr.tempfile, 'TemporaryFile', open_temporary)
    return calls, temporary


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


def test_refinement_error_closes_private_temporary_audio(monkeypatch):
    calls, temporary = install_fakes(monkeypatch, fail=True)
    async def run():
        ws, events = Socket(), Events()
        await utterance(ws)
        await ws.queue.put({'text': '{"type":"stop"}'})
        with pytest.raises(RuntimeError, match='refinement failure'):
            await asr.session(ws, events, {'two_pass': True}, {'history_enabled': False})
        assert calls
        assert all(f.closed for f in temporary)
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


def test_long_decode_pacing_preserves_partial_batches_and_fast_session_start(monkeypatch):
    import sys
    from types import SimpleNamespace
    decoded = []
    def initialize(**kwargs):
        return SimpleNamespace(chunk_id=0, chunk_size_samples=5120,
                               buffered=0, text='', stable_text='')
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
    assert decoded[:8] == [5120] * 8
    assert decoded[8:] == [10240] * 2
    assert sum(decoded) + decoder.state.buffered == 13 * 5120
    assert decoder.state.buffered == 5120, 'Finalization must still receive the pending half-batch'
    assert asr.Decoder({}).state.chunk_size_samples == 5120, 'New utterances retain fast first words'
