"""Interleaved full-frame GPU layout comparison; never plays audio."""
import json
import os
from pathlib import Path
import sys
import time
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')

def run():
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from breeze_performance import experiment
    breeze_kernels=experiment('breeze_kernels')
    from voicedock.models import models
    from voicedock.breeze_options import validate
    out=Path('Artifacts/qa/breeze-performance-2026-10-26/depth-layouts.json')
    options=validate(dict(mode='clone'))
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    models.active_tts='tts-breeze'
    models.prepare_tts(reference,ref['text'],('现在先生成草稿，再继续修改。',),options=options)
    runtime,model=models._breeze_runtime(),models.loaded['tts-breeze']
    prompt=runtime._prompt('现在先生成草稿，再继续修改。',reference,ref['text'],'',None)
    cache=model.backbone_model.make_cache()
    hidden=model.backbone_model(input_embeddings=prompt,cache=cache)[:,-1,:]
    mx.eval(hidden)
    ordinary=mx.quantized_matmul
    def accelerated(inputs,weights,scales,biases=None,**kwargs):
        if breeze_kernels.eligible(inputs,weights,scales,biases=biases,**kwargs):
            return breeze_kernels.gemv(inputs,weights,scales)
        return ordinary(inputs,weights,scales,biases,**kwargs)
    layouts=[('original',None),('tuned',None)]+[(f'r{r}g{g}',(r,g)) for r,g in
        ((1,1),(1,2),(1,4),(1,8),(2,1),(2,2),(2,4),(4,1),(4,2),(4,4),(8,1),(8,2),(8,4),(8,8))]
    kernels={};report={}
    for name,layout in layouts:
        mx.quantized_matmul=ordinary if name=='original' else accelerated
        breeze_kernels._layout_override=layout
        runtime.compiled_depth=runtime.compiled_key=None
        runtime.depth_kernels.clear()
        codes,_=runtime._depth_frame(1,hidden,None,options,mx.random.key(42))
        mx.eval(codes)
        kernels[name]=runtime.compiled_depth
        report[name]=dict(layout=layout,codes=codes.tolist(),times_ms=[])
    order=np.random.default_rng(947).permutation([x[0] for x in layouts]).tolist()
    for iteration in range(6):
        for name in order[iteration%len(order):]+order[:iteration%len(order)]:
            start=time.perf_counter()
            codes,key=kernels[name](hidden,mx.array([1],mx.int32),mx.random.key(42))
            mx.eval(codes,key)
            report[name]['times_ms'].append((time.perf_counter()-start)*1000)
        out.write_text(json.dumps(report,indent=2)+'\n')
    for name,row in report.items():
        row['median_ms']=float(np.median(row['times_ms']))
        row['identical']=row['codes']==report['original']['codes']
    out.write_text(json.dumps(report,indent=2)+'\n')
    for name,row in sorted(report.items(),key=lambda pair:pair[1]['median_ms']):
        print(name,row['median_ms'],row['identical'],row['times_ms'],flush=True)
    mx.quantized_matmul=ordinary

if __name__=='__main__':
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,())
    finally:
        generation=residency.release()
        if generation is not None:residency.restore_if_idle(generation)
