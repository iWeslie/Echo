import asyncio
import pytest
from fastapi import WebSocketDisconnect
from voicedock import playback

class Native:
    def __init__(self,accept=True,finish=True):
        self.events=[];self.audio=[];self.incoming=asyncio.Queue();self.accept=accept;self.finish=finish
    async def send_bytes(self,data): self.audio.append(data)
    async def send_json(self,event):
        self.events.append(event)
        if event['type']=='remote_start': await self.incoming.put(dict(type='accepted' if self.accept else 'rejected',id=event['id']))
        elif self.finish and event['type']=='remote_event' and event['event']['type']=='done': await self.incoming.put(dict(type='playback_finished',id=event['id']))
    async def receive_json(self):
        value=await self.incoming.get()
        if value is None: raise WebSocketDisconnect()
        return value

class Client:
    def __init__(self): self.events=[];self.audio=[];self.incoming=asyncio.Queue()
    async def send_bytes(self,data): self.audio.append(data)
    async def send_json(self,event): self.events.append(event)
    async def receive(self): return await self.incoming.get()


def test_mac_route_requires_native_sink(monkeypatch):
    async def run():
        monkeypatch.setattr(playback,'hub',playback.MacPlayback())
        socket=playback.MacAudioSocket(Client(),'say')
        with pytest.raises(RuntimeError,match='打开 VoiceDock'): await socket.begin({})
        assert playback.hub.active is None
    asyncio.run(run())


def test_audio_routes_to_native_and_waits_for_finished_callback(monkeypatch):
    async def run():
        monkeypatch.setattr(playback,'hub',playback.MacPlayback())
        native,client=Native(),Client()
        attached=asyncio.create_task(playback.hub.attach(native))
        await asyncio.sleep(0)
        socket=playback.MacAudioSocket(client,'say')
        try:
            await socket.begin({})
            await socket.send_json(dict(type='ready'))
            await socket.send_json(dict(type='playback_plan', startup_buffer_ms=3000))
            await socket.send_bytes(b'\0'*960)
            from voicedock.server import Events
            await Events(socket).send('done')
            assert native.audio==[b'\0'*960] and client.audio==[]
            assert client.events[0]['play_on']=='mac' and client.events[-1]['type']=='done'
            assert any(event.get('event', {}).get('type') == 'playback_plan'
                       and event['event']['startup_buffer_ms'] == 3000 for event in native.events)
            await socket.end()
        finally:
            attached.cancel();await asyncio.gather(attached,return_exceptions=True)
    asyncio.run(run())


def test_busy_native_rejects_before_inference(monkeypatch):
    async def run():
        monkeypatch.setattr(playback,'hub',playback.MacPlayback())
        native=Native(accept=False)
        attached=asyncio.create_task(playback.hub.attach(native));await asyncio.sleep(0)
        try:
            with pytest.raises(RuntimeError,match='正在使用音频'): await playback.MacAudioSocket(Client(),'say').begin({})
            assert playback.hub.active is None
        finally:
            attached.cancel();await asyncio.gather(attached,return_exceptions=True)
    asyncio.run(run())


def test_barge_in_is_not_blocked_by_native_playback_completion(monkeypatch):
    async def run():
        from voicedock.server import Events
        monkeypatch.setattr(playback,'hub',playback.MacPlayback())
        native,client=Native(finish=False),Client()
        attached=asyncio.create_task(playback.hub.attach(native));await asyncio.sleep(0)
        socket=playback.MacAudioSocket(client,'converse')
        try:
            await socket.begin({});await socket.send_bytes(b'\0'*960)
            events=Events(socket)
            waiting=asyncio.create_task(events.send('done'))
            await asyncio.sleep(0)
            await asyncio.wait_for(events.send('barge_in'),0.2)
            await asyncio.wait_for(waiting,0.2)
            assert [event['type'] for event in client.events]==['barge_in','cancelled']
            await socket.end()
        finally:
            attached.cancel();await asyncio.gather(attached,return_exceptions=True)
    asyncio.run(run())
