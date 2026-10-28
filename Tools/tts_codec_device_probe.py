"""Compare the original full-precision codec on CPU with its live GPU path.

Read-only voice/model input. No synthesis policy or installed app is changed.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.scheduling import SpeechPriority
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT / 'voices' / voice['id'] / ref['audio']
    models.active_tts = 'tts-quality'
    SpeechPriority().run(models.prepare_tts, (path, ref['text']))
    runtime = models.tts_streams[models.active_tts]
    model = models.loaded[models.active_tts]
    raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
    codes = runtime.reference['codes'][..., :12]
    mx.eval(codes)
    report = dict(model=models.active_tts, rounds=[])
    waves = {}
    for turn, device in enumerate((mx.gpu, mx.cpu, mx.gpu, mx.cpu)):
        chunks, timings = [], []
        try:
            with mx.stream(device):
                runtime._restore_decoder(raw)
                for start in range(0, codes.shape[-1], 3):
                    began = time.perf_counter()
                    function = raw.streaming_step if device == mx.gpu else lambda value: type(raw).streaming_step(raw, value)
                    wave = function(codes[..., start:start + 3]).squeeze(1)[0]
                    mx.eval(wave)
                    chunks.append(np.asarray(wave).copy())
                    timings.append(round((time.perf_counter() - began) * 1000, 2))
            waves[str(device)] = np.concatenate(chunks)
            row = dict(device=str(device), packets_ms=timings, samples=len(waves[str(device)]))
        except Exception as error:
            row = dict(device=str(device), error_type=type(error).__name__, error=str(error)[:300])
        finally:
            raw.reset_streaming_state()
        report['rounds'].append(row)
        print(json.dumps(row), flush=True)
    if len(waves) == 2:
        difference = waves[str(mx.gpu)] - waves[str(mx.cpu)]
        report['max_sample_error'] = float(np.abs(difference).max())
        report['rms_error'] = float(np.sqrt(np.mean(difference ** 2)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2))
    for key in list(models.loaded):
        models.unload(key)
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
