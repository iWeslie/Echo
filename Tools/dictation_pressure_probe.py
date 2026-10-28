"""Offline, bounded memory/streaming probe. Never touches an editor or microphone.

Run using the bundled Runtime/PythonPackages and --module-root pointing to the
engine under test. Memory is opt-in, capped at 4 GiB, and released on exit.
"""
import argparse
import asyncio
import json
import importlib.metadata
import mmap
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time

sys.dont_write_bytecode = True  # Also protect a signed --module-root bundle.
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
parser.add_argument('--trim-tail', action='store_true')
parser.add_argument('--word-alignment', type=Path)
args = parser.parse_args()
for name in ['module_root', 'cache_root', 'fixture', 'output', 'control', 'word_alignment']:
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
from voicedock.memory_usage import available_memory_mb, process_memory, mlx_memory, configure_cache, system_memory_pressure_level
from voicedock.context_worker_client import worker
from voicedock import asr, scheduling
import numpy as np
import soundfile as sf
import hashlib
from asr_continuous_acceptance import word_latency, errors
probe_stop = None
alignments = json.loads(args.word_alignment.read_text())['fixtures'] if args.word_alignment else {}

MIB = 1048576
# Use the production read path; no simulated pressure notifications.
pressure_level = system_memory_pressure_level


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
    if args.trim_tail:
        voiced=np.flatnonzero(abs(audio)>.008)
        if len(voiced): audio=audio[:min(len(audio),int(voiced[-1])+161)]
    return audio


def alignment_for(audio):
    digest=hashlib.sha256(audio.tobytes()).hexdigest()
    return next((a for a in alignments.values() if a['pcm_float_sha256']==digest),None)


