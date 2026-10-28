"""Real candidate PCM through the bounded production bridge and a busy loop.

No GUI/speaker-output claim: writes the transported packets for content checks.
Intentionally stall only this isolated event loop, never the app's UI thread.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
from tts_batch_probe import probe


def verify_transport(folder, cancelled):
    import numpy as np
    import soundfile as sf
    actual, rate = sf.read(folder / 'transported.wav', dtype='int16')
    assert rate == 24000
    expected = np.concatenate([sf.read(folder / f'batch-{b}.wav', dtype='int16')[0] for b in range(2)])
    assert len(actual) <= len(expected)
    error = int(np.max(np.abs(actual.astype(np.int32)-expected[:len(actual)].astype(np.int32)), initial=0))
    assert error <= 2  # WAV scaling versus network PCM rounding, not speech loss.
    if not cancelled:
        assert len(actual) == len(expected)
    return dict(expected_samples=len(expected), transported_samples=len(actual),
        complete_samples=len(actual)==len(expected), max_pcm16_error=error)


async def run(args):
    import numpy as np
    import soundfile as sf
    from voicedock.pcm_bridge import PCMBridge
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    cancelled = args.cancelled = threading.Event()
    loop = asyncio.get_running_loop()
    bridge = PCMBridge(loop, cancelled)
    arrivals, chunks, gaps = [], [], []
    endpoint = None
    def output(lane, wave, rate):
        pcm = (np.clip(wave, -1, 1)*32767).astype('<i2').tobytes()
        bridge.put((lane, pcm, rate, time.monotonic()))
    args.packet_output = output
    def worker():
        residency = SpeechResidency()
        residency.acquire(6144)
        error = None
        try:
            with ProcessActivity():
                SpeechPriority(live_quality=0x21).run(probe, (args,))
        except BaseException as failure:
            error = failure
        finally:
            generation = residency.release()
            if generation is not None:
                residency.restore_if_idle(generation)
            bridge.finish(error)
    async def stall():
        while True:
            await asyncio.sleep(.08)
            time.sleep(args.loop_stall_ms/1000)
    task = loop.run_in_executor(None, worker)
    staller = asyncio.create_task(stall()) if args.loop_stall_ms else None
    try:
        while True:
            value = await bridge.get()
            if value is None:
                break
            if isinstance(value, BaseException):
                raise value
            lane, pcm, rate, produced = value
            now = time.monotonic()
            if cancelled.is_set():
                continue  # Drain every reservation through the terminal.
            if endpoint is not None:
                gaps.append(max(0, now-endpoint)*1000)
            endpoint = max(endpoint or now, now)+len(pcm)/(rate*2)
            arrivals.append(dict(lane=lane, samples=len(pcm)//2,
                dispatch_ms=(now-produced)*1000))
            chunks.append(pcm)
            if args.disconnect_after_packets and len(arrivals) >= args.disconnect_after_packets:
                cancelled.set()
        await task
    finally:
        if staller:
            staller.cancel()
            await asyncio.gather(staller, return_exceptions=True)
    samples = np.frombuffer(b''.join(chunks), dtype='<i2')
    sf.write(args.output / 'transported.wav', samples, 24000, subtype='PCM_16')
    report = dict(loop_stall_ms=args.loop_stall_ms, cancelled=cancelled.is_set(),
        packets=arrivals, samples=len(samples), max_supply_gap_ms=max(gaps, default=0),
        max_dispatch_ms=max((r['dispatch_ms'] for r in arrivals), default=0),
        ordered=[r['lane'] for r in arrivals] == sorted(r['lane'] for r in arrivals),
        bridge=bridge.metrics(), pending=bridge._pending,
        scope='Real model/ordered PCM/production bridge; not native speaker playback')
    report.update(verify_transport(args.output, cancelled.is_set()))
    (args.output / 'transport.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='packets'}), flush=True)
    assert report['ordered'] and report['pending'] == 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--loop-stall-ms', type=float, default=35)
    parser.add_argument('--disconnect-after-packets', type=int, default=0)
    args = parser.parse_args()
    args.cancel_after_packets = 0
    asyncio.run(run(args))
