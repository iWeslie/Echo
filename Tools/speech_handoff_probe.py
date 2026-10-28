"""Silent real-model TTS -> paced ASR comparison; no microphone or editor.

The control function comes from the explicitly selected installed server file.
Both policies use the same original voice, TTS packets and labelled PCM input.
Only the choice to release already warm recognition weights differs. Original
voice files and app settings are never rewritten. No sound is played.
"""
import argparse
import ast
import asyncio
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


def normalized(value):
    return re.sub(r'[\W_]+', '', value).lower()


async def replay(audio):
    import numpy as np
    from voicedock import asr
    class Socket:
        def __init__(self):
            self.queue = asyncio.Queue()
        async def receive(self):
            return await self.queue.get()
    class Events:
        def __init__(self):
            self.items = []
        async def send(self, kind, **data):
            self.items.append((time.perf_counter(), kind, data))
    socket, events = Socket(), Events()
    pcm = (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()
    began, stopped = time.perf_counter(), None
    async def feed():
        nonlocal stopped
        for offset in range(0, len(pcm), 640):
            await asyncio.sleep(max(0, began+offset/32000-time.perf_counter()))
            await socket.queue.put({'bytes':pcm[offset:offset+640]})
        await asyncio.sleep(max(0, began+len(audio)/16000-time.perf_counter()))
        stopped = time.perf_counter()
        await socket.queue.put({'text':'{"type":"stop"}'})
    producer = asyncio.create_task(feed())
    try:
        # This comparison isolates acoustic startup. Optional LLM correction is
        # disabled for both arms; the production setting is not changed. Full
        # acoustic two-pass review remains enabled for both arms.
        await asyncio.wait_for(asr.session(socket, events,
            dict(two_pass=True, contextual_revision=False, diagnostics_progress=True),
            dict(history_enabled=False, cleanup_enabled=False)), len(audio)/16000+30)
        await producer
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)
    partials = [(at, data) for at, kind, data in events.items if kind == 'partial' and data.get('text')]
    ended, final = next((at, data) for at, kind, data in events.items if kind == 'final')
    return dict(first_partial_ms=(partials[0][0]-began)*1000 if partials else None,
        stop_to_final_ms=(ended-stopped)*1000, partials=len(partials), text=final['text'],
        max_partial_gap_ms=max((b[0]-a[0] for a,b in zip(partials,partials[1:])), default=0)*1000,
        performance=final.get('performance'), cache_metrics=final.get('cache_metrics'))


