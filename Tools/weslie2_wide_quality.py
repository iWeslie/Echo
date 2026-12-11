"""Content and diagnostic proxies, never subjective identity acceptance."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'Artifacts/qa/weslie2-wide-v30/listening'
BASE = ROOT / 'Artifacts/qa/weslie2-long-v2'
REAL = (Path(__file__).resolve().parents[1]/'Build/TestData')
os.environ.update(VOICEDOCK_DATA=str(OUT / 'data'), HF_HOME=str(REAL / 'models/huggingface'),
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
sys.path.insert(0, str(ROOT / 'Engine'))
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from voicedock import store
from voicedock.analysis import embedding
from voicedock.models import models, EXECUTOR
from voicedock.reference_window import letters
from voicedock.scheduling import SpeechPriority

auxiliary = store.ROOT / 'models/auxiliary'
if not auxiliary.exists():
    auxiliary.symlink_to(REAL / 'models/auxiliary', target_is_directory=True)
os.nice(10)
audition = json.loads((OUT / 'acceptance.json').read_text())
assert audition['completed']
original = {r['number']: r for r in json.loads((BASE / 'acceptance.json').read_text())['cases']}
report = dict(quality_accepted=False, scope='ASR checks content; speaker proxies cannot override human feedback', rows=[])


def pcm(path):
    wave, rate = sf.read(path, dtype='float32')
    return resample_poly(wave, 16000, rate).astype(np.float32)


def run():
    models.active_asr = 'asr-standard'
    try:
        reference = embedding(pcm(REAL / 'voices/voice_8aac2ca47ee940c0/ref/calm.wav'))
        for case in audition['cases']:
            while json.loads((REAL / 'dictation-status.json').read_text()).get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
                time.sleep(.25)
            audio = pcm(OUT / case['audio'])
            transcript = models.transcribe(audio)
            row = dict(number=case['number'], expected=case['text'], transcript=transcript,
                       normalized_content_match=letters(case['text']) == letters(transcript),
                       reference_cosine=float(embedding(audio) @ reference),
                       previous_reference_cosine=float(embedding(pcm(BASE / original[case['number']]['audio'])) @ reference))
            report['rows'].append(row)
            (OUT / 'content-check.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)


EXECUTOR.submit(lambda: SpeechPriority(live_quality=0x11).run(run, ())).result()
