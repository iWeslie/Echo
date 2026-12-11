"""Real scoped-adapter streaming and old/new/old isolation, in a copied voice DB."""
import os,sys,json,shutil,hashlib,time,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=Path(os.environ.get('WESLIE2_LISTENING_OUT',str(ROOT/'Artifacts/qa/weslie2-finetune-v1/listening')))
OUT.mkdir(parents=True,exist_ok=False)
ORIGINAL=(Path(__file__).resolve().parents[1]/'Build/TestData')
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),HF_HOME=str(ORIGINAL/'models/huggingface'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
sys.path.insert(0,str(ROOT/'Engine'))
import numpy as np,soundfile as sf
from voicedock import store
from voicedock.models import models,EXECUTOR
OLD='voice_a52c36d55dfd4c54';NEW='voice_8aac2ca47ee940c0'
checkpoint=ROOT/'Artifacts/qa/weslie2-finetune-v1/training'
manifest=json.loads((checkpoint/'acceptance.json').read_text());assert manifest['validation_improved'] and not manifest.get('error')
for vid in [OLD,NEW]:
    source=ORIGINAL/'voices'/vid;target=store.ROOT/'voices'/vid
    shutil.copytree(source,target)
    data=json.loads((target/'voice.json').read_text())
    if vid==NEW:
        (target/'adapter').mkdir();shutil.copyfile(checkpoint/'adapter.safetensors',target/'adapter/adapter.safetensors')
        shutil.copyfile(checkpoint/'acceptance.json',target/'adapter/manifest.json')
        data['mode']='local_lora_preview';data['fine_tune']=dict(enabled=True,status='preview',sha256=manifest['adapter_sha256'])
    store.save_voice(data);(target/'voice.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
report=dict(checkpoint_sha256=manifest['adapter_sha256'],scope='Copied voice records; actual unchanged production streaming code; not human identity acceptance',cases=[])
texts=['请先生成年度报告，再生成长期计划。',
       '接下来，请检查这句话的停顿和语气。',
       '等等，这个结果不对！我们再核对一遍。',
       '太好啦，这次终于成功了！',
       '别着急，我们先把事情说明白，再一步一步处理。',
       '昨天的任务已经完成。今天，我们继续检查新的声音。',
       '构建十三。已解锁，现在可以继续了。',
       '谢谢你耐心听到这里。最后这一句，也应该保持同一个声音。']


def case(vid,text,name):
    voice=store.voice(vid);ref=voice['references'][0];path=store.ROOT/'voices'/vid/ref['audio']
    chunks=[];arrivals=[];began=time.perf_counter()
    def output(audio,rate):
        assert rate==24000
        arrivals.append(time.perf_counter()-began);chunks.append(audio.copy())
    result=models.synthesize(text,path,ref['text'],output,threading.Event())
    audio=np.concatenate(chunks);sf.write(OUT/(name+'.wav'),audio,24000,subtype='PCM_16')
    row=dict(name=name,voice_id=vid,text=text,audio=name+'.wav',duration_s=len(audio)/24000,
        wall_s=time.perf_counter()-began,first_chunk_s=arrivals[0],chunks=len(chunks),synthesis=result)
    report['cases'].append(row);(OUT/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(name,len(chunks),row['wall_s'],result.get('voice_adapter_voice_id'),flush=True)
    return audio,result


def run():
    models.active_tts='tts-quality'
    try:
        before,base=case(OLD,texts[0],'old-before')
        def base_digest():
            digest=hashlib.sha256()
            for layer in models.loaded['tts-quality'].talker.model.layers[-4:]:
                for name in ['q_proj','v_proj']:
                    projection=getattr(layer.self_attn,name)
                    digest.update(np.asarray(projection.weight).tobytes())
            return digest.hexdigest()
        original_weights=base_digest()
        assert base['voice_adapter_sha256'] is None
        waves=[];cues=[];offset=0
        for i,text in enumerate(texts,1):
            wave,result=case(NEW,text,f'{i:02}-weslie2')
            assert result['voice_adapter_voice_id']==NEW and result['voice_adapter_sha256']==manifest['adapter_sha256']
            assert result['chunks']>1
            cues.append(dict(number=i,start_s=offset/24000,end_s=(offset+len(wave))/24000,text=text))
            waves.extend([wave,np.zeros(7200,dtype=np.float32)]);offset+=len(wave)+7200
        sf.write(OUT/'weslie2-finetuned-long.wav',np.concatenate(waves),24000,subtype='PCM_16')
        after,restored=case(OLD,texts[0],'old-after')
        assert restored['voice_adapter_sha256'] is None
        assert base_digest()==original_weights
        assert base['codes_sha256']==restored['codes_sha256']
        max_difference=float(np.max(np.abs(before-after))) if before.shape==after.shape else float('inf')
        # Wall-clock packet grouping can change codec rounding by less than one
        # PCM16 step. Require identical acoustic codes and original base weights.
        assert max_difference<=1/32768
        again,result=case(NEW,texts[0],'weslie2-again')
        first,_=sf.read(OUT/'01-weslie2.wav',dtype='float32')
        # PCM16 output quantization is separate from deterministic acoustic codes.
        assert result['codes_sha256']==report['cases'][1]['synthesis']['codes_sha256']
        report.update(old_voice_codes_restored_exactly=True,base_weights_restored_exactly=True,
            restored_waveform_max_abs_difference=max_difference,new_voice_codes_reapplied_exactly=True,cues=cues,
            preview_audio=str(OUT/'weslie2-finetuned-long.wav'),quality_accepted=False)
    finally:
        for mid in list(models.loaded):models.unload(mid)
        (OUT/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
EXECUTOR.submit(run).result()
