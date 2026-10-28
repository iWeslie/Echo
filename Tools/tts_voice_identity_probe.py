"""Reproduce short-phrase voice drift with the original local reference.

Only deterministic voice-level seed candidates change. Model precision, every
codebook, reference PCM/transcript and natural text stay fixed. No candidate is
installed or accepted solely from a speaker score or pitch statistic.
"""
import argparse
from contextlib import contextmanager, ExitStack, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import inspect
import textwrap
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


@contextmanager
def conditioning_candidate(name):
    """Only this test process: same original speaker, optional stronger ICL."""
    from voicedock.qwen_stream import QwenStream, FrameCache
    repeat = 2 if name.startswith('repeat-reference') else 1
    residual = .5 if name.endswith('residual-half') or name == 'residual-half' else .9
    original_reference = QwenStream._reference
    def repeated(runtime, path, transcript, language, cancelled):
        original_reference(runtime, path, transcript, language, cancelled)
        if runtime.reference is None or (cancelled and cancelled.is_set()):
            return
        if getattr(runtime, '_probe_repeated_reference', None) is runtime.reference:
            return
        mx, model = runtime.mx, runtime.owner()
        r = dict(runtime.reference)
        r['codes'] = mx.concatenate([r['codes']]*repeat, axis=-1)
        ids = mx.array(model.tokenizer.encode(f'<|im_start|>assistant\n{transcript*repeat}<|im_end|>\n'))[None,3:-2]
        r['text'] = model.talker.text_projection(model.talker.get_text_embeddings()(ids))
        r['codec'] = mx.concatenate([r['codec'][:,:1]]+[r['codec'][:,1:]]*repeat, axis=1)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        raw.reset_streaming_state()
        try:
            for start in range(0,r['codes'].shape[-1],50):
                mx.eval(raw.streaming_step(r['codes'][...,start:start+50]))
            r['decoder'] = runtime._snapshot_decoder(raw)
        finally:
            raw.reset_streaming_state()
        mx.eval(r['codes'],r['text'],r['codec'])
        runtime.reference = r
        runtime._probe_repeated_reference = r
        runtime._clear_prompts()
        runtime.prefix_states = None
        runtime.prefix_variants.clear()
    with ExitStack() as stack:
        if name in ('rolling-context', 'pinned-first-context'):
            import voicedock.qwen_stream as stream_module
            source = textwrap.dedent(inspect.getsource(QwenStream.generate))
            marker = 'self.codes_digest = hashlib.sha256(np.asarray(values).tobytes()).hexdigest()'
            assert source.count(marker) == 1
            source = source.replace(marker, marker+'\n        self._probe_last_codes = mx.transpose(mx.stack(acoustic_codes, axis=1), (0, 2, 1))')
            namespace = dict(vars(stream_module))
            exec(compile(source, '<test-only-rolling-context>', 'exec'), namespace)
            stack.enter_context(patch.object(QwenStream, 'generate', namespace['generate']))
        if repeat != 1:
            stack.enter_context(patch.object(QwenStream,'_reference',repeated))
        if residual != .9:
            source = textwrap.dedent(inspect.getsource(QwenStream._residual))
            assert source.count(' / 0.9') == 1
            namespace = dict(FrameCache=FrameCache)
            exec(compile(source.replace(' / 0.9',f' / {residual}'),'<test-only-residual>', 'exec'),namespace)
            stack.enter_context(patch.object(QwenStream,'_residual',namespace['_residual']))
        yield dict(reference_repetitions=repeat,residual_temperature=residual,
                   rolling_previous_clause=name == 'rolling-context',
                   fixed_first_clause_context=name == 'pinned-first-context')


