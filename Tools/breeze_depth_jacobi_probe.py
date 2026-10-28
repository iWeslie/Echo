"""Offline experiment: causal parallel depth refinement, never plays audio."""
import json
import os
from pathlib import Path
import sys
import time
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')

def run():
    import numpy as np
    import mlx.core as mx
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    from voicedock.qwen_stream import FrameCache
    from mlx_audio.lm.models.base import create_attention_mask
    root=Path('Artifacts/qa/breeze-performance-2026-10-26/jacobi')
    root.mkdir(parents=True,exist_ok=False)
    options=validate(dict(mode='clone'))
    voice=store.voice('voice_8aac2ca47ee940c0')
    ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    models.active_tts='tts-breeze'
    models.prepare_tts(reference,ref['text'],('现在先生成草稿，再继续修改。',),options=options)
    model,runtime=models.loaded['tts-breeze'],models._breeze_runtime()
    prompt=runtime._prompt('现在先生成草稿，再继续修改。',reference,ref['text'],'',None)
    cache=model.backbone_model.make_cache()
    hidden=model.backbone_model(input_embeddings=prompt,cache=cache)[:,-1,:]
    mx.eval(hidden)
    depth=model.depth_decoder.model
    def parallel(states,first,guesses,key):
        ids=mx.concatenate([first,guesses[:-1]])+mx.arange(15)*depth.vocab_size
        embeds=depth.embed_tokens(ids[None,:]).astype(depth.norm.weight.dtype)
        if depth.backbone_hidden_state_projector is not None:
            states=depth.backbone_hidden_state_projector(states)
        value=depth.inputs_embeds_projector(mx.concatenate([states[:,None,:],embeds],axis=1))
        caches=[FrameCache(mx) for _ in depth.layers]
        mask=create_attention_mask(value,caches[0])
        for layer,state in zip(runtime.packed_depth,caches):
            value=layer(value,mask,state)
        value=depth.norm(value)[:,1:,:]
        logits=mx.matmul(value[0,:,None,:],model.depth_decoder.codebooks_head.weight)[:,0,:]
        result=[]
        for head in range(15):
            token,key=runtime._sample(logits[head:head+1],options,key)
            result.append(token.reshape(1))
        return mx.concatenate(result),key
    parallel=mx.compile(parallel)
    rows=[]
    previous=mx.zeros((15,),mx.int32)
    for frame in range(12):
        logits=model.lm_head(hidden)
        first,key=runtime._sample(logits,options,mx.random.key(42+frame),allow_eos=True)
        first=int(first.item())
        if first==model.vocab_size:break
        start=time.perf_counter()
        expected,_=runtime._depth_frame(first,hidden,None,options,key)
        expected=expected.tolist()
        serial_ms=(time.perf_counter()-start)*1000
        guesses=previous
        start=time.perf_counter()
        iterations=[]
        for iteration in range(16):
            begun=time.perf_counter()
            candidate,_=parallel(hidden,mx.array([first],mx.int32),guesses,key)
            values=candidate.tolist()
            diff=sum(a!=b for a,b in zip(values,guesses.tolist()))
            iterations.append(dict(ms=(time.perf_counter()-begun)*1000,changed=diff))
            guesses=candidate
            if diff==0:break
        elapsed=(time.perf_counter()-start)*1000
        row=dict(frame=frame,serial_ms=serial_ms,parallel_ms=elapsed,iterations=iterations,
                 identical=values==expected[1:],differing=sum(a!=b for a,b in zip(values,expected[1:])))
        rows.append(row)
        print(json.dumps(row),flush=True)
        (root/'performance.json').write_text(json.dumps(rows,indent=2)+'\n')
        previous=candidate
        embeds=model.backbone_model.embed_tokens(mx.array(expected,mx.int32)[None,None,:]).astype(model.backbone_model.norm.weight.dtype)
        hidden=model.backbone_model(input_embeddings=embeds,cache=cache)[:,-1,:]
        mx.eval(hidden)

if __name__=='__main__':
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,())
    finally:
        generation=residency.release()
        if generation is not None:residency.restore_if_idle(generation)
