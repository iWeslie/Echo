"""Bounded local LoRA proof, not a trained-voice quality acceptance or installer.

Uses one already-accepted same-speaker clip, the original complete reference,
the installed model precision, and all sixteen codebooks. No downloads, dummy
tokens, uploads, full-media analysis, or changes to the user's voice settings.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def run(args):
    # Set the engine's offline model cache before mlx-lm imports HF constants.
    from voicedock import store
    from voicedock.models import models
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten
    from mlx_lm.tuner.lora import LoRALinear
    from mlx_audio.utils import load_audio
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from math import gcd
    from voicedock.memory_usage import available_memory_mb, system_memory_pressure_level
    from voicedock.voice_adapter import teacher_forcing, loss
    from voicedock.tts import model_text

    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(quality_accepted=False, installed=False, steps=args.steps,
                  scope='Real bounded local adapter gradient proof; not voice identity acceptance')
    voice = store.voice(args.voice_id)
    if (voice.get('source') or {}).get('project_id') != args.project_id:
        raise ValueError('音色与素材项目不匹配')
    ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    ref_digest = hashlib.sha256(reference.read_bytes()).hexdigest()
    # Source project is supplied explicitly so a voice metadata field cannot
    # accidentally pick a different user's project or an unreviewed utterance.
    dbpath = store.ROOT/'projects'/args.project_id/'project.sqlite'
    db = sqlite3.connect(dbpath.as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        def accepted(cid):
            row = db.execute('SELECT * FROM candidates WHERE id=?', (cid,)).fetchone()
            if row is None or row['status'] != 'accepted' or row['deleted']:
                raise ValueError('只允许使用现有已审核接受且未删除的片段')
            return dict(row)
        clip, anchor = accepted(args.clip_id), accepted(args.anchor_clip_id)
        if not anchor['speaker_cluster'] or clip['speaker_cluster'] != anchor['speaker_cluster']:
            raise ValueError('片段与原声音色的说话人分组不一致')
    finally:
        db.close()
    # Reuse only the already-extracted narrow QA clip, with exact reviewed text.
    text = args.text_file.read_text().strip()
    if text != clip['text'].strip():
        raise ValueError('参考片段文字与已审核字幕不一致')
    def source_pcm(row):
        source = store.ROOT/'projects'/args.project_id/'media'/row['media_id']/'vocals.wav'
        with sf.SoundFile(source) as f:
            rate = f.samplerate
            f.seek(round(row['start_ms']*rate/1000))
            wave = f.read(round((row['end_ms']-row['start_ms'])*rate/1000),dtype='float32')
        if wave.ndim == 2: wave = wave.mean(axis=1)
        factor = gcd(rate,24000)
        return resample_poly(wave,24000//factor,rate//factor)
    def bound_to_source(path,row):
        wave,rate = sf.read(path,dtype='float32')
        source = source_pcm(row)
        if rate != 24000 or wave.ndim != 1 or len(wave) != len(source):
            raise ValueError('音频与已审核素材区间不匹配')
        correlation = float(np.corrcoef(wave,source)[0,1])
        if not np.isfinite(correlation) or correlation < .995:
            raise ValueError('音频内容与已审核原区间不一致')
        return correlation
    report['source_binding'] = dict(project_id=args.project_id,anchor_clip_id=args.anchor_clip_id,
        speaker_cluster=anchor['speaker_cluster'],target_correlation=bound_to_source(args.audio,clip),
        reference_correlation=bound_to_source(reference,anchor))
    available = available_memory_mb()
    if available is None or available < 6144 or system_memory_pressure_level() == 4:
        raise RuntimeError('当前内存余量不足以安全做训练验证；保留实时语音资源')
    os.nice(10)
    mx.set_memory_limit(8*1024**3)
    mx.set_cache_limit(256*1024**2)
    started = time.perf_counter()
    try:
        models.active_tts = 'tts-quality'
        models.load(models.active_tts)
        model = models.loaded[models.active_tts]
        runtime = models._tts_runtime(reference, ref['text'])
        runtime.cache_path = None  # Never evict the app's persistent reference.
        runtime.prepare(reference, ref['text'], 'chinese')
        t = model.talker
        audio = load_audio(str(args.audio), sample_rate=model.sample_rate)
        codes = model.speech_tokenizer.encode(audio[None,None,:])
        mx.eval(codes)
        if codes.shape[1] != 16 or not 1 <= codes.shape[-1] <= 150:
            raise ValueError('验证使用完整 16 组、最多 12 秒的单段音频，不裁断语音')
        target = model_text(text)
        inputs, labels, offset = teacher_forcing(runtime, target, codes)
        mx.eval(inputs, labels)

        # Causality check: later teacher-forced audio must not alter the first
        # predicted frame. Also compare all residual heads with cached decoding.
        prompt, _ = runtime._prompt(target)
        base_logits, _ = t(prompt)
        logits, hidden = t(inputs)
        full_features = hidden[:,offset:offset+1,:]
        pred = t.code_predictor
        teacher = [full_features, t.get_input_embeddings()(codes[:,0,:1])]
        for i in range(14):
            teacher.append(pred.codec_embedding[i](codes[:,i+1,:1]))
        joined = mx.concatenate(teacher,axis=1)
        if pred.small_to_mtp_projection is not None:
            joined = pred.small_to_mtp_projection(joined)
        features = pred.model(joined)
        cache = pred.make_cache()
        residual_differences = []
        for i in range(15):
            incoming = mx.concatenate(teacher[:2],axis=1) if i == 0 else teacher[i+1]
            step, cache, _ = pred(incoming,cache=cache,generation_step=i)
            expected = pred.lm_head[i](features[:,i+1,:])
            residual_differences.append(mx.max(mx.abs(step[:,-1,:]-expected)))
        first_difference = mx.max(mx.abs(base_logits[:,-1,:]-logits[:,offset,:]))
        mx.eval(first_difference,residual_differences)
        report['causality_first_logits_max_difference'] = float(first_difference)
        report['residual_head_max_differences'] = [float(v) for v in residual_differences]
        if float(first_difference) > .5 or max(report['residual_head_max_differences']) > .5:
            raise AssertionError('Teacher forcing differs materially from the streaming architecture')
        del logits, hidden, base_logits, features, cache, teacher
        baseline = loss(t,mx,nn,inputs,labels,offset,codes)
        mx.eval(baseline)
        report['baseline_losses'] = [float(v) for v in baseline]
        t.freeze()
        mx.random.seed(7301)
        bases = []
        for layer in t.model.layers[-4:]:
            for name in ('q_proj','v_proj'):
                base = getattr(layer.self_attn,name)
                bases.append((base,hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest()))
                adapted = LoRALinear.from_base(base,r=4,dropout=0,scale=2)
                adapted.linear.freeze()
                setattr(layer.self_attn,name,adapted)
        parameters = dict(tree_flatten(t.trainable_parameters()))
        if len(parameters) != 16 or any(not k.endswith(('lora_a','lora_b')) for k in parameters):
            raise AssertionError('Frozen base weights or speaker encoder became trainable')
        zero = loss(t,mx,nn,inputs,labels,offset,codes)
        mx.eval(zero)
        report['zero_adapter_losses'] = [float(v) for v in zero]
        if max(abs(a-b) for a,b in zip(report['baseline_losses'],report['zero_adapter_losses'])) > .001:
            raise AssertionError('Zero LoRA changed the baseline')
        optimizer = optim.Adam(learning_rate=2e-5)
        grad_fn = nn.value_and_grad(t,lambda module: loss(module,mx,nn,inputs,labels,offset,codes)[0])
        history = []
        for step in range(args.steps):
            if system_memory_pressure_level() == 4 or (available_memory_mb() or 0) < 2048:
                raise RuntimeError('训练验证让出内存，未安装任何适配器')
            value, grads = grad_fn(t)
            squares = [mx.sum(v.astype(mx.float32)**2) for _,v in tree_flatten(grads)]
            norm = mx.sqrt(mx.sum(mx.stack(squares)))
            mx.eval(value,norm)
            if not np.isfinite(float(value)) or not 0 < float(norm) < float('inf'):
                raise AssertionError('Invalid or empty real gradients')
            optimizer.update(t,grads)
            mx.eval(t.trainable_parameters(),optimizer.state)
            history.append(dict(step=step+1,loss=float(value),gradient_norm=float(norm)))
            print(history[-1],flush=True)
        after = loss(t,mx,nn,inputs,labels,offset,codes)
        mx.eval(after)
        report['after_losses'] = [float(v) for v in after]
        report['frozen_adapted_bases_unchanged'] = all(
            hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest()==digest for base,digest in bases)
        assert report['frozen_adapted_bases_unchanged']
        adapter_path = args.output/'adapter.safetensors'
        mx.save_safetensors(str(adapter_path),dict(tree_flatten(t.trainable_parameters())))
        report.update(model=models.active_tts,revision=models.entry(models.active_tts)['revision'],
            voice_id=args.voice_id,lora=dict(rank=4,scale=2,last_layers=4,targets=['q_proj','v_proj'],seed=7301),
            adapter_sha256=hashlib.sha256(adapter_path.read_bytes()).hexdigest(),
            clip_id=args.clip_id,reference_sha256=ref_digest,codebooks=int(codes.shape[1]),
            target_frames=int(codes.shape[-1]),first_frame_supervised=True,eos_supervised=True,
            residual_heads_supervised=15,trainable_parameters=sum(x.size for x in parameters.values()),
            history=history,peak_mlx_mb=mx.get_peak_memory()/1048576,
            duration_seconds=time.perf_counter()-started)
    except BaseException as exc:
        report['error'] = repr(exc)
        raise
    finally:
        for mid in list(models.loaded): models.unload(mid)
        report['reference_unchanged'] = hashlib.sha256(reference.read_bytes()).hexdigest()==ref_digest
        (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--voice-id',required=True)
    p.add_argument('--project-id',required=True)
    p.add_argument('--clip-id',required=True)
    p.add_argument('--anchor-clip-id',required=True)
    p.add_argument('--audio',type=Path,required=True)
    p.add_argument('--text-file',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--steps',type=int,default=1)
    a=p.parse_args()
    if not 1 <= a.steps <= 8: p.error('This bounded proof allows one to eight real steps')
    run(a)
