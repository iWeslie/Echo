"""Offline handoff example: load either current voice or the reviewed wider QA candidate.

Incrementally writes PCM to a temporary WAV, then commits the completed file.
This is a local export example, not an audio-device player or a latency benchmark.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VOICE = 'voice_8aac2ca47ee940c0'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=['app-current', 'weslie2-wide'], default='weslie2-wide')
    parser.add_argument('--voice-id', default=DEFAULT_VOICE)
    parser.add_argument('--data-root', type=Path, default=(Path(__file__).resolve().parents[1]/'Build/TestData'))
    parser.add_argument('--checkpoint', type=Path, default=ROOT / 'Artifacts/qa/weslie2-wide-v30/training-retry1')
    text = parser.add_mutually_exclusive_group()
    text.add_argument('--text')
    text.add_argument('--text-file', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--inspect', action='store_true', help='Read metadata only; do not load MLX or synthesize')
    args = parser.parse_args()
    data_root = args.data_root.expanduser().resolve()
    with sqlite3.connect((data_root / 'history.sqlite').as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute('SELECT data FROM voices WHERE id=?', (args.voice_id,)).fetchone()
    if row is None:
        parser.error('Voice ID is absent from the source database')
    voice = json.loads(row[0])
    source = data_root / 'voices' / args.voice_id
    reference = voice['references'][0]
    expected_sha = (voice.get('fine_tune') or {}).get('sha256')
    if args.profile == 'weslie2-wide':
        manifest = json.loads((args.checkpoint / 'acceptance.json').read_text())
        expected_sha = digest(args.checkpoint / 'adapter.safetensors')
        if manifest.get('error') or manifest.get('voice_id') != args.voice_id or manifest.get('adapter_sha256') != expected_sha:
            parser.error('Checkpoint does not match this voice or its recorded SHA')
        if not manifest.get('training_started_from_original_base'):
            parser.error('This example requires a checkpoint trained from the original base')
    metadata = dict(profile=args.profile, voice_id=args.voice_id, voice_name=voice['name'],
                    model='tts-quality', adapter_sha256=expected_sha,
                    reference_sha256=digest(source / reference['audio']),
                    installs_candidate=False, source_voice_modified=False)
    if args.inspect:
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        return
    utterance = args.text_file.read_text().strip() if args.text_file else (args.text or '').strip()
    if not utterance or len(utterance) > 500 or args.output is None:
        parser.error('Provide --output and a short --text/--text-file of 1 to 500 characters')
    output = args.output.expanduser().resolve()
    if output.exists() or output.with_suffix('.json').exists():
        parser.error('Output or its JSON sidecar already exists; choose a new name')
    output.parent.mkdir(parents=True, exist_ok=True)
    run = ROOT / 'Artifacts/handoff/runs' / uuid.uuid4().hex
    target = run / 'data/voices' / args.voice_id
    shutil.copytree(source, target)
    original_hashes = {str(p.relative_to(source)): digest(p) for p in source.rglob('*') if p.is_file()}
    os.environ.update(VOICEDOCK_DATA=str(run / 'data'), HF_HOME=str(data_root / 'models/huggingface'),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')
    sys.path[:0] = [str(ROOT / 'Engine'), str(ROOT / 'Tools')]
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models, EXECUTOR
    from voicedock.scheduling import SpeechPriority
    from voicedock.memory_usage import available_memory_mb, system_memory_pressure_level
    from tts_voice_dataset_train import paused_training_slot, training_slot
    if args.profile == 'weslie2-wide':
        # The strict QA loader supports wider layers. Never stack the installed
        # narrow preview or relabel this wider checkpoint as a production voice.
        voice['fine_tune'] = dict(enabled=False)
    store.save_voice(voice)
    (target / 'voice.json').write_text(json.dumps(voice, ensure_ascii=False, indent=2))
    from voicedock.voice_lora import configuration
    namespace = 'tts-quality'
    if args.profile == 'app-current':
        option = configuration(target / reference['audio'], reference['text'], 'tts-quality', models.entry('tts-quality')['revision'])
        if option:
            namespace += '-' + option['identity'][:16]
    cached = data_root / 'cache/tts-reference' / namespace / 'reference.safetensors'
    if cached.exists():
        copied = run / 'data/cache/tts-reference' / namespace / 'reference.safetensors'
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, copied)  # The runtime still checks revision/content identity.
    partial = run / 'output.partial.wav'
    metadata.update(run_directory=str(run), output=str(output), chunks=0, samples=0)
    os.nice(10)

    def guard():
        paused_training_slot(data_root, available_memory_mb, system_memory_pressure_level)

    def run_synthesis():
        import mlx.core as mx
        mx.set_wired_limit(1024 ** 3)
        models.active_tts = 'tts-quality'
        training_slot(data_root, available_memory_mb, system_memory_pressure_level, minimum_mb=8192)
        try:
            if args.profile == 'weslie2-wide':
                from tts_voice_identity_probe import load_probe_adapter
                result = load_probe_adapter(args.checkpoint, 'tts-quality', args.voice_id, metadata['reference_sha256'])
                assert result['sha256'] == expected_sha
            began = time.perf_counter()
            with sf.SoundFile(partial, mode='w', samplerate=24000, channels=1, subtype='PCM_16') as wav:
                def output_pcm(audio, rate):
                    guard()
                    assert rate == 24000 and np.isfinite(audio).all()
                    if metadata['chunks'] == 0:
                        metadata['first_pcm_ms'] = (time.perf_counter() - began) * 1000
                    wav.write(audio)
                    metadata['chunks'] += 1
                    metadata['samples'] += len(audio)
                guard()
                metrics = models.synthesize(utterance, target / reference['audio'], reference['text'], output_pcm, threading.Event())
            if args.profile == 'app-current':
                assert metrics.get('voice_adapter_sha256') == expected_sha
            assert metadata['chunks'] > 0 and metadata['samples'] > 0
            metadata.update(synthesis=metrics, duration_s=metadata['samples'] / 24000,
                            total_wall_s=time.perf_counter() - began, stream_export=True)
        finally:
            for mid in list(models.loaded):
                models.unload(mid)

    EXECUTOR.submit(lambda: SpeechPriority(live_quality=0x11).run(run_synthesis, ())).result()
    assert original_hashes == {str(p.relative_to(source)): digest(p) for p in source.rglob('*') if p.is_file()}
    # Original reference/configuration and any pre-existing destination remain untouched.
    with partial.open('rb') as source_audio, output.open('xb') as destination:
        shutil.copyfileobj(source_audio, destination)
    metadata['output_sha256'] = digest(output)
    with output.with_suffix('.json').open('x') as result_file:
        json.dump(metadata, result_file, ensure_ascii=False, indent=2)
    print(json.dumps({k: metadata[k] for k in ['profile', 'voice_id', 'output', 'duration_s', 'chunks', 'source_voice_modified']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
