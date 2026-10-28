"""Run the real threaded server/PCM bridge path without a GUI or mock model."""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import uuid

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')


async def run_cases(args):
    if not args.installed:
        sys.path.insert(0, str(ROOT / 'Engine'))
    import numpy as np
    import soundfile as sf
    from voicedock import server, store
    from voicedock.models import models, compute, INTERACTIVE
    text = args.text_file.read_text().strip()
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    options=server._speech_options({})
    args.output.mkdir(parents=True, exist_ok=False)
    loop = asyncio.get_running_loop()
    startup = None
    if args.asr_first:
        # Reproduce the GUI's startup order without recording a microphone.
        # The ASR model is released before TTS, as on memory-limited desktops.
        startup = await server.prepare_asr({'contextual_revision': False})
        await compute(models.unload, models.active_asr)
    prepared = await compute(lambda: server._resident_tts_call(
        models.prepare_tts, (reference, ref['text']), loop, prompts=[text], options=options))
    cases = []
    for trial in range(2):
        packets = []
        class Socket:
            async def send_bytes(self, packet):
                packets.append((time.monotonic(), len(packet)))
        class Events:
            sid = 'probe_' + uuid.uuid4().hex[:16]
            ws = Socket()
            tts_options=options
            async def send(self, kind, **values):
                pass
        if not args.background_active:INTERACTIVE.set()
        try:
            pcm, metric = await server.synthesize_segment(
                Events(), text, args.voice_id, 0, threading.Event())
        finally:
            if not args.background_active:INTERACTIVE.clear()
        sf.write(args.output / f'{trial + 1:02}.wav', np.frombuffer(pcm, dtype='<i2'), 24000, subtype='PCM_16')
        cases.append(metric)
        print(json.dumps({k: v for k, v in metric.items() if k != 'synthesis'}), flush=True)
    report = dict(prepared=prepared, cases=cases, installed=args.installed,
                  lifespan=args.lifespan, asr_startup=startup)
    (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for key in list(models.loaded):
        await compute(models.unload, key)


async def run(args):
    if not args.installed:
        sys.path.insert(0, str(ROOT / 'Engine'))
    from voicedock import server
    async with contextlib.AsyncExitStack() as stack:
        poll = None
        if args.lifespan:
            await stack.enter_async_context(server.lifespan(server.app))
            async def poll_health():
                while True:
                    await asyncio.to_thread(server.health)
                    await asyncio.sleep(2)
            poll = asyncio.create_task(poll_health())
        try:
            await run_cases(args)
        finally:
            if poll:
                poll.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await poll


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--installed', action='store_true', help='Use the Engine/Packages on PYTHONPATH')
    parser.add_argument('--lifespan', action='store_true', help='Include maintenance, memory history and health polling')
    parser.add_argument('--asr-first', action='store_true', help='Warm and release ASR before preparing TTS, like GUI startup')
    parser.add_argument('--background-active',action='store_true',help='Keep normal background maintenance active during TTS')
    asyncio.run(run(parser.parse_args()))


if __name__ == '__main__':
    main()
