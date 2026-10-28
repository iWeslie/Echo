"""Silent one-frame GPU graph experiment with original weights and sampling.

No default inference code or installed settings are changed. Every emitted
frame must be checked against the existing scalar path before any adoption.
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


class AcousticFrame:
    def __init__(self, runtime, options, capacity, dtype):
        import mlx.core as mx
        from voicedock.breeze_backbone import _DecodeCache
        self.runtime = runtime
        model = runtime.owner()
        rt = runtime
        if not rt.compiled_depth: raise ValueError('Prepare the depth graph first')
        depth_frame = rt.compiled_depth
        def frame(hidden, buffers, position, seen, key):
            logits = model.lm_head(hidden)
            penalty = options['repetition_penalty']
            if penalty != 1:
                changed = mx.where(logits < 0, logits*penalty, logits/penalty)
                logits = mx.where(seen[None, :], changed, logits)
            first, key = rt._sample(logits, options, key, allow_eos=True)
            codes, key = depth_frame(hidden, first.reshape(1), key)
            seen = seen | (mx.arange(seen.size) == first.reshape(()))
            embeds = model.backbone_model.embed_tokens(codes[None, None, :]).astype(dtype)
            states = [_DecodeCache(position, keys, values) for keys, values in buffers]
            mask = mx.arange(capacity) <= position
            for layer, state in zip(model.backbone_model.layers, states):
                embeds = layer(embeds, mask, state)
            next_hidden = model.backbone_model.norm(embeds)[:, -1, :]
            return codes, key, next_hidden, tuple((state.keys, state.values) for state in states), seen
        self.frame = mx.compile(frame)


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
    report = dict(production_enabled=False, audio_played=False, frames=[], synthesis=[])
    def save():
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    try:
        models.active_tts = 'tts-breeze'
        models.prepare_tts(reference, ref['text'], args.texts, options=options)
        rt, model = models._breeze_runtime(), models.loaded['tts-breeze']
        raw = model.backbone_model
        dtype = raw.norm.weight.dtype
        prompt = rt._prompt(args.texts[0], reference, ref['text'], '', None)
        hidden, initial_cache, _ = rt._prefill(prompt, None)
        mx.eval(hidden, [(state.keys,state.values) for state in initial_cache])
        capacity = initial_cache[0].keys.shape[2]
        initial_buffers = tuple((state.keys,state.values) for state in initial_cache)
        initial_position = mx.array(initial_cache[0].offset, mx.int32)
        initial_seen = mx.zeros((model.lm_head.weight.shape[0],), mx.bool_)
        initial_key = mx.random.key(options['seed'])
        acoustic = AcousticFrame(rt, options, capacity, dtype)

        def ordinary():
            states = raw.make_cache()
            for state, (keys,values) in zip(states, initial_buffers):
                state.keys,state.values=keys,values
                state.offset=initial_cache[0].offset
            first,key=rt._sample(model.lm_head(hidden),options,initial_key,allow_eos=True)
            code,key=rt._depth_frame(int(first.item()),hidden,None,options,key)
            mx.eval(code,key)
            embeds=raw.embed_tokens(code[None,None,:]).astype(dtype)
            next_hidden=rt.backbone_decode(embeds,states)[:,-1,:]
            mx.eval(next_hidden,[(state.keys,state.values) for state in states])
            return code,key,next_hidden,tuple((state.keys,state.values) for state in states)
        def combined():
            values=acoustic.frame(hidden,initial_buffers,initial_position,initial_seen,initial_key)
            mx.eval(values)
            return values
        expected=ordinary(); actual=combined()
        report['micro_identity'] = dict(codes=bool(mx.array_equal(expected[0],actual[0]).item()),
            random_key=bool(mx.array_equal(expected[1],actual[1]).item()),
            hidden=bool(mx.array_equal(expected[2],actual[2]).item()),
            caches=all(bool(mx.array_equal(a,b).item()) for pair_a,pair_b in zip(expected[3],actual[3]) for a,b in zip(pair_a,pair_b)))
        for i in range(12):
            order=[('ordinary',ordinary),('combined',combined)]
            if i%2: order.reverse()
            row={}
            for name,fn in order:
                began=time.perf_counter(); fn(); row[name]=(time.perf_counter()-began)*1000
            report['frames'].append(row);save()
        report['median_ms']={name:float(np.median([r[name] for r in report['frames']])) for name in ['ordinary','combined']}
        save();print(json.dumps({k:report[k] for k in ['micro_identity','median_ms']}),flush=True)
        if not all(report['micro_identity'].values()): return
        if args.micro_only: return

        def synthesize(text, output):
            prompt=rt._prompt(text, reference, ref['text'], '', None)
            hidden,cache,_=rt._prefill(prompt,None)
            buffers=tuple((state.keys,state.values) for state in cache)
            position=cache[0].offset
            frame_decoder=acoustic if cache[0].keys.shape[2]==capacity else AcousticFrame(rt,options,cache[0].keys.shape[2],dtype)
            seen=initial_seen;key=initial_key;digest=hashlib.sha256();count=0;pending=[]
            decoder=model.audio_tokenizer.decoder;decoder.reset_streaming_state()
            began=time.perf_counter()
            def publish():
                codes=mx.stack(pending,axis=1)[None,:,:]
                wave=model._audio_vector(decoder.streaming_step(codes))
                mx.eval(wave)
                output(np.asarray(wave,dtype=np.float32),24000)
                pending.clear()
            try:
                for index in range(round(options['max_audio_seconds']*12.5)):
                    if position>=buffers[0][0].shape[2]: raise ValueError('Probe context full')
                    code,key,hidden,buffers,seen=frame_decoder.frame(hidden,buffers,mx.array(position,mx.int32),seen,key)
                    frame=code.tolist()
                    if frame[0]==model.vocab_size: break
                    position+=1;count+=1
                    digest.update(np.asarray(frame,dtype='<i4').tobytes())
                    pending.append(code)
                    if len(pending)>=(1 if index<6 else max(1,round(options['chunk_ms']/80))):
                        publish()
                else: raise ValueError('Probe maximum duration reached')
                if pending: publish()
            finally: decoder.reset_streaming_state()
            return dict(codes_sha256=digest.hexdigest(),generation_ms=(time.perf_counter()-began)*1000,frames=count)

        for name,text in [(name,text) for text in args.texts for name in ['ordinary','combined','combined','ordinary']]:
            waves=[];arrivals=[];began=time.perf_counter()
            def output(wave,rate):
                assert rate==24000
                waves.append(wave.copy());arrivals.append((time.perf_counter()-began)*1000)
            if name=='ordinary': meta=models.synthesize(text,reference,ref['text'],output,threading.Event(),options=options)
            else: meta=synthesize(text,output)
            elapsed=time.perf_counter()-began;wave=np.concatenate(waves)
            row=dict(route=name,text=text,first_ms=arrivals[0],elapsed_s=elapsed,audio_s=wave.size/24000,
                rtf=elapsed/(wave.size/24000),pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),meta=meta)
            report['synthesis'].append(row);save()
            sf.write(args.output/f'{len(report["synthesis"]):02}-{name}.wav',wave,24000,subtype='PCM_16')
            print(json.dumps({k:v for k,v in row.items() if k!='meta'},ensure_ascii=False),flush=True)
    finally:
        for mid in list(models.loaded): models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--micro-only',action='store_true')
    parser.add_argument('--texts',nargs='+',default=['现在先生成草稿，再继续修改。'])
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
