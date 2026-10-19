"""Offline, bounded memory/streaming probe. Never touches an editor or microphone.

Run using the bundled Runtime/PythonPackages and --module-root pointing to the
engine under test. Memory is opt-in, capped at 4 GiB, and released on exit.
"""
import argparse
import asyncio
import ctypes
import json
import mmap
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--module-root', type=Path, required=True)
parser.add_argument('--cache-root', type=Path, required=True)
parser.add_argument('--fixture', type=Path)
parser.add_argument('--rapid-fixtures', type=Path, nargs='*', default=[])
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--control', type=Path, required=True)
parser.add_argument('--balloon-mb', type=int, default=0)
parser.add_argument('--reserve-mb', type=int, default=2048)
parser.add_argument('--long-repeats', type=int, default=3)
parser.add_argument('--baseline-long', action='store_true')
parser.add_argument('--hold-seconds', type=int, default=0)
args = parser.parse_args()
for name in ['module_root', 'cache_root', 'fixture', 'output', 'control']:
    value = getattr(args, name)
    if value is not None: setattr(args, name, value.resolve())
args.rapid_fixtures = [path.resolve() for path in args.rapid_fixtures]
if not 0 <= args.balloon_mb <= 4096 or args.reserve_mb < 2048 or not 0 <= args.hold_seconds <= 120:
    parser.error('Use at most 4096 MiB, reserve at least 2048 MiB, hold at most 120 seconds')
if not args.hold_seconds and not args.fixture:
    parser.error('--fixture is required for replay')
args.output.parent.mkdir(parents=True, exist_ok=True)
data_root = args.output.parent / (args.output.stem + '-runtime')
data_root.mkdir(exist_ok=True)
models_link = data_root / 'models'
if not models_link.exists():
    models_link.symlink_to(args.cache_root.resolve(), target_is_directory=True)
os.environ.update(VOICEDOCK_DATA=str(data_root), HF_HOME=str(args.cache_root/'huggingface'),
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')
sys.path.insert(0, str(args.module_root))
from voicedock.memory_usage import available_memory_mb, process_memory, mlx_memory, configure_cache
from voicedock.context_worker_client import worker
from voicedock import asr, scheduling
import numpy as np
import soundfile as sf
probe_stop = None

MIB = 1048576
lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]


def pressure_level():
    # The sysctl converts internal levels to dispatch flags: 1/2/4.
    value, size = ctypes.c_uint32(), ctypes.c_size_t(4)
    if lib.sysctlbyname(b'kern.memorystatus_vm_pressure_level', ctypes.byref(value), ctypes.byref(size), None, 0):
        return None
    return value.value


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
    temporary.replace(path)


def normal(text):
    return re.sub(r'[\W_]+', '', text).lower()


class Balloon:
    def __init__(self):
        self.blocks = []
        self.peak_mb = 0
        self.safety_releases = 0
        self.enabled = True
        self.lock = threading.Lock()

    @property
    def mb(self):
        return len(self.blocks) * 32

    def _release(self):
        while self.blocks:
            self.blocks.pop().close()

    def release(self):
        with self.lock:
            self.enabled = False
            self._release()

    def adjust(self):
        with self.lock:
            self._adjust()

    def _adjust(self):
        if not self.enabled:
            return
        available, level = available_memory_mb(), pressure_level()
        if level == 4 or (available is not None and available < 1536):
            self.enabled = False; self._release(); self.safety_releases += 1
            return
        if available is None:
            return  # No reliable safety budget: do not allocate.
        if available < args.reserve_mb and self.blocks:
            self.blocks.pop().close()
        elif available > args.reserve_mb + 128 and self.mb + 32 <= args.balloon_mb:
            block = mmap.mmap(-1, 32*MIB)
            try:
                block[:] = os.urandom(32*MIB)  # Avoid a compressible zero balloon.
            except BaseException:
                block.close(); raise
            self.blocks.append(block); self.peak_mb = max(self.peak_mb, self.mb)


class Socket:
    def __init__(self): self.queue = asyncio.Queue()
    async def receive(self): return await self.queue.get()


class Events:
    def __init__(self): self.items = []
    async def send(self, kind, **values): self.items.append((time.monotonic(), kind, values))


def audio_file(path):
    audio, rate = sf.read(path, dtype='float32')
    if rate != 16000 or audio.ndim != 1:
        raise ValueError('Fixtures must be mono 16 kHz')
    return audio