async def replay(audio, name, alignment=None, repeats=1):
    socket, events = Socket(), Events()
    pcm = (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()
    began = time.monotonic()
    stopped = None
    async def feed():
        nonlocal stopped
        for offset in range(0, len(pcm), 640):
            if probe_stop and probe_stop.is_set():
                await socket.queue.put({'text':'{"type":"cancel"}'}); return
            await asyncio.sleep(max(0, began + offset/32000 - time.monotonic()))
            await socket.queue.put({'bytes':pcm[offset:offset+640]})
        await asyncio.sleep(max(0, began + len(audio)/16000 - time.monotonic()))
        stopped=time.monotonic()
        await socket.queue.put({'text':'{"type":"stop"}'})
    producer = asyncio.create_task(feed())
    try:
        await asyncio.wait_for(asr.session(socket, events,
            dict(two_pass=True, contextual_revision=True, diagnostics_progress=True, context={'hotwords':['VoiceDock']}),
            dict(history_enabled=False, cleanup_enabled=False)), len(audio)/16000 + 20)
        await producer
    finally:
        producer.cancel(); await asyncio.gather(producer, return_exceptions=True)
    partials = [(t, d) for t, k, d in events.items if k == 'partial' and d.get('text')]
    end, final = next((t, d) for t, k, d in events.items if k == 'final')
    result = dict(name=name, audio_seconds=len(audio)/16000, first_partial_ms=(partials[0][0]-began)*1000 if partials else None,
        max_partial_gap_ms=max((b[0]-a[0] for a,b in zip(partials,partials[1:])), default=0)*1000,
        stop_to_final_ms=(end-stopped)*1000, final_at_ms=(end-began)*1000,
        updates=len(partials), final_text=final['text'], text=final['text'],
        performance=final.get('performance'), context_review=final.get('context_review'),
        realtime_priority_active=final.get('realtime_priority_active'), refinement_skipped_for_latency=final.get('refinement_skipped_for_latency'),
        raw_text=final.get('raw_text',final['text']),
        partial_timing=[dict(at_ms=(t-began)*1000,characters=len(d['text']),text=d['text']) for t,d in partials],
        cache_metrics=final.get('cache_metrics'),
        process_memory=process_memory(os.getpid()), mlx_memory=mlx_memory())
    gaps=[(b[0]-a[0])*1000 for a,b in zip(partials,partials[1:])]
    result['p95_text_gap_ms']=float(np.percentile(gaps,95)) if gaps else 0
    if alignment:
        result['reference']=alignment['reference']*repeats
        result['token_errors']=errors(result['reference'],result['text'])
        result['word_latency']=word_latency(result,alignment,repeats)
        result['hypothesis_latency']=word_latency(result,alignment,repeats,correct_only=False)
    compact={k:v for k,v in result.items() if k not in ['partial_timing','word_latency','hypothesis_latency','text','raw_text','final_text','reference','cache_metrics']}
    for key in ['word_latency','hypothesis_latency']:
        if key in result:compact[key]={k:v for k,v in result[key].items() if k!='words'}
    print(json.dumps(compact, ensure_ascii=False), flush=True)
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
        while not stopped.is_set():
            if time.monotonic()-began > 270:
                raise TimeoutError('Bounded probe time limit')
            if args.balloon_mb:
                await asyncio.to_thread(balloon.adjust)
            worker.check_memory_budget()
            sample = dict(epoch=time.time(), available_mb=available_memory_mb(), pressure_level=pressure_level(),
                balloon_mb=balloon.mb, reviewer_ready=worker.ready,
                reviewer_memory_mb=worker.memory_mb, realtime_limited=worker.realtime_limited,
                native_pressure_notified=worker.memory_pressure, polled_pressure_limited=worker.system_pressure_limited)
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
            # Warm review before ASR to exercise real release of its weights.
            reviewer_warmed = await worker.prepare()
            prepared = await asr.compute(asr.prepare)
            if not prepared.get('prepared'):
                raise RuntimeError('Cached ASR model must already be installed')
            fixture = audio_file(args.fixture)
            alignment=alignment_for(fixture)
            if args.word_alignment and alignment is None:raise ValueError('Fixture does not match labelled alignment PCM')
            trials.append(await replay(fixture, 'before_balloon',alignment))
            if args.baseline_long:
                trials.append(await replay(np.concatenate([fixture]*args.long_repeats), 'before_balloon_long',alignment,args.long_repeats))
            for index, path in enumerate(args.rapid_fixtures):
                sample=audio_file(path)
                trials.append(await replay(sample, 'before_handoff_'+str(index+1),alignment_for(sample)))
        else:
            reviewer_warmed = False
        monitor_task = asyncio.create_task(monitor())
        for _ in range(300):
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
            trials.append(await replay(long_audio, 'balloon_long',alignment,args.long_repeats))
            baseline = next((x for x in trials if x['name']=='before_balloon_long'),None)
            reference = normal(baseline['raw_text']) if baseline else normal(trials[0]['raw_text'])*args.long_repeats
            trials[-1]['matches_baseline_all_text'] = normal(trials[-1]['raw_text']) == reference
            for index, path in enumerate(args.rapid_fixtures):
                sample=audio_file(path)
                trials.append(await replay(sample, 'handoff_'+str(index+1),alignment_for(sample)))
            balloon.release()
            trials.append(await replay(fixture, 'after_release',alignment))
            if args.word_alignment:
                for trial in trials:
                    assert trial['stop_to_final_ms']<=1000, ('release_tail',trial['name'])
                    assert trial['p95_text_gap_ms']<=800, ('continuous_updates',trial['name'])
                    assert trial['hypothesis_latency']['last20_max_ms']<=1000, ('late_utterance_latency',trial['name'])
                if baseline:
                    assert trials[-len(args.rapid_fixtures)-2]['token_errors']<=baseline['token_errors'], 'Memory load reduced final accuracy'
            await asyncio.sleep(scheduling.SPEECH_RESIDENCY_IDLE_SECONDS + 1)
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
        result = dict(compute_runtime={name:importlib.metadata.version(name) for name in ['mlx','mlx-metal']},
            residency_refresh_interval_ms=os.getenv('MLX_METAL_RESIDENCY_REFRESH_INTERVAL_MS'),
            metal_submission={name:os.getenv(name) for name in ['MLX_MAX_OPS_PER_BUFFER','MLX_MAX_MB_PER_BUFFER']},
            module=asr.__file__, parent_pid=os.getppid(), duration_seconds=time.monotonic()-began, trials=trials, samples=samples,
            max_balloon_mb=balloon.peak_mb, safety_releases=balloon.safety_releases,
            reviewer_warmed=reviewer_warmed, all_balloon_memory_released=not balloon.blocks,
            speech_qos=scheduling.metrics(),
            speech_residency=asr.speech_memory.metrics(),
            source_sha256={name:hashlib.sha256((args.module_root/'voicedock'/name).read_bytes()).hexdigest() for name in ['asr.py','asr_acceleration.py','asr_language.py','scheduling.py','context_worker_client.py']},
            scope='Real local model computation and bounded random memory allocation; no microphone or external editor; no system pressure injection',error=error)
        write_json(args.output, result)


async def bounded():
    await asyncio.wait_for(main(), 270)

asyncio.run(bounded())
