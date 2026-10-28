"""Secondary local content/speaker check for an isolated two-lane probe.

These checks can reject a candidate. They cannot establish human naturalness
or prove that a listener will hear exactly the same voice on arbitrary text.
"""
import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--folder', type=Path, required=True)
    args = parser.parse_args()
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.analysis import embedding
    report = json.loads((args.folder / 'acceptance.json').read_text())
    output = args.folder / 'quality.json'
    if output.exists():
        raise FileExistsError(output)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference, rate = sf.read(store.ROOT / 'voices' / voice['id'] / ref['audio'])
    reference = embedding(resample_poly(reference, 16000, rate).astype(np.float32))
    rows = []
    try:
        for lane, text in enumerate(report['texts']):
            vectors = {}
            for kind in ('solo', 'batch'):
                wave, rate = sf.read(args.folder / f'{kind}-{lane}.wav')
                vector = embedding(resample_poly(wave, 16000, rate).astype(np.float32))
                vectors[kind] = vector
                rows.append(dict(lane=lane, kind=kind, expected=text,
                                 reference_cosine=float(vector @ reference)))
            rows[-1]['solo_batch_cosine'] = float(vectors['solo'] @ vectors['batch'])
        models.unload('speaker')
        for row in rows:
            wave, rate = sf.read(args.folder / f"{row['kind']}-{row['lane']}.wav")
            row['transcript'] = models.transcribe(resample_poly(wave, 16000, rate).astype(np.float32))
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
