"""Local Breeze acoustic LoRA on reviewed real clips; no Qwen weight transfer.

Dataset preparation is CPU/file work. The bounded training worker is a separate
utility process, suspended by the parent during interactive speech. Every model
operation also checks current dictation/memory state. Original media, labels,
reference WAV, Qwen adapter and model weights are never overwritten.
"""
import argparse
import contextlib
import gc
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import sys
import time
from . import store
from .breeze_options import MODEL_ID, REVISION, ACTIVATION_POLICY
from .breeze_lora import RECIPE
from . import confirmed_material, assembled_reference
from .voice_training_data import (
    source_pcm, normalized_text, split_reviewed, review_digest,
    review_exclusions, review_confirmations, require_training_ready, check_current_review,
)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
    temporary.replace(path)


def prepare_dataset(vid, output, progress=lambda *args: None):
    import numpy as np
    import soundfile as sf
    voice = store.voice(vid)
    folder = store.ROOT/'voices'/vid
    if not voice.get('references'):
        raise ValueError('请先添加目标音色的参考录音')
    reference = folder/voice['references'][0]['audio']
    transcript = voice['references'][0]['text']
    reference_sha = hashlib.sha256(reference.read_bytes()).hexdigest()
    review_path = folder/'source-review.json'
    review = json.loads(review_path.read_text()) if review_path.exists() else None
    require_training_ready(review)
    pid = (voice.get('source') or {}).get('project_id')
    if not pid:
        raise ValueError('请先在音色工作室选出并审核训练片段；单条参考已可直接克隆')
    excluded = review_exclusions(review, vid, pid, reference_sha)
    confirmed = review_confirmations(review, vid, pid, reference_sha)
    with store.project_db(pid) as db:
        rows = [dict(row) for row in db.execute('SELECT * FROM candidates')]
    # A reference assembled from confirmed clips proves its provenance piece by piece
    # instead of through one studio anchor clip.
    assembled = assembled_reference.binding(voice, folder) if assembled_reference.declared(voice) else None
    anchor_id = None if assembled else (voice.get('source') or {}).get('clip_id')
    legacy = folder/'adapter/manifest.json'
    if not assembled and not anchor_id and legacy.exists():
        previous = json.loads(legacy.read_text())
        if previous.get('reference_sha256') == reference_sha:
            anchor_id = (previous.get('source_binding') or {}).get('anchor_clip_id')
    if not assembled and not anchor_id:
        matches = [row for row in rows if normalized_text(row.get('text', '')) == normalized_text(transcript)
                   and abs(row['dur_s']-sf.info(reference).duration) < .1]
        if len(matches) == 1:
            anchor_id = matches[0]['id']
    anchor = next((row for row in rows if row['id'] == anchor_id), None)
    if anchor is None and not assembled:
        raise ValueError('无法唯一确认原参考的来源，请从工作室片段创建音色后训练')
    training, validation, reasons = split_reviewed(rows, anchor, excluded_sources=excluded, confirmed_sources=confirmed)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    sources, records = {}, []
    if assembled:
        correlation = assembled['reference_correlation']
    else:
        raw, rate = sf.read(reference, dtype='float32')
        original = source_pcm(store.ROOT, pid, anchor, sources)
        correlation = float(np.corrcoef(raw, original)[0, 1]) if rate == 24000 and raw.shape == original.shape else 0.
        if not np.isfinite(correlation) or correlation < .995:
            raise ValueError('原参考录音与已审核来源不一致')
    approved = {row['id']: row['sha256'] for row in confirmed or []}
    selected = [('training', row) for row in training]+[('validation', row) for row in validation]
    for index, (phase, row) in enumerate(selected):
        wave = source_pcm(store.ROOT, pid, row, sources)
        name = row['id']+'.wav'
        original_file = folder/'reviewed-originals'/name
        if confirmed is not None and original_file.exists():
            if hashlib.sha256(original_file.read_bytes()).hexdigest() != approved.get(row['id']):
                raise ValueError('已审核原声归档校验失败')
            approved_wave, approved_rate = sf.read(original_file, dtype='float32')
            if approved_rate != 24000 or not np.array_equal(approved_wave, wave):
                raise ValueError('当前来源与已审核原声归档不一致')
            # FLOAT WAV's PEAK chunk includes a creation timestamp. Copy the
            # exact reviewed container instead of treating a new timestamp as
            # changed speech or weakening the approved-file hash contract.
            shutil.copy2(original_file, output/name)
        else:
            sf.write(output/name, wave, 24000, subtype='FLOAT')
        digest = hashlib.sha256((output/name).read_bytes()).hexdigest()
        if confirmed is not None and approved.get(row['id']) != digest:
            raise ValueError('训练片段与人工确认的音频不一致，需重新核对该素材')
        record = {key: row.get(key) for key in ('id', 'media_id', 'start_ms', 'end_ms', 'start_sample',
                                                'end_sample', 'text', 'speaker_cluster', 'status')}
        records.append(dict(record, phase=phase, audio=name, sha256=digest, duration_s=len(wave)/24000))
        progress((index+1)/len(selected), f'整理已审核原声 {index+1}/{len(selected)}')
    # User-confirmed clips from outside the studio project (see confirmed_material).
    material = confirmed_material.load(folder)
    material_training, material_validation = [], []
    if material is not None:
        confirmed_extra = confirmed_material.validate(material, folder, vid, reference_sha)
        confirmed_extra, reference_sources = reference_split(confirmed_extra, assembled)
        reasons.update(reference_sources)
        material_training, material_validation, material_excluded = confirmed_material.split(
            confirmed_extra, [transcript]+(assembled['texts'] if assembled else [])+[row['text'] for _, row in selected])
        reasons.update(material_excluded)
        extra = [('training', s) for s in material_training]+[('validation', s) for s in material_validation]
        for index, (phase, source) in enumerate(extra):
            wave = confirmed_material.pcm(folder, source)
            name = 'material-'+source['sha256'][:24]+'.wav'
            sf.write(output/name, wave, 24000, subtype='FLOAT')
            records.append(dict(id=source['id'], text=source['text'], phase=phase, audio=name,
                                origin='confirmed_material', source_sha256=source['sha256'],
                                sha256=hashlib.sha256((output/name).read_bytes()).hexdigest(),
                                duration_s=len(wave)/24000))
            progress((index+1)/len(extra), f'整理人工确认的补充原声 {index+1}/{len(extra)}')
    manifest = dict(model=MODEL_ID, revision=REVISION, voice_id=vid, project_id=pid,
                    anchor_clip_id=anchor_id, reference_binding=assembled, reference_sha256=reference_sha,
                    reference_text=transcript, reference_correlation=correlation, samples=records, sources=sources, excluded=reasons,
                    source_review=review, source_review_sha256=review_digest(review) if review else None,
                    material_sha256=confirmed_material.digest(material),
                    material_clips=len(material_training)+len(material_validation),
                    training_clips=len(training)+len(material_training),
                    validation_clips=len(validation)+len(material_validation),
                    reviewed_seconds=sum(row['duration_s'] for row in records))
    validate_dataset(manifest, output)
    write_json(output/'dataset.json', manifest)
    return manifest


