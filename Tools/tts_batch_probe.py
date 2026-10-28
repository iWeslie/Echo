"""Isolated two-lane feasibility probe, never used by the installed app.

Both lanes retain the original reference decoder state, all 16 codebooks,
per-lane random keys, and the complete text prefill. Record code differences
before considering throughput; this probe does not establish perceptual quality.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def probe(args):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.models import models
    from voicedock.qwen_stream import FrameCache
    from voicedock.qwen_sampling import first_codebook
    from voicedock.tts import model_text, readout_seed
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    from voicedock.speech_packets import PacketSchedule

    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    path = store.ROOT / 'voices' / voice['id'] / ref['audio']
    reference_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    texts = ['请先生成年度报告，再生成长期计划。',
             '请先生成工作报告，再生成项目计划。',
             '请先生成测试报告，再生成工作计划。']
    if args.text_file:
        texts = [line.strip() for line in args.text_file.read_text().splitlines() if line.strip()]
        if len(texts) != 2:
            raise ValueError('Supply exactly two complete test phrases')
    models.active_tts = 'tts-quality'
    preparation = models.prepare_tts(path, ref['text'], texts)
    model = models.loaded[models.active_tts]
    runtime = models.tts_streams[models.active_tts]
    plans = [runtime.prompt_cache[runtime._prompt_key(model_text(text),
        'Chinese' if re.search(r'[\u3400-\u9fff]', text) else 'auto')] for text in texts]
    length = plans[0]['states'][0][0].shape[2]
    match = 1 if args.text_file else next((i for i in range(1, len(plans)) if plans[i]['states'][0][0].shape[2] == length), 0)
    texts, plans = [texts[0], texts[match]], [plans[0], plans[match]]
    solo, solo_audio = [], []
    for i, text in enumerate(texts):
        chunks = []
        start = time.perf_counter()
        meta = models.synthesize(text, path, ref['text'], lambda a, sr: chunks.append(a.copy()), threading.Event())
        solo.append(dict(elapsed_s=time.perf_counter()-start, synthesis=meta))
        wave = np.concatenate(chunks)
        solo_audio.append(wave)
        sf.write(args.output / f'solo-{i}.wav', wave, 24000, subtype='PCM_16')

    t, cfg = model.talker, model.config.talker_config
    prompt_lengths = [p['states'][0][0].shape[2] for p in plans]
    longest = max(prompt_lengths)
    valid_prefix = mx.arange(longest)[None, :] < mx.array(prompt_lengths)[:, None]
    def restore_cache():
        cache = t.make_cache()
        for layer, item in enumerate(cache):
            item.state = tuple(mx.concatenate([
                mx.pad(p['states'][layer][j], [(0, 0), (0, 0), (0, longest-prompt_lengths[b]), (0, 0)])
                for b, p in enumerate(plans)], axis=0) for j in (0, 1))
        return cache
    raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
    def restore_decoder():
        runtime._restore_decoder(raw)
        for module, field, value in runtime.reference['decoder'][0]:
            assert value.shape[0] == 1
            setattr(module, field, mx.repeat(value, 2, axis=0))
        for item in raw._transformer_cache:
            item.state = tuple(mx.repeat(value, 2, axis=0) for value in item.state)
    logits = mx.concatenate([p['logits'] for p in plans], axis=0)
    hidden = mx.concatenate([p['hidden'] for p in plans], axis=0)
    pad = mx.repeat(runtime.reference['pad'], 2, axis=0)

    def residual(hidden, first, keys):
        residual_cache = [FrameCache(mx) for _ in t.code_predictor.model.layers]
        codes = [first]
        for group in range(cfg.num_code_groups - 1):
            embed = t.get_input_embeddings()(first) if group == 0 else t.code_predictor.codec_embedding[group-1](codes[-1])
            inputs = mx.concatenate([hidden, embed], axis=1) if group == 0 else embed
            values, _, _ = t.code_predictor(inputs, cache=residual_cache, generation_step=group)
            values = values[:, -1, :] / .9
            mask = mx.argpartition(-values, kth=49, axis=-1)[..., 50:]
            values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
            pairs = [mx.random.split(k) for k in keys]
            keys = tuple(p[0] for p in pairs)
            codes.append(mx.concatenate([mx.random.categorical(values[b:b+1], key=pairs[b][1])[:, None] for b in range(2)]))
        embedding = t.get_input_embeddings()(first)
        for group, code in enumerate(codes[1:]):
            embedding = embedding + t.code_predictor.codec_embedding[group](code)
        return mx.concatenate(codes, axis=1), embedding, keys

    residual = mx.compile(residual)
    # Compile shapes with dummy conditions, restoring decoder before live work.
    warm_started = time.perf_counter()
    key = mx.random.key(readout_seed('', path, ref['text'], models.active_tts))
    mx.eval(residual(mx.zeros_like(hidden), mx.zeros((2, 1), mx.int32), (key, key)))
    warm_cache = restore_cache()
    for step in (1, 2, 3):
        positions = mx.array(prompt_lengths, mx.int32)[:, None] + step - 1
        valid = mx.concatenate([valid_prefix, mx.ones((2, step), mx.bool_)], axis=1)
        mask = mx.where(valid[:, None, None, :], 0., -float('inf')).astype(hidden.dtype)
        mx.eval(t(mx.zeros_like(hidden), cache=warm_cache, position_ids=positions, mask=mask))
    del warm_cache
    for count in (1, 2, 3):
        restore_decoder()
        reference_codes = mx.repeat(runtime.reference['codes'][..., :count], 2, axis=0)
        reference_codes = mx.transpose(mx.contiguous(mx.transpose(reference_codes, (0, 2, 1))), (0, 2, 1))
        mx.eval(raw.streaming_step(reference_codes))
    restore_decoder()
    cache = restore_cache()
    warm_ms = (time.perf_counter()-warm_started)*1000
    keys = (key, key)
    generated, code_rows, waves = [[], []], [[], []], [[], []]
    done, pending, lengths, arrivals, gaps = [False, False], [], [], [], []
    cancelled = getattr(args, 'cancelled', None) or threading.Event()
    from voicedock.paired_pcm import OrderedPairPCM
    ordered_packets = []
    def ordered_output(lane, wave, sample_rate):
        ordered_packets.append(dict(lane=lane, samples=len(wave), arrived_ms=(time.perf_counter()-started)*1000))
        callback = getattr(args, 'packet_output', None)
        if callback:
            callback(lane, wave, sample_rate)
    order = OrderedPairPCM(ordered_output, cancelled)
    schedule = PacketSchedule()
    suppress = [i for i in range(cfg.vocab_size-1024, cfg.vocab_size) if i != cfg.codec_eos_token_id]
    started, endpoint = time.perf_counter(), None
    def emit():
        nonlocal endpoint
        before = time.perf_counter()
        wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)
        mx.eval(wave)
        cost = (time.perf_counter()-before)*1000
        now = time.perf_counter()
        for lane in range(2):
            count = sum(pair[lane] for pair in lengths)
            if count:
                packet = np.asarray(wave[lane, :count*1920]).copy()
                waves[lane].append(packet)
                order.emit(lane, packet, 24000)
        count = sum(pair[0] for pair in lengths)
        if count:
            arrivals.append((now-started)*1000)
            if endpoint is not None:
                gaps.append(max(0, now-endpoint)*1000)
            endpoint = max(endpoint or now, now) + count*.08
        schedule.sent(wave.shape[1], now, cost)
        pending.clear(); lengths.clear()
        if args.cancel_after_packets and len(arrivals) >= args.cancel_after_packets:
            cancelled.set()
    try:
        for step in range(4096):
            if cancelled.is_set():
                break
            before = time.perf_counter()
            if step:
                if prompt_lengths[0] == prompt_lengths[1]:
                    logits, hidden = t(emb, cache=cache)
                else:
                    # Right-pad physical KV storage without rotating any keys.
                    # Each lane's query keeps its original logical position;
                    # the padding gap is excluded from attention at every step.
                    positions = mx.array(prompt_lengths, mx.int32)[:, None] + step - 1
                    valid = mx.concatenate([valid_prefix, mx.ones((2, step), mx.bool_)], axis=1)
                    mask = mx.where(valid[:, None, None, :], 0., -float('inf')).astype(emb.dtype)
                    logits, hidden = t(emb, cache=cache, position_ids=positions, mask=mask)
            pairs = [first_codebook(mx, logits[b:b+1], generated[b], suppress, keys[b]) for b in range(2)]
            first = mx.concatenate([p[0] for p in pairs])
            keys = tuple(p[1] for p in pairs)
            codes, codec, keys = residual(hidden[:, -1:, :], first, keys)
            emb = codec + pad
            mx.eval(codes, emb, first, keys)
            tokens = first[:, 0].tolist()
            active = []
            for b in range(2):
                done[b] |= tokens[b] == cfg.codec_eos_token_id
                active.append(not done[b])
                if not done[b]:
                    generated[b].append(tokens[b]); code_rows[b].append(codes[b:b+1])
            if not all(done):
                pending.append(mx.where(mx.array(active)[:, None], codes, mx.zeros_like(codes)))
                lengths.append(active)
            schedule.computed((time.perf_counter()-before)*1000)
            newly_finished = [b for b in range(2) if done[b] and not order.finished[b]]
            # Flush a finished lane's pending tail before releasing the next
            # sentence. Do not hold a shorter first lane until both reach EOS.
            if pending and (newly_finished or schedule.ready(len(pending), time.perf_counter())):
                emit()
            for b in newly_finished:
                order.finish(b)
            if all(done):
                break
        else:
            raise RuntimeError('No natural EOS in batch probe')
        if pending:
            emit()
    finally:
        raw.reset_streaming_state()
        if cancelled.is_set():
            order.clear()
    elapsed = time.perf_counter()-started
    records = []
    for b in range(2):
        wave = np.concatenate(waves[b])
        sf.write(args.output / f'batch-{b}.wav', wave, 24000, subtype='PCM_16')
        digest = hashlib.sha256(np.asarray(mx.concatenate(code_rows[b], axis=0).astype(mx.uint16)).tobytes()).hexdigest()
        records.append(dict(codes_identical=digest == solo[b]['synthesis']['codes_sha256'],
            codes_sha256=digest, duration_s=len(wave)/24000,
            max_sample_error=float(np.abs(wave-solo_audio[b]).max()) if wave.shape == solo_audio[b].shape else None))
    after = []
    for text in texts:
        start = time.perf_counter()
        meta = models.synthesize(text, path, ref['text'], lambda a, sr: None, threading.Event())
        after.append(dict(elapsed_s=time.perf_counter()-start, synthesis=meta))
    from voicedock.memory_usage import process_memory, available_memory_mb, system_memory_pressure_level, mlx_memory
    report = dict(texts=texts, preparation=preparation, batch_shape_warm_ms=warm_ms,
        prepared_target_audio=False, prompt_lengths=prompt_lengths, solo=solo, lanes=records, elapsed_s=elapsed,
        solo_after=after,
        cancelled=cancelled.is_set(), reference_sha256=reference_digest,
        ordered_packets=ordered_packets, future_pcm_peak_bytes=order.peak_bytes,
        future_pcm_pending_bytes=order.buffered_bytes,
        reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==reference_digest,
        num_codebooks=cfg.num_code_groups, model=models.active_tts,
        first_lane_packet_ms=arrivals[0], first_lane_max_supply_gap_ms=max(gaps, default=0),
        total_throughput_rtf=elapsed/sum(r['duration_s'] for r in records),
        all_codes_identical=all(r['codes_identical'] for r in records),
        process_memory=process_memory(os.getpid()), available_mb=available_memory_mb(),
        pressure=system_memory_pressure_level(),
        mlx_active_mb=mx.get_active_memory()/1048576, mlx_peak_mb=mx.get_peak_memory()/1048576,
        mlx_memory=mlx_memory(),
        scope='Experimental two-lane computation, not installed or actual speaker playback')
    (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({k:v for k,v in report.items() if k != 'solo'}, ensure_ascii=False), flush=True)
    for mid in list(models.loaded):
        models.unload(mid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--text-file', type=Path)
    parser.add_argument('--cancel-after-packets', type=int, default=0)
    args = parser.parse_args()
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    residency = SpeechResidency()
    residency.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x21).run(probe, (args,))
    finally:
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)


if __name__ == '__main__':
    main()
