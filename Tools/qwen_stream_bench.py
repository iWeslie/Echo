"""Silent streaming benchmark of the Qwen TTS models for the 试听 page default.

Starts one disposable source engine on the isolated Build/TestData data root, then for each
model (tts-standard, tts-light, tts-quality by default) loads it, prepares the voice and
streams the 4 fixed presets of VoiceDock/Resources/VoiceReviewScripts.json over the real
/v1/tts/stream socket, the same path the 试听 page uses. Nothing is played: packets are
timed on arrival and a simulated player measures supply gaps (underruns) at several
startup buffers. Two delivery modes:
  whole  – the full text in one message (试听 page);
  typed  – text arriving at --cps characters per second (LLM / conversation upstream).
After the engine exits, Tools/voice_metrics.py scores every sentence (CAM++ similarity to
the reference and to the 167-clip centroid, ASR error rate, pause noise floor).

  Engine/.venv/bin/python Tools/qwen_stream_bench.py --output Artifacts/qa/qwen-stream-2026-11/run1
"""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'VoiceDock/Resources/VoiceReviewScripts.json'
STATION = Path('/Users/iweslie/Documents/Him/Eilik/private/station-tts/samples/weslie2-station-167/wav44k')
RATE = 24000
BUFFERS_MS = (0, 300, 600)


class Engine:
    """A disposable source engine (Engine/.venv) on an isolated data root."""

    def __init__(self, data, log, prelude=''):
        # prelude: probe-only Python run in the disposable engine before the server starts
        # (e.g. pointing the Breeze catalog entry at a candidate checkpoint). Never used by the app.
        self.data, self.log, self.prelude = Path(data).resolve(), Path(log), prelude

    async def __aenter__(self):
        import httpx
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1',
                   VOICEDOCK_PARENT_PID=str(os.getpid()), VOICEDOCK_DATA=str(self.data),
                   HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        self.stderr = self.log.open('wb')
        self.process = await asyncio.create_subprocess_exec(
            str(ROOT / 'Engine/.venv/bin/python'),
            *(['-c', self.prelude + "\nimport runpy, sys\nsys.argv=['voicedock']\nrunpy.run_module('voicedock', run_name='__main__')"]
              if self.prelude else ['-m', 'voicedock']), env=env, cwd=ROOT / 'Engine',
            stdout=asyncio.subprocess.PIPE, stderr=self.stderr)
        hello = json.loads(await asyncio.wait_for(self.process.stdout.readline(), 120))
        self.port, token = hello['port'], hello['token']
        self.headers = {'Authorization': 'Bearer ' + token}
        self.url = f'http://127.0.0.1:{self.port}'
        self.client = httpx.AsyncClient(headers=self.headers, timeout=900)
        for _ in range(600):
            with contextlib.suppress(httpx.HTTPError, OSError):
                self.health = (await self.client.get(self.url + '/v1/health')).raise_for_status().json()
                break
            await asyncio.sleep(.1)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        if self.process.returncode is None:
            self.process.terminate()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.process.wait(), 30)
        if self.process.returncode is None:
            self.process.kill()
            await self.process.wait()
        self.stderr.close()

    async def post(self, path, **body):
        response = await self.client.post(self.url + path, json=body)
        if response.status_code >= 400:
            raise RuntimeError(f'{path}: {response.status_code} {response.text[:500]}')
        return response.json()

    async def job(self, job):
        while job.get('state') in ('running', 'queued', 'pending'):
            await asyncio.sleep(.5)
            job = (await self.client.get(self.url + f"/v1/jobs/{job['id']}")).raise_for_status().json()
        if job.get('state') == 'error':
            raise RuntimeError(job.get('message'))
        return job

    async def use_tts(self, model):
        await self.post('/v1/config', tts_model=model)
        await self.job(await self.post(f'/v1/models/{model}/load'))
        self.health = (await self.client.get(self.url + '/v1/health')).raise_for_status().json()
        if self.health.get('active_tts') != model:
            raise RuntimeError(f'active_tts is {self.health.get("active_tts")}, expected {model}')

    async def unload(self, model):
        with contextlib.suppress(Exception):
            await self.job((await self.client.post(self.url + f'/v1/models/{model}/unload')).raise_for_status().json())

    async def stream(self, voice_id, text, cps=0, breeze=None, extra=None):
        """Returns pcm bytes, [(arrival_ms, bytes)], sentence spans, events, elapsed seconds."""
        from websockets.asyncio.client import connect
        pcm, packets, starts, events = bytearray(), [], [], []
        began = time.monotonic()
        async with connect(f'ws://127.0.0.1:{self.port}/v1/tts/stream',
                           additional_headers=self.headers, max_size=8 * 1024 * 1024,
                           ping_interval=None) as ws:  # like the app's URLSession socket
            start = dict(type='start', voice_id=voice_id, sample_rate=RATE, split='sentence', speed=1.0)
            if breeze is not None:
                start['breeze'] = breeze
            start.update(extra or {})
            await ws.send(json.dumps(start))

            async def feed():
                if cps:
                    for char in text:
                        await ws.send(json.dumps(dict(type='text', delta=char)))
                        await asyncio.sleep(1 / cps)
                else:
                    await ws.send(json.dumps(dict(type='text', delta=text)))
                await ws.send(json.dumps(dict(type='end')))
            feeder = asyncio.create_task(feed())
            try:
                async for packet in ws:
                    if isinstance(packet, bytes):
                        packets.append(((time.monotonic() - began) * 1000, len(packet)))
                        pcm.extend(packet)
                        continue
                    event = json.loads(packet)
                    events.append(dict(event, at_ms=(time.monotonic() - began) * 1000))
                    if event['type'] == 'segment':
                        starts.append((event.get('text', ''), len(pcm)))
                    elif event['type'] == 'error':
                        raise RuntimeError(event.get('message'))
                    elif event['type'] in ('done', 'cancelled'):
                        break
            finally:
                feeder.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await feeder
        spans = []
        for offset, (sentence, byte) in enumerate(starts):
            end = starts[offset + 1][1] if offset + 1 < len(starts) else len(pcm)
            spans.append(dict(text=sentence, start=byte / 2 / RATE, end=end / 2 / RATE))
        return bytes(pcm), packets, spans, events, time.monotonic() - began


