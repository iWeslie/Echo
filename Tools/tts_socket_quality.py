"""Local per-sentence content/speaker diagnosis of real socket/native output.

Transcription and speaker vectors can reject regressions; they never replace
human judgment of pronunciation, original voice identity or naturalness.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def main(args):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.analysis import embedding
    from voicedock.reference_window import letters
    report = json.loads((args.folder/'acceptance.json').read_text())
    folder = args.folder/'quality'
    folder.mkdir(exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT/'voices'/voice['id']/ref['audio']
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    source, rate = sf.read(path, dtype='float32')
    vector = embedding(resample_poly(source, 16000, rate).astype(np.float32))
    rows, waves = [], []
    try:
        for case in report['cases']:
            events = case.get('events', case.get('native', {}).get('events'))
            name = case['mode']
            if 'native' in case:
                audio_path = next(e['audio_path'] for e in events if e['type']=='done')
            else:
                audio_path = args.folder/f'{name}.wav'
            wave, rate = sf.read(audio_path, dtype='float32')
            assert rate == 24000
            segments = {e['index']: e['text'] for e in events if e['type']=='segment'}
            lengths = {e['index']: round(e['duration_s']*24000) for e in events if e['type']=='segment_done'}
            offset = 0
            for index in sorted(segments):
                count = lengths[index]
                clip = wave[offset:offset+count]; offset += count
                assert count == len(clip) and count > 0
                sf.write(folder/f'{index+1:02}-{name}.wav', clip, rate, subtype='PCM_16')
                vec = embedding(resample_poly(clip, 2, 3).astype(np.float32))
                rows.append(dict(mode=name, index=index, expected=segments[index],
                    reference_cosine=float(vec@vector), samples=count))
                waves.append(clip)
            assert offset == len(wave)
        models.unload('speaker')
        for row, wave in zip(rows, waves):
            row['transcript'] = models.transcribe(resample_poly(wave, 2, 3).astype(np.float32))
            row['normalized_content_match'] = letters(row['expected'])==letters(row['transcript'])
            print(row['mode'], row['index'], round(row['reference_cosine'],3), row['transcript'], flush=True)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
    result = dict(cases=rows, reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==original,
        scope='Actual audio segments, local ASR and speaker proxy. Human naturalness/phonemes are not inferred.')
    (folder/'acceptance.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--folder', type=Path, required=True)
    main(parser.parse_args())
