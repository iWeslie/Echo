"""Silently pre-generate listening-review runs for the app's 听感复核 page.

Starts a disposable source engine on an isolated data root (Build/TestData by default),
streams each preset in VoiceDock/Resources/VoiceReviewScripts.json as one
continuous /v1/tts/stream request, and writes <data>/voice-reviews/<id>/ with
run.json and audio.wav in the same format the app writes. Nothing is played.
Copy finished folders into Assets/voice-reviews to review them in the installed app.
"""
import argparse
import asyncio
import contextlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'VoiceDock/Resources/VoiceReviewScripts.json'
RATE = 24000


async def stream(port, headers, voice, options, script):
    from websockets.asyncio.client import connect
    pcm, starts, began = bytearray(), [], time.monotonic()
    async with connect(f'ws://127.0.0.1:{port}/v1/tts/stream',
                       additional_headers=headers, max_size=4 * 1024 * 1024) as ws:
        await ws.send(json.dumps(dict(type='start', voice_id=voice['id'], sample_rate=RATE,
                                      split='sentence', speed=1.0, breeze=options)))
        await ws.send(json.dumps(dict(type='text', delta=''.join(script['sentences']))))
        await ws.send(json.dumps(dict(type='end')))
        async for packet in ws:
            if isinstance(packet, bytes):
                pcm.extend(packet)
                continue
            event = json.loads(packet)
            if event['type'] == 'segment':
                # Each sentence's PCM follows its segment event, after the previous one closed.
                starts.append((event.get('index', len(starts)), event.get('text', ''), len(pcm)))
            elif event['type'] == 'error':
                raise RuntimeError(event.get('message'))
            elif event['type'] == 'cancelled':
                raise RuntimeError('stream cancelled')
            elif event['type'] == 'done':
                break
    if not starts or not pcm:
        raise RuntimeError('no audio for ' + script['id'])
    sentences = []
    for offset, (_, text, byte) in enumerate(starts):
        end = starts[offset + 1][2] if offset + 1 < len(starts) else len(pcm)
        sentences.append(dict(index=offset, text=text, start=byte / 2 / RATE, end=end / 2 / RATE))
    return bytes(pcm), sentences, time.monotonic() - began


async def run(args):
    import httpx
    scripts = json.loads(args.scripts.read_text())
    if args.preset:
        scripts = [s for s in scripts if s['id'] in args.preset]
    data = args.data.resolve()
    reviews = args.output or data / 'voice-reviews'
    resources = args.app / 'Contents/Resources'
    engine = ROOT / 'Engine'
    env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1',
               VOICEDOCK_PARENT_PID=str(os.getpid()), VOICEDOCK_DATA=str(data),
               PYTHONPATH=str(resources / 'PythonPackages') + ':' + str(engine),
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    log = ROOT / 'Artifacts/qa' / ('voice-review-generate-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    report = dict(data=str(data), runs=[])
    with log.open('wb') as stderr:
        process = await asyncio.create_subprocess_exec(
            str(resources / 'Runtime/bin/python3.12'), '-m', 'voicedock', env=env, cwd=engine,
            stdout=asyncio.subprocess.PIPE, stderr=stderr)
        try:
            hello = json.loads(await asyncio.wait_for(process.stdout.readline(), 60))
            port, token = hello['port'], hello['token']
            headers = {'Authorization': 'Bearer ' + token}
            url = f'http://127.0.0.1:{port}'
            async with httpx.AsyncClient(headers=headers, timeout=600) as client:
                for _ in range(300):
                    with contextlib.suppress(httpx.HTTPError, OSError):
                        health = (await client.get(url + '/v1/health')).raise_for_status().json()
                        break
                    await asyncio.sleep(.1)
                if health.get('active_tts') != 'tts-breeze':
                    job = (await client.post(url + '/v1/models/tts-breeze/load')).raise_for_status().json()
                    while job.get('state') == 'running':
                        await asyncio.sleep(.5)
                        job = (await client.get(url + f"/v1/jobs/{job['id']}")).raise_for_status().json()
                    if job.get('state') == 'error':
                        raise RuntimeError(job.get('message'))
                voice = next(v for v in (await client.get(url + '/v1/voices')).raise_for_status().json()
                             if v['id'] == args.voice_id)
                options = dict(mode='direction', emotion='reference', seed=args.seed, use_adapter=not args.no_adapter)
                began = time.monotonic()
                (await client.post(url + '/v1/tts/prepare', json=dict(
                    voice_id=voice['id'], preview_text=scripts[0]['sentences'][0], breeze=options))).raise_for_status()
                report['prepare_s'] = time.monotonic() - began
                for script in scripts:
                    pcm, sentences, elapsed = await stream(port, headers, voice, options, script)
                    stamp = datetime.now()
                    rid = 'review_' + stamp.strftime('%Y%m%d-%H%M%S') + '_' + script['id']
                    folder = reviews / rid
                    folder.mkdir(parents=True, exist_ok=False)
                    with wave.open(str(folder / 'audio.wav'), 'wb') as wav:
                        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
                        wav.writeframes(pcm)
                    record = dict(id=rid, title=script['title'], preset=script['id'],
                                  voice_id=voice['id'], voice_name=voice['name'], model='tts-breeze',
                                  seed=args.seed, created_at=stamp.astimezone(timezone.utc).isoformat(timespec='seconds'),
                                  sample_rate=RATE, audio='audio.wav', source='tool', sentences=sentences)
                    (folder / 'run.json').write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True))
                    summary = dict(id=rid, sentences=len(sentences), expected=len(script['sentences']),
                                   duration_s=round(len(pcm) / 2 / RATE, 2), elapsed_s=round(elapsed, 2))
                    report['runs'].append(summary)
                    print(json.dumps(summary, ensure_ascii=False), flush=True)
                    await asyncio.sleep(1.1)  # distinct second-resolution ids
        finally:
            if process.returncode is None:
                process.terminate()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(process.wait(), 20)
            if process.returncode is None:
                process.kill()
                await process.wait()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--app', type=Path, default=Path('/Applications/VoiceDock.app'),
                        help='installed app whose Python runtime and packages run the source engine')
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--preset', action='append', help='only this preset id (repeatable)')
    parser.add_argument('--scripts', type=Path, default=SCRIPTS, help='preset file in the same format')
    parser.add_argument('--output', type=Path, help='write runs here instead of <data>/voice-reviews')
    parser.add_argument('--no-adapter', action='store_true', help='diagnostic: generate without the voice fine-tune')
    asyncio.run(run(parser.parse_args()))
