"""Silent check: release the idle text encoder without changing any weights."""
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import numpy as np
    from voicedock import store
    from voicedock.models import models
    from mlx.utils import tree_flatten
    from mlx_audio.utils import load_weights
    from huggingface_hub import snapshot_download
    from voicedock.breeze_options import REVISION, validate
    from voicedock.downloads import manifest
    from voicedock.memory_usage import process_memory
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(playback='none; PCM capture only', memory={}, cases=[])
    def save(): (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    def memory(label):
        report['memory'][label]=dict(mlx_active_mb=mx.get_active_memory()/1048576,
            mlx_cache_mb=mx.get_cache_memory()/1048576,process=process_memory(os.getpid()))
        save()
    voice=store.voice(args.voice_id);ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    target='现在先生成草稿，再继续修改。'
    future='新的文本到达以后，仍然需要保持相同的声音。'
    options=validate(dict(mode='clone'))
    models.active_tts='tts-breeze'
    models.prepare_tts(reference,ref['text'],(target,),options=options)
    rt,model=models._breeze_runtime(),models.loaded['tts-breeze']
    future_prompt=rt._prompt(future,reference,ref['text'],'',None)
    memory('initial')
    def synthesize(route):
        chunks,arrivals=[],[];start=time.perf_counter()
        def output(wave,rate):
            chunks.append(wave.copy());arrivals.append((time.perf_counter()-start)*1000)
        meta=models.synthesize(target,reference,ref['text'],output,threading.Event(),options=options)
        elapsed=time.perf_counter()-start;wave=np.concatenate(chunks)
        row=dict(route=route,first_ms=arrivals[0],rtf=elapsed/(wave.size/24000),
            pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(),synthesis=meta)
        report['cases'].append(row);save()
        print(json.dumps({k:v for k,v in row.items() if k!='synthesis'}),flush=True)
    try:
        synthesize('resident')
        path=Path(snapshot_download('mlx-community/Breeze-TTS-2-mlx-8bit',revision=REVISION,
            local_files_only=True,allow_patterns=list(manifest('tts-breeze')['files'])))
        weights=load_weights(path)
        expected={key for key,_ in tree_flatten(model.text_encoder.parameters())}
        replacements={key.removeprefix('text_encoder.'):value for key,value in weights.items()
            if key.startswith('text_encoder.') and not key.endswith('.initialized')
            and 'rotary_emb.inv_freq' not in key}
        assert set(replacements)==expected
        model.text_encoder.load_weights(list(replacements.items()),strict=True)
        del weights,replacements
        gc.collect();mx.clear_cache()
        memory('deferred')
        synthesize('deferred')
        memory('after_cached_speech')
        # A genuinely new sentence must read the exact original tensors again.
        for key,value in list(rt.prompts.items()):
            if value is future_prompt:
                rt.prompts.pop(key);rt.cache_bytes-=value.nbytes
        start=time.perf_counter();restored=rt._prompt(future,reference,ref['text'],'',None)
        mx.eval(restored)
        report['reload_ms']=(time.perf_counter()-start)*1000
        report['reload_prompt_identical']=bool(mx.array_equal(future_prompt,restored).item())
        report['pcm_identical']=report['cases'][0]['pcm_sha256']==report['cases'][1]['pcm_sha256']
        memory('after_new_text')
        print(json.dumps(dict(memory=report['memory'],reload_ms=report['reload_ms'],
            reload_prompt_identical=report['reload_prompt_identical'],pcm_identical=report['pcm_identical'])),flush=True)
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id',default='voice_8aac2ca47ee940c0')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=residency.release()
        if generation is not None:residency.restore_if_idle(generation)
