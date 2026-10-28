"""Offline QA: isolate conditioning and the pinned upstream generation loop.

No candidate is installed. Both paths stream, use the same original reference,
all sixteen codebooks, and the same local RNG sequence and temperatures. The
upstream decoder is primed with the original reference to match the app.
Real Fn dictation preempts this optional process; editor and clipboard APIs
are never accessed. Subjective speaker identity is not inferred from a score.
"""
import argparse
from contextlib import contextmanager, nullcontext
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


class Deferred(Exception):
    pass


def joint_projection_prompt(runtime, text):
    """QA-only minimal change: project reference and target text in one call."""
    mx, model = runtime.mx, runtime.owner()
    r, t, cfg = runtime.reference, model.talker, model.config.talker_config
    transcript = runtime.window['text'] if runtime.window else runtime.key[1]
    ref_ids = mx.array(model.tokenizer.encode(
        f'<|im_start|>assistant\n{transcript}<|im_end|>\n'))[None, 3:-2]
    target_ids = mx.array(model.tokenizer.encode(
        f'<|im_start|>assistant\n{text}<|im_end|>\n<|im_start|>assistant\n'))[None, 3:-5]
    hidden = t.text_projection(t.get_text_embeddings()(mx.concatenate([ref_ids, target_ids], axis=1)))
    text_emb = mx.concatenate([hidden, r['eos']], axis=1)
    icl = mx.concatenate([text_emb + t.get_input_embeddings()(mx.array([[cfg.codec_pad_id]])),
                          r['codec'] + r['pad']], axis=1)
    return mx.concatenate([r['prefix'], icl], axis=1), t.make_cache()


@contextmanager
def reference_attention_bias(runtime, text, strength):
    """QA hypothesis: increase original conditioning attention for target queries.

    Reference-prefill queries stay unchanged. The final prefill query and each
    generated target query get an additive logit bias only for reference codec
    positions and the original speaker token. No target/future audio exists.
    Zero is an explicit-mask control, not a claimed quality improvement.
    """
    if strength is None:
        yield
        return
    import mlx.nn as nn
    mx, model = runtime.mx, runtime.owner()
    prompt, _ = joint_projection_prompt(runtime, text)
    length = prompt.shape[1]
    ref_start = length-runtime.reference['codes'].shape[-1]
    speaker = runtime.reference['prefix'].shape[1]-2
    owner = model.talker.model
    original = type(owner).__call__

    def call(instance, inputs_embeds, position_ids=None, mask=None, cache=None, attention_mask=None):
        if instance is not owner:
            return original(instance, inputs_embeds, position_ids, mask, cache, attention_mask)
        offset = cache[0].offset if cache else 0
        count = inputs_embeds.shape[1]
        if offset+count >= length:
            keys = mx.arange(offset+count)[None, :]
            queries = (offset+mx.arange(count))[:, None]
            if mask is None:
                mask = (nn.MultiHeadAttention.create_additive_causal_mask(count).astype(inputs_embeds.dtype)
                        if count > 1 else mx.zeros((count, offset+count), inputs_embeds.dtype))
            selected = ((keys >= ref_start) & (keys < length)) | (keys == speaker)
            active = queries >= length-1
            mask = mask+mx.where(active & selected, strength, 0.).astype(inputs_embeds.dtype)
        return original(instance, inputs_embeds, position_ids, mask, cache, attention_mask)

    with patch.object(type(owner), '__call__', call):
        yield


