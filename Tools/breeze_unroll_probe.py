"""Silent original-order MXFP8 loop-scheduling test on the full depth frame.

Variants change compiler scheduling only, keeping original quantized values,
per-lane sum order, adapters and the full set of sixteen codebooks.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import types

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.breeze_options import validate
    from voicedock.models import models
    from breeze_performance import experiment
    original=mx.quantized_matmul
    args.output.mkdir(parents=True,exist_ok=False)
    source=(Path(__file__).resolve().parents[1]/'Artifacts/qa/breeze-performance-2026-10-26/experiments/breeze_kernels.py').read_text()
    variants={'lookup_control':experiment('breeze_kernels')}
    needle='for(uint col=lane*8;col<K;col+=256){'
    assert source.count(needle)==1
    for name,directive in [('unrolled','#pragma unroll'),('unroll_four','#pragma clang loop unroll_count(4)')]:
        candidate=types.ModuleType('qa_breeze_'+name)
        exec(compile(source.replace(needle,directive+'\n        '+needle).replace('gemv_v1','gemv_'+name),name,'exec'),candidate.__dict__)
        variants[name]=candidate
    def route(name):
        if name=='original':return original
        module=variants[name]
        def matmul(inputs,weights,scales,biases=None,**kwargs):
            if module.eligible(inputs,weights,scales,biases=biases,**kwargs):
                return module.gemv(inputs,weights,scales)
            return original(inputs,weights,scales,biases,**kwargs)
        return matmul
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'));text='现在先生成草稿，再继续修改。'
    report=dict(production_enabled=False,audio_played=False,frames={})
    def save():(args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    try:
        models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze']
        hidden,_,_=rt._prefill(rt._prompt(text,reference,ref['text'],'',None),None)
        functions={}
        for name in ['original',*variants]:
            mx.quantized_matmul=route(name)
            rt.compiled_depth=rt.compiled_key=None;rt.depth_kernels.clear()
            codes,key=rt._depth_frame(1,hidden,None,options,mx.random.key(42));mx.eval(codes,key)
            functions[name]=rt.compiled_depth
            report['frames'][name]=dict(codes=codes.tolist(),ms=[])
        mx.quantized_matmul=original
        for i in range(16):
            order=list(functions)
            if i%2:order.reverse()
            for name in order:
                began=time.perf_counter();mx.eval(functions[name](hidden,mx.array([1],mx.int32),mx.random.key(42)))
                report['frames'][name]['ms'].append((time.perf_counter()-began)*1000)
            save()
        for name,row in report['frames'].items():
            row['median_ms']=float(np.median(row['ms']))
            row['codes_equal']=row['codes']==report['frames']['original']['codes']
        save();print(json.dumps({name:{k:v for k,v in row.items() if k not in ['codes','ms']} for name,row in report['frames'].items()}),flush=True)
    finally:
        mx.quantized_matmul=original
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
