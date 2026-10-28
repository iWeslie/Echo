"""Silent proposal-distribution diagnostic; never changes the production model.

Reports overlap against the complete original depth decoder. A cheap proposal
alone is never accepted as speech. This probe does not publish or play audio.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from mlx_audio.lm.models.base import create_attention_mask
    from voicedock import store
    from voicedock.breeze_options import validate
    from voicedock.models import models
    from voicedock.qwen_stream import FrameCache

    args.output.mkdir(parents=True, exist_ok=False)
    options = validate(dict(mode='clone'))
    voice = store.voice('voice_8aac2ca47ee940c0')
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    report = dict(production_enabled=False, audio_played=False,
        proposal_bits=8 if args.student_layers else args.bits,
        proposal_storage='original MXFP8' if args.student_layers else 'private affine proposal',
        student_layers=args.student_layers, frames=[])
    def save():
        (args.output / 'acceptance.json').write_text(json.dumps(report, indent=2)+'\n')
    try:
        models.active_tts = 'tts-breeze'
        models.prepare_tts(reference, ref['text'], (args.text,), options=options)
        rt, model = models._breeze_runtime(), models.loaded['tts-breeze']
        prompt = rt._prompt(args.text, reference, ref['text'], '', None)
        hidden, cache, _ = rt._prefill(prompt, None)
        mx.eval(hidden)
        import copy
        import mlx.nn as nn
        from types import SimpleNamespace
        from mlx.utils import tree_unflatten
        from voicedock.breeze_depth import DepthBlock
        student=copy.deepcopy(model.depth_decoder)
        if args.student_layers:
            indices=[int(value) for value in args.student_layers.split(',')]
            if indices!=sorted(set(indices)) or any(i<0 or i>=len(student.model.layers) for i in indices):
                raise ValueError('Invalid student layer selection')
            student.model.layers=[student.model.layers[index] for index in indices]
        else:
            replacements=[]
            for name,module in student.named_modules():
                if not isinstance(module,nn.QuantizedLinear): continue
                weight=mx.dequantize(module.weight,module.scales,module.get('biases'),
                    group_size=module.group_size,bits=module.bits,mode=module.mode,dtype=mx.bfloat16)
                linear=nn.Linear(weight.shape[1],weight.shape[0],bias='bias' in module)
                linear.weight=weight
                if 'bias' in module: linear.bias=module.bias
                replacements.append((name,nn.QuantizedLinear.from_linear(linear,group_size=32,bits=args.bits)))
            student.update_modules(tree_unflatten(replacements))
        student.eval()
        mx.eval(student.parameters())
        draft=SimpleNamespace(draft=student,blocks=tuple(DepthBlock(layer) for layer in student.model.layers))

        def sequential(raw, blocks, states, first, key, teacher=None):
            depth = raw.model
            saved = [FrameCache(mx) for _ in depth.layers]
            if depth.backbone_hidden_state_projector is not None:
                states = depth.backbone_hidden_state_projector(states)
            def step(embeds):
                value = depth.inputs_embeds_projector(embeds)
                mask = create_attention_mask(value, saved[0])
                for layer, state in zip(blocks, saved): value = layer(value, mask, state)
                return depth.norm(value)[:, -1, :]
            step(states[:, None, :])
            previous = first
            codes, scores = [first.reshape(1)], []
            for head in range(15):
                ids = previous.reshape(1, 1) + head*depth.vocab_size
                value = step(depth.embed_tokens(ids).astype(depth.norm.weight.dtype))
                logits = value @ raw.codebooks_head.weight[head]
                scores.append(logits)
                predicted, key = rt._sample(logits, options, key)
                previous = predicted if teacher is None else teacher[head+1:head+2]
                codes.append(previous.reshape(1))
            return mx.concatenate(codes), mx.concatenate(scores), key

        draft_frame = mx.compile(lambda states, first, key:
            sequential(draft.draft, draft.blocks, states, first, key))
        target_teacher = mx.compile(lambda states, first, key, teacher:
            sequential(model.depth_decoder, rt.packed_depth, states, first, key, teacher))

        def parallel(states, proposal):
            depth = model.depth_decoder.model
            ids = proposal[:-1] + mx.arange(15)*depth.vocab_size
            embeds = depth.embed_tokens(ids[None, :]).astype(depth.norm.weight.dtype)
            if depth.backbone_hidden_state_projector is not None:
                states = depth.backbone_hidden_state_projector(states)
            value = depth.inputs_embeds_projector(mx.concatenate([states[:, None, :], embeds], axis=1))
            saved = [FrameCache(mx) for _ in depth.layers]
            mask = create_attention_mask(value, saved[0])
            for layer, state in zip(rt.packed_depth, saved): value = layer(value, mask, state)
            value = depth.norm(value)[:, 1:, :]
            return mx.matmul(value.transpose(1, 0, 2), model.depth_decoder.codebooks_head.weight)[:, 0, :]
        target_parallel = mx.compile(parallel)

        def distribution(logits):
            # Keep the exact filtering/temperature order used by _sample.
            import mlx.nn as nn
            values = nn.log_softmax(model._mask_reserved_codec_logits(logits)[..., :model.vocab_size], axis=-1)
            if options['top_p'] != 1: raise ValueError('This diagnostic requires top_p=1')
            count = min(options['top_k'], model.vocab_size)
            if 0 < count < model.vocab_size:
                mask = mx.argpartition(-values, kth=count-1, axis=-1)[..., count:]
                values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
            return np.asarray(mx.softmax((values/options['temperature']).astype(mx.float32), axis=-1))

        key = mx.random.key(options['seed'])
        for frame in range(args.frames):
            first, key = rt._sample(model.lm_head(hidden), options, key, allow_eos=True)
            first_value = int(first.item())
            if first_value == model.vocab_size: break
            proposed, qlogits, _ = draft_frame(hidden, first, key)
            serial_logits = target_teacher(hidden, first, key, proposed)[1]
            parallel_logits = target_parallel(hidden, proposed)
            mx.eval(proposed, qlogits, serial_logits, parallel_logits)
            times = {}
            for name, fn in [
                ('original', lambda: rt._depth_frame(first_value, hidden, None, options, key)),
                ('proposal', lambda: draft_frame(hidden, first, key)),
                ('verify_parallel', lambda: target_parallel(hidden, proposed)),
                ('verify_serial', lambda: target_teacher(hidden, first, key, proposed)),
            ]:
                values = []
                mx.eval(fn())
                for _ in range(3):
                    began = time.perf_counter(); mx.eval(fn()); values.append((time.perf_counter()-began)*1000)
                times[name] = values
            p, q, batch_p = distribution(serial_logits), distribution(qlogits), distribution(parallel_logits)
            row = dict(index=frame, expected_acceptance=np.minimum(p, q).sum(-1).tolist(),
                batched_target_overlap=np.minimum(p, batch_p).sum(-1).tolist(),
                batched_target_logits_equal=bool(mx.array_equal(serial_logits, parallel_logits).item()),
                median_ms={name:float(np.median(values)) for name,values in times.items()})
            report['frames'].append(row); save()
            print(json.dumps(row), flush=True)
            original_codes, key = rt._depth_frame(first_value, hidden, None, options, key)
            embeds = model.backbone_model.embed_tokens(original_codes[None, None, :]).astype(model.backbone_model.norm.weight.dtype)
            hidden = rt.backbone_decode(embeds, cache)[:, -1, :]
            mx.eval(hidden, key)
    finally:
        for mid in list(models.loaded): models.unload(mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bits', type=int, choices=(4, 8), default=4)
    parser.add_argument('--student-layers', help='QA proposal only: retained original layers; original verifier is untouched')
    parser.add_argument('--frames', type=int, default=3)
    parser.add_argument('--text', default='现在先生成草稿，再继续修改。')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease = SpeechResidency(); lease.acquire(6144)
    try:
        with ProcessActivity(): SpeechPriority(live_quality=0x21).run(run, (args,))
    finally:
        generation = lease.release()
        if generation is not None: lease.restore_if_idle(generation)
