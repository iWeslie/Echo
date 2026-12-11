"""Read-only speaker-proxy audit; no automatic source approval or exclusion."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'Artifacts/qa/weslie2-data-audit-v30'
OUT.mkdir(exist_ok=True)
REAL = (Path(__file__).resolve().parents[1]/'Build/TestData')
os.environ.update(VOICEDOCK_DATA=str(OUT / 'data'), HF_HOME=str(REAL / 'models/huggingface'),
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
sys.path.insert(0, str(ROOT / 'Engine'))

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from voicedock import store
from voicedock.analysis import embedding
from voicedock.models import models

auxiliary = store.ROOT / 'models/auxiliary'
if not auxiliary.exists():
    auxiliary.symlink_to(REAL / 'models/auxiliary', target_is_directory=True)
os.nice(10)


def vector(path):
    wave, rate = sf.read(path, dtype='float32')
    return embedding(resample_poly(wave, 16000, rate).astype(np.float32))


try:
    ref = vector(REAL / 'voices/voice_8aac2ca47ee940c0/ref/calm.wav')
    base = ROOT / 'Artifacts/qa/weslie2-finetune-v1/dataset'
    data = json.loads((base / 'dataset.json').read_text())
    rows, vectors = [], []
    for number, sample in enumerate(data['samples'], 1):
        while json.loads((REAL / 'dictation-status.json').read_text()).get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
            time.sleep(.25)
        value = vector(base / sample['audio'])
        vectors.append(value)
        rows.append(dict(number=number, id=sample['id'], text=sample['text'], phase=sample['phase'],
                         cluster=sample.get('speaker_cluster'), reference_cosine=float(value @ ref),
                         duration_s=sample['duration_s'], audio=str(base / sample['audio'])))
    vectors = np.stack(vectors)
    pairwise = vectors @ vectors.T
    for index, row in enumerate(rows):
        row['mean_other_cosine'] = float((pairwise[index].sum() - 1) / (len(rows) - 1))
    np.savez(OUT / 'speaker-proxies.npz', vectors=vectors, reference=ref, pairwise=pairwise)
    report = dict(scope='Read-only diagnostic proxies; never override human role labels or delete clips automatically',
                  rows=rows, minimum_reference_cosine=min(r['reference_cosine'] for r in rows),
                  maximum_reference_cosine=max(r['reference_cosine'] for r in rows), human_identity_accepted=False)
    (OUT / 'audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for row in sorted(rows, key=lambda r: r['reference_cosine'])[:12]:
        print(json.dumps(row, ensure_ascii=False), flush=True)
finally:
    for mid in list(models.loaded):
        models.unload(mid)
