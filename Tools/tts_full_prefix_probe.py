"""Uninstalled full-reference prefix-cache experiment, without future text.

Reuse only the causal reference-text prefix. Keep every original reference
audio code and all 16 generated codebooks. This is not overlapping target
text/audio, speculative target generation, or a new conditioning reference.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def full_prefix(runtime, reference, transcript, language, cancelled=None):
    """Same causal prefix arithmetic as QwenStream.prepare, including full refs."""
    runtime._reference(reference, transcript, language, cancelled)
    if (cancelled and cancelled.is_set()) or runtime.prefix_states is not None:
        return
    mx, model = runtime.mx, runtime.owner()
    r, talker = runtime.reference, model.talker
    common = mx.concatenate([r['prefix'], r['text']+talker.get_input_embeddings()(
        mx.array([[model.config.talker_config.codec_pad_id]]))], axis=1)
    length = common.shape[1]
    if length > 64:
        return
    cache = talker.make_cache()
    hidden = talker.model(mx.concatenate([common,
        mx.zeros((1, 64-length, common.shape[-1]), common.dtype)], axis=1), cache=cache)
    mx.eval(hidden)
    runtime.prefix_states = [tuple(mx.array(value[..., :length, :]) for value in item.state) for item in cache]
    mx.eval(runtime.prefix_states)
    if len(runtime.prefix_variants) >= 2:
        runtime.prefix_variants.pop(next(iter(runtime.prefix_variants)))
    runtime.prefix_variants[language] = runtime.prefix_states


def main(args):
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.qwen_stream import QwenStream
    from voicedock.tts import SpeechSplitter
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    args.output.mkdir(parents=True, exist_ok=False)
    texts = SpeechSplitter().feed(args.text_file.read_text().strip(), final=True)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT/'voices'/voice['id']/ref['audio']
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    models.active_tts = 'tts-quality'
    priority, residency = SpeechPriority(live_quality=0x21), SpeechResidency()
    residency.acquire(6144)
    rows = []
    try:
        with ProcessActivity():
            for mode in ('baseline', 'full-prefix', 'baseline-recovery'):
                for runtime in models.tts_streams.values():
                    runtime.clear()
                control = patch.object(QwenStream, 'prepare', full_prefix) if mode == 'full-prefix' else contextlib.nullcontext()
                with control:
                    prepared = priority.run(models.prepare_tts, (path, ref['text']))
                    runtime = models.tts_streams[models.active_tts]
                    prefix_tokens = runtime.reference['prefix'].shape[1]+runtime.reference['text'].shape[1]
                    for index, text in enumerate(texts):
                        chunks, first = [], []
                        start = time.perf_counter()
                        def output(wave, rate):
                            if not first:
                                first.append((time.perf_counter()-start)*1000)
                            chunks.append(wave.copy())
                        synthesis = priority.run(models.synthesize, (text, path, ref['text'], output, threading.Event()))
                        elapsed = time.perf_counter()-start
                        wave = np.concatenate(chunks)
                        sf.write(args.output/f'{index+1:02}-{mode}.wav', wave, 24000, subtype='PCM_16')
                        row = dict(mode=mode, index=index, text=text, preparation=prepared,
                            common_prefix_tokens=prefix_tokens, common_prefix_cached=runtime.prefix_states is not None,
                            first_pcm_ms=first[0], elapsed_s=elapsed, duration_s=len(wave)/24000,
                            rtf=elapsed/(len(wave)/24000), synthesis=synthesis)
                        rows.append(row)
                        print(mode, index, round(first[0],1), round(row['rtf'],3), flush=True)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)
    controls = [r for r in rows if r['mode']=='baseline']
    candidate = [r for r in rows if r['mode']=='full-prefix']
    recovery = [r for r in rows if r['mode']=='baseline-recovery']
    report = dict(cases=rows,
        candidate_codes_unchanged=[a['synthesis']['codes_sha256']==b['synthesis']['codes_sha256'] for a,b in zip(controls,candidate)],
        baseline_recovery=[a['synthesis']['codes_sha256']==b['synthesis']['codes_sha256'] for a,b in zip(controls,recovery)],
        reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==digest,
        scope='Actual model; test-only causal reference-prefix cache. No future target preview, no installed change, no human naturalness claim.')
    (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    assert report['reference_unchanged'] and all(report['baseline_recovery'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id',required=True)
    parser.add_argument('--text-file',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    main(parser.parse_args())
