import asyncio
import threading
import time

from voicedock.pcm_bridge import PCMBridge


class DelayedLoop:
    def __init__(self):
        self.callbacks = []
        self.closed = False

    def is_closed(self):
        return self.closed

    def call_soon_threadsafe(self, callback, *args):
        if self.closed:
            raise RuntimeError('closed')
        self.callbacks.append((callback, args))

    def run(self):
        while self.callbacks:
            callback, args = self.callbacks.pop(0)
            callback(*args)


def test_model_owner_can_continue_before_busy_loop_acknowledges_packet():
    loop = DelayedLoop()
    bridge = PCMBridge(loop, threading.Event(), capacity=2)
    assert bridge.put(b'first')
    assert bridge.put(b'second')
    assert bridge.queue.empty()
    assert len(loop.callbacks) == 2
    # Pending callbacks count against the same bound as delivered PCM.
    assert not bridge.slots.acquire(blocking=False)
    loop.run()
    async def read():
        assert await bridge.get() == b'first'
        assert await bridge.get() == b'second'
    asyncio.run(read())


def test_full_queue_applies_backpressure_and_cancel_unblocks_owner():
    loop, cancelled = DelayedLoop(), threading.Event()
    bridge = PCMBridge(loop, cancelled, capacity=1)
    assert bridge.put(b'first')
    result = []
    thread = threading.Thread(target=lambda: result.append(bridge.put(b'second')))
    thread.start()
    time.sleep(.02)
    assert thread.is_alive()
    cancelled.set()
    thread.join(.3)
    assert not thread.is_alive() and result == [False]
    assert len(loop.callbacks) == 1


def test_closed_loop_does_not_strand_a_reserved_slot():
    loop = DelayedLoop()
    bridge = PCMBridge(loop, threading.Event(), capacity=1)
    def close(callback, *args):
        loop.closed = True
        raise RuntimeError('closed while publishing')
    loop.call_soon_threadsafe = close
    assert not bridge.put(b'first')
    assert bridge.slots.acquire(blocking=False)
    bridge.finish()


def test_full_bridge_delivers_every_packet_before_completion():
    async def trial():
        loop = asyncio.get_running_loop()
        bridge = PCMBridge(loop, threading.Event(), capacity=2)
        def produce():
            for index in range(40):
                assert bridge.put(index)
            bridge.finish()
        worker = asyncio.create_task(asyncio.to_thread(produce))
        got = []
        while (value := await bridge.get()) is not None:
            got.append(value)
            await asyncio.sleep(.001)
        await worker
        assert got == list(range(40))
        metrics = bridge.metrics()
        assert metrics['packets'] == 40 and metrics['peak_pending'] <= 2
        assert metrics['max_producer_wait_ms'] > 0
        assert all(bridge.slots.acquire(blocking=False) for _ in range(2))
    asyncio.run(trial())


def test_failure_is_ordered_after_earlier_pcm_when_loop_was_delayed():
    loop = DelayedLoop()
    bridge = PCMBridge(loop, threading.Event(), capacity=2)
    failure = ValueError('model failed')
    assert bridge.put(b'last complete packet')
    bridge.finish(failure)
    loop.run()
    async def read():
        assert await bridge.get() == b'last complete packet'
        assert await bridge.get() is failure
    asyncio.run(read())


def test_full_abandoned_bridge_publishes_one_terminal_without_a_waiting_task():
    loop = DelayedLoop()
    bridge = PCMBridge(loop, threading.Event(), capacity=2)
    assert bridge.put(b'first') and bridge.put(b'second')
    bridge.finish()
    bridge.finish()  # Cancellation and cleanup must not enqueue two terminals.
    # No asyncio loop is running here: a hidden queue.put task would fail.
    loop.run()
    assert bridge.queue.qsize() == 3
    async def read():
        assert await bridge.get() == b'first'
        assert await bridge.get() == b'second'
        assert await bridge.get() is None
    asyncio.run(read())
    assert all(bridge.slots.acquire(blocking=False) for _ in range(2))


def test_disconnected_synthesis_drains_packets_even_after_worker_completes(monkeypatch):
    import numpy as np
    import pytest
    from voicedock import server, pcm_bridge, scheduling

    bridges = []
    class TrackedBridge(PCMBridge):
        def __init__(self, *args):
            super().__init__(*args, capacity=2)
            bridges.append(self)
    monkeypatch.setattr(pcm_bridge, 'PCMBridge', TrackedBridge)
    monkeypatch.setattr(server.store, 'voice', lambda _: dict(
        id='voice_test', references=[dict(audio='unused.wav', text='reference')]))
    monkeypatch.setattr(server, '_resident_tts_call',
                        lambda function, arguments, loop: function(*arguments))
    monkeypatch.setattr(scheduling.SpeechPriority, 'run',
                        lambda self, function, arguments: function(*arguments))
    def synthesize(text, path, reference, output, cancelled, speed):
        for _ in range(40):
            output(np.zeros(1920, dtype=np.float32), 24000)
            if cancelled.is_set():
                break
        return {}
    monkeypatch.setattr(server.models, 'synthesize', synthesize)
    class Socket:
        async def send_bytes(self, packet):
            raise ConnectionError('reader disconnected')
    class Events:
        ws = Socket()
        async def send(self, kind, **values):
            pass
    async def trial():
        before = asyncio.all_tasks()
        with pytest.raises(ConnectionError):
            await server._synthesize_segment(Events(), 'text', 'voice_test', 0,
                threading.Event(), 1, 0, time.monotonic())
        for _ in range(100):
            pending = asyncio.all_tasks() - before
            if not pending:
                break
            await asyncio.sleep(.01)
        assert not pending, 'Cancellation cleanup must terminate without abandoned tasks'
        assert bridges[0].queue.empty()
        assert all(bridges[0].slots.acquire(blocking=False) for _ in range(2))
    asyncio.run(trial())
