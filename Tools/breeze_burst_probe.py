"""Silent bounded acoustic-burst experiment, never installed as an engine.

The initial six 80 ms packets keep their original streaming cadence. Later
packets retain the original configured frame count. The experiment
builds these frames together on the GPU, avoiding a Python readback at each
frame. All weights, random draws, 16 codebooks and codec state are retained.
EOS may compute a packet's discarded tail; none is published or reused.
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
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


class BurstFrame:
    def __init__(self, runtime, options, capacity, count):
        import mlx.core as mx
        from voicedock.breeze_backbone import _DecodeCache
        model = runtime.owner()
        dtype = model.backbone_model.norm.weight.dtype
        depth = runtime.compiled_depth
        if not depth:
            raise ValueError('Prepare the original depth graph first')

        def burst(hidden, buffers, position, seen, key):
            frames, firsts = [], []
            for _ in range(count):
                logits = model.lm_head(hidden)
                penalty = options['repetition_penalty']
                if penalty != 1:
                    changed = mx.where(logits < 0, logits*penalty, logits/penalty)
                    logits = mx.where(seen[None, :], changed, logits)
                first, key = runtime._sample(logits, options, key, allow_eos=True)
                # EOS is terminal. A valid placeholder only prevents speculative
                # post-EOS work from indexing outside an embedding table.
                safe_first = mx.where(first == model.vocab_size, mx.zeros_like(first), first)
                codes, key = depth(hidden, safe_first.reshape(1), key)
                firsts.append(first.reshape(()))
                frames.append(codes)
                seen = seen | (mx.arange(seen.size) == first.reshape(()))
                embeds = model.backbone_model.embed_tokens(codes[None, None, :]).astype(dtype)
                states = [_DecodeCache(position, keys, values) for keys, values in buffers]
                mask = mx.arange(capacity) <= position
                for layer, state in zip(model.backbone_model.layers, states):
                    embeds = layer(embeds, mask, state)
                hidden = model.backbone_model.norm(embeds)[:, -1, :]
                buffers = tuple((state.keys, state.values) for state in states)
                position = position + 1
            return mx.stack(frames), mx.stack(firsts), hidden, buffers, seen, key

        self.graph = mx.compile(burst)


def run(args):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.breeze_options import validate
    from voicedock.models import models

    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice('voice_8aac2ca47ee940c0')
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    options = validate(dict(mode='clone'))
    chunk = max(1, round(options['chunk_ms']/80))
    report = dict(production_enabled=False, audio_played=False, cases=[], warm_ms={})

    def save():
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')

    try:
        models.active_tts = 'tts-breeze'
        models.prepare_tts(reference, ref['text'], args.texts, options=options)
        runtime, model = models._breeze_runtime(), models.loaded['tts-breeze']
        graphs = {}

        def context(text):
            prompt = runtime._prompt(text, reference, ref['text'], '', None)
            hidden, cache, _ = runtime._prefill(prompt, None)
            buffers = tuple((state.keys, state.values) for state in cache)
            return hidden, buffers, mx.array(cache[0].offset, mx.int32), mx.zeros((model.lm_head.weight.shape[0],), mx.bool_), mx.random.key(options['seed'])

        # Preparation only. Discard every warm-up code and all KV state.
        for text in args.texts:
            state = context(text)
            for count in (1, chunk):
                identity = (state[1][0][0].shape[2], count)
                if identity not in graphs:
                    graph = BurstFrame(runtime, options, identity[0], count)
                    start = time.perf_counter()
                    mx.eval(graph.graph(*state))
                    report['warm_ms'][str(identity)] = (time.perf_counter()-start)*1000
                    graphs[identity] = graph
            save()

        def synthesize(text, output):
            hidden, buffers, position, seen, key = context(text)
            offset = int(position.item())
            capacity = buffers[0][0].shape[2]
            decoder = model.audio_tokenizer.decoder
            decoder.reset_streaming_state()
            count, digest, groups = 0, hashlib.sha256(), []
            limit = round(options['max_audio_seconds']*12.5)
            began = time.perf_counter()
            try:
                while count < limit:
                    length = 1 if count < 6 else min(chunk, limit-count)
                    if offset+length > capacity:
                        raise ValueError('QA context capacity exceeded; never overwrite KV')
                    identity = (capacity, length)
                    if identity not in graphs:
                        graphs[identity] = BurstFrame(runtime, options, capacity, length)
                    start = time.perf_counter()
                    codes, firsts, hidden, buffers, seen, key = graphs[identity].graph(hidden, buffers, position, seen, key)
                    values = firsts.tolist()
                    actual = values.index(model.vocab_size) if model.vocab_size in values else length
                    groups.append(dict(frames=length, valid_frames=actual, compute_ms=(time.perf_counter()-start)*1000))
                    if actual:
                        valid = codes[:actual]
                        digest.update(np.asarray(valid, dtype='<i4').tobytes())
                        wave = model._audio_vector(decoder.streaming_step(valid.transpose(1, 0)[None, :, :]))
                        mx.eval(wave)
                        output(np.asarray(wave, dtype=np.float32), 24000)
                        count += actual
                    if actual < length:
                        break
                    offset += length
                    position = mx.array(offset, mx.int32)
                else:
                    raise ValueError('QA duration limit reached')
            finally:
                decoder.reset_streaming_state()
            return dict(codes_sha256=digest.hexdigest(), frames=count, groups=groups, generation_ms=(time.perf_counter()-began)*1000)

        for text in args.texts:
            for route in args.routes:
                waves, packets = [], []
                began = time.perf_counter()
                def output(wave, rate):
                    if rate != 24000 or not np.isfinite(wave).all():
                        raise ValueError('Invalid audio packet')
                    waves.append(wave.copy())
                    packets.append(dict(arrival_ms=(time.perf_counter()-began)*1000, samples=wave.size))
                if route == 'original':
                    meta = models.synthesize(text, reference, ref['text'], output, threading.Event(), options=options)
                else:
                    meta = synthesize(text, output)
                elapsed = time.perf_counter()-began
                wave = np.concatenate(waves)
                play_until, gaps = packets[0]['arrival_ms'], []
                for packet in packets:
                    gaps.append(max(0, packet['arrival_ms']-play_until))
                    play_until = max(play_until, packet['arrival_ms'])+packet['samples']/24
                row = dict(route=route, text=text, elapsed_s=elapsed, audio_s=wave.size/24000,
                    rtf=elapsed/(wave.size/24000), first_ms=packets[0]['arrival_ms'], packets=packets,
                    total_supply_gap_ms=sum(gaps), max_supply_gap_ms=max(gaps),
                    pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(), meta=meta)
                report['cases'].append(row)
                save()
                sf.write(args.output/f'{len(report["cases"]):02}-{route}.wav', wave, 24000, subtype='PCM_16')
                print(json.dumps({k:row[k] for k in ('route','text','elapsed_s','audio_s','rtf','first_ms','total_supply_gap_ms')}, ensure_ascii=False), flush=True)
        comparisons = []
        for text in args.texts:
            rows = [row for row in report['cases'] if row['text'] == text]
            comparisons.append(dict(text=text,
                pcm_equal=len({row['pcm_sha256'] for row in rows}) == 1,
                codes_equal=len({row['meta']['codes_sha256'] for row in rows}) == 1))
        report['comparisons'] = comparisons
        report['all_identity_passed'] = all(row['pcm_equal'] and row['codes_equal'] for row in comparisons)
        report['sustained_realtime_passed'] = all(row['rtf'] < 1 and row['max_supply_gap_ms'] < 20 for row in report['cases'] if row['route'] == 'burst')
        save()
    finally:
        for mid in list(models.loaded):
            models.unload(mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--texts', nargs='+', default=['现在先生成草稿，再继续修改。', '完成后，请检查断句是否自然，读音是否连贯，并保持同一个声音持续播放。'])
    parser.add_argument('--routes', nargs='+', choices=('original', 'burst'), default=['original', 'burst', 'burst', 'original'])
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease = SpeechResidency()
    lease.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = lease.release()
        if generation is not None:
            lease.restore_if_idle(generation)
