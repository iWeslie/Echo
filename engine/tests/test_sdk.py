"""Public SDK imports and local frame negotiation must work without any service."""
import importlib.util
from pathlib import Path
import pytest


def load_client():
    path = Path(__file__).resolve().parents[2] / 'sdk/python/voicedock_client/__init__.py'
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