def main(args):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from voicedock import store
    from voicedock.memory_usage import available_memory_mb, mlx_memory
    from voicedock.models import models
    from mlx_audio.utils import load_audio
    from voicedock.qwen_sampling import first_codebook
    from voicedock.qwen_stream import QwenStream
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.tts import model_text, readout_seed

    status = store.ROOT / 'dictation-status.json'

    def speaking():
        try:
            return json.loads(status.read_text()).get('stage') not in (
                'finished', 'cancelled', 'error', 'idle')
        except (OSError, ValueError):
            return False

    deadline, idle_since = time.monotonic()+args.wait_for_idle, None
    while True:
        live, available = speaking(), available_memory_mb() or 0
        now = time.monotonic()
        if not live and available >= 8192:
            idle_since = idle_since or now
            if not args.wait_for_idle or now-idle_since >= 1.5:
                break
        else:
            idle_since = None
        if now >= deadline:
            raise Deferred(f'Admission deferred: live_dictation={live}, available_mb={available:.0f}, minimum_mb=8192')
        time.sleep(.2)
    args.output.mkdir(parents=True, exist_ok=args.resume)
    voice = store.voice(args.voice_id)
    if args.adapter:
        from voicedock.voice_training_data import require_training_ready
        review_path=store.ROOT/'voices'/voice['id']/'source-review.json'
        require_training_ready(json.loads(review_path.read_text()) if review_path.exists() else None)
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    tracked = [reference, reference.parent.parent / 'voice.json',
               reference.parent.parent / 'source-review.json']
    originals = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in tracked if p.exists()}
    texts = json.loads(args.texts_file.read_text())
    seed = readout_seed('', reference, ref['text'], 'tts-quality')
    adapter_files = ({str(args.adapter/name): hashlib.sha256((args.adapter/name).read_bytes()).hexdigest()
                     for name in ('acceptance.json','adapter.safetensors')} if args.adapter else None)
    signature = hashlib.sha256(json.dumps(dict(
        originals=originals, texts=texts, modes=args.modes, seed=seed,
        revision=models.entry('tts-quality')['revision'],
        bias=args.reference_attention_bias,
        warm_kernels=args.warm_kernels,
        adapter=adapter_files,
        adapter_loader=hashlib.sha256(Path(__file__).with_name('tts_voice_identity_probe.py').read_bytes()).hexdigest(),
        tool=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), sort_keys=True).encode()).hexdigest()
    report = dict(schema=1, installed=False, quality_accepted=False,
                  model='tts-quality', cases=[], prompt_audit=[],
                  inference_signature=signature, reference_attention_bias=args.reference_attention_bias)
    saved = args.output/'acceptance.json'
    if args.resume and saved.exists():
        old = json.loads(saved.read_text())
        if old.get('inference_signature') != signature:
            raise ValueError('QA resume conditions changed; keep this output and start a new candidate')
        for row in old['cases']:
            path = args.output/row['audio']
            if hashlib.sha256(path.read_bytes()).hexdigest() != row.get('audio_sha256'):
                raise ValueError('Completed QA audio changed; refusing to resume')
        report = old
        for field in ('error', 'deferred', 'reason'):
            report.pop(field, None)
        if not args.audit_only and len(report['cases']) == len(texts)*len(args.modes):
            print('All completed QA audio verified; no model reload needed', flush=True)
            return
    priority, residency = SpeechPriority(live_quality=0x11), SpeechResidency()
    cancel, done = threading.Event(), threading.Event()
    reasons = []

    def check():
        if cancel.is_set():
            raise Deferred(reasons[0])

    def watch():
        while not done.wait(.1):
            reason = ('real Fn dictation' if speaking() else
                      'less than 4 GiB available' if (available_memory_mb() or 0) < 4096 else None)
            if reason:
                reasons.append(reason)
                cancel.set()
                return

    def run(function, *arguments):
        check()
        result = priority.run(function, arguments)
        check()
        return result

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        residency.acquire(6144)
        run(models.load, 'tts-quality')
        if args.adapter:
            from tts_voice_identity_probe import load_probe_adapter
            report['adapter'] = run(load_probe_adapter,args.adapter,'tts-quality',voice['id'],originals[str(reference)])
        model = models.loaded['tts-quality']
        runtime = QwenStream(model, mx, cache_path=None)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        run(runtime.prepare, reference, ref['text'], 'Chinese', cancel)
        source = load_audio(str(reference), sample_rate=model.sample_rate)
        ref_codes = runtime.reference['codes']
        report.update(reference_sha256=originals[str(reference)], seed=seed,
                      reference_frames=int(ref_codes.shape[-1]),
                      pinned_revision=models.entry('tts-quality')['revision'])
        if args.warm_kernels:
            def warm():
                # Existing product warm-up, attached to this QA-only runtime so
                # reference cache writes stay disabled. No future target text.
                models.tts_streams['tts-quality']=runtime
                prepared=models.prepare_tts(reference,ref['text'],(),cancel)
                # Short complete references have no cached prefix variants;
                # warm their full prefill and one-query decode explicitly.
                t=model.talker
                hidden_size=model.config.talker_config.hidden_size
                dtype=runtime.reference['prefix'].dtype
                for count in (128,192,256):
                    check()
                    cache=t.make_cache()
                    logits,hidden=t(mx.zeros((1,count,hidden_size),dtype),cache=cache)
                    mx.eval(logits,hidden,[item.state for item in cache])
                    logits,hidden=t(mx.zeros((1,1,hidden_size),dtype),cache=cache)
                    mx.eval(logits,hidden,[item.state for item in cache])
                raw.reset_streaming_state()
                return dict(product_warmup=prepared,full_reference_shapes=[128,192,256],future_target_text_used=False)
            report['kernel_warmup']=run(warm)
        if args.source_json:
            sources = json.loads(args.source_json.read_text())['sources']
            vectors = []
            for entry in [dict(id='original', path=str(reference), sha256=originals[str(reference)])]+sources:
                check()
                path = Path(entry['path'])
                if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                    raise ValueError('Reviewed source checksum changed')
                vector = run(model.extract_speaker_embedding, load_audio(str(path), sample_rate=24000))
                values = np.asarray(vector.astype(mx.float32)).reshape(-1)
                vectors.append((entry['id'], values))
            report['speaker_vector_audit'] = dict(
                ids=[name for name, _ in vectors], norms=[float(np.linalg.norm(v)) for _, v in vectors],
                cosine=[[float(a@b/(np.linalg.norm(a)*np.linalg.norm(b))) for _, b in vectors] for _, a in vectors],
                scope='Model speaker vectors only, not a speaker identity acceptance')

        for index, text in enumerate(texts):
            completed = {row['mode'] for row in report['cases'] if row['index'] == index}
            if not args.audit_only and set(args.modes) <= completed:
                continue
            text_for_model = model_text(text)

            def compare_prompt():
                ours, _ = runtime._prompt(text_for_model)
                theirs, trailing, pad, codes = model._prepare_icl_generation_inputs(
                    text_for_model, source, ref['text'], 'Chinese')
                joint, _ = joint_projection_prompt(runtime, text_for_model)
                mx.eval(ours, theirs, trailing, pad, codes, joint)
                a, b = np.asarray(ours.astype(mx.float32)), np.asarray(theirs.astype(mx.float32))
                changed = np.flatnonzero(np.any(a[0] != b[0], axis=-1)).tolist()
                return dict(index=index, shape=list(a.shape), bit_equal=bool(np.array_equal(a, b)),
                            max_absolute_error=float(np.max(np.abs(a-b))),
                            rms_error=float(np.sqrt(np.mean((a-b)**2))),
                            changed_rows=changed,
                            joint_projection_bit_equal=bool(np.array_equal(np.asarray(joint.astype(mx.float32)), b)),
                            reference_codes_equal=bool(np.array_equal(np.asarray(codes), np.asarray(ref_codes))),
                            trailing_equal=bool(np.array_equal(np.asarray(trailing.astype(mx.float32)),
                                                               np.asarray(runtime.reference['pad'].astype(mx.float32)))))

            if not any(row['index'] == index for row in report['prompt_audit']):
                report['prompt_audit'].append(run(compare_prompt))
            for mode in ([] if args.audit_only else args.modes):
                if mode in completed:
                    continue
                waves, arrivals, captured_codes = [], [], []
                started = time.perf_counter()

                def generate():
                    if mode in ('app-loop', 'app-upstream-prompt', 'joint-projection'):
                        def upstream_prompt(target):
                            inputs, _, _, _ = model._prepare_icl_generation_inputs(
                                target, source, ref['text'], 'Chinese')
                            return inputs, model.talker.make_cache()
                        control = (patch.object(runtime, '_prompt', upstream_prompt)
                                   if mode == 'app-upstream-prompt' else
                                   patch.object(runtime, '_prompt', lambda target: joint_projection_prompt(runtime, target))
                                   if mode == 'joint-projection' else nullcontext())
                        with control, reference_attention_bias(runtime, text_for_model, args.reference_attention_bias):
                            generator = runtime.generate(text_for_model, reference, ref['text'],
                                                         'Chinese', cancel, seed=seed)
                            try:
                                for result in generator:
                                    check()
                                    waves.append(np.asarray(result.audio).copy())
                                    arrivals.append((time.perf_counter()-started)*1000)
                            finally:
                                generator.close()
                        return runtime.codes_digest

                    key = mx.random.key(seed)

                    def sample(logits, temperature=.9, top_k=50, top_p=1.,
                               repetition_penalty=1., generated_tokens=None,
                               suppress_tokens=None):
                        nonlocal key
                        check()
                        if suppress_tokens is not None:
                            value, key = first_codebook(mx, logits, generated_tokens or [], suppress_tokens, key)
                            return value
                        values = logits[:, -1, :] / .9
                        mask = mx.argpartition(-values, kth=49, axis=-1)[..., 50:]
                        values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
                        pair = mx.random.split(key)
                        key = pair[0]
                        return mx.random.categorical(values, key=pair[1])[:, None]

                    original_step = raw.streaming_step
                    primed = False

                    def step(codes):
                        nonlocal primed
                        check()
                        if not primed:
                            for start in range(0, ref_codes.shape[-1], 50):
                                mx.eval(original_step(ref_codes[..., start:start+50]))
                            primed = True
                        captured_codes.append(np.asarray(codes).copy())
                        return original_step(codes)

                    def app_prompt(text, ref_audio, ref_text, language):
                        inputs, _ = runtime._prompt(text)
                        return inputs, runtime.reference['pad'], runtime.reference['pad'], ref_codes

                    prompt_control = (patch.object(model, '_prepare_icl_generation_inputs', app_prompt)
                                      if mode == 'upstream-app-prompt' else nullcontext())
                    with patch.object(model, '_sample_token', sample), patch.object(raw, 'streaming_step', step), prompt_control:
                        generator = model._generate_icl(text_for_model, source, ref['text'],
                            language='Chinese', stream=True, streaming_interval=.08)
                        try:
                            for result in generator:
                                check()
                                waves.append(np.asarray(result.audio).copy())
                                arrivals.append((time.perf_counter()-started)*1000)
                        finally:
                            generator.close()
                            raw.reset_streaming_state()
                    codes = np.concatenate(captured_codes, axis=-1)
                    ordered = np.transpose(codes, (0, 2, 1)).reshape(-1, 16).astype(np.uint16)
                    return hashlib.sha256(ordered.tobytes()).hexdigest()

                digest = run(generate)
                wave = np.concatenate(waves)
                compute_ms = (time.perf_counter()-started)*1000
                def supply_gap(buffer_ms):
                    endpoint = arrivals[0]+buffer_ms
                    largest = 0.
                    for arrival, packet in zip(arrivals, waves):
                        largest = max(largest, max(0., arrival-endpoint))
                        endpoint = max(endpoint, arrival)+len(packet)/24
                    return largest
                filename = f'{index+1:02}-{mode}.wav'
                sf.write(args.output / filename, wave, 24000, subtype='PCM_16')
                row = dict(index=index, text=text, mode=mode, audio=filename,
                           audio_sha256=hashlib.sha256((args.output/filename).read_bytes()).hexdigest(),
                           duration_s=len(wave)/24000, elapsed_s=time.perf_counter()-started,
                           first_pcm_ms=arrivals[0], codes_sha256=digest,
                           chunks=len(waves), original_reference_primed=True,
                           compute_ms=compute_ms,
                           model_supply_gap_ms=supply_gap(0),
                           model_supply_gap_600ms_buffer_ms=supply_gap(600),
                           packet_trace=[dict(ready_ms=arrival,samples=len(packet))
                                         for arrival,packet in zip(arrivals,waves)])
                report['cases'].append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                model._icl_cache.clear()
        report['memory'] = mlx_memory()
    except Deferred as error:
        report.update(deferred=True, reason=str(error))
        raise
    except Exception as error:
        report.update(error=repr(error))
        raise
    finally:
        done.set()
        watcher.join(timeout=.3)
        for mid in list(models.loaded):
            models.unload(mid)
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)
        report['originals_unchanged'] = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h
                                             for p, h in originals.items())
        (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--texts-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--modes', nargs='+', choices=[
        'app-loop', 'upstream-loop', 'app-upstream-prompt', 'upstream-app-prompt', 'joint-projection'],
        default=['app-loop', 'upstream-loop'])
    parser.add_argument('--audit-only', action='store_true')
    parser.add_argument('--source-json', type=Path)
    parser.add_argument('--adapter', type=Path, help='Offline QA adapter bound to the latest human source-role labels')
    parser.add_argument('--reference-attention-bias', type=float)
    parser.add_argument('--wait-for-idle', type=float, default=0., metavar='SECONDS')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--warm-kernels',action='store_true',help='QA full-reference kernel warm-up without target text, audio output or changed weights')
    args = parser.parse_args()
    if args.reference_attention_bias is not None and not 0 <= args.reference_attention_bias <= 1:
        parser.error('Only bounded QA strengths between zero and one are permitted')
    if not 0 <= args.wait_for_idle <= 45:
        parser.error('QA admission waits are bounded to 45 seconds')
    try:
        main(args)
    except Deferred as error:
        print(f'QA deferred: {error}', flush=True)
        raise SystemExit(3)
