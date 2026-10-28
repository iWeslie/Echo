"""Actual authenticated loopback WebSocket acceptance of the candidate route."""
import argparse
import asyncio
import contextlib
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import time
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


async def run(args):
    import httpx
    import numpy as np
    import soundfile as sf
    import uvicorn
    import websockets
    from voicedock import server, store
    from voicedock.models import models, compute
    from voicedock.tts import SpeechSplitter
    args.output.mkdir(parents=True, exist_ok=False)
    text = args.text_file.read_text().strip()
    expected = SpeechSplitter().feed(text, final=True)
    chunks = ([text[i:i+args.chunk_chars] for i in range(0, len(text), args.chunk_chars)]
              if args.interval_ms > 0 else [text])
    # Preview must not leak future words into a streamed-input benchmark.
    preview = '' if args.interval_ms > 0 else text
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    digest = hashlib.sha256(reference.read_bytes()).hexdigest()
    models.active_tts = 'tts-quality'
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0)); sock.listen(128); sock.setblocking(False)
    port = sock.getsockname()[1]
    listener = uvicorn.Server(uvicorn.Config(server.app, log_level='warning', access_log=False))
    task = asyncio.create_task(listener.serve(sockets=[sock]))
    cases = []
    lease_checks, warning_tasks = [], []
    original_send_pcm = server._send_tts_pcm
    try:
        while not listener.started:
            if task.done():
                await task
                raise RuntimeError('Local test listener failed')
            await asyncio.sleep(.01)
        headers = {'Authorization': 'Bearer '+server.TOKEN}
        async with httpx.AsyncClient(headers=headers, timeout=120) as client:
            async def notify_warning(check):
                response = await client.post(f'http://127.0.0.1:{port}/v1/system/memory-pressure', json=dict(level='warning'))
                response.raise_for_status()
                check['response'] = response.json()
                check['tts_retained'] = models.active_tts in models.loaded
                assert models.active_tts not in check['response']['released'] and check['tts_retained']
            async def send_with_expired_lease(events, pcm, rate, cancelled):
                await original_send_pcm(events, pcm, rate, cancelled)
                if not lease_checks:
                    # Test-process-only reproduction of an expired ready lease
                    # plus a concurrent request clearing the shared ASR flag.
                    # No system pressure is injected and no microphone is used.
                    check = dict(active_phrases=server._TTS_ACTIVE,
                        scope='Injected warning notification during real model/native playback; expired ready lease and cleared shared flag. Not a natural-load performance measurement.')
                    assert check['active_phrases'] > 0
                    lease_checks.append(check)
                    server._TTS_WARM_UNTIL = 0
                    server.INTERACTIVE.clear()
                    warning_tasks.append(asyncio.create_task(notify_warning(check)))
            if args.exercise_active_lease:
                server._send_tts_pcm = send_with_expired_lease
            plans = [(paired, 'paired' if paired else 'scalar', args.startup_buffer_ms)
                     for paired in {'both': (False, True), 'scalar': (False,), 'paired': (True,)}[args.modes]]
            if args.buffer_comparison:
                plans = [(False, 'unbuffered', 0), (False, 'buffered', 600),
                         (False, 'unbuffered-repeat', 0), (False, 'buffered-repeat', 600)]
            for paired, mode, startup_buffer_ms in plans:
                response = await client.post(f'http://127.0.0.1:{port}/v1/tts/prepare', json=dict(
                    voice_id=args.voice_id, preview_text=preview, paired=paired))
                response.raise_for_status()
                preparation = response.json()
                if not preparation.get('prepared'):
                    raise RuntimeError('Memory admission deferred actual preparation')
                if args.native_executable:
                    config_path = args.output/f'{mode}-native-config.json'
                    native_output = (args.output/f'{mode}-native.json').resolve()
                    config = dict(port=port, token=server.TOKEN, voice_id=args.voice_id,
                        text=text, paired=paired, output=str(native_output),
                        text_chunks=chunks, text_interval_ms=args.interval_ms)
                    config['muted'] = args.muted
                    if startup_buffer_ms is not None:
                        config['startup_buffer_ms'] = startup_buffer_ms
                    fd = os.open(config_path, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
                    with os.fdopen(fd, 'w') as output:
                        json.dump(config, output, ensure_ascii=False)
                    try:
                        with (args.output/f'{mode}-native.log').open('w') as log:
                            process = await asyncio.create_subprocess_exec(str(args.native_executable.resolve()),
                                str(config_path.resolve()), stdout=log, stderr=asyncio.subprocess.STDOUT)
                            try:
                                code = await asyncio.wait_for(process.wait(), timeout=120)
                            except BaseException:
                                if process.returncode is None:
                                    process.terminate()
                                    await process.wait()
                                raise
                        if code:
                            raise RuntimeError(f'Native audio acceptance failed (exit {code}); inspect private local log')
                        native = json.loads(native_output.read_text())
                    finally:
                        config_path.unlink(missing_ok=True)
                    events = native['events']
                    segments = [e['text'] for e in events if e['type']=='segment']
                    done = [e for e in events if e['type']=='done']
                    assert segments==expected and len(done)==1
                    exported, rate = sf.read(done[0]['audio_path'], dtype='int16')
                    assert rate==24000 and len(exported)==native['playback']['samples']
                    stream_splitter, available, split_texts = SpeechSplitter(), [], []
                    for offset, chunk in enumerate(chunks):
                        for phrase in stream_splitter.feed(chunk):
                            available.append(offset)
                            split_texts.append(phrase)
                    for phrase in stream_splitter.feed(final=True):
                        available.append(len(chunks)-1)
                        split_texts.append(phrase)
                    assert split_texts == expected
                    metrics = [e for e in events if e['type']=='segment_done']
                    timing = [dict(index=e['index'], source_chunk=available[e['index']],
                        available_to_first_pcm_ms=e['first_audio_mono_ms']-native['input_receipts'][available[e['index']]]['sent_mono_ms'])
                        for e in metrics]
                    cases.append(dict(mode=mode, preparation=preparation, native=native,
                        streamed_sentence_timing=timing,
                        exported_samples=len(exported), all_exported_samples_scheduled=True))
                    print(mode, 'native all buffers played', native['playback']['played'], flush=True)
                    continue
                chunks, packets, events, gaps = [], [], [], []
                current, endpoint, first = None, None, None
                began = time.monotonic()
                async with websockets.connect(f'ws://127.0.0.1:{port}/v1/tts/stream', additional_headers=headers) as ws:
                    await ws.send(json.dumps(dict(type='start', voice_id=args.voice_id, paired=paired)))
                    await ws.send(json.dumps(dict(type='text', delta=text)))
                    await ws.send(json.dumps(dict(type='end')))
                    async for message in ws:
                        now = time.monotonic()
                        if isinstance(message, bytes):
                            if first is None:
                                first = (now-began)*1000
                            if endpoint is not None:
                                gaps.append(max(0, now-endpoint)*1000)
                            endpoint = max(endpoint or now, now)+len(message)/48000
                            packets.append(dict(index=current, samples=len(message)//2, arrived_ms=(now-began)*1000))
                            chunks.append(message)
                        else:
                            event = json.loads(message); events.append(event)
                            if event['type']=='segment':
                                current = event['index']
                            if event['type']=='error':
                                raise RuntimeError(event.get('message', 'candidate failed'))
                            if event['type']=='done':
                                break
                wave = np.frombuffer(b''.join(chunks), dtype='<i2')
                sf.write(args.output/f'{mode}.wav', wave, 24000, subtype='PCM_16')
                segments = [e['text'] for e in events if e['type']=='segment']
                done = [e for e in events if e['type']=='done']
                assert segments == expected and len(done)==1 and done[0]['segments']==len(expected)
                # Exported result and transported live packets must be identical.
                exported, rate = sf.read(done[0]['audio_path'], dtype='int16')
                assert rate==24000 and np.array_equal(wave, exported)
                cases.append(dict(mode=mode, preparation=preparation, events=events, packets=packets,
                    first_packet_ms=first, duration_s=len(wave)/24000, elapsed_s=time.monotonic()-began,
                    max_supply_gap_ms=max(gaps, default=0), export_matches_transport=True))
                print(mode, 'first', round(first, 1), 'gap', round(max(gaps, default=0), 1), flush=True)
            if args.exercise_active_lease:
                assert warning_tasks, 'No real PCM reached the warning reproduction'
                await asyncio.gather(*warning_tasks)
    finally:
        server._send_tts_pcm = original_send_pcm
        for warning in warning_tasks:
            if not warning.done():
                warning.cancel()
        if warning_tasks:
            await asyncio.gather(*warning_tasks, return_exceptions=True)
        listener.should_exit = True
        with contextlib.suppress(Exception):
            await task
        for mid in list(models.loaded):
            await compute(models.unload, mid)
    report = dict(cases=cases, reference_unchanged=hashlib.sha256(reference.read_bytes()).hexdigest()==digest,
        full_reference=args.full_reference,
        active_lease_probe=lease_checks,
        scope='Actual HTTP preparation, FastAPI lifecycle, authenticated WebSocket and exported PCM. No speaker-output claim.')
    (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native-executable', type=Path)
    parser.add_argument('--full-reference', action='store_true')
    parser.add_argument('--modes', choices=['both', 'scalar', 'paired'], default='both')
    parser.add_argument('--exercise-active-lease', action='store_true')
    parser.add_argument('--chunk-chars', type=int, default=2)
    parser.add_argument('--interval-ms', type=float, default=0)
    parser.add_argument('--startup-buffer-ms', type=float)
    parser.add_argument('--buffer-comparison', action='store_true')
    parser.add_argument('--muted', action='store_true', help='Render native audio at zero volume; never an acoustic listening acceptance')
    args = parser.parse_args()
    if args.chunk_chars < 1 or args.interval_ms < 0:
        parser.error('Positive chunk size and nonnegative interval required')
    if args.startup_buffer_ms is not None and not 0 <= args.startup_buffer_ms <= 800:
        parser.error('Startup buffer must be between 0 and 800ms')
    if args.interval_ms and not args.native_executable:
        parser.error('Paced input currently requires the native receiver for concurrent feed/playback')
    if args.buffer_comparison and not args.native_executable:
        parser.error('Buffer comparison requires actual native playback')
    from unittest.mock import patch
    with (patch('voicedock.reference_window.prepare', return_value=None) if args.full_reference else contextlib.nullcontext()):
        asyncio.run(run(args))