def supply(packets, buffer_ms):
    """Simulated player: starts buffer_ms after the first packet, plays packets back to back."""
    if not packets:
        return dict(gap_ms=None, max_gap_ms=None, gaps=None)
    clock = packets[0][0] + buffer_ms
    total = worst = 0.0
    count = 0
    for arrival, size in packets:
        if arrival > clock:
            gap = arrival - clock
            total += gap
            worst = max(worst, gap)
            count += gap > 20
            clock = arrival
        clock += size / 2 / RATE * 1000
    return dict(gap_ms=round(total, 1), max_gap_ms=round(worst, 1), gaps=count)


def write_wav(path, pcm):
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm)


async def synthesize(args):
    scripts = json.loads(SCRIPTS.read_text())
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock.memory_usage import process_memory
    report = dict(voice_id=args.voice_id, data=str(args.data.resolve()), cps=args.cps,
                  trials=args.trials, buffers_ms=BUFFERS_MS, models={})
    items = []
    async with Engine(args.data, out / 'engine-stderr.log') as engine:
        listed = {v['id']: v for v in (await engine.client.get(engine.url + '/v1/voices')).raise_for_status().json()}
        configs = [(c.split('@')[0], c.split('@')[1] if '@' in c else args.voice_id) for c in args.models]
        first = listed[configs[0][1]]
        report['reference'] = str(args.data.resolve() / 'voices' / first['id'] / first['references'][0]['audio'])
        # Models are interleaved per preset (order rotated every round) so thermal drift on a
        # fanless Mac and background load affect every model alike.
        active = None

        async def switch(config):
            nonlocal active
            model, voice_id = config
            key = f'{model}@{voice_id}' if voice_id != args.voice_id else model
            if active == config:
                return key, listed[voice_id]
            voice = listed[voice_id]
            began = time.monotonic()
            if not active or active[0] != model:
                if active:
                    await engine.unload(active[0])
                await engine.use_tts(model)
            load_s = time.monotonic() - began
            began = time.monotonic()
            await engine.post('/v1/tts/prepare', voice_id=voice['id'], preview_text=scripts[0]['sentences'][0])
            entry = report['models'].setdefault(key, dict(
                adapter=(voice.get('fine_tune') or {}).get('base_model') == model, loads=[], cases=[]))
            entry['loads'].append(dict(load_s=round(load_s, 2), prepare_s=round(time.monotonic() - began, 2)))
            entry['load_s'], entry['prepare_s'] = entry['loads'][0]['load_s'], entry['loads'][0]['prepare_s']
            entry['memory_after_prepare_mb'] = process_memory(engine.process.pid)
            active = config
            return key, voice

        plan = [('whole', trial) for trial in range(args.trials)] + ([('typed', 0)] if args.cps else [])
        for round_index, (mode, trial) in enumerate(plan):
            for script_index, script in enumerate(scripts):
                rotation = (round_index + script_index) % len(configs)
                for config in configs[rotation:] + configs[:rotation]:
                    model, voice = await switch(config)
                    entry = report['models'][model]
                    text = ''.join(script['sentences'])
                    name = f'{model}-{mode}{trial}-{script["id"]}'
                    try:
                        pcm, packets, spans, events, elapsed = await engine.stream(
                            voice['id'], text, cps=args.cps if mode == 'typed' else 0)
                    except Exception as error:
                        # A stream that fails (e.g. runaway generation hitting the length cap) is a
                        # dropped utterance: record it against the model and keep going.
                        entry['cases'].append(dict(name=name, mode=mode, trial=trial, preset=script['id'],
                                                   failed=str(error), errors=[str(error)]))
                        print(json.dumps(dict(name=name, failed=str(error)), ensure_ascii=False), flush=True)
                        continue
                    write_wav(out / f'{name}.wav', pcm)
                    duration = len(pcm) / 2 / RATE
                    case = dict(name=name, mode=mode, trial=trial, preset=script['id'], duration_s=round(duration, 2),
                                elapsed_s=round(elapsed, 2), rtf=round(elapsed / duration, 3) if duration else None,
                                first_packet_ms=round(packets[0][0], 1) if packets else None,
                                packets=len(packets), sentences=len(spans), expected=len(script['sentences']),
                                errors=[e for e in events if e['type'] == 'error'],
                                supply={str(b): supply(packets, b) for b in BUFFERS_MS})
                    if mode == 'typed':
                        case['text_arrival_s'] = round(len(text) / args.cps, 2)
                    entry['cases'].append(case)
                    entry['memory_after_cases_mb'] = process_memory(engine.process.pid)
                    print(json.dumps({k: v for k, v in case.items() if k != 'errors'}, ensure_ascii=False), flush=True)
                    if mode == 'whole' and trial == 0:
                        for index, span in enumerate(spans):
                            items.append(dict(id=f'{name}#{index}', group=model, audio=str(out / f'{name}.wav'),
                                              start=span['start'], end=span['end'], text=span['text']))
                    (out / 'stream.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    spec = dict(reference=report['reference'], centroid=str(args.centroid), items=items)
    (out / 'metrics-input.json').write_text(json.dumps(spec, ensure_ascii=False, indent=2))
    return report


def summarize(out):
    report = json.loads((out / 'stream.json').read_text())
    metrics = json.loads((out / 'metrics.json').read_text())
    import statistics
    table = {}
    for model, entry in report['models'].items():
        whole = [c for c in entry['cases'] if c['mode'] == 'whole' and 'failed' not in c]
        typed = [c for c in entry['cases'] if c['mode'] == 'typed' and 'failed' not in c]
        quality = metrics['groups'].get(model, {})
        table[model] = dict(
            failed_cases=[c['name'] for c in entry['cases'] if 'failed' in c],
            load_s=entry['load_s'], prepare_s=entry['prepare_s'], adapter=entry['adapter'],
            memory_mb=entry.get('memory_after_cases_mb'),
            loads=entry.get('loads'),
            first_packet_ms_median=statistics.median(c['first_packet_ms'] for c in whole),
            first_packet_ms_max=max(c['first_packet_ms'] for c in whole),
            rtf_mean=round(statistics.mean(c['rtf'] for c in whole), 3),
            gap_ms_total={b: round(sum(c['supply'][b]['gap_ms'] for c in whole), 1) for b in map(str, BUFFERS_MS)},
            max_gap_ms={b: max(c['supply'][b]['max_gap_ms'] for c in whole) for b in map(str, BUFFERS_MS)},
            typed_gap_ms_total={b: round(sum(c['supply'][b]['gap_ms'] for c in typed), 1) for b in map(str, BUFFERS_MS)} if typed else None,
            # The splitter may cut 我？你？ into more sentences than the preset lists.
            sentences_ok=all(c['sentences'] >= c['expected'] for c in whole) and not any(c['errors'] for c in entry['cases']),
            sentence_counts=[(c['preset'], c['sentences'], c['expected']) for c in whole if c['trial'] == 0],
            **{k: quality.get(k) for k in ('sim_reference', 'sim_centroid', 'sim_centroid_min', 'cer', 'cer_without_digits',
                                           'pause_median_dbfs', 'pause_p90_dbfs', 'long_tail_segments')})
    (out / 'summary.json').write_text(json.dumps(table, ensure_ascii=False, indent=2))
    print(json.dumps(table, ensure_ascii=False, indent=2))
    return table


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--models', nargs='+', default=['tts-standard', 'tts-light', 'tts-quality'],
                        help='model or model@voice_id (default voice: --voice-id)')
    parser.add_argument('--trials', type=int, default=2)
    parser.add_argument('--cps', type=float, default=20, help='typed-mode text rate; 0 skips typed mode')
    parser.add_argument('--centroid', type=Path, default=STATION, help='wav folder or .npy of the target speaker')
    parser.add_argument('--score-only', action='store_true', help='rescore an existing --output folder')
    parser.add_argument('--summary-only', action='store_true', help='only rebuild summary.json')
    args = parser.parse_args()
    if args.summary_only:
        summarize(args.output)
        raise SystemExit
    if not args.score_only:
        asyncio.run(synthesize(args))
    subprocess.run([sys.executable, str(ROOT / 'Tools/voice_metrics.py'), '--data', str(args.data),
                    '--input', str(args.output / 'metrics-input.json'), '--output', str(args.output / 'metrics.json'),
                    '--save-centroid', str(args.output / 'centroid.npy')], check=True)
    summarize(args.output)
