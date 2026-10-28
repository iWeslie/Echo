"""Silent alignment of cached internal teacher features and live decoding."""
import argparse,json,os,sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')


def run(args):
    import mlx.core as mx
    import mlx.nn as nn
    from voicedock.models import models
    from voicedock import store
    from voicedock.breeze_options import validate
    from breeze_reused_layers import ReusedLayers
    from breeze_scalar_verifier import PrefixVerifier
    from breeze_early_calibration import predict
    args.output.mkdir(parents=True,exist_ok=False);report=dict(audio_played=False,production_enabled=False)
    def compare(a,b):
        mx.eval(a,b);aa,bb=a.astype(mx.float32),b.astype(mx.float32)
        return dict(shape=list(a.shape),same=bool(mx.array_equal(a,b).item()),max_error=float(mx.max(mx.abs(aa-bb)).item()),cosine=float((mx.sum(aa*bb)/(mx.sqrt(mx.sum(aa**2)*mx.sum(bb**2))+1e-12)).item()))
    try:
        source=args.data/'utterance-20.safetensors';data=mx.load(str(source))
        saved_prompt=mx.load(str(args.data/'prompt-20.safetensors'))['prompt']
        traces=mx.load(str(args.data/'utterance-20-trace-2-5-8-11.safetensors'))['features']
        voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0];reference=store.ROOT/'voices'/voice['id']/ref['audio'];text='现在先生成草稿，再继续修改。'
        options=validate(dict(mode='clone'));models.active_tts='tts-breeze';models.prepare_tts(reference,ref['text'],(text,),options=options,complete_preview=True)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze'];depth=model.depth_decoder.model
        prompt=rt._prompt(text,reference,ref['text'],'',None);report['prompt']=compare(prompt,saved_prompt)
        hidden,_,_=rt._prefill(prompt,None);report['backbone_hidden']=compare(hidden,data['hidden'][:1])
        first,key=rt._sample(model.lm_head(hidden),options,mx.random.key(options['seed']),allow_eos=True)
        code,_=rt._depth_frame(int(first.item()),hidden,None,options,key);report['sampled_frame']=compare(code,data['codes'][0])
        prefix=PrefixVerifier(rt,2,2,streamed=True,batch_norm=True,batch_rope=True,parallel_attention=True)
        feature,caches=prefix.initial_features(hidden);mx.eval(feature,caches);report['initial_depth_feature']=compare(feature,data['features'][:1,0,:])
        fixed=tuple((mx.pad(k,[(0,0),(0,0),(0,32-k.shape[2]),(0,0)]),mx.pad(v,[(0,0),(0,0),(0,32-v.shape[2]),(0,0)])) for k,v in caches)
        reused=ReusedLayers(rt,3,2)
        low,_=reused.lower_step(code[:1],fixed[:3],mx.array(0,mx.int32));mx.eval(low)
        report['early_feature_native_vs_live']=compare(low[:,0,:],traces[:1,0,1,:])
        logits,_,full=prefix.static_block(code[:2],fixed,mx.array(0,mx.int32));mx.eval(logits,full)
        report['final_feature_trace_vs_live']=compare(full[:,:1,:],data['features'][:1,1:2,:])
        report['logits_trace_vs_live']=compare(logits[:1],data['logits'][:1,0,:])
        weights=mx.load(str(args.proposal/'head-00.safetensors'))['weight']
        predicted=predict(low[:,0,:],feature,hidden,weights,'previous')
        cached_pred=predict(traces[:1,0,1,:],data['features'][:1,0,:],data['hidden'][:1],weights,'previous')
        report['proposal_cached_vs_live']=compare(predicted,cached_pred)
        def values(raw):
            out=nn.log_softmax(model._mask_reserved_codec_logits(raw),axis=-1)[...,:model.vocab_size]
            rejected=mx.argpartition(-out,kth=options['top_k']-1,axis=-1)[...,options['top_k']:]
            return mx.put_along_axis(out,rejected,mx.array(-float('inf'),out.dtype),axis=-1)/options['temperature']
        p=values(logits[:1]);q=values(depth.norm(predicted)@model.depth_decoder.codebooks_head.weight[0])
        overlap=mx.sum(mx.minimum(nn.softmax(p.astype(mx.float32),axis=-1),nn.softmax(q.astype(mx.float32),axis=-1)))
        agreement=[]
        for seed in range(64):
            key=mx.random.key(seed+23);agreement.append(mx.mean((mx.random.categorical(p,key=key)==mx.random.categorical(q,key=key)).astype(mx.float32)))
        report['first_head_canonical_overlap']=float(overlap.item());report['first_head_canonical_coupling']=float(mx.mean(mx.stack(agreement)).item());report['wrapper_vocabulary']=model.vocab_size;report['codec_vocabulary']=model.config.codec_vocab_size
        (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--data',type=Path,required=True);parser.add_argument('--proposal',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