async def replay(audio, name):
    socket, events = Socket(), Events()
    pcm = (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()
    began = time.monotonic()
    async def feed():
        for offset in range(0, len(pcm), 640):
            if probe_stop and probe_stop.is_set():
                await socket.queue.put({'text':'{"type":"cancel"}'}); return
            await asyncio.sleep(max(0, began + offset/32000 - time.monotonic()))
            await socket.queue.put({'bytes':pcm[offset:offset+640]})
        await asyncio.sleep(max(0, began + len(audio)/16000 - time.monotonic()))
        await socket.queue.put({'text':'{"type":"stop"}'})
    producer = asyncio.create_task(feed())
    try:
        await asyncio.wait_for(asr.session(socket, events,
            dict(two_pass=True, contextual_revision=True, context={'hotwords':['VoiceDock']}),
            dict(history_enabled=False, cleanup_enabled=False)), len(audio)/16000 + 20)
        await producer
    finally:
        producer.cancel(); await asyncio.gather(producer, return_exceptions=True)
    partials = [(t, d) for t, k, d in events.items if k == 'partial' and d.get('text')]
    end, final = next((t, d) for t, k, d in events.items if k == 'final')
    result = dict(name=name, audio_seconds=len(audio)/16000, first_partial_ms=(partials[0][0]-began)*1000 if partials else None,
        max_partial_gap_ms=max((b[0]-a[0] for a,b in zip(partials,partials[1:])), default=0)*1000,
        stop_to_final_ms=(end-began-len(audio)/16000)*1000, updates=len(partials), final_text=final['text'],
        performance=final.get('performance'), context_review=final.get('context_review'),
        realtime_priority_active=final.get('realtime_priority_active'), refinement_skipped_for_latency=final.get('refinement_skipped_for_latency'),
        raw_text=final.get('raw_text',final['text']),
        partial_timing=[dict(at_ms=(t-began)*1000,characters=len(d['text'])) for t,d in partials],
        process_memory=process_memory(os.getpid()), mlx_memory=mlx_memory())
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


async def main():
    global probe_stop
    balloon, samples, trials = Balloon(), [], []
    began = time.monotonic()
    stopped = asyncio.Event()
    probe_stop = stopped
    loop = asyncio.get_running_loop()
    for signum in [signal.SIGINT, signal.SIGTERM]:
        loop.add_signal_handler(signum, stopped.set)
    async def monitor():
        previous_pressure = None
        while not stopped.is_set():
            if time.monotonic()-began > 210:
                raise TimeoutError('Bounded probe time limit')
            if args.balloon_mb:
                await asyncio.to_thread(balloon.adjust)
            level = pressure_level()
            if level != previous_pressure:
                if level in [2, 4]:
                    await worker.set_memory_pressure(True)
                elif level == 1 and previous_pressure in [2, 4]:
                    await worker.set_memory_pressure(False)
                previous_pressure = level
            sample = dict(epoch=time.time(), available_mb=available_memory_mb(), pressure_level=pressure_level(),
                balloon_mb=balloon.mb, reviewer_ready=worker.ready,
                reviewer_memory_mb=worker.memory_mb, realtime_limited=worker.realtime_limited)
            samples.append(sample)
            if len(samples)>600: samples.pop(0)
            if armed[0]: write_json(args.control, dict(active=True, pid=os.getpid(), **sample))
            await asyncio.sleep(.2)
    armed = [False]
    monitor_task = None
    error = None
    reviewer_warmed = False
    try:
        if not args.hold_seconds:
            await asr.compute(configure_cache)
            if pressure_level() in [2, 4]:
                await worker.set_memory_pressure(True)
            # Warm review before ASR to exercise real release of its weights.
            reviewer_warmed = await worker.prepare()
            prepared = await asr.compute(asr.prepare)
            if not prepared.get('prepared'):
                raise RuntimeError('Cached ASR model must already be installed')
            fixture = audio_file(args.fixture)
            trials.append(await replay(fixture, 'before_balloon'))
            if args.baseline_long:
                trials.append(await replay(np.concatenate([fixture]*args.long_repeats), 'before_balloon_long'))
            for index, path in enumerate(args.rapid_fixtures):
                trials.append(await replay(audio_file(path), 'before_handoff_'+str(index+1)))
        else:
            reviewer_warmed = False
        monitor_task = asyncio.create_task(monitor())
        for _ in range(160):
            if stopped.is_set(): return
            if balloon.mb >= args.balloon_mb or (available_memory_mb() or 0) <= args.reserve_mb+128:
                break
            await asyncio.sleep(.2)
        armed[0] = True
        if args.hold_seconds:
            try: await asyncio.wait_for(stopped.wait(), args.hold_seconds)
            except asyncio.TimeoutError: pass
        else:
            long_audio = np.concatenate([fixture] * args.long_repeats)
            trials.append(await replay(long_audio, 'balloon_long'))
            baseline = next((x for x in trials if x['name']=='before_balloon_long'),None)
            reference = normal(baseline['raw_text']) if baseline else normal(trials[0]['raw_text'])*args.long_repeats
            trials[-1]['matches_baseline_all_text'] = normal(trials[-1]['raw_text']) == reference
            for index, path in enumerate(args.rapid_fixtures):
                trials.append(await replay(audio_file(path), 'handoff_'+str(index+1)))
            balloon.release()
            trials.append(await replay(fixture, 'after_release'))
            await asyncio.sleep(16)  # Verify the speech-only residency grace ends.
    except BaseException as exc:
        error = repr(exc)
        raise
    finally:
        stopped.set()
        if monitor_task:
            monitor_task.cancel(); await asyncio.gather(monitor_task, return_exceptions=True)
        balloon.release()
        await worker.close()
        write_json(args.control, dict(active=False, epoch=time.time(), pid=os.getpid(), balloon_mb=0))
        result = dict(module=asr.__file__, duration_seconds=time.monotonic()-began, trials=trials, samples=samples,
            max_balloon_mb=balloon.peak_mb, safety_releases=balloon.safety_releases,
            reviewer_warmed=reviewer_warmed, all_balloon_memory_released=not balloon.blocks,
            speech_qos=scheduling.metrics(),
            speech_residency=asr.speech_memory.metrics(),
            scope='Real local model computation and bounded random memory allocation; no microphone or external editor; no system pressure injection',error=error)
        write_json(args.output, result)


async def bounded():
    await asyncio.wait_for(main(), 210)

asyncio.run(bounded())