def advance_context(runtime, original_text, previous_text):
    """QA only: original speaker plus one complete prior clause, bounded to 12s.

    Reuse actual generated codes; never add a dummy spoken prefix or synthesize
    future text. No cross-request state or production cache is changed.
    """
    mx, model = runtime.mx, runtime.owner()
    previous = runtime._probe_last_codes
    if previous.shape[-1] > 150:
        raise ValueError('QA clause exceeds the complete-context limit')
    if not hasattr(runtime, '_probe_canonical_reference'):
        runtime._probe_canonical_reference = runtime.reference
    r = dict(runtime._probe_canonical_reference)
    r['codes'] = mx.concatenate([r['codes'], previous], axis=-1)
    ids = mx.array(model.tokenizer.encode(
        f'<|im_start|>assistant\n{original_text}{previous_text}<|im_end|>\n'))[None,3:-2]
    t, cfg = model.talker, model.config.talker_config
    r['text'] = t.text_projection(t.get_text_embeddings()(ids))
    codec = t.get_input_embeddings()(r['codes'][:,0,:])
    for i in range(cfg.num_code_groups-1):
        codec = codec + t.code_predictor.codec_embedding[i](r['codes'][:,i+1,:])
    r['codec'] = mx.concatenate([t.get_input_embeddings()(mx.array([[cfg.codec_bos_id]])),codec], axis=1)
    raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
    raw.reset_streaming_state()
    try:
        for start in range(0,r['codes'].shape[-1],50):
            mx.eval(raw.streaming_step(r['codes'][...,start:start+50]))
        r['decoder'] = runtime._snapshot_decoder(raw)
    finally:
        raw.reset_streaming_state()
    mx.eval(r['codes'],r['text'],r['codec'])
    runtime.reference = r
    runtime._clear_prompts()
    runtime.prefix_states = None
    runtime.prefix_variants.clear()


@contextmanager
def canonical_speaker(path):
    """Test a clean ICL clip without changing the original speaker vector."""
    if path is None:
        yield
        return
    from voicedock.qwen_stream import QwenStream
    from mlx_audio.utils import load_audio
    original_reference = QwenStream._reference
    def reference(runtime, *args, **kwargs):
        model = runtime.owner()
        extract = model.extract_speaker_embedding
        def original_speaker(_audio):
            return extract(load_audio(str(path), sample_rate=model.sample_rate))
        with patch.object(model, 'extract_speaker_embedding', original_speaker):
            return original_reference(runtime, *args, **kwargs)
    with patch.object(QwenStream, '_reference', reference):
        yield


def load_probe_adapter(folder, model_id, voice_id, reference_digest):
    """QA only, strictly bound to the original voice, base revision and shapes."""
    from voicedock.models import models
    from voicedock import store
    from voicedock.voice_training_data import review_digest
    import mlx.core as mx
    from mlx.utils import tree_flatten
    from mlx_lm.tuner.lora import LoRALinear
    manifest = json.loads((folder/'acceptance.json').read_text())
    adapter_path = folder/'adapter.safetensors'
    source_binding = manifest.get('source_binding', {})
    source_project = (store.voice(voice_id).get('source') or {}).get('project_id')
    review_path = store.ROOT/'voices'/voice_id/'source-review.json'
    current_review = json.loads(review_path.read_text()) if review_path.exists() else None
    if current_review is not None and manifest.get('source_review_sha256') != review_digest(current_review):
        raise ValueError('Adapter was trained before the latest human source-role corrections')
    if manifest.get('validation_improved') is False:
        raise ValueError('Adapter did not improve independent validation; refusing a zero/baseline checkpoint')
    expected = dict(rank=4,scale=2,last_layers=4,targets=['q_proj','v_proj'],seed=7301)
    main_layers=manifest.get('lora',{}).get('last_layers')
    # The pinned 1.7B model has 28 main layers. Runtime shape/count checks below
    # must also pass; a manifest cannot request arbitrary target modules.
    all_layers=dict(expected,last_layers=28)
    allowed=[expected,all_layers]+[dict(x,residual_layers=5,residual_targets=['q_proj','v_proj']) for x in (expected,all_layers)]
    if (manifest.get('error') or manifest.get('model') != model_id or
        manifest.get('revision') != models.entry(model_id)['revision'] or
        manifest.get('voice_id') != voice_id or manifest.get('reference_sha256') != reference_digest or
        manifest.get('lora') not in allowed or not manifest.get('frozen_adapted_bases_unchanged') or
        source_binding.get('project_id') != source_project or not source_binding.get('anchor_clip_id') or
        source_binding.get('target_correlation',0) < .995 or source_binding.get('reference_correlation',0) < .995 or
        manifest.get('adapter_sha256') != hashlib.sha256(adapter_path.read_bytes()).hexdigest()):
        raise ValueError('Adapter does not match this original voice and exact base model')
    models.load(model_id)
    talker = models.loaded[model_id].talker
    if len(talker.model.layers)!=28 or main_layers not in (4,len(talker.model.layers)):
        raise ValueError('Main adapter layer count does not match the pinned architecture')
    talker.freeze()
    for layer in talker.model.layers[-main_layers:]:
        for name in expected['targets']:
            base = getattr(layer.self_attn,name)
            adapted = LoRALinear.from_base(base,r=4,dropout=0,scale=2)
            adapted.linear.freeze()
            setattr(layer.self_attn,name,adapted)
    if 'residual_layers' in manifest['lora']:
        if len(talker.code_predictor.model.layers)!=5:raise ValueError('Residual adapter architecture mismatch')
        for layer in talker.code_predictor.model.layers:
            for name in manifest['lora']['residual_targets']:
                base=getattr(layer.self_attn,name)
                adapted=LoRALinear.from_base(base,r=4,dropout=0,scale=2)
                adapted.linear.freeze()
                setattr(layer.self_attn,name,adapted)
    weights = mx.load(str(adapter_path))
    parameters = dict(tree_flatten(talker.trainable_parameters()))
    if set(weights) != set(parameters) or any(weights[k].shape != parameters[k].shape for k in weights):
        raise ValueError('Adapter tensor keys or shapes do not match')
    talker.load_weights(list(weights.items()),strict=False)
    mx.eval(talker.trainable_parameters())
    return dict(sha256=manifest['adapter_sha256'],training_steps=manifest['steps'],quality_accepted=False)


