"""Compare isolated short sentences with bounded shared text context.

Original punctuation/voice/precision are retained. All audio is generated via
the live PCM callback, with no complete-utterance playback or speed/pitch edit.
The candidate is not installed and has no effect on streaming input policy.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def run(args):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.tts import SpeechSplitter
    from voicedock.analysis import embedding
    texts = ['真的成功了？太好了！', '构建十三。已解锁。',
             '先别着急。我们重新检查。', '等等，这个结果不对！我们再试一次。']
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT / 'voices' / voice['id'] / ref['audio']
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    clauses = [SpeechSplitter().feed(text, final=True) for text in texts]
    prompts = [phrase for group in clauses for phrase in group] + texts
    models.active_tts = 'tts-quality'
    preparation = models.prepare_tts(path, ref['text'], prompts)
    rows, waves = [], []
    for index, text in enumerate(texts):
        for mode, phrases in [('separate', clauses[index]), ('grouped', [text])]:
            chunks, metrics, packets = [], [], []
            began = time.perf_counter()
            endpoint, gaps = None, []
            def output(wave, rate):
                nonlocal endpoint
                now = time.perf_counter()
                if endpoint is not None:
                    gaps.append(max(0, now-endpoint)*1000)
                endpoint = max(endpoint or now, now) + len(wave)/rate
                packets.append((now-began)*1000)
                chunks.append(wave.copy())
            for phrase in phrases:
                metrics.append(models.synthesize(phrase, path, ref['text'], output, threading.Event()))
            wave = np.concatenate(chunks)
            sf.write(args.output / f'{index+1:02}-{mode}.wav', wave, 24000, subtype='PCM_16')
            rows.append(dict(index=index+1, mode=mode, text=text, phrases=phrases,
                first_ms=packets[0], elapsed_s=time.perf_counter()-began,
                duration_s=len(wave)/24000, packet_count=len(packets),
                max_supply_gap_ms=max(gaps, default=0), synthesis=metrics))
            waves.append(wave)
            print(index+1, mode, 'streamed', flush=True)
    models.unload('tts-quality')
    reference, rate = sf.read(path)
    ref_vec = embedding(resample_poly(reference, 16000, rate).astype(np.float32))
    for row, wave in zip(rows, waves):
        row['reference_cosine'] = float(embedding(resample_poly(wave, 2, 3).astype(np.float32)) @ ref_vec)
    models.unload('speaker')
    for row, wave in zip(rows, waves):
        row['transcript'] = models.transcribe(resample_poly(wave, 2, 3).astype(np.float32))
        print(row['index'], row['mode'], row['transcript'], flush=True)
    models.unload(models.active_asr)
    for row, wave in zip(rows, waves):
        if row['index'] == 2:
            row['alignment'] = models.align(resample_poly(wave, 2, 3).astype(np.float32), '构建十三已解锁')
    for mid in list(models.loaded):
        models.unload(mid)
    report = dict(preparation=preparation, cases=rows, reference_sha256=original,
        reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==original,
        scope='Actual streaming PCM, content/speaker proxies and identifier alignment; human naturalness unverified')
    (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency = SpeechResidency()
    residency.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)


if __name__ == '__main__':
    main()
