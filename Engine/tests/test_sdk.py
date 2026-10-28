"""Public SDK imports and local frame negotiation must work without any service."""
import importlib.util
from pathlib import Path
import pytest


def load_client():
    path = Path(__file__).resolve().parents[2] / 'SDK/Python/voicedock_client/__init__.py'
    spec = importlib.util.spec_from_file_location('voicedock_client', path, submodule_search_locations=[str(path.parent)])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_client_defaults_and_opus_negotiation():
    client = load_client().VoiceDock
    assert client('http://127.0.0.1:1234', 'local-token').audio_format == 'pcm_s16le'
    assert client('http://127.0.0.1:1234', 'robot-token', robot=True, audio_format='opus').audio_format == 'opus'
    with pytest.raises(ValueError): client('http://localhost', 'token', audio_format='opus')
    with pytest.raises(ValueError): client('http://localhost', 'token', audio_format='aac')


def test_public_stream_forwards_breeze_controls_without_playback_or_audio_buffering():
    import asyncio
    import json
    module = load_client()
    async def run():
        sent = []
        class Socket:
            async def send(self, value): sent.append(json.loads(value))
            async def close(self): pass
            async def __aiter__(self):
                await asyncio.sleep(0)
                yield b'first-pcm'
                yield json.dumps({'type': 'done'})
        client = module.VoiceDock('http://127.0.0.1', 'test-token', 'voice')
        async def open_connection(path):
            assert path == '/v1/tts/stream'
            return Socket()
        client._open_connection = open_connection
        async def phrases(): yield '[笑] Hello.'
        chunks = [chunk async for chunk in client.stream_say(phrases(), reference_index=1,
                  speed=.9, breeze={'mode': 'direction', 'emotion': 'happy'})]
        assert chunks == [b'first-pcm']
        assert sent[0]['play_on'] == 'robot'  # Local consumer receives PCM, no Mac speaker.
        assert sent[0]['breeze'] == {'mode': 'direction', 'emotion': 'happy'}
        assert sent[0]['reference_index'] == 1 and sent[0]['speed'] == .9
        assert sent[1]['delta'] == '[笑] Hello.' and sent[2]['type'] == 'end'
    asyncio.run(run())


@pytest.mark.parametrize("sender_error",[False,True])
def test_finite_conversation_finishes_after_last_turn_without_another_event(sender_error):
    import asyncio
    import contextlib
    import json
    module=load_client()
    async def run():
        class Socket:
            def __init__(self): self.incoming=asyncio.Queue()
            async def send(self,value): pass
            async def recv(self): return await self.incoming.get()
        socket=Socket()
        for kind in ['ready','user_final','turn_done']:
            socket.incoming.put_nowait(json.dumps(dict(type=kind)))
        @contextlib.asynccontextmanager
        async def session(path): yield socket
        client=module.VoiceDock('http://127.0.0.1','test-token')
        client._session=session
        async def microphone():
            yield b"\0"*640
            await asyncio.sleep(0.03)
            if sender_error: raise ValueError('microphone disconnected')
        async def collect(): return [event async for event in client.converse(microphone())]
        if sender_error:
            with pytest.raises(ValueError,match='microphone disconnected'):
                await asyncio.wait_for(collect(),timeout=0.3)
        else:
            result=await asyncio.wait_for(collect(),timeout=0.3)
            assert result[-1]['type']=='turn_done'
    asyncio.run(run())
