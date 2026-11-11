"""Bounded, offline multi-clip adapter training with untouched validation.

This creates QA checkpoints only. It never enables a voice or installs an app.

Datasets prepared by voicedock.breeze_training.prepare_dataset for a reference assembled
from confirmed clips (anchor_clip_id None, reference_binding set; 2026-11-03) are accepted
too: they are re-validated with breeze_training.validate_dataset (review, exclusions,
split, confirmed material, file hashes) and confirmed-material samples are checked
against their archived clips instead of a studio span.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import sqlite3
import sys
import time

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')


class TrainingDeferred(RuntimeError):
    def __init__(self,message,reason=None):
        super().__init__(message)
        self.reason=reason


def training_slot(root, available_memory_mb, system_memory_pressure_level, minimum_mb=4096):
    """QA background work yields at each bounded Metal operation.

    Missing state allows offline use. Corrupt or active state fails closed;
    no editor content, clipboard, microphone, or unrelated process is queried.
    A running kernel finishes before the next check; this is not hard GPU
    preemption or a guarantee of zero contention.
    """
    path=Path(root)/'dictation-status.json'
    try:
        state=json.loads(path.read_text())
        stage=state.get('stage') if isinstance(state,dict) else None
    except FileNotFoundError:
        stage='idle'
    except (OSError,ValueError):
        raise TrainingDeferred('无法确认实时听写状态，暂不运行后台训练')
    if stage not in ('idle','finished','cancelled','error'):
        raise TrainingDeferred('后台训练让出实时 Fn 听写',reason='dictation')
    available=available_memory_mb()
    pressure=system_memory_pressure_level()
    if available is None or available<minimum_mb or pressure in (2,4):
        reason='memory_warning' if available is not None and available>=minimum_mb and pressure==2 else 'memory'
        raise TrainingDeferred(f'后台训练让出内存，优先实时语音与动画 (available_mb={available}, pressure={pressure}, minimum_mb={minimum_mb})',reason=reason)
    return dict(stage=stage,available_mb=available,pressure=pressure,minimum_mb=minimum_mb)


def recovered_training_slot(root,available_memory_mb,system_memory_pressure_level,timeout=3.,clock=time.monotonic,sleep=time.sleep):
    """Wait without computing through a transient warning; never bypass it.

    Fn, critical pressure and insufficient headroom still abort immediately.
    Waiting is bounded, and every poll checks Fn before memory. Continued
    warnings unload the job through the existing finally clause.
    """
    deadline=clock()+timeout
    while True:
        try:return training_slot(root,available_memory_mb,system_memory_pressure_level)
        except TrainingDeferred as exc:
            if exc.reason!='memory_warning' or clock()>=deadline:raise
        sleep(.1)


def paused_training_slot(root,available_memory_mb,system_memory_pressure_level,timeout=45.,
                         clock=time.monotonic,sleep=time.sleep,on_pause=None):
    """Suspend computation during Fn when idle weights safely fit in memory.

    This process has a 1GiB wired ceiling. It may keep its unchanged pageable
    weights while waiting, but never computes through active dictation. A real
    warning/critical state or less than 4GiB headroom still tears down the job.
    """
    began=clock();paused=False
    while True:
        try:
            state=recovered_training_slot(root,available_memory_mb,system_memory_pressure_level,
                                           clock=clock,sleep=sleep)
            state['waited_for_dictation_s']=clock()-began if paused else 0.
            return state
        except TrainingDeferred as exc:
            if exc.reason!='dictation':raise
            available=available_memory_mb();pressure=system_memory_pressure_level()
            if available is None or available<4096 or pressure in (2,4):
                raise TrainingDeferred('Fn 活动期间后台训练让出内存，退出并释放模型',reason='memory')
            if clock()-began>=timeout:raise
            if not paused:
                paused=True
                if on_pause:on_pause()
        sleep(.1)


def main(args):
    # Engine cache selection must precede any Hugging Face library import.
    from voicedock import store
    from voicedock.voice_training_data import require_training_ready
    manifest_path=args.dataset/'dataset.json';manifest=json.loads(manifest_path.read_text())
    voice=store.voice(manifest['voice_id']);ref=voice['references'][0]
    current_review_path=store.ROOT/'voices'/voice['id']/'source-review.json'
    require_training_ready(json.loads(current_review_path.read_text()) if current_review_path.exists() else None)
    # A user deferral is checked before importing/initializing Metal or loading
    # any model, so rejected old datasets consume no GPU resources.
    from voicedock.models import models
    from voicedock.memory_usage import available_memory_mb,system_memory_pressure_level
    from voicedock.scheduling import SpeechPriority
    from voicedock.voice_adapter import teacher_forcing,loss
    from voicedock.voice_training_data import split_reviewed,review_digest,review_exclusions,review_confirmations,check_current_review,require_training_ready,source_pcm
    from voicedock.tts import model_text
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten,tree_map
    from mlx_lm.tuner.lora import LoRALinear
    from mlx_audio.utils import load_audio
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from math import gcd

    reference=store.ROOT/'voices'/voice['id']/ref['audio']
    reference_digest=hashlib.sha256(reference.read_bytes()).hexdigest()
    if reference_digest!=manifest['reference_sha256'] or ref['text']!=manifest['reference_text']:
        raise ValueError('原声音色已改变，拒绝使用旧训练集')
    if (voice.get('source') or {}).get('project_id')!=manifest['project_id']:
        raise ValueError('音色与训练集源项目不一致')
    project=store.ROOT/'projects'/manifest['project_id']
    samples=manifest['samples']
    source_review=manifest.get('source_review')
    if source_review and manifest.get('source_review_sha256')!=review_digest(source_review):
        raise ValueError('人工角色核对记录摘要不一致')
    exclusions=review_exclusions(source_review,voice['id'],manifest['project_id'],reference_digest)
    confirmations=review_confirmations(source_review,voice['id'],manifest['project_id'],reference_digest)
    confirmed_hashes={source['id']:source['sha256'] for source in confirmations or []}
    assembled=manifest.get('anchor_clip_id') is None and manifest.get('reference_binding')
    from voicedock import confirmed_material
    voice_folder=store.ROOT/'voices'/voice['id']
    material={x['id']:x for x in (confirmed_material.load(voice_folder) or {}).get('sources',[])}
    def revalidate():
        if assembled:
            from voicedock.breeze_training import validate_dataset
            validate_dataset(manifest,args.dataset)
            if hashlib.sha256(reference.read_bytes()).hexdigest()!=reference_digest:raise ValueError('原参考已改变')
            return
        review_path=store.ROOT/'voices'/voice['id']/'source-review.json'
        check_current_review(manifest,json.loads(review_path.read_text()) if review_path.exists() else None)
        db=sqlite3.connect((project/'project.sqlite').as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        try:
            current=[dict(r) for r in db.execute("SELECT * FROM candidates")]
            anchor=next((r for r in current if r['id']==manifest['anchor_clip_id']),None)
            if anchor is None or anchor['speaker_cluster']!=manifest['speaker_cluster']:
                raise ValueError('原音色来源或说话人分组已改变')
            expected_train,expected_validation,_=split_reviewed(current,anchor,excluded_sources=exclusions,confirmed_sources=confirmations)
            for phase,expected in [('training',expected_train),('validation',expected_validation)]:
                if {s['id'] for s in samples if s['phase']==phase}!={r['id'] for r in expected}:
                    raise ValueError('训练与验证划分不匹配当前已审核数据')
            if len({s['id'] for s in samples})!=len(samples):raise ValueError('训练集内存在重复样本')
            for s in samples:
                row=db.execute('SELECT * FROM candidates WHERE id=?',(s['id'],)).fetchone()
                if row is None or row['status']!=s['status'] or row['deleted']:
                    raise ValueError('训练素材审核状态已改变')
                for key in ['text','media_id','start_ms','end_ms','speaker_cluster']+(["start_sample","end_sample"] if 'start_sample' in s else []):
                    if row[key]!=s[key]:raise ValueError('训练素材内容或选区发生变化')
        finally:db.close()
        for name,state in manifest['sources'].items():
            stat=Path(name).stat()
            if state!=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns):raise ValueError('源人声缓存已改变')
        if hashlib.sha256(reference.read_bytes()).hexdigest()!=reference_digest:raise ValueError('原参考已改变')
    revalidate()
    correlations=[]
    for s in samples:
        path=args.dataset/s['audio']
        from_material=s.get('origin')=='confirmed_material'
        if from_material:
            if not assembled and manifest.get('material_sha256') is None:raise ValueError('训练集未声明补充原声')
            if s['id'] not in material or material[s['id']]['sha256']!=s.get('source_sha256'):
                raise ValueError('补充原声与人工确认记录不一致')
        elif confirmations is not None and confirmed_hashes.get(s['id'])!=s['sha256']:
            raise ValueError('训练样本没有匹配的目标角色人工确认音频')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=s['sha256']:raise ValueError('训练音频校验失败')
        wave,rate=sf.read(path,dtype='float32')
        source=confirmed_material.pcm(voice_folder,material[s['id']]) if from_material else source_pcm(store.ROOT,manifest['project_id'],s)
        if rate!=24000 or wave.ndim!=1 or len(wave)!=len(source):raise ValueError('训练波形与源区间不一致')
        corr=float(np.corrcoef(wave,source)[0,1]);correlations.append(corr)
        if not np.isfinite(corr) or corr<.995:raise ValueError('训练波形与已审核来源不一致')
    training=[s for s in samples if s['phase']=='training'];validation=[s for s in samples if s['phase']=='validation']
    if not training or not validation:raise ValueError('训练与独立验证均不能为空')
    deadline=time.monotonic()+args.wait_for_idle
    idle_since=None
    while True:
        try:
            admission=training_slot(store.ROOT,available_memory_mb,system_memory_pressure_level,8192)
            idle_since=idle_since or time.monotonic()
            if not args.wait_for_idle or time.monotonic()-idle_since>=1.5:break
        except TrainingDeferred:
            idle_since=None
            if time.monotonic()>=deadline:raise
        if time.monotonic()>=deadline:raise TrainingDeferred('后台训练等待空闲超时；保留实时语音')
        time.sleep(.2)
    args.output.mkdir(parents=True,exist_ok=False)
    report=dict(quality_accepted=False,installed=False,voice_id=voice['id'],model='tts-quality',
        dataset_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        training_ids=[s['id'] for s in training],validation_ids=[s['id'] for s in validation],
        source_binding=dict(project_id=manifest['project_id'],anchor_clip_id=manifest['anchor_clip_id'],
            speaker_cluster=manifest.get('speaker_cluster'),reference_correlation=manifest['reference_correlation'],
            target_correlation=min(correlations),
            **(dict(kind='assembled',reference_material_ids=manifest['reference_binding']['material_ids']) if assembled else {})),
        reference_sha256=reference_digest,material_sha256=manifest.get('material_sha256'),
        training_clips=len(training),validation_clips=len(validation),
        reviewed_seconds=sum(s.get('duration_s',0) for s in samples),
        source_review_sha256=manifest.get('source_review_sha256'),
        background_admission=admission,
        lora=dict(rank=4,scale=2,last_layers=4,targets=['q_proj','v_proj'],seed=7301),
        scope='Real local multi-clip acoustic supervision. Validation clips never enter gradients; not a human voice identity acceptance.')
    os.nice(10);began=time.perf_counter()
    priority=SpeechPriority(live_quality=0x11)
    def wait_slot():
        def pause():
            mx.clear_cache()
            print('Background training paused for live Fn dictation',flush=True)
        state=paused_training_slot(store.ROOT,available_memory_mb,system_memory_pressure_level,on_pause=pause)
        if state['waited_for_dictation_s']:
            report.setdefault('dictation_pauses_s',[]).append(state['waited_for_dictation_s'])
            print(f"Background training resumed after {state['waited_for_dictation_s']:.2f}s",flush=True)
    def background_call(function,*arguments):
        while True:
            wait_slot()
            try:
                result=priority.run(function,arguments)
                break
            except TrainingDeferred as exc:
                # Only gradient_step checks Fn internally, before committing
                # its optimizer update. It may be recomputed safely on resume.
                if exc.reason!='dictation':raise
                wait_slot()
        wait_slot()
        return result
    try:
        mx.set_memory_limit(8*1024**3)
        # This optional process must not pin as much GPU memory as live speech.
        # Accept slower background paging rather than raise live speech's budget.
        mx.set_wired_limit(1024*1024**2)
        report['background_wired_limit_mb']=1024
        def load_training_model():
            models.active_tts='tts-quality';models.load('tts-quality')
            # Discard cold-loader intermediates before checking real headroom.
            # Keep all model weights and full-precision acoustic supervision.
            mx.set_cache_limit(256*1024**2);mx.clear_cache()
        background_call(load_training_model)
        model=models.loaded['tts-quality'];t=model.talker
        main_layers=len(t.model.layers) if args.all_main_layers else 4
        report['lora']['last_layers']=main_layers
        runtime=models._tts_runtime(reference,ref['text'],base_only=True)
        if getattr(model,'_vd_voice_adapter_sha256',None) is not None:
            raise AssertionError('训练必须从原始基座开始，不能叠加已有音色微调')
        report['training_started_from_original_base']=True
        cache_path=runtime.cache_path
        cache_sha=hashlib.sha256(cache_path.read_bytes()).hexdigest() if cache_path and cache_path.exists() else None
        # Read only the strict model/revision/content-bound production reference
        # cache. Avoid priming its unused waveform decoder again during training;
        # disable all cache writes even when a miss needs fresh computation.
        from unittest.mock import patch
        with patch('voicedock.qwen_reference.save'):
            background_call(runtime.prepare,reference,ref['text'],'chinese')
        report['reference_condition_cache']=dict(source=runtime.reference_source,read_only=True,sha256=cache_sha)
        if cache_sha and hashlib.sha256(cache_path.read_bytes()).hexdigest()!=cache_sha:
            raise ValueError('训练准备期间原参考缓存已改变')
        def encode_sample(s):
            audio=load_audio(str(args.dataset/s['audio']),sample_rate=model.sample_rate)
            codes=model.speech_tokenizer.encode(audio[None,None,:]);mx.eval(codes)
            if codes.shape[1]!=16 or not 1<=codes.shape[-1]<=150:
                raise ValueError('本次有界训练仅接受完整16码本、最多12秒的单段，不裁断声音')
            inputs,labels,offset=teacher_forcing(runtime,model_text(s['text']),codes)
            mx.eval(inputs,labels)
            return (inputs,labels,offset,codes),int(codes.shape[-1])
        for s in samples:
            s['tensors'],s['frames']=background_call(encode_sample,s)
        def evaluate_sample(s):
            values=loss(t,mx,nn,*s['tensors']);mx.eval(values)
            return float(values[0])
        def evaluate(subset):
            total=0.;count=0
            for s in subset:
                total+=background_call(evaluate_sample,s)*s['frames'];count+=s['frames']
            return total/count
        report['baseline_validation_loss']=evaluate(validation)
        report['baseline_training_loss']=evaluate(training)
        t.freeze();mx.random.seed(7301);bases=[]
        for layer in t.model.layers[-main_layers:]:
            for name in ['q_proj','v_proj']:
                base=getattr(layer.self_attn,name)
                bases.append((base,hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest()))
                adapter=LoRALinear.from_base(base,r=4,dropout=0,scale=2);adapter.linear.freeze()
                setattr(layer.self_attn,name,adapter)
        if args.residual_adapter:
            report['lora'].update(residual_layers=len(t.code_predictor.model.layers),residual_targets=['q_proj','v_proj'])
            for layer in t.code_predictor.model.layers:
                for name in ['q_proj','v_proj']:
                    base=getattr(layer.self_attn,name)
                    bases.append((base,hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest()))
                    adapter=LoRALinear.from_base(base,r=4,dropout=0,scale=2);adapter.linear.freeze()
                    setattr(layer.self_attn,name,adapter)
        parameters=dict(tree_flatten(t.trainable_parameters()))
        expected=4*main_layers+(4*len(t.code_predictor.model.layers) if args.residual_adapter else 0)
        if len(parameters)!=expected or any(not k.endswith(('lora_a','lora_b')) for k in parameters):
            raise AssertionError('只有低秩适配器可以训练')
        zero=evaluate(validation)
        if abs(zero-report['baseline_validation_loss'])>.001:raise AssertionError('零适配器改变了基线')
        best=zero;best_epoch=0;best_parameters={k:mx.array(v) for k,v in parameters.items()}
        optimizer=optim.Adam(learning_rate=2e-5)
        grad_fn=nn.value_and_grad(t,lambda tensors:loss(t,mx,nn,*tensors)[0])
        def gradient_step(tensors):
            value,grads=grad_fn(tensors)
            norm=mx.sqrt(mx.sum(mx.stack([mx.sum(v.astype(mx.float32)**2) for _,v in tree_flatten(grads)])))
            mx.eval(value,norm)
            training_slot(store.ROOT,available_memory_mb,system_memory_pressure_level)
            if not np.isfinite(float(value)) or not 0<float(norm)<float('inf'):
                raise AssertionError('训练梯度无效')
            scale=mx.minimum(mx.array(1.),1/mx.maximum(norm,1e-8))
            optimizer.update(t,tree_map(lambda g:g*scale,grads))
            mx.eval(t.trainable_parameters(),optimizer.state)
        history=[];steps=0;rng=random.Random(7301)
        for epoch in range(1,args.epochs+1):
            order=list(training);rng.shuffle(order)
            for s in order:
                background_call(gradient_step,s['tensors'])
                steps+=1;time.sleep(.01)
            revalidate()
            val=evaluate(validation);train=evaluate(training)
            history.append(dict(epoch=epoch,steps=steps,validation_loss=val,training_loss=train))
            print(history[-1],flush=True)
            # Fixed criterion before training; never select a checkpoint from
            # its in-sample loss or generated speaker score alone.
            if val<best-.005:
                best=val;best_epoch=epoch
                best_parameters={k:mx.array(v) for k,v in tree_flatten(t.trainable_parameters())}
                mx.eval(best_parameters)
        t.load_weights(list(best_parameters.items()),strict=False)
        final_validation=evaluate(validation)
        path=args.output/'adapter.safetensors';mx.save_safetensors(str(path),best_parameters)
        bases_unchanged=all(hashlib.sha256(np.asarray(b.weight).tobytes()).hexdigest()==digest for b,digest in bases)
        assert bases_unchanged
        report.update(revision=models.entry('tts-quality')['revision'],codebooks=16,residual_heads_supervised=15,
            zero_adapter_validation_loss=zero,selected_validation_loss=final_validation,best_epoch=best_epoch,
            validation_improved=best_epoch>0,steps=best_epoch*len(training),attempted_steps=steps,
            epochs=history,adapter_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            frozen_adapted_bases_unchanged=bases_unchanged,trainable_parameters=sum(v.size for v in parameters.values()),
            peak_mlx_mb=mx.get_peak_memory()/1048576,duration_seconds=time.perf_counter()-began)
    except BaseException as exc:
        report['error']=repr(exc);raise
    finally:
        for mid in list(models.loaded):priority.run(models.unload,(mid,))
        report.setdefault('peak_mlx_mb',mx.get_peak_memory()/1048576)
        report.setdefault('duration_seconds',time.perf_counter()-began)
        report['reference_unchanged']=hashlib.sha256(reference.read_bytes()).hexdigest()==reference_digest
        (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--epochs',type=int,default=3)
    p.add_argument('--residual-adapter',action='store_true')
    p.add_argument('--all-main-layers',action='store_true',help='QA comparison: low-rank attention adaptation across all main layers instead of the final four')
    p.add_argument('--wait-for-idle',type=float,default=0.,help='Bounded wait for 1.5 seconds of idle dictation and safe memory headroom')
    a=p.parse_args()
    if not 1<=a.epochs<=3:p.error('This bounded QA run permits one to three epochs')
    if not 0<=a.wait_for_idle<=45:p.error('Idle admission wait must be between zero and 45 seconds')
    main(a)