def reference_split(confirmed_extra, assembled):
    """Keep the clips an assembled reference is made of out of training (as the anchor was)."""
    if not assembled:
        return confirmed_extra, {}
    used = set(assembled['material_ids'])
    return ([s for s in confirmed_extra if s['id'] not in used],
            {s['id']: 'reference_source' for s in confirmed_extra if s['id'] in used})


def validate_dataset(manifest, folder):
    voice = store.voice(manifest['voice_id'])
    root = store.ROOT/'voices'/voice['id']
    review_file = root/'source-review.json'
    current = json.loads(review_file.read_text()) if review_file.exists() else None
    require_training_ready(current)
    check_current_review(manifest, current)
    reference = root/voice['references'][0]['audio']
    if (manifest.get('model') != MODEL_ID or manifest.get('revision') != REVISION
            or hashlib.sha256(reference.read_bytes()).hexdigest() != manifest['reference_sha256']
            or voice['references'][0]['text'] != manifest['reference_text']
            or (voice.get('source') or {}).get('project_id') != manifest['project_id']):
        raise ValueError('Breeze 训练集与当前音色或基座不一致')
    excluded = review_exclusions(current, voice['id'], manifest['project_id'], manifest['reference_sha256'])
    confirmed = review_confirmations(current, voice['id'], manifest['project_id'], manifest['reference_sha256'])
    with store.project_db(manifest['project_id']) as db:
        rows = [dict(row) for row in db.execute('SELECT * FROM candidates')]
    assembled = None
    if manifest.get('anchor_clip_id') is None:
        assembled = assembled_reference.binding(voice, root)
        if manifest.get('reference_binding') != assembled:
            raise ValueError('合成参考录音的来源核对已改变')
        anchor = None
    else:
        anchor = next((row for row in rows if row['id'] == manifest['anchor_clip_id']), None)
        if anchor is None:
            raise ValueError('参考来源已移除')
    training, validation, _ = split_reviewed(rows, anchor, excluded_sources=excluded, confirmed_sources=confirmed)
    samples = manifest['samples']
    if len({row['id'] for row in samples}) != len(samples):
        raise ValueError('训练集包含重复片段')
    studio = [row for row in samples if row.get('origin') != 'confirmed_material']
    extra = [row for row in samples if row.get('origin') == 'confirmed_material']
    material = confirmed_material.load(root)
    if manifest.get('material_sha256') != confirmed_material.digest(material) or (extra and material is None):
        raise ValueError('人工确认的补充原声记录已改变，需重新整理训练集')
    material_split = ([], [])
    if material is not None:
        confirmed_extra = confirmed_material.validate(material, root, voice['id'], manifest['reference_sha256'])
        confirmed_extra, _ = reference_split(confirmed_extra, assembled)
        material_split = confirmed_material.split(
            confirmed_extra, [manifest['reference_text']]+(assembled['texts'] if assembled else [])
            +[row['text'] for row in training+validation])[:2]
        by_source = {source['id']: source for source in confirmed_extra}
        for row in extra:
            source = by_source.get(row['id'])
            if source is None or source['sha256'] != row.get('source_sha256') or source['text'] != row.get('text'):
                raise ValueError('补充原声与人工确认记录不一致')
    by_id = {row['id']: row for row in rows}
    for phase, group, added in [('training', training, material_split[0]), ('validation', validation, material_split[1])]:
        if ({row['id'] for row in group} != {row['id'] for row in studio if row['phase'] == phase}
                or {s['id'] for s in added} != {row['id'] for row in extra if row['phase'] == phase}):
            raise ValueError('训练与验证划分已改变')
    for row in extra:
        file = Path(folder)/row['audio']
        if file.resolve().parent != Path(folder).resolve() or hashlib.sha256(file.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('训练音频校验失败')
    for row in studio:
        current_row = by_id[row['id']]
        if any(current_row.get(key) != row.get(key) for key in ('media_id', 'start_ms', 'end_ms', 'start_sample',
                                                               'end_sample', 'text', 'status', 'speaker_cluster')):
            raise ValueError('训练片段内容、选区或审核状态已改变')
        file = Path(folder)/row['audio']
        if file.resolve().parent != Path(folder).resolve() or hashlib.sha256(file.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('训练音频校验失败')
    for name, expected in manifest['sources'].items():
        stat = Path(name).stat()
        if expected != dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns):
            raise ValueError('来源人声缓存已改变')


def acoustic_loss(model, tensors):
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.nn.utils import checkpoint
    from mlx_audio.lm.models.base import create_attention_mask
    prompt, codes = tensors
    if codes.ndim != 3 or codes.shape[0] != 1 or codes.shape[2] != 16 or codes.shape[1] < 1:
        raise ValueError('需要完整的 16 码本真实声音序列')
    frames = codes.shape[1]
    acoustic = model.backbone_model.embed_tokens(codes).astype(prompt.dtype)
    inputs = mx.concatenate([prompt, acoustic], axis=1)
    def transform(stack, hidden):
        mask = create_attention_mask(hidden, None)
        def one(layer, value):
            # Checkpoint each layer rather than the entire stack. Recomputing
            # one transformer layer bounds the gradient activation peak.
            return checkpoint(layer, lambda tensor: layer(tensor, mask, None))(value)
        for layer in stack.layers:
            hidden = one(layer, hidden)
        return stack.norm(hidden)
    hidden = transform(model.backbone_model, inputs)
    offset = prompt.shape[1]-1
    logits = model.lm_head(hidden[:, offset:offset+frames+1, :])
    labels = mx.concatenate([codes[:, :, 0], mx.full((1, 1), model.vocab_size, dtype=mx.int32)], axis=1)
    main = nn.losses.cross_entropy(logits.astype(mx.float32), labels, reduction='mean')
    positions = mx.concatenate([mx.zeros((frames, 1), dtype=mx.int32), codes[0, :, :-1]], axis=1)
    depth = model.depth_decoder.model
    indices = mx.maximum(mx.arange(positions.shape[1])-1, 0)
    embeds = depth.embed_tokens(positions+indices[None, :]*depth.vocab_size).astype(hidden.dtype)
    states = hidden[0, offset:offset+frames, :]
    if depth.backbone_hidden_state_projector is not None:
        states = depth.backbone_hidden_state_projector(states)
    embeds = mx.concatenate([states[:, None, :], embeds[:, 1:, :]], axis=1)
    features = transform(depth, depth.inputs_embeds_projector(embeds))
    residual_logits = mx.einsum('fqh,qhv->fqv', features[:, 1:, :], model.depth_decoder.codebooks_head.weight)
    residual = nn.losses.cross_entropy(residual_logits.astype(mx.float32), codes[0, :, 1:], reduction='mean')
    return main+.3*residual


def train(dataset, output, epochs=3, resume=False):
    import numpy as np
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten, tree_map
    from mlx_lm.tuner.lora import LoRALinear
    from .models import models
    from .breeze_stream import BreezeStream, load_model
    from .breeze_lora import projections
    from .memory_usage import available_memory_mb, system_memory_pressure_level
    from .scheduling import SpeechPriority
    dataset, output = Path(dataset), Path(output)
    manifest = json.loads((dataset/'dataset.json').read_text())
    validate_dataset(manifest, dataset)
    # resume: continue a run that was paused (memory pressure / live dictation) from its last
    # completed epoch. Same dataset, recipe, epoch count, shuffle order and optimizer state, so
    # the result equals an uninterrupted run; anything that does not match starts nothing.
    saved = json.loads((output/'resume.json').read_text()) if resume and (output/'resume.json').exists() else None
    if resume and saved is None and output.exists():
        raise ValueError('没有可继续的训练进度')
    output.mkdir(parents=True, exist_ok=saved is not None)
    progress_path = output.parent/'progress.json'
    began = time.monotonic()
    report = dict(model=MODEL_ID, revision=REVISION, activation_policy=ACTIVATION_POLICY, voice_id=manifest['voice_id'], lora=RECIPE,
                  reference_sha256=manifest['reference_sha256'], reference_text=manifest['reference_text'],
                  source_review_sha256=manifest['source_review_sha256'], training_clips=manifest['training_clips'],
                  material_sha256=manifest.get('material_sha256'), material_clips=manifest.get('material_clips', 0),
                  validation_clips=manifest['validation_clips'], reviewed_seconds=manifest['reviewed_seconds'],
                  codebooks=16, residual_heads_supervised=15, human_identity_accepted=False,
                  dataset_sha256=hashlib.sha256((dataset/'dataset.json').read_bytes()).hexdigest())
    if saved is not None and (saved.get('dataset_sha256') != report['dataset_sha256'] or saved.get('lora') != RECIPE
                              or saved.get('epochs') != epochs or saved.get('revision') != REVISION):
        raise ValueError('训练进度与当前训练集或配方不一致，请重新开始')
    os.nice(10)
    priority = SpeechPriority(live_quality=0x11)
    def notify(value, message):
        write_json(progress_path, dict(progress=value, message=message))
    def slot():
        deadline = time.monotonic()+8
        while True:
            status = store.ROOT/'dictation-status.json'
            if status.exists():
                state = json.loads(status.read_text())
                if state.get('stage') not in ('idle', 'finished', 'cancelled', 'error'):
                    raise InterruptedError('实时听写进行中，训练已暂停；可重新开始')
            available, pressure = available_memory_mb(), system_memory_pressure_level()
            # Warning pressure can coexist with many GiB of reclaimable
            # memory. The phased worker keeps only ~2 GiB of weights resident;
            # retain a larger 6 GiB system margin while under warning.
            margin = 6144 if pressure == 2 else 4096
            if pressure in (1, 2) and available is not None and available >= margin:
                return
            if pressure == 4 or available is None or available < 4096 or time.monotonic() >= deadline:
                raise InterruptedError(f'内存压力较高，训练已暂停并释放模型 (余量 {available:.0f} MiB，压力 {pressure})' if available is not None else '无法确认内存余量，训练已暂停')
            # Loader/transient warning recovery waits without submitting GPU
            # work. Fn and critical memory are rechecked on every poll.
            time.sleep(.2)
    def call(fn, *args):
        slot()
        result = priority.run(fn, args)
        slot()
        return result
    model = None
    try:
        slot()
        mx.set_memory_limit(12*1024**3)
        mx.set_wired_limit(1024**3)
        mx.set_cache_limit(128*1024**2)
        notify(.12, '加载 Breeze 8bit 训练基座')
        from huggingface_hub import snapshot_download
        from .downloads import local_path, manifest as model_manifest
        alternative = local_path(store.ROOT, MODEL_ID)
        path = str(alternative) if (alternative/'.verified.json').exists() else snapshot_download(
            models.entry(MODEL_ID)['repo'], revision=REVISION, local_files_only=True,
            allow_patterns=list(model_manifest(MODEL_ID)['files']))
        def load_stage(purpose):
            result = load_model(path, purpose=purpose)
            mx.clear_cache()
            return result
        model = call(load_stage, 'encoding')
        runtime = BreezeStream(model, store.ROOT, REVISION)
        reference = store.ROOT/'voices'/manifest['voice_id']/store.voice(manifest['voice_id'])['references'][0]['audio']
        prepared = []
        for index, sample in enumerate(manifest['samples']):
            def encode():
                codes = model._encode_reference(str(dataset/sample['audio']))
                mx.eval(codes)
                if codes.shape[2] != 16 or not 1 <= codes.shape[1] <= 150:
                    raise ValueError('训练片段须保留完整 16 码本，单段最多 12 秒，不截断原声')
                prompt = runtime._prompt(sample['text'], reference, manifest['reference_text'], '', None)
                mx.eval(prompt)
                return prompt, codes
            tensors = call(encode)
            prepared.append(dict(sample, tensors=tensors, frames=tensors[1].shape[1]))
            notify(.12+.18*(index+1)/len(manifest['samples']), f'编码原声 {index+1}/{len(manifest["samples"])}')
        # Prompt vectors and codec IDs are immutable evaluated data. Release
        # T5Gemma/codec before loading the acoustic transformer for gradients.
        runtime.clear()
        del runtime, model
        model = None
        gc.collect()
        mx.clear_cache()
        notify(.3, '素材编码完成，释放编码器并加载低秩训练部分')
        model = call(load_stage, 'training')
        training = [sample for sample in prepared if sample['phase'] == 'training']
        validation = [sample for sample in prepared if sample['phase'] == 'validation']
        model.freeze()
        mx.random.seed(RECIPE['seed'])
        bases = []
        for prefix, parent, name in projections(model):
            base = getattr(parent, name)
            bases.append((base, hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest()))
            wrapper = LoRALinear.from_base(base, r=RECIPE['rank'], dropout=0, scale=RECIPE['scale'])
            wrapper.linear.freeze()
            setattr(parent, name, wrapper)
        parameters = dict(tree_flatten(model.trainable_parameters()))
        if len(parameters) != 4*(RECIPE['main_layers']+RECIPE['depth_layers']) or any(
                not key.endswith(('lora_a', 'lora_b')) for key in parameters):
            raise ValueError('训练范围超过低秩适配器')
        report['trainable_parameters'] = sum(value.size for value in parameters.values())
        def evaluation():
            values = []
            for sample in validation:
                def measure():
                    value = acoustic_loss(model, sample['tensors'])
                    mx.eval(value)
                    return float(value)
                values.append((call(measure), sample['frames']))
            return sum(value*frames for value, frames in values)/sum(frames for _, frames in values)
        optimizer = optim.Adam(learning_rate=2e-5)
        from mlx.utils import tree_unflatten
        if saved is None:
            baseline = evaluation()
            best, best_epoch, steps, history, completed = baseline, 0, 0, [], 0
            best_weights = {key: mx.array(value) for key, value in parameters.items()}
            mx.save_safetensors(str(output/'initial.safetensors'), best_weights)
        else:
            baseline, best, best_epoch = saved['baseline'], saved['best'], saved['best_epoch']
            steps, history, completed = saved['steps'], saved['history'], saved['completed_epochs']
            current = mx.load(str(output/'resume.safetensors'))
            if set(current) != set(parameters) or any(current[k].shape != parameters[k].shape for k in parameters):
                raise ValueError('训练进度张量结构不匹配，请重新开始')
            model.load_weights(list(current.items()), strict=False)
            best_weights = mx.load(str(output/('checkpoint.safetensors' if best_epoch else 'initial.safetensors')))
            optimizer.init(model.trainable_parameters())
            optimizer.state = tree_unflatten(list(mx.load(str(output/'resume-optimizer.safetensors')).items()))
            mx.eval(model.trainable_parameters(), optimizer.state)
            report['resumed_after_epoch'] = saved.get('resumed_after_epoch', []) + [completed]
        report['baseline_validation_loss'] = baseline
        gradient = nn.value_and_grad(model, lambda tensors: acoustic_loss(model, tensors))
        def step(tensors):
            value, grads = gradient(tensors)
            norm = mx.sqrt(mx.sum(mx.stack([mx.sum(value.astype(mx.float32)**2) for _, value in tree_flatten(grads)])))
            mx.eval(value, norm)
            slot()
            if not np.isfinite(float(value)) or not 0 < float(norm) < float('inf'):
                raise ValueError('训练损失或梯度无效')
            scale = mx.minimum(mx.array(1.), 1/mx.maximum(norm, 1e-8))
            optimizer.update(model, tree_map(lambda value: value*scale, grads))
            mx.eval(model.trainable_parameters(), optimizer.state)
        rng = random.Random(RECIPE['seed'])
        for epoch in range(1, epochs+1):
            ordered = list(training)
            rng.shuffle(ordered)
            if epoch <= completed:
                continue  # replayed only to keep the shuffle order of an uninterrupted run
            for sample in ordered:
                call(step, sample['tensors'])
                steps += 1
                notify(.3+.6*steps/(epochs*len(training)), f'本地微调 · 第 {epoch}/{epochs} 轮 · {steps}/{epochs*len(training)}')
                time.sleep(.01)
            validate_dataset(manifest, dataset)
            value = evaluation()
            history.append(dict(epoch=epoch, validation_loss=value))
            if value < best-.005:
                best, best_epoch = value, epoch
                best_weights = {key: mx.array(value) for key, value in tree_flatten(model.trainable_parameters())}
                mx.eval(best_weights)
                mx.save_safetensors(str(output/'checkpoint.safetensors'), best_weights)
            mx.save_safetensors(str(output/'resume.safetensors'), dict(tree_flatten(model.trainable_parameters())))
            mx.save_safetensors(str(output/'resume-optimizer.safetensors'), dict(tree_flatten(optimizer.state)))
            write_json(output/'resume.json', dict(dataset_sha256=report['dataset_sha256'], lora=RECIPE, revision=REVISION,
                                                  epochs=epochs, completed_epochs=epoch, steps=steps, history=history,
                                                  baseline=baseline, best=best, best_epoch=best_epoch,
                                                  resumed_after_epoch=report.get('resumed_after_epoch', [])))
            print(json.dumps(history[-1]), flush=True)
        model.load_weights(list(best_weights.items()), strict=False)
        final = evaluation()
        path = output/'adapter.safetensors'
        mx.save_safetensors(str(path), best_weights)
        report.update(epochs=history, selected_validation_loss=final, selected_epoch=best_epoch,
                      attempted_steps=steps, validation_improved=best_epoch > 0,
                      adapter_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      frozen_bases_unchanged=all(hashlib.sha256(np.asarray(base.weight).tobytes()).hexdigest() == digest
                                                for base, digest in bases))
        if not report['validation_improved'] or not report['frozen_bases_unchanged']:
            raise ValueError('本次微调未通过独立验证，保留原声克隆，不启用候选')
        notify(.95, '独立验证完成，正在校验并保存微调')
    except BaseException as exc:
        report['error'] = str(exc)
        report['deferred'] = isinstance(exc, InterruptedError)
        raise
    finally:
        report.update(duration_seconds=round(time.monotonic()-began, 2), peak_mlx_mb=mx.get_peak_memory()/1048576)
        reference = store.ROOT/'voices'/manifest['voice_id']/store.voice(manifest['voice_id'])['references'][0]['audio']
        report['reference_unchanged'] = hashlib.sha256(reference.read_bytes()).hexdigest() == manifest['reference_sha256']
        write_json(output/'manifest.json', report)
        model = None
        gc.collect()
        mx.clear_cache()
    return report


def install(vid, output):
    output = Path(output)
    report = json.loads((output/'manifest.json').read_text())
    voice = store.voice(vid)
    ref = voice['references'][0]
    review_file = store.ROOT/'voices'/vid/'source-review.json'
    review = json.loads(review_file.read_text()) if review_file.exists() else None
    require_training_ready(review)
    weights = output/'adapter.safetensors'
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    if (report.get('error') or not report.get('validation_improved') or not report.get('reference_unchanged')
            or not report.get('frozen_bases_unchanged') or report.get('model') != MODEL_ID
            or report.get('revision') != REVISION or report.get('voice_id') != vid or report.get('lora') != RECIPE
            or report.get('activation_policy') != ACTIVATION_POLICY
            or report.get('reference_sha256') != hashlib.sha256((store.ROOT/'voices'/vid/ref['audio']).read_bytes()).hexdigest()
            or report.get('reference_text') != ref['text'] or report.get('codebooks') != 16
            or report.get('source_review_sha256') != (review_digest(review) if review else None)
            or report.get('adapter_sha256') != digest or not 0 < weights.stat().st_size < 8*1048576
            or (report.get('material_sha256') is not None and report['material_sha256']
                != confirmed_material.digest(confirmed_material.load(store.ROOT/'voices'/vid)))):
        raise ValueError('该 Breeze 微调没有通过验证')
    folder = store.ROOT/'voices'/vid/'breeze/adapters'/digest
    folder.mkdir(parents=True, exist_ok=True)
    # Immutable per-checkpoint directories keep the previous voice usable while
    # the replacement is validated and published through the voice record.
    for name in ('adapter.safetensors', 'manifest.json'):
        temporary = folder/(name+'.tmp')
        shutil.copy2(output/name, temporary)
        temporary.replace(folder/name)
    previous = voice.get('breeze_fine_tune')
    voice['breeze_fine_tune'] = dict(enabled=True, status='preview', base_model=MODEL_ID,
        sha256=report['adapter_sha256'], trained_at=store.now(), training_clips=report['training_clips'],
        validation_clips=report['validation_clips'], reviewed_seconds=report['reviewed_seconds'], human_identity_accepted=False)
    store.save_voice(voice)
    from .breeze_lora import configuration
    try:
        configuration(store.ROOT/'voices'/vid/ref['audio'], ref['text'])
    except Exception:
        if previous is None:
            voice.pop('breeze_fine_tune', None)
        else:
            voice['breeze_fine_tune'] = previous
        store.save_voice(voice)
        raise
    return voice['breeze_fine_tune']


def run_job(vid, epochs, jid):
    from . import studio
    job = studio.JOBS[jid]
    root = store.ROOT/'voices'/vid/'breeze/runs'/jid
    root.mkdir(parents=True, exist_ok=False)
    manifest = prepare_dataset(vid, root/'dataset', lambda value, message: job.update(progress=value*.1, message=message))
    def progress():
        if not (root/'progress.json').exists():
            return
        try:
            value = json.loads((root/'progress.json').read_text())
            if not studio.INTERACTIVE.is_set():
                job.update(progress=value['progress'], message=value['message'])
        except (OSError, ValueError, KeyError):
            pass
    try:
        studio.run([sys.executable, '-m', 'voicedock.breeze_training', '--dataset', str(root/'dataset'),
                    '--output', str(root/'training'), '--epochs', str(epochs)], on_poll=progress)
    except RuntimeError:
        file = root/'training/manifest.json'
        report = json.loads(file.read_text()) if file.exists() else {}
        if report.get('deferred'):
            raise InterruptedError(report.get('error', '后台训练已暂停'))
        raise
    validate_dataset(manifest, root/'dataset')
    result = install(vid, root/'training')
    job.update(state='done', progress=1, message='Breeze 本地微调已就绪，等待试听确认音色', result=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--epochs', type=int, default=3, choices=(1, 2, 3))
    parser.add_argument('--resume', action='store_true', help='continue a paused run in --output from its last epoch')
    args = parser.parse_args()
    train(args.dataset, args.output, args.epochs, args.resume)
