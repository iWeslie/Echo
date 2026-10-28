"""Authenticated native Mac playback relay. Robot callers never receive admin access."""
import asyncio
import contextlib
import json
import time
from . import store


class MacPlayback:
    def __init__(self):
        self.queue = None
        self.active = None

    def emit(self, value):
        if self.queue is None:
            raise RuntimeError('请打开 VoiceDock，才能在 Mac 上播放；也可以选择机器人端播放')
        try: self.queue.put_nowait(value)
        except asyncio.QueueFull: raise RuntimeError('Mac 播放队列繁忙，已停止本次任务')

    async def attach(self, ws):
        if self.queue is not None:
            raise RuntimeError('本地播放器已经连接')
        self.queue = queue = asyncio.Queue(maxsize=32)
        async def writer():
            while True:
                value = await queue.get()
                if isinstance(value, bytes): await ws.send_bytes(value)
                else: await ws.send_json(value)
        output = asyncio.create_task(writer())
        try:
            await ws.send_json(dict(type='ready',sample_rate=24000))
            while True:
                value = await ws.receive_json()
                session = self.active
                if session is None or value.get('id') != session.id: continue
                kind = value.get('type')
                if kind == 'accepted' and not session.accepted.done(): session.accepted.set_result(True)
                elif kind in ['rejected','cancel']:
                    session.cancelled.set()
                    if not session.accepted.done(): session.accepted.set_result(False)
                    if not session.finished.done(): session.finished.set_result(False)
                elif kind in ['playback_started','playback_finished']:
                    record_playback(value)
                    if kind == 'playback_finished' and not session.finished.done(): session.finished.set_result(True)
        finally:
            self.queue = None
            if self.active:
                self.active.cancelled.set()
                for future in [self.active.accepted,self.active.finished]:
                    if not future.done(): future.set_result(False)
            output.cancel()
            await asyncio.gather(output,return_exceptions=True)


def record_playback(value):
    turn = str(value.get('turn_id',''))
    if not turn: return
    received = time.monotonic()*1000
    actual = float(value.get('client_mono_ms',received))
    shared = value.get('clock') == 'mac_uptime' and abs(actual-received)<60000
    kind = value['type']
    with store.connect() as db:
        row=db.execute('SELECT data FROM metrics WHERE id=?',(turn,)).fetchone()
        if not row: return
        record=json.loads(row[0]);record[kind]=actual if shared else received
        record['playback_clock']='mac_uptime' if shared else 'server_receipt'
        if kind=='playback_started': record['audible_response_ms']=record[kind]-record['user_end']
        db.execute('UPDATE metrics SET data=? WHERE id=?',(json.dumps(record),turn))


hub = MacPlayback()


class MacAudioSocket:
    def __init__(self, ws, mode):
        self.ws = ws
        self.mode = mode
        self.id = store.uid('playback')
        self.accepted = asyncio.get_running_loop().create_future()
        self.finished = asyncio.get_running_loop().create_future()
        self.cancelled = asyncio.Event()
        self.cancel_delivered = False
        self.audio_bytes = 0

    async def begin(self, start):
        if hub.active is not None: raise RuntimeError('Mac 正在播放另一项机器人任务')
        hub.active = self
        try:
            hub.emit(dict(type='remote_start',id=self.id,mode=self.mode,voice_id=start.get('voice_id',''),started_ms=time.monotonic()*1000))
            if not await asyncio.wait_for(asyncio.shield(self.accepted),5): raise RuntimeError('Mac 正在使用音频，请结束当前播放或对话后重试')
        except BaseException:
            if hub.active is self: hub.active=None
            raise

    async def receive(self):
        incoming=asyncio.create_task(self.ws.receive())
        interrupt=asyncio.create_task(self.cancelled.wait())
        try:
            if self.cancel_delivered: return await incoming
            done,_=await asyncio.wait([incoming,interrupt],return_when=asyncio.FIRST_COMPLETED)
            if incoming in done: return await incoming
            self.cancel_delivered=True
            return dict(type='websocket.receive',text=json.dumps(dict(type='end' if self.mode=='converse' else 'cancel')))
        finally:
            for task in [incoming,interrupt]:
                if not task.done(): task.cancel()
            await asyncio.gather(incoming,interrupt,return_exceptions=True)

    async def receive_json(self):
        value=await self.receive()
        return json.loads(value.get('text','{}'))

    async def send_bytes(self, data):
        if self.cancelled.is_set(): return
        hub.emit(data);self.audio_bytes+=len(data)

    async def prepare_event(self, kind, values):
        # Playback waits stay outside Events.lock so an acoustic barge-in is never blocked.
        if kind in ['done','turn_done']:
            if hub.queue is not None: hub.emit(dict(type='remote_event',id=self.id,event=dict(type=kind,**values)))
            if self.audio_bytes and not self.cancelled.is_set():
                completed=await asyncio.wait_for(asyncio.shield(self.finished),max(10,self.audio_bytes/48000+5))
                if not completed: return 'cancelled',values
                if hub.queue is not None: hub.emit(dict(type='remote_event',id=self.id,event=dict(type='playback_complete')))
        return kind,values

    async def send_json(self, value):
        kind=value['type']
        if kind=='ready': value=dict(value,play_on='mac')
        if kind=='user_final':
            self.finished=asyncio.get_running_loop().create_future();self.audio_bytes=0
        if kind in ['barge_in','cancelled','error'] and not self.finished.done(): self.finished.set_result(False)
        if kind in ['user_final','segment','segment_done','playback_plan','llm_delta','cancelled','barge_in','error'] and hub.queue is not None:
            hub.emit(dict(type='remote_event',id=self.id,event=value))
        await self.ws.send_json(value)

    async def end(self):
        if hub.active is self:
            with contextlib.suppress(Exception): hub.emit(dict(type='remote_end',id=self.id))
            hub.active=None
        close=getattr(self.ws,'close_codec',None)
        if close: close()
