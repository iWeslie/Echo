"""Silent Breeze compute/supply profiler. Writes audio, never opens a player."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')
if '--allow-transformers-torch' in sys.argv:os.environ['USE_TORCH']='1'


def experiment(name):
    import importlib.util
    identity='voicedock.'+name
    if identity in sys.modules:return sys.modules[identity]
    path=Path(__file__).resolve().parents[1]/'Artifacts/qa/breeze-performance-2026-10-26/experiments'/(name+'.py')
    spec=importlib.util.spec_from_file_location(identity,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[identity]=module
    spec.loader.exec_module(module)
    return module


def run(args):
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    if args.lookup:
        candidate=experiment('breeze_kernels')
        eligible,gemv=candidate.eligible,candidate.gemv
        ordinary=mx.quantized_matmul
        def accelerated(inputs,weights,scales,biases=None,**kwargs):
            if eligible(inputs,weights,scales,biases=biases,**kwargs):
                return gemv(inputs,weights,scales)
            return ordinary(inputs,weights,scales,biases,**kwargs)
        mx.quantized_matmul=accelerated
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.memory_usage import process_memory, available_memory_mb, system_memory_pressure_level

    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT / 'voices' / voice['id'] / ref['audio']
    options = validate(dict(mode='clone', max_audio_seconds=60))
    models.active_tts = 'tts-breeze'
    report = dict(playback='none; WAV files only', voice_id=voice['id'], cases=[], phases={})
    def save():
        report.update(memory=process_memory(os.getpid()), available_mb=available_memory_mb(),
                      pressure=system_memory_pressure_level(), mlx_peak_mb=mx.get_peak_memory()/1048576)
        (args.output/'performance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    target = args.text
    if args.asr_first:
        models.load('asr-standard')
        models.unload('asr-standard')
    report['torch_loaded']='torch' in sys.modules
    report['preparation'] = models.prepare_tts(reference, ref['text'], (target,), options=options)
    runtime, model = models._breeze_runtime(), models.loaded['tts-breeze']
    if args.pipeline:
        experiment('breeze_pipeline').install(runtime)
    if args.compiled_main:
        from voicedock.breeze_backbone import Backbone
        backbone=Backbone(model)
        original_main=type(model.backbone_model).__call__
        def main(raw,input_ids=None,*,input_embeddings=None,cache=None):
            value=input_embeddings if input_embeddings is not None else raw.embed_tokens(input_ids)
            if value.shape[1]==1 and cache and cache[0].keys is not None and cache[0].offset<cache[0].keys.shape[2]:
                return backbone(value,cache)
            return original_main(raw,input_ids,input_embeddings=input_embeddings,cache=cache)
        type(model.backbone_model).__call__=main
    if args.speculative:
        VerifiedDepth=experiment('breeze_speculative').VerifiedDepth
        verified=VerifiedDepth(runtime,bits=args.speculative)
        runtime._depth_frame=verified.frame
        report['verified_depth_frames']=verified.stats
    if args.packed_main:
        from voicedock.breeze_depth import DepthBlock
        from mlx_audio.lm.models.base import create_attention_mask
        backbone=model.backbone_model
        blocks=tuple(DepthBlock(layer) for layer in backbone.layers)
        def main(raw,input_ids=None,*,input_embeddings=None,cache=None):
            value=input_embeddings if input_embeddings is not None else raw.embed_tokens(input_ids)
            mask=create_attention_mask(value,cache[0])
            for layer,state in zip(blocks,cache):
                value=layer(value,mask,state)
            return raw.norm(value)
        type(backbone).__call__=main
    if args.expand_depth:
        import mlx.nn as nn
        from mlx.utils import tree_unflatten
        def expand(module):
            if not isinstance(module, nn.QuantizedLinear):
                return module
            weight=mx.dequantize(module.weight, module.scales, module.get('biases'),
                group_size=module.group_size,bits=module.bits,mode=module.mode,dtype=mx.bfloat16)
            replacement=nn.Linear(weight.shape[1],weight.shape[0],bias='bias' in module)
            replacement.weight=weight
            if 'bias' in module:
                replacement.bias=module.bias
            return replacement
        replacements=[(key,expand(module)) for key,module in model.depth_decoder.named_modules()
                      if isinstance(module,nn.QuantizedLinear)]
        model.depth_decoder.update_modules(tree_unflatten(replacements))
        assert not any(isinstance(module,nn.QuantizedLinear)
                       for _,module in model.depth_decoder.named_modules())
        mx.eval(model.depth_decoder.parameters())
        runtime.compiled_depth=runtime.compiled_key=runtime.packed_depth=None
        runtime.depth_kernels.clear()
        runtime.ready_kernels.clear()
        report['depth_weights']='lossless BF16 expansion of original MXFP8 values'
    prompt = runtime._prompt(target, reference, ref['text'], '', None)
    cache = model.backbone_model.make_cache()
    hidden = model.backbone_model(input_embeddings=prompt, cache=cache)[:, -1, :]
    mx.eval(hidden)
    report['hidden_dtype']=str(hidden.dtype)
    def measure(name, fn, count=5):
        start = time.perf_counter()
        mx.eval(fn())
        cold = time.perf_counter()-start
        values=[]
        for _ in range(count):
            start=time.perf_counter()
            result=fn()
            mx.eval(result)
            values.append((time.perf_counter()-start)*1000)
        report['phases'][name] = dict(first_ms=cold*1000, mean_ms=float(np.mean(values)), samples_ms=values)
        save()
        print(name, report['phases'][name], flush=True)
        return result
    codes, _ = measure('depth_frame', lambda:runtime._depth_frame(1, hidden, None, options, mx.random.key(42)))
    codebooks = codes[None, None, :]
    embeds = model.backbone_model.embed_tokens(codebooks).astype(model.backbone_model.norm.weight.dtype)
    measure('backbone_decode', lambda:model.backbone_model(input_embeddings=embeds, cache=cache)[:, -1, :])
    decoder = model.audio_tokenizer.decoder
    for size in (1, 2, 3, 4):
        decoder.reset_streaming_state()
        measure('codec_'+str(size), lambda:decoder.streaming_step(mx.broadcast_to(codes[None, :, None], (1,16,size))), 3)
    decoder.reset_streaming_state()
    save()
    if args.stages:
        from types import MethodType
        original_sample=runtime._sample
        original_depth=runtime._depth_frame
        original_codec=decoder.streaming_step
        timings={name:[] for name in ('backbone_and_first','depth','codec')}
        def sample(logits,control,key,allow_eos=False):
            start=time.perf_counter()
            value=original_sample(logits,control,key,allow_eos)
            if allow_eos:
                mx.eval(value)
                timings['backbone_and_first'].append((time.perf_counter()-start)*1000)
            return value
        def depth(*values):
            start=time.perf_counter()
            value=original_depth(*values)
            mx.eval(value)
            timings['depth'].append((time.perf_counter()-start)*1000)
            return value
        def codec(*values):
            start=time.perf_counter()
            value=original_codec(*values)
            mx.eval(value)
            timings['codec'].append((time.perf_counter()-start)*1000)
            return value
        runtime._sample=sample
        runtime._depth_frame=depth
        decoder.streaming_step=codec
        report['stage_times_ms']=timings
    for iteration in range(args.repeat):
        waves, packets = [], []
        start = time.perf_counter()
        def output(wave, rate):
            assert rate == 24000 and np.isfinite(wave).all()
            waves.append(wave.copy())
            packets.append(dict(arrival_ms=(time.perf_counter()-start)*1000, samples=wave.size))
        meta = models.synthesize(target, reference, ref['text'], output, threading.Event(), options=options)
        elapsed=time.perf_counter()-start
        wave=np.concatenate(waves)
        sf.write(args.output/f'{iteration}.wav',wave,24000,subtype='PCM_16')
        row=dict(iteration=iteration, text=target, elapsed_s=elapsed, audio_s=wave.size/24000,
                 rtf=elapsed/(wave.size/24000), packets=packets, synthesis=meta)
        report['cases'].append(row)
        save()
        print(json.dumps({k:row[k] for k in ('iteration','elapsed_s','audio_s','rtf')},ensure_ascii=False),flush=True)
    for mid in list(models.loaded):
        models.unload(mid)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--text',default='现在先生成草稿，再继续修改。')
    parser.add_argument('--repeat',type=int,default=2)
    parser.add_argument('--expand-depth',action='store_true')
    parser.add_argument('--lookup',action='store_true')
    parser.add_argument('--stages',action='store_true')
    parser.add_argument('--packed-main',action='store_true')
    parser.add_argument('--compiled-main',action='store_true')
    parser.add_argument('--speculative',type=int,choices=(3,4,6,8))
    parser.add_argument('--worker-thread',action='store_true')
    parser.add_argument('--asr-first',action='store_true')
    parser.add_argument('--allow-transformers-torch',action='store_true')
    parser.add_argument('--requested-qos',type=int,choices=(21,25,33))
    parser.add_argument('--pipeline',action='store_true')
    parser.add_argument('--task-throughput',action='store_true')
    parser.add_argument('--task-role',type=int,choices=(1,9))
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    def execute():
        if args.task_throughput or args.task_role is not None:
            import ctypes
            library=ctypes.CDLL('/usr/lib/libSystem.B.dylib')
            task=ctypes.c_uint32.in_dll(library,'mach_task_self_').value
            setter=library.task_policy_set
            setter.argtypes=[ctypes.c_uint32,ctypes.c_uint32,ctypes.POINTER(ctypes.c_int),ctypes.c_uint32]
            setter.restype=ctypes.c_int
            if args.task_throughput:
                quality=(ctypes.c_int*2)(0xFF0001,0xFE0001)
                assert setter(task,8,quality,2)==0
            if args.task_role is not None:
                role=ctypes.c_int(args.task_role)
                assert setter(task,1,ctypes.byref(role),1)==0
        if args.requested_qos is not None:
            import ctypes
            library=ctypes.CDLL('/usr/lib/libSystem.B.dylib')
            setter=library.pthread_set_qos_class_self_np
            setter.argtypes=[ctypes.c_uint32,ctypes.c_int];setter.restype=ctypes.c_int
            assert setter(args.requested_qos,0)==0
        residency=SpeechResidency()
        with ProcessActivity():
            def held():
                residency.acquire(6144)
                try:run(args)
                finally:
                    generation=residency.release()
                    if generation is not None:residency.restore_if_idle(generation)
            SpeechPriority(live_quality=0x21).run(held,())
    if args.worker_thread:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(execute).result()
    else:execute()
