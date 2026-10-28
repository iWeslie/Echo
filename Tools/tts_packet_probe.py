"""Paired real-model packet scheduling probe; the installed policy is unchanged."""
import argparse
import functools
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.memory_usage import available_memory_mb, system_memory_pressure_level
    text = args.text_file.read_text().strip()
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    args.output.mkdir(parents=True, exist_ok=False)
    mx.set_cache_limit(256 * 1048576)
    models.active_tts = 'tts-quality'
    priority, residency = SpeechPriority(live_quality=0x21), SpeechResidency()
    residency.acquire(6144)
    with ProcessActivity():
        preparation = priority.run(models.prepare_tts, (reference, ref['text'], [text]))
        runtime = models.tts_streams[models.active_tts]
        original = runtime.generate
        rows, waves = [], []
        for index, frames in enumerate((1, 3, 3, 1)):
            runtime.generate = functools.partial(original, packet_frames=frames)
            chunks, arrivals, gaps = [], [], []
            start, endpoint = time.perf_counter(), None
            def output(audio, rate):
                nonlocal endpoint
                now = time.perf_counter()
                arrivals.append((now - start) * 1000)
                if endpoint is not None:
                    gaps.append(max(0, now - endpoint) * 1000)
                endpoint = max(endpoint or now, now) + len(audio) / rate
                chunks.append(audio.copy())
            metadata = priority.run(models.synthesize, (text, reference, ref['text'], output, threading.Event()))
            elapsed = time.perf_counter() - start
            wave = np.concatenate(chunks)
            waves.append(wave)
            sf.write(args.output / f'{index + 1:02}-{frames}.wav', wave, 24000)
            row = dict(packet_frames=frames, first_ms=arrivals[0], duration_s=len(wave) / 24000,
                elapsed_s=elapsed, rtf=elapsed / (len(wave) / 24000),
                max_supply_gap_ms=max(gaps, default=0), available_mb=available_memory_mb(),
                pressure=system_memory_pressure_level(), synthesis=metadata)
            rows.append(row)
            print(json.dumps({key: value for key, value in row.items() if key != 'synthesis'}), flush=True)
        runtime.generate = original
    report = dict(preparation=preparation, cases=rows,
        reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
        codes_identical=len({row['synthesis']['codes_sha256'] for row in rows}) == 1,
        max_sample_errors=[float(np.abs(wave - waves[0]).max()) if wave.shape == waves[0].shape else None for wave in waves])
    (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for key in list(models.loaded):
        models.unload(key)
    generation = residency.release()
    if generation is not None:
        residency.restore_if_idle(generation)
    print(json.dumps({key: value for key, value in report.items() if key != 'cases'}), flush=True)


if __name__ == '__main__':
    main()
