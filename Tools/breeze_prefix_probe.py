"""Silent exact-output check of a reusable, causal reference-prefix KV cache."""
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
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


class PrefixCandidate:
    """Probe-local cache, invalidated by the exact prefix and adapter identity."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.original = runtime._prefill
        self.identity = self.states = None
        self.build_ms = 0.

    def __call__(self, prompt, cancelled):
        import mlx.core as mx
        rt = self.runtime
        rt._check(cancelled)
        reference = next(reversed(rt.references.values()))
        prefix = reference['prefix']
        identity = (reference['identity'], getattr(rt.owner(), '_vd_voice_adapter_key', None))
        if self.identity != identity:
            start = time.perf_counter()
            cache = rt.owner().backbone_model.make_cache()
            rt.owner().backbone_model(input_embeddings=prefix, cache=cache)
            states = tuple(tuple(mx.contiguous(value) for value in item.state) for item in cache)
            mx.eval(states)
            rt._check(cancelled)
            self.identity, self.states = identity, states
            self.build_ms = (time.perf_counter()-start)*1000
        cache = rt.owner().backbone_model.make_cache()
        capacity = ((prompt.shape[1]+32+255)//256)*256
        for item, state in zip(cache, self.states):
            padding = [(0,0), (0,0), (0,capacity-state[0].shape[2]), (0,0)]
            item.keys, item.values = (mx.pad(value, padding) for value in state)
            item.offset = prefix.shape[1]
        hidden = rt.owner().backbone_model(input_embeddings=prompt[:, prefix.shape[1]:], cache=cache)[:, -1, :]
        mx.eval(hidden, [item.state for item in cache])
        rt._check(cancelled)
        return hidden, cache, False


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    texts = ['现在先生成草稿，再继续修改。', '接下来，请先生成会议纪要，再生成行动清单。',
        '完成后，请检查断句是否自然，读音是否连贯，并保持同一个声音持续播放。']
    options = validate(dict(mode='clone'))
    models.active_tts = 'tts-breeze'
    report = dict(playback='none; PCM capture only', prefills=[], cases=[])
    def save(): (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    models.prepare_tts(reference, ref['text'], (texts[0],), options=options)
    rt = models._breeze_runtime()
    ordinary = rt._prefill
    candidate = PrefixCandidate(rt)
    try:
        for target in texts:
            prompt = rt._prompt(target, reference, ref['text'], '', None)
            rt.prefills.clear(); rt.prefill_bytes = 0
            start = time.perf_counter(); original, caches, _ = ordinary(prompt, None)
            mx.eval(original, [item.state for item in caches]); normal_ms = (time.perf_counter()-start)*1000
            start = time.perf_counter(); value, other, _ = candidate(prompt, None)
            candidate_ms = (time.perf_counter()-start)*1000
            original_arrays = [original, *[value for item in caches for value in item.state]]
            candidate_arrays = [value, *[value for item in other for value in item.state]]
            matching = [bool(mx.array_equal(a,b).item()) for a,b in zip(original_arrays,candidate_arrays)]
            row = dict(text=target, original_ms=normal_ms, candidate_ms=candidate_ms,
                prefix_build_ms=candidate.build_ms, all_tensors_identical=all(matching),
                hidden_identical=matching[0], differing_tensors=sum(not x for x in matching),
                max_hidden_error=float(mx.max(mx.abs(value.astype(mx.float32)-original.astype(mx.float32))).item()),
                cached_prefix_mb=mx.get_array_buffer_size(candidate.states)/1048576)
            report['prefills'].append(row); save(); print(json.dumps(row, ensure_ascii=False), flush=True)
            del caches, other, original_arrays, candidate_arrays
        if args.synthesis:
            for route, target in [('original', texts[0]), ('prefix', texts[0]),
                                  ('prefix', texts[1]), ('original', texts[1])]:
                rt.prefills.clear(); rt.prefill_bytes = 0
                rt._prefill = ordinary if route == 'original' else candidate
                chunks, arrivals = [], []
                start = time.perf_counter()
                def output(wave, rate):
                    chunks.append(wave.copy()); arrivals.append((time.perf_counter()-start)*1000)
                meta = models.synthesize(target, reference, ref['text'], output, threading.Event(), options=options)
                elapsed = time.perf_counter()-start
                wave = np.concatenate(chunks)
                row = dict(route=route, text=target, first_ms=arrivals[0], elapsed_s=elapsed,
                    audio_s=wave.size/24000, rtf=elapsed/(wave.size/24000),
                    pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(), synthesis=meta)
                report['cases'].append(row); save()
                print(json.dumps({k:v for k,v in row.items() if k != 'synthesis'}, ensure_ascii=False), flush=True)
        save()
    finally:
        rt._prefill = ordinary
        for mid in list(models.loaded): models.unload(mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--synthesis', action='store_true')
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency = SpeechResidency(); residency.acquire(6144)
    try:
        with ProcessActivity(): SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = residency.release()
        if generation is not None: residency.restore_if_idle(generation)
