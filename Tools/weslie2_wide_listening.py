"""QA-only wider adapter audition, bound to the original reviewed dataset."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'Artifacts/qa/weslie2-long-v2'
TRAINING = ROOT / 'Artifacts/qa/weslie2-wide-v30/training-retry1'
OUT = ROOT / 'Artifacts/qa/weslie2-wide-v30/listening'
REAL = (Path(__file__).resolve().parents[1]/'Build/TestData')
VOICE = 'voice_8aac2ca47ee940c0'
OUT.mkdir(exist_ok=False)
os.environ.update(VOICEDOCK_DATA=str(OUT / 'data'), HF_HOME=str(REAL / 'models/huggingface'),
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
sys.path[:0] = [str(ROOT / 'Engine'), str(ROOT / 'Tools')]
import numpy as np
import soundfile as sf
from voicedock import store
from voicedock.models import models, EXECUTOR
from voicedock.scheduling import SpeechPriority
from tts_voice_identity_probe import load_probe_adapter

target = store.ROOT / 'voices' / VOICE
shutil.copytree(REAL / 'voices' / VOICE, target)
voice = json.loads((target / 'voice.json').read_text())
# Manual QA loader validates the wider layout. Production accepts only its
# existing narrow recipe; never masquerade this candidate as an enabled voice.
voice['fine_tune'] = dict(enabled=False)
store.save_voice(voice)
reference = voice['references'][0]
reference_path = target / reference['audio']
original = json.loads((BASE / 'acceptance.json').read_text())
cases = {row['number']: row for row in original['cases']}
manifest = json.loads((TRAINING / 'acceptance.json').read_text())
assert not manifest.get('error') and manifest['training_started_from_original_base']
report = dict(quality_accepted=False, installed=False, voice_id=VOICE,
              qa_adapter_sha256=manifest['adapter_sha256'], cases=[], cues=[],
              scope='Wider local LoRA candidate only, never installed; same text, reference, seed and streaming path')
os.nice(10)


def wait():
    while json.loads((REAL / 'dictation-status.json').read_text()).get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
        time.sleep(.25)


def run():
    import mlx.core as mx
    mx.set_wired_limit(1024 ** 3)
    models.active_tts = 'tts-quality'
    waves, offset = [], 0
    try:
        wait()
        loaded = load_probe_adapter(TRAINING, 'tts-quality', VOICE, hashlib.sha256(reference_path.read_bytes()).hexdigest())
        assert loaded['sha256'] == manifest['adapter_sha256']
        for number in [1, 2, 4, 7, 9, 11, 13, 14, 22, 24]:
            wait()
            chunks = []
            def output(audio, rate):
                assert rate == 24000
                chunks.append(audio.copy())
                wait()
            result = models.synthesize(cases[number]['text'], reference_path, reference['text'], output, threading.Event())
            wave = np.concatenate(chunks)
            path = OUT / f'{number:02}-wide.wav'
            sf.write(path, wave, 24000, subtype='PCM_16')
            row = dict(number=number, name=f'{number:02}-wide', text=cases[number]['text'], audio=path.name,
                       synthesis=result, duration_s=len(wave) / 24000, qa_adapter_sha256=loaded['sha256'])
            assert result.get('voice_adapter_sha256') is None
            assert row['synthesis']['codes_sha256'] != cases[number]['synthesis']['codes_sha256']
            report['cases'].append(row)
            report['cues'].append(dict(number=number, start_s=offset / 24000, end_s=(offset + len(wave)) / 24000, text=row['text']))
            waves.extend([wave, np.zeros(7200, dtype=np.float32)])
            offset += len(wave) + 7200
            (OUT / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps(dict(number=number, duration_s=row['duration_s']), ensure_ascii=False), flush=True)
        sf.write(OUT / 'wide-adapter-10-lines.wav', np.concatenate(waves), 24000, subtype='PCM_16')
        report.update(completed=True, duration_s=offset / 24000)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
        (OUT / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


EXECUTOR.submit(lambda: SpeechPriority(live_quality=0x11).run(run, ())).result()
