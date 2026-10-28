"""Exercise the actual reusable pair runtime, independent of the old prototype."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def run(args):
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    texts = [x.strip() for x in args.text_file.read_text().splitlines() if x.strip()]
    if len(texts) != 2:
        raise ValueError('Two complete phrases required')
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT/'voices'/voice['id']/ref['audio']
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    models.active_tts = 'tts-quality'
    preparation = models.prepare_tts(path, ref['text'], texts)
    pair_preparation = models.prepare_tts_pair(path, ref['text'], texts)
    controls = []
    for text in texts:
        start = time.perf_counter()
        meta = models.synthesize(text, path, ref['text'], lambda *_: None, threading.Event())
        controls.append(dict(elapsed_s=time.perf_counter()-start, synthesis=meta))
    waves, arrivals = [[], []], []
    cancelled = threading.Event()
    began = time.perf_counter()
    def output(lane, wave, rate):
        waves[lane].append(wave.copy())
        arrivals.append(dict(lane=lane, samples=len(wave), arrived_ms=(time.perf_counter()-began)*1000))
        if args.cancel_after_packets and len(arrivals) >= args.cancel_after_packets:
            cancelled.set()
    result = models.synthesize_pair(texts, path, ref['text'], output, cancelled)
    for lane in range(2):
        wave = np.concatenate(waves[lane]) if waves[lane] else np.zeros(0, np.float32)
        sf.write(args.output/f'pair-{lane}.wav', wave, 24000, subtype='PCM_16')
    after = [models.synthesize(text, path, ref['text'], lambda *_: None, threading.Event()) for text in texts]
    report = dict(texts=texts, preparation=preparation, pair_preparation=pair_preparation,
        scalar=controls, result=result, packets=arrivals,
        scalar_recovery=[a['synthesis']['codes_sha256']==b['codes_sha256'] for a,b in zip(controls, after)],
        reference_sha256=original, reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==original,
        scope='Actual reusable model pair runtime; not installed or speaker playback')
    for mid in list(models.loaded):
        models.unload(mid)
    (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('scalar','packets')}, ensure_ascii=False), flush=True)
    assert all(report['scalar_recovery']) and report['reference_unchanged']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cancel-after-packets', type=int, default=0)
    args = parser.parse_args()
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    residency = SpeechResidency()
    residency.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)
