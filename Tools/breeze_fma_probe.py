"""Silent original-scalar versus exact-order explicit-FMA experiment."""
import os,sys,json,time,hashlib,threading
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run():
    import numpy as np
    import mlx.core as mx
    from breeze_performance import experiment
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    candidate=experiment('breeze_fma');ordinary=mx.quantized_matmul
    voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    options=validate(dict(mode='clone'));target='现在先生成草稿，再继续修改。'
    models.active_tts='tts-breeze';report=[]
    def accelerated(inputs,weights,scales,biases=None,**kw):
        if candidate.eligible(inputs,weights,scales,biases=biases,**kw):return candidate.gemv(inputs,weights,scales)
        return ordinary(inputs,weights,scales,biases,**kw)
    try:
        models.prepare_tts(reference,ref['text'],(target,),options=options)
        rt=models._breeze_runtime()
        for route in ('original','fma','fma','original'):
            mx.quantized_matmul=accelerated if route=='fma' else ordinary
            rt.compiled_depth=rt.compiled_key=None;rt.depth_kernels.clear();rt.ready_kernels.clear();rt.backbone_decode.clear()
            models.prepare_tts(reference,ref['text'],(target,),options=options)
            waves=[];start=time.perf_counter()
            meta=models.synthesize(target,reference,ref['text'],lambda w,r:waves.append(w.copy()),threading.Event(),options=options)
            elapsed=time.perf_counter()-start;wave=np.concatenate(waves)
            row=dict(route=route,rtf=elapsed/(len(wave)/24000),synthesis=meta,pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest())
            report.append(row);print(route,round(row['rtf'],4),meta['codes_sha256'],flush=True)
            Path('Artifacts/qa/breeze-performance-2026-10-26/fma-acceptance-retry.json').write_text(json.dumps(report,indent=2))
    finally:
        mx.quantized_matmul=ordinary
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency=SpeechResidency();residency.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,())
    finally:
        g=residency.release()
        if g is not None:residency.restore_if_idle(g)