def main(args):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.tts import readout_seed
    from voicedock.process_activity import ProcessActivity
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.analysis import embedding
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    canonical_path = store.ROOT/'voices'/voice['id']/ref['audio']
    digest = hashlib.sha256(canonical_path.read_bytes()).hexdigest()
    path = args.reference.resolve(strict=True) if args.reference else canonical_path
    ref_text = args.reference_text_file.read_text().strip() if args.reference_text_file else ref['text']
    conditioning_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    texts = ['请先生成年度报告，再生成长期计划。', '真的成功了？', '太好了！',
             '等等，这个结果不对！', '我们再试一次。',
             'VoiceDock 现在使用 MLX，在 Mac 上运行本地语音模型。']
    if args.texts_file:
        texts = json.loads(args.texts_file.read_text())
        if not isinstance(texts, list) or not texts or any(not isinstance(x, str) or not x.strip() for x in texts):
            raise ValueError('Texts file must contain a nonempty JSON list of utterances')
    rows = []
    residency, priority = SpeechResidency(), SpeechPriority(live_quality=0x21)
    residency.acquire(6144)
    from voicedock.qwen_stream import QwenStream
    original_init = QwenStream.__init__
    def no_shared_reference_cache(runtime, model, mx, cache_path=None, identity='', window=None):
        # A QA-derived reference must never evict the app's persistent prompt.
        original_init(runtime, model, mx, cache_path=None, identity=identity, window=window)
    try:
        with ProcessActivity(), patch.object(QwenStream, '__init__', no_shared_reference_cache), canonical_speaker(canonical_path if args.canonical_speaker else None), (patch('voicedock.reference_window.prepare',return_value=None) if args.reference else nullcontext()):
            for model in args.models:
                models.active_tts = model
                adapter = priority.run(load_probe_adapter, (args.adapter, model, voice['id'], digest)) if args.adapter else None
                seed = readout_seed('', canonical_path, ref['text'], model)
                for variant in args.variants:
                  for runtime in models.tts_streams.values():
                    runtime.clear()
                    for attr in ('_probe_canonical_reference', '_probe_last_codes', '_probe_repeated_reference'):
                        runtime.__dict__.pop(attr, None)
                  with conditioning_candidate(variant) as conditioning:
                    prepared = priority.run(models.prepare_tts, (path, ref_text))
                    for offset in args.seed_offsets:
                      runtime = models.tts_streams[model]
                      if hasattr(runtime, '_probe_canonical_reference'):
                          runtime.reference = runtime._probe_canonical_reference
                          runtime._clear_prompts()
                          runtime.prefix_states = None
                          runtime.prefix_variants.clear()
                      chosen = (seed+offset) & 0xffffffff
                      with patch('voicedock.tts.readout_seed', return_value=chosen):
                        for index, text in enumerate(texts):
                            chunks = []
                            began = time.perf_counter()
                            synthesis = priority.run(models.synthesize,
                                (text, path, ref_text, lambda wave, rate: chunks.append(wave.copy()), threading.Event()))
                            elapsed = time.perf_counter()-began
                            wave = np.concatenate(chunks)
                            name = f'{model}-{variant}-{offset}-{index+1:02}.wav'
                            sf.write(args.output/name, wave, 24000, subtype='PCM_16')
                            rows.append(dict(model=model, variant=variant, conditioning=conditioning,
                                adapter=adapter,
                                seed_offset=offset, seed=chosen, index=index,
                                text=text, audio=name, elapsed_s=elapsed, duration_s=len(wave)/24000,
                                preparation=prepared, synthesis=synthesis))
                            print(model, variant, offset, index, round(elapsed,2), flush=True)
                            if variant == 'rolling-context' or (variant == 'pinned-first-context' and index == 0):
                                runtime = models.tts_streams[model]
                                priority.run(advance_context, (runtime, ref_text, text))
                models.unload(model)
    finally:
        for mid in list(models.loaded):
            models.unload(mid)
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)
    source, rate = sf.read(canonical_path,dtype='float32')
    source = resample_poly(source,16000,rate).astype(np.float32)
    vector = embedding(source)
    import librosa
    def pitch(wave, rate):
        f0, voiced, _ = librosa.pyin(wave, sr=rate, fmin=65, fmax=500, frame_length=1024, hop_length=240)
        values = f0[voiced & np.isfinite(f0)]
        return dict(median_hz=float(np.median(values)) if len(values) else None,
            voiced_frames=int(len(values)), frames=int(len(f0)))
    reference_pitch = pitch(source,16000)
    try:
        for row in rows:
            wave, rate = sf.read(args.output/row['audio'],dtype='float32')
            row['reference_cosine'] = float(embedding(resample_poly(wave,2,3).astype(np.float32))@vector)
            row['pitch'] = pitch(wave,rate)
            print('identity',row['model'],row['seed_offset'],row['index'],round(row['reference_cosine'],3),row['pitch']['median_hz'],flush=True)
    finally:
        models.unload('speaker')
    report = dict(cases=rows, reference_pitch=reference_pitch, reference_sha256=digest,
        reference_unchanged=hashlib.sha256(canonical_path.read_bytes()).hexdigest()==digest,
        conditioning_reference_sha256=conditioning_digest,
        original_speaker_vector=args.canonical_speaker,
        conditioning_reference_unchanged=hashlib.sha256(path.read_bytes()).hexdigest()==conditioning_digest,
        scope='Real same-reference cloned synthesis, deterministic seed controls and independent speaker/pitch proxies. Human-reported stranger voice is a failure regardless of these scores.')
    (args.output/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--models',nargs='+',default=['tts-quality'])
    parser.add_argument('--seed-offsets',nargs='+',type=int,default=[0,1,2,3])
    parser.add_argument('--variants',nargs='+',choices=['current','residual-half','repeat-reference','repeat-reference-residual-half','rolling-context','pinned-first-context'],default=['current'])
    parser.add_argument('--reference',type=Path)
    parser.add_argument('--reference-text-file',type=Path)
    parser.add_argument('--texts-file',type=Path)
    parser.add_argument('--canonical-speaker',action='store_true')
    parser.add_argument('--adapter',type=Path)
    args=parser.parse_args()
    if bool(args.reference) != bool(args.reference_text_file):
        parser.error('Derived reference audio and matching text are required together')
    main(args)
