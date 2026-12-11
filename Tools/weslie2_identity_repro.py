"""Reproduce human-rejected sentences in reverse order with fresh runtimes."""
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
OUT = ROOT / 'Artifacts/qa/weslie2-identity-repro-v30'
REAL = (Path(__file__).resolve().parents[1]/'Build/TestData')
VOICE = 'voice_8aac2ca47ee940c0'
OUT.mkdir(exist_ok=False)
os.environ.update(VOICEDOCK_DATA=str(OUT / 'data'), HF_HOME=str(REAL / 'models/huggingface'),
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
sys.path.insert(0, str(ROOT / 'Engine'))
import numpy as np
import soundfile as sf
from voicedock import store
from voicedock.models import models, EXECUTOR
from voicedock.scheduling import SpeechPriority

target = store.ROOT / 'voices' / VOICE
shutil.copytree(REAL / 'voices' / VOICE, target)
voice = json.loads((target / 'voice.json').read_text())
store.save_voice(voice)
reference = voice['references'][0]
original = json.loads((BASE / 'acceptance.json').read_text())
cases = {row['number']: row for row in original['cases']}
report = dict(quality_accepted=False, scope='Same voice, text and seed; reversed order, runtime discarded before every sentence', cases=[])
os.nice(10)


def run():
    import mlx.core as mx
    mx.set_wired_limit(1024 ** 3)
    models.active_tts = 'tts-quality'
    try:
        for number in [24, 22, 14, 13, 11, 9, 7, 4, 1]:
            while json.loads((REAL / 'dictation-status.json').read_text()).get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
                time.sleep(.25)
            previous = models.tts_streams.pop('tts-quality', None)
            if previous is not None:
                previous.clear()
            chunks = []
            def output(audio, rate):
                assert rate == 24000
                chunks.append(audio.copy())
                while json.loads((REAL / 'dictation-status.json').read_text()).get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
                    time.sleep(.25)
            result = models.synthesize(cases[number]['text'], target / reference['audio'], reference['text'], output, threading.Event())
            assert result['voice_adapter_sha256'] == original['adapter_sha256']
            wave = np.concatenate(chunks)
            path = OUT / f'{number:02}-fresh.wav'
            sf.write(path, wave, 24000, subtype='PCM_16')
            row = dict(number=number, text=cases[number]['text'], synthesis=result, audio=path.name,
                       codes_equal=result['codes_sha256'] == cases[number]['synthesis']['codes_sha256'],
                       duration_s=len(wave) / 24000)
            report['cases'].append(row)
            (OUT / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({k: row[k] for k in ('number', 'codes_equal', 'duration_s')}, ensure_ascii=False), flush=True)
        report['completed'] = True
        report['all_codes_equal'] = all(row['codes_equal'] for row in report['cases'])
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
        (OUT / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


EXECUTOR.submit(lambda: SpeechPriority(live_quality=0x11).run(run, ())).result()
