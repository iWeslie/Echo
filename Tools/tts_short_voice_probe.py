"""Isolate short expressive phrases without changing words or punctuation.

Variants are test-process-only; never mutate the voice or installed runtime.
Whole-reference conditioning and a conservative main-codebook temperature are
independent controls. Human listening remains required for speaker acceptance.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


@contextmanager
def variant_control(whole_reference, temperature, decoder_snapshot=None, repetition=1.5):
    from voicedock import qwen_sampling
    original = qwen_sampling.first_codebook
    def sample(mx, logits, generated, suppress, key):
        if generated and repetition != 1.5:
            # Undo only the extra MLX ICL penalty relative to the official
            # Qwen generation configuration, keeping the identical random keys.
            ids = mx.array(list(set(generated[-64:])), mx.int32)
            values = logits[:, -1, :]
            selected = mx.take(values, ids, axis=-1)
            adjusted = mx.where(selected < 0, selected*(repetition/1.5), selected*(1.5/repetition))
            values = mx.put_along_axis(values, ids[None, :], adjusted, axis=-1)
            logits = mx.concatenate([logits[:, :-1, :], values[:, None, :]], axis=1)
        # Apply the same upstream repetition penalty/top-k policy. A temperature
        # transform before the original sampler preserves every other decision.
        # Do not rescale penalties after top-k or alter the residual predictor.
        return original(mx, logits * (.5 / temperature), generated, suppress, key)
    from voicedock.qwen_stream import QwenStream
    restore = QwenStream._restore_decoder
    def restore_full_decoder(runtime, decoder):
        reference = runtime.reference
        runtime.reference = dict(reference, decoder=decoder_snapshot)
        try:
            restore(runtime, decoder)
        finally:
            runtime.reference = reference
    from contextlib import nullcontext
    decoder_control = (patch.object(QwenStream, '_restore_decoder', restore_full_decoder)
                       if decoder_snapshot else nullcontext())
    with patch('voicedock.qwen_sampling.first_codebook', sample), decoder_control:
        if whole_reference:
            with patch('voicedock.reference_window.prepare', return_value=None):
                yield
        else:
            yield


def run(args):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.analysis import embedding
    args.output.mkdir(parents=True, exist_ok=False)
    texts = ['等等，这个结果不对！', '我们再试一次。',
             '真的成功了？', '太好了！', '请先生成年度报告，再生成长期计划。']
    controls = [('current', False, .5), ('whole-reference', True, .5),
                ('conservative-main', False, .35), ('full-decoder', False, .5),
                ('upstream-repetition', False, .5), ('whole-upstream-repetition', True, .5)]
    if args.variants:
        controls = [x for x in controls if x[0] in args.variants.split(',')]
        if not controls:
            raise ValueError('No known variants requested')
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT / 'voices' / voice['id'] / ref['audio']
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    models.active_tts = 'tts-quality'
    full_decoder, full_decoder_frames = None, None
    if any(name == 'full-decoder' for name, _, _ in controls):
        with variant_control(True, .5):
            models.prepare_tts(path, ref['text'], ())
            runtime = models.tts_streams['tts-quality']
            full_decoder = runtime.reference['decoder']
            full_decoder_frames = int(runtime.reference['codes'].shape[-1])
    rows, preparations, waves = [], [], []
    for name, whole, temperature in controls:
        repetition = 1.05 if 'upstream-repetition' in name else 1.5
        with variant_control(whole, temperature, full_decoder if name == 'full-decoder' else None, repetition):
            preparation = models.prepare_tts(path, ref['text'], texts)
            preparations.append(dict(variant=name, preparation=preparation))
            for i, text in enumerate(texts):
                chunks, arrivals, gaps = [], [], []
                start, endpoint = time.perf_counter(), None
                def output(wave, rate):
                    nonlocal endpoint
                    now = time.perf_counter()
                    if endpoint is not None:
                        gaps.append(max(0, now-endpoint)*1000)
                    endpoint = max(endpoint or now, now)+len(wave)/rate
                    arrivals.append((now-start)*1000)
                    chunks.append(wave.copy())
                meta = models.synthesize(text, path, ref['text'], output, threading.Event())
                wave = np.concatenate(chunks)
                sf.write(args.output / f'{i+1:02}-{name}.wav', wave, 24000, subtype='PCM_16')
                waves.append(wave)
                rows.append(dict(index=i+1, variant=name, text=text, temperature=temperature, repetition_penalty=repetition,
                    first_ms=arrivals[0], elapsed_s=time.perf_counter()-start,
                    max_supply_gap_ms=max(gaps, default=0), synthesis=meta,
                    decoder_reference_frames=full_decoder_frames if name == 'full-decoder' else meta['reference_tokens']))
                print(i+1, name, 'streamed', flush=True)
    models.unload('tts-quality')
    audio, rate = sf.read(path, dtype='float32')
    reference_vec = embedding(resample_poly(audio, 16000, rate).astype(np.float32))
    vecs = []
    for row, wave in zip(rows, waves):
        vec = embedding(resample_poly(wave, 2, 3).astype(np.float32))
        vecs.append(vec)
        row['reference_cosine'] = float(vec @ reference_vec)
    for row, vec in zip(rows, vecs):
        control = next((i for i, r in enumerate(rows) if r['variant']=='current' and r['index']==row['index']), None)
        row['current_cosine'] = float(vec @ vecs[control]) if control is not None else None
    models.unload('speaker')
    for row, wave in zip(rows, waves):
        row['transcript'] = models.transcribe(resample_poly(wave, 2, 3).astype(np.float32))
        print(row['index'], row['variant'], row['transcript'], flush=True)
    for mid in list(models.loaded):
        models.unload(mid)
    report = dict(preparations=preparations, cases=rows, reference_sha256=digest,
        reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==digest,
        scope='Candidate diagnosis only. No perceptual acceptance or app installation.')
    (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--variants', help='Comma-separated isolated controls to run')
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
