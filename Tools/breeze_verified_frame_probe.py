"""Silent exact-target proposal experiment, never installed as a voice model."""
import argparse,hashlib,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',USE_TORCH='0')
from breeze_scalar_verifier import ScalarVerifier


def run(args):
    import mlx.core as mx
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_options import validate
    args.output.mkdir(parents=True,exist_ok=False)
    archived=Path(__file__).resolve().parents[1]/'Artifacts/qa/breeze-performance-2026-10-26/experiments/breeze_speculative.py'
    namespace={'__name__':'voicedock.qa_verified_depth','__package__':'voicedock'}
    exec(compile(archived.read_text(),str(archived),'exec'),namespace)
    Parent=namespace['VerifiedDepth']
    class ExactDepth(Parent):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            self.scalar=ScalarVerifier(self.runtime,4,2,batch_norm=True,batch_rope=True,parallel_attention=True,adaptive=True)
        def _verify(self,hidden,proposed,key,options):
            settings=(options['temperature'],options['top_p'],options['top_k'])
            if settings not in self.verifiers:
                def verify(hidden,proposed,key):
                    logits=self.scalar.heads(hidden,proposed)
                    result=[proposed[:1]]
                    for head in range(15):
                        token,key=self.runtime._sample(logits[head:head+1],options,key)
                        result.append(token.reshape(1))
                    return mx.concatenate(result),key
                self.verifiers[settings]=mx.compile(verify)
            return self.verifiers[settings](hidden,proposed,key)
    report={'audio_played':False,'production_enabled':False,'cases':[],'bits':args.bits}
    def save(): (args.output/'acceptance.json').write_text(json.dumps(report,indent=2)+'\n')
    try:
        voice=store.voice('voice_8aac2ca47ee940c0');ref=voice['references'][0]
        reference=store.ROOT/'voices'/voice['id']/ref['audio']
        report['reference_sha256']=hashlib.sha256(reference.read_bytes()).hexdigest()
        options=validate(dict(mode='clone'))
        models.active_tts='tts-breeze'
        models.prepare_tts(reference,ref['text'],(args.text,),options=options)
        rt,model=models._breeze_runtime(),models.loaded['tts-breeze']
        hidden,cache,_=rt._prefill(rt._prompt(args.text,reference,ref['text'],'',None),None)
        candidate=ExactDepth(rt,bits=args.bits)
        key=mx.random.key(options['seed'])
        for index in range(args.frames):
            first,start_key=rt._sample(model.lm_head(hidden),options,key,allow_eos=True)
            first=int(first.item())
            if first==model.vocab_size:break
            began=time.perf_counter();expected,end_key=rt._depth_frame(first,hidden,None,options,start_key);mx.eval(expected,end_key)
            row={'index':index,'original_ms':(time.perf_counter()-began)*1000,'candidate':[]}
            for repeat in range(2):
                began=time.perf_counter();actual,actual_key=candidate.frame(first,hidden,None,options,start_key);mx.eval(actual,actual_key)
                trial={'ms':(time.perf_counter()-began)*1000,'same_codes':bool(mx.array_equal(expected,actual).item()),'same_key':bool(mx.array_equal(end_key,actual_key).item()),'accepted':candidate.stats[-1]['accepted']}
                row['candidate'].append(trial)
                if not trial['same_codes'] or not trial['same_key']:
                    row['expected']=expected.tolist();row['actual']=actual.tolist()
                    report['cases'].append(row);save();raise AssertionError('Exact verification did not reproduce the target')
            report['cases'].append(row);save();print(json.dumps(row),flush=True)
            key=end_key
            embeds=model.backbone_model.embed_tokens(expected[None,None,:]).astype(model.backbone_model.norm.weight.dtype)
            hidden=rt.backbone_decode(embeds,cache)[:,-1,:];mx.eval(hidden)
    finally:
        for mid in list(models.loaded):models.unload(mid)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--bits',type=int,choices=(4,8),default=4)
    parser.add_argument('--frames',type=int,default=4)
    parser.add_argument('--text',default='现在先生成草稿，再继续修改。')
    args=parser.parse_args()
    from voicedock.scheduling import SpeechPriority,SpeechResidency
    from voicedock.process_activity import ProcessActivity
    lease=SpeechResidency();lease.acquire(6144)
    try:
        with ProcessActivity():SpeechPriority(live_quality=0x21).run(run,(args,))
    finally:
        generation=lease.release()
        if generation is not None:lease.restore_if_idle(generation)
