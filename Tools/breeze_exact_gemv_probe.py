"""Silent comparison of lossless MXFP8 decoding instructions on the real model.

Experimental only: no production module, checkpoint, adapter or setting changes.
Every candidate retains the original rows, block scales and accumulation order.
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


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.breeze_options import validate
    from voicedock.models import models

    args.output.mkdir(parents=True, exist_ok=False)
    constants = []
    for byte in range(256):
        exponent, mantissa = (byte >> 3) & 15, byte & 7
        value = mantissa * 2**-9 if exponent == 0 else (1 + mantissa / 8) * 2**(exponent - 7)
        constants.append('NAN' if (byte & 127) == 127 else repr(float(value * (-1 if byte & 128 else 1))) + 'f')
    header = 'constant float fp8_table[256]={' + ','.join(constants) + '};'
    converters = {
        'float-bits': '''uint magnitude=byte&127;
            float positive=magnitude<8 ? float(magnitude)*0.001953125f
                : as_type<float>((magnitude<<20)+0x3c000000u);
            float weight=as_type<float>(as_type<uint>(positive)|((byte&128)<<24));''',
        'constant-table': 'float weight=fp8_table[byte];',
        'shared-table': 'float weight=local_table[byte];',
    }
    kernels = {}
    for name, convert in converters.items():
        initialize = ''
        if name == 'shared-table':
            initialize = '''threadgroup float local_table[256];
                uint local_index=thread_position_in_threadgroup.y*32+thread_index_in_simdgroup;
                for(uint t=local_index;t<256;t+=GROUPS*32)local_table[t]=fp8_table[t];
                threadgroup_barrier(mem_flags::mem_threadgroup);'''
        source = initialize + '''
            uint lane=thread_index_in_simdgroup;
            uint row=thread_position_in_grid.y*ROWS;
            float total[ROWS];
            for(uint r=0;r<ROWS;++r)total[r]=0.0f;
            for(uint col=lane*8;col<K;col+=256){
                float xs[8];
                for(uint i=0;i<8;++i)xs[i]=float(x[col+i]);
                for(uint r=0;r<ROWS;++r){
                    uint sb=uint(scales[(row+r)*(K/32)+col/32]);
                    float scale=as_type<float>(sb==0?0x400000u:sb<<23);
                    uint2 packed=*(const device uint2 *)(weights+((row+r)*K+col)/4);
                    float subtotal=0.0f;
                    #pragma unroll
                    for(uint i=0;i<8;++i){
                        uint byte=(packed[i/4]>>((i%4)*8))&255;
                        CONVERT
                        subtotal+=xs[i]*weight;
                    }
                    total[r]+=scale*subtotal;
                }
            }
            for(uint r=0;r<ROWS;++r){
                float value=simd_sum(total[r]);
                if(lane==0)y[row+r]=T(value);
            }
        '''.replace('CONVERT', convert)
        kernels[name] = mx.fast.metal_kernel(name='vd_fp8_' + name.replace('-', '_'),
            input_names=['x', 'weights', 'scales'], output_names=['y'],
            source=source, header=header, compile_options={'math_mode': 'safe'})

    ordinary = mx.quantized_matmul
    def candidate(name, inputs, weights, scales):
        n, k = weights.shape[0], inputs.shape[-1]
        rows, groups = {(1024, 1024): (8, 8), (1536, 1024): (4, 8),
            (16384, 1024): (8, 4), (1024, 8192): (1, 4)}.get((n, k), (4, 2))
        return kernels[name](inputs=[inputs, weights, scales],
            template=[('T', inputs.dtype), ('K', k), ('ROWS', rows), ('GROUPS', groups)],
            grid=(32, n // rows, 1), threadgroup=(32, groups, 1),
            output_shapes=[(*inputs.shape[:-1], n)], output_dtypes=[inputs.dtype])[0]

    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    target = '现在先生成草稿，再继续修改。'
    options = validate(dict(mode='clone'))
    models.active_tts = 'tts-breeze'
    report = dict(playback='none; no output device opened', small_only=args.small_only,
        matrix={}, frames={}, synthesis=[])
    def save():
        (args.output / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    try:
        models.prepare_tts(reference, ref['text'], (target,), options=options)
        rt, model = models._breeze_runtime(), models.loaded['tts-breeze']
        prompt = rt._prompt(target, reference, ref['text'], '', None)
        hidden, cache, _ = rt._prefill(prompt, None)
        mx.eval(hidden)
        for label, packed in [('qkv', rt.packed_depth[0].qkv), ('gate_up', rt.packed_depth[0].gate_up)]:
            weights, scales, _ = packed.packed
            x = mx.random.normal((1, 1, weights.shape[-1] * 4), dtype=mx.bfloat16, key=mx.random.key(932))
            expected = ordinary(x, weights, scales, transpose=True, group_size=32, bits=8, mode='mxfp8')
            mx.eval(x, expected)
            def raw():
                return ordinary(x, weights, scales, transpose=True, group_size=32, bits=8, mode='mxfp8')
            functions = {'original': raw, **{name: (lambda name=name: candidate(name, x, weights, scales)) for name in kernels}}
            rows = {name: dict(identical=bool(mx.array_equal(fn(), expected).item()), ms=[]) for name, fn in functions.items()}
            for iteration in range(12):
                order = list(functions)
                order = order[iteration % 4:] + order[:iteration % 4]
                for name in order:
                    start = time.perf_counter(); mx.eval(functions[name]())
                    rows[name]['ms'].append((time.perf_counter()-start)*1000)
            for row in rows.values(): row['median_ms'] = float(np.median(row['ms']))
            report['matrix'][label] = rows
            save()
            print(json.dumps(dict(matrix=label, results={k:dict(median_ms=v['median_ms'], identical=v['identical']) for k,v in rows.items()})), flush=True)

        def route(name):
            def accelerated(inputs, weights, scales, biases=None, **kw):
                if (name != 'original' and kw.get('mode') == 'mxfp8' and kw.get('bits') == 8
                        and kw.get('group_size') == 32 and kw.get('transpose', True) and biases is None
                        and inputs.size == inputs.shape[-1] and inputs.dtype == mx.bfloat16
                        and weights.ndim == 2 and weights.shape[0] % 8 == 0
                        and inputs.shape[-1] % 256 == 0
                        and (not args.small_only or weights.size * 4 <= 4*1024**2)):
                    return candidate(name, inputs, weights, scales)
                return ordinary(inputs, weights, scales, biases, **kw)
            return accelerated
        functions = {}
        for name in ['original', *kernels]:
            mx.quantized_matmul = route(name)
            rt.compiled_depth = rt.compiled_key = None
            rt.depth_kernels.clear()
            values = rt._depth_frame(1, hidden, None, options, mx.random.key(42))
            mx.eval(values)
            functions[name] = rt.compiled_depth
            report['frames'][name] = dict(codes=values[0].tolist(), ms=[])
        mx.quantized_matmul = ordinary
        for iteration in range(12):
            order = list(functions)
            order = order[iteration % 4:] + order[:iteration % 4]
            for name in order:
                start = time.perf_counter()
                mx.eval(functions[name](hidden, mx.array([1], mx.int32), mx.random.key(42)))
                report['frames'][name]['ms'].append((time.perf_counter()-start)*1000)
            save()
        for name, row in report['frames'].items():
            row['median_ms'] = float(np.median(row['ms']))
            row['identical'] = row['codes'] == report['frames']['original']['codes']
        save()
        print(json.dumps(dict(frames=report['frames'])), flush=True)
        if args.synthesis:
            long_text = '完成后，请检查断句是否自然，读音是否连贯，并保持同一个声音持续播放。'
            for name, text in [('original', target), ('float-bits', target),
                               ('float-bits', long_text), ('original', long_text)]:
                mx.quantized_matmul = route(name)
                rt.compiled_depth = rt.compiled_key = None
                rt.depth_kernels.clear(); rt.ready_kernels.clear(); rt.backbone_decode.clear()
                models.prepare_tts(reference, ref['text'], (text,), options=options)
                chunks, arrivals = [], []
                start = time.perf_counter()
                def output(wave, rate):
                    chunks.append(wave.copy()); arrivals.append((time.perf_counter()-start)*1000)
                meta = models.synthesize(text, reference, ref['text'], output, threading.Event(), options=options)
                elapsed = time.perf_counter()-start
                wave = np.concatenate(chunks)
                row = dict(route=name, text=text, first_ms=arrivals[0], elapsed_s=elapsed,
                    audio_s=wave.size/24000, rtf=elapsed/(wave.size/24000),
                    pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(), synthesis=meta)
                report['synthesis'].append(row); save()
                print(json.dumps({k:v for k,v in row.items() if k != 'synthesis'}, ensure_ascii=False), flush=True)
    finally:
        mx.quantized_matmul = ordinary
        for mid in list(models.loaded): models.unload(mid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--small-only', action='store_true')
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
