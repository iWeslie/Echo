"""Repeatable local ASR acceptance on explicit synthetic audio fixtures.

Replays actual PCM at realtime speed. It does not use the microphone, write to
an editor, save user speech, download weights or imply a personal accuracy rate.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Engine'))


class Socket:
    def __init__(self): self.queue = asyncio.Queue()
    async def receive(self): return await self.queue.get()


class Events:
    def __init__(self): self.items = []
    async def send(self, kind, **data): self.items.append((time.monotonic(), kind, data))


async def trial(name, audio, *, two_pass=False, contextual=False, cancel=False):
    from voicedock import asr
    from voicedock.diagnostics import resident_mb
    from voicedock.asr_language import supported
    socket, events = Socket(), Events()
    pcm = (np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes()
    began = time.monotonic()
    stopped = None

    async def produce():
        nonlocal stopped
        for offset in range(0, len(pcm), 640):
            await asyncio.sleep(max(0, began + offset / 32000 - time.monotonic()))
            await socket.queue.put({'bytes': pcm[offset:offset+640]})
        await asyncio.sleep(max(0, began + len(audio) / 16000 - time.monotonic()))
        stopped = time.monotonic()
        await socket.queue.put({'text': json.dumps({'type': 'cancel' if cancel else 'stop'})})

    producer = asyncio.create_task(produce())
    try:
        await asyncio.wait_for(asr.session(socket, events,
            {'two_pass': two_pass, 'contextual_revision': contextual,
             'context': {'hotwords': ['VoiceDock', 'classification']}},
            {'history_enabled': False, 'cleanup_enabled': False}), len(audio)/16000 + 90)
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)
    ended = time.monotonic()
    updates = [(t, d) for t, k, d in events.items if k == 'partial' and d['text']]
    final = next((d for t, k, d in events.items if k == 'final'), None)
    gaps = [(b[0]-a[0])*1000 for a, b in zip(updates, updates[1:])]
    live = [(t,d) for t,d in updates if t <= stopped]
    live_gaps = [(b[0]-a[0])*1000 for a,b in zip(live,live[1:])]
    report = dict(name=name, audio_seconds=len(audio)/16000, two_pass=two_pass,
        contextual_revision=contextual, cancel=cancel,
        first_partial_ms=(updates[0][0]-began)*1000 if updates else None,
        maximum_partial_gap_ms=max(gaps) if gaps else None,
        p95_partial_gap_ms=float(np.percentile(gaps, 95)) if gaps else None,
        maximum_live_partial_gap_ms=max(live_gaps) if live_gaps else None,
        p95_live_partial_gap_ms=float(np.percentile(live_gaps,95)) if live_gaps else None,
        stop_to_final_ms=(ended-stopped)*1000, updates=len(updates),
        language_valid=all(supported(d.get('text', '')) for t, k, d in events.items),
        final_text=final['text'] if final else None,
        performance=final.get('performance') if final else None,
        latency_ms=final.get('latency_ms') if final else None,
        refinement_failures=final.get('refinement_failures') if final else None,
        refinement_budget_exhausted=final.get('refinement_budget_exhausted') if final else None,
        context_review=final.get('context_review') if final else None,
        process_resident_mb=resident_mb(0))
    assert (final is None) == cancel, report
    assert report['language_valid'], report
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return report


async def run(args):
    from voicedock import asr
    from voicedock.context_worker_client import worker
    short, sr = sf.read(ROOT/'Artifacts/qa/reference16.wav', dtype='float32')
    mixed, rate = sf.read(ROOT/'Artifacts/qa/context-mixed16.wav', dtype='float32')
    assert sr == rate == 16000 and short.ndim == mixed.ndim == 1
    indices = np.flatnonzero(abs(short) > .001)
    short = short[max(0, indices[0]-160):min(len(short), indices[-1]+160)]
    ffmpeg = ROOT/'Build/ffmpeg-runtime/bin/ffmpeg'
    speed = subprocess.run([str(ffmpeg), '-v', 'error', '-f', 'f32le', '-ar', '16000',
        '-ac', '1', '-i', 'pipe:0', '-af', 'atempo=1.35', '-f', 'f32le', 'pipe:1'],
        input=short.astype('<f4').tobytes(), capture_output=True, check=True)
    fast = np.frombuffer(speed.stdout, dtype='<f4').copy()
    reports = []
    try:
        await asr.compute(asr.prepare)
        if args.long_only:
            reports.append(await trial('long_14_repetitions', np.tile(short,14), two_pass=True, contextual=True))
            reports.append(await trial('mixed_zh_en_with_two_pass_and_correction', mixed, two_pass=True, contextual=True))
        else:
            await run_short_trials(reports, short, mixed, fast)
        if not args.skip_long and not args.long_only:
            reports.append(await trial('long_14_repetitions', np.tile(short,14), two_pass=True, contextual=True))
        for report in reports:
            text = report['final_text']
            if report['name'] in ['silence','quiet_background']:
                assert text == '', report
            elif not report['cancel']:
                assert 'voicedock' in text.lower(), report
            if report['name'].startswith('long_'):
                report['reference_name_count'] = text.lower().count('voicedock')
                assert report['reference_name_count'] == 14, report
        result = dict(scope=__doc__.strip(), model='asr-standard', trials=reports,
                      microphone_test=False, editor_test=False, personal_accuracy_test=False)
        Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    finally:
        await worker.close()


async def run_short_trials(reports, short, mixed, fast):
    from voicedock.context_worker_client import worker
    reports.append(await trial('silence', np.zeros(16000, np.float32)))
    reports.append(await trial('quiet_background', np.random.default_rng(19).normal(0,.0004,32000).astype('float32')))
    reports.append(await trial('mixed_zh_en_with_two_pass_and_correction', mixed, two_pass=True, contextual=True))
    await worker.close()
    for i in range(3):
        reports.append(await trial('repeat_short_'+str(i+1), short, two_pass=True))
    reports.append(await trial('pitch_preserving_1.35x', fast, two_pass=True))
    reports.append(await trial('cancel_mid_speech', short[:16000], cancel=True))
    reports.append(await trial('after_cancel', short, two_pass=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(ROOT/'Artifacts/qa/asr-audit-performance.json'))
    parser.add_argument('--skip-long', action='store_true')
    parser.add_argument('--long-only', action='store_true')
    parser.add_argument('--data', default=str((Path(__file__).resolve().parents[1]/'Build/TestData')))
    args = parser.parse_args()
    os.environ.update(VOICEDOCK_DATA=args.data, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    asyncio.run(run(args))