async def run(args):
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from voicedock import asr, store, server
    from voicedock.models import models, compute
    from voicedock.breeze_options import validate
    from voicedock.scheduling import SpeechPriority
    from voicedock.memory_usage import available_memory_mb, system_memory_pressure_level, process_memory

    args.output.mkdir(parents=True, exist_ok=False)
    source = args.control.read_text()
    node = next(node for node in ast.parse(source).body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == '_release_competing_models_for_tts')
    namespace = dict(server.__dict__)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(args.control), 'exec'), namespace)
    control = namespace['_release_competing_models_for_tts']
    audio, rate = sf.read(args.fixture, dtype='float32')
    if rate != 16000 or audio.ndim != 1:
        raise ValueError('Expected labelled mono 16kHz fixture')
    voice = store.voice('voice_8aac2ca47ee940c0')
    folder = store.ROOT/'voices'/voice['id']
    reference = folder/voice['references'][0]['audio']
    transcript = voice['references'][0]['text']
    originals = [reference, folder/'adapter/adapter.safetensors']
    originals += list((folder/'breeze/adapters').glob('*/adapter.safetensors'))
    def hashes():
        return {str(path.relative_to(folder)):hashlib.sha256(path.read_bytes()).hexdigest() for path in originals}
    def memory():
        return dict(available_mb=available_memory_mb(), pressure=system_memory_pressure_level(),
            process=process_memory(os.getpid()), loaded=list(models.loaded))
    report = dict(audio_played=False, microphone=False, third_party_editor=False,
        actual_system_pressure=True, original_files_before=hashes(),
        control_source_sha256=hashlib.sha256(source.encode()).hexdigest(),
        fixture_sha256=hashlib.sha256(args.fixture.read_bytes()).hexdigest(),
        expected=args.expected, tts_text=args.text, cases=[])
    def save():
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    loop = asyncio.get_running_loop()
    def tts_call(function, arguments, **keywords):
        return SpeechPriority(live_quality=0x21).run(
            lambda: server._resident_tts_call(function, arguments, loop, **keywords), ())
    options = validate(dict(mode='direction', emotion='reference'))
    texts = [args.text]
    if args.pair:
        from voicedock.tts import SpeechSplitter
        texts = SpeechSplitter().feed(args.text, final=True)
        if len(texts) != 2:
            raise ValueError('Pair handoff requires exactly two sentences')
    try:
        models.active_tts = 'tts-breeze'
        report['stage'] = 'prepare_asr'
        save()
        report['initial_asr_prepare'] = await compute(asr.prepare)
        report['stage'] = 'prepare_tts'
        save()
        print('ASR preparation ready; preparing original Breeze voice', flush=True)
        report['tts_prepare'] = await compute(lambda: tts_call(models.prepare_tts,
            (reference, transcript), prompts=tuple(texts), options=options, complete_preview=True))
        if args.pair:
            report['pair_prepare'] = await compute(lambda: tts_call(models.prepare_tts_pair,
                (reference, transcript, texts), options=options))
        report['stage'] = 'comparison'
        save()
        for index, policy in enumerate(args.order):
            await compute(asr.prepare)
            # Do not keep a strong QA reference alive across a real eviction.
            identity = id(models.loaded[models.active_asr])
            row = dict(policy=policy, before=memory())
            row['released'] = await (control() if policy == 'control' else server._release_competing_models_for_tts())
            row['asr_object_preserved'] = id(models.loaded.get(models.active_asr)) == identity
            waves = []
            def output(wave, rate):
                if rate != 24000 or not np.isfinite(wave).all():
                    raise ValueError('Invalid TTS packet')
                waves.append(wave.copy())
            began = time.perf_counter()
            if args.pair:
                row['synthesis'] = await compute(lambda: tts_call(models.synthesize_pair,
                    (texts, reference, transcript, lambda lane,wave,rate:output(wave,rate), threading.Event()), options=options))
            else:
                row['synthesis'] = await compute(lambda: tts_call(models.synthesize,
                    (args.text, reference, transcript, output, threading.Event()), options=options))
            wave = np.concatenate(waves)
            row['tts_seconds'] = len(wave)/24000
            row['tts_rtf'] = (time.perf_counter()-began)/row['tts_seconds']
            row['tts_float_pcm_sha256'] = hashlib.sha256(wave.tobytes()).hexdigest()
            sf.write(args.output/f'{index+1:02}-{policy}.wav', wave, 24000, subtype='PCM_16')
            row['before_asr'] = memory()
            row['recognition'] = await replay(audio)
            row['recognition']['matches_label'] = normalized(row['recognition']['text']) == normalized(args.expected)
            row['after_asr'] = memory()
            report['cases'].append(row)
            save()
            print(json.dumps(dict(policy=policy, retained=row['asr_object_preserved'],
                first_ms=row['recognition']['first_partial_ms'], tail_ms=row['recognition']['stop_to_final_ms'],
                label_match=row['recognition']['matches_label'], tts_rtf=row['tts_rtf']), ensure_ascii=False), flush=True)
        report['original_files_after'] = hashes()
        report['original_files_preserved'] = report['original_files_before'] == report['original_files_after']
        report['same_tts_pcm'] = len({row['tts_float_pcm_sha256'] for row in report['cases']}) == 1
        candidate = [row for row in report['cases'] if row['policy'] == 'candidate']
        report['candidate_startup_passed'] = bool(candidate) and all(
            row['asr_object_preserved'] and row['recognition']['matches_label']
            and row['recognition']['first_partial_ms'] < 1000 for row in candidate)
        report['stage'] = 'finished'
        save()
    finally:
        await asr.correction_worker.close()
        for mid in list(models.loaded):
            await compute(models.unload, mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control', type=Path, default=Path('/Applications/VoiceDock.app/Contents/Resources/Engine/voicedock/server.py'))
    parser.add_argument('--fixture', type=Path, default=Path('Artifacts/qa/asr-prompt-chinese16.wav'))
    parser.add_argument('--expected', default='今天只记录我正在说的话，明天上午九点开会，请不要漏掉后半句。')
    parser.add_argument('--text', default='现在先生成草稿，再继续修改。')
    parser.add_argument('--order', nargs='+', choices=('control','candidate'), default=['control','candidate','candidate','control'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pair', action='store_true')
    faulthandler.dump_traceback_later(120, repeat=True)
    asyncio.run(run(parser.parse_args()))
    faulthandler.cancel_dump_traceback_later()
