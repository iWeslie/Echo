"""Breeze MLX backend, isolated from the Qwen loader and voice adapters.

The cached depth steps follow mlx-audio PR #1010, commit
c072a6b6af94fe261b68f928798eb5c97f62eac0 (MIT, Prince Canuma and
contributors). All sixteen codebooks and the selected 8-bit weights remain.
Only the serial Metal owner may call these methods.
"""
from collections import OrderedDict
import hashlib
import os
import json
from pathlib import Path
import threading
import time
import weakref
import numpy as np
from .breeze_options import validate, instruction, text as visible_text, model_text as spoken_text, ACTIVATION_POLICY


class BreezeTokenizer:
    def __init__(self, path):
        from tokenizers import Tokenizer
        self.raw = Tokenizer.from_file(str(Path(path)/'tokenizer.json'))

    def __call__(self, text, add_special_tokens=True):
        return {'input_ids': self.raw.encode(text, add_special_tokens=add_special_tokens).ids}


def load_model(path, purpose='inference'):
    import mlx.core as mx
    from mlx_audio.utils import apply_quantization, load_weights
    from mlx_audio.tts.models.breeze_tts.breeze_tts import Model
    from mlx_audio.tts.models.breeze_tts.config import ModelConfig
    from .qwen_codec import repair_streaming_upsamples, compile_streaming_wave
    path = Path(path)
    if purpose not in ('inference', 'encoding', 'training'):
        raise ValueError('未知的 Breeze 加载阶段')
    config = json.loads((path/'config.json').read_text())
    if config.get('model_type') not in ('breeze', 'breeze_tts'):
        raise ValueError('不是已支持的 Breeze 模型')
    model = Model(ModelConfig.from_dict(config))
    weights = model.sanitize(load_weights(path))
    apply_quantization(model, config, weights)
    model.load_weights(list(weights.items()), strict=True)
    model._vd_acoustic_dtype = model.backbone_model.norm.weight.dtype
    # Breeze's active text path is T5Gemma2, not this legacy wrapper table.
    # Validate the full snapshot first, then avoid evaluating 554 MB of an
    # unreachable embedding. All used weights retain their original precision.
    unused = ['embed_text_tokens']
    if purpose == 'encoding':
        # Reference prefixes need the audio embedding, but neither transformer
        # stack. Training consumes already evaluated prompt/code tensors.
        model.backbone_model.pop('layers')
        model.backbone_model.pop('norm')
        unused += ['depth_decoder', 'lm_head']
    elif purpose == 'training':
        unused += ['text_encoder', 'text_encoder_proj']
    for name in unused:
        model.pop(name)
    weights.clear()  # Do not keep pruned, lazily loaded snapshot tensors alive.
    mx.eval(model.parameters())
    model.eval()
    model._vd_checkpoint_path = str(path)
    model._vd_text_encoder_deferred = False
    if purpose != 'training':
        model.tokenizer = BreezeTokenizer(path)
        model.audio_tokenizer = Model._load_audio_tokenizer(path/'audio_tokenizer')
        repair_streaming_upsamples(model.audio_tokenizer.decoder)
        compile_streaming_wave(model.audio_tokenizer.decoder)
    return model


class _Cancelled(Exception):
    pass


class BreezeStream:
    def __init__(self, model, root, revision):
        self.owner = weakref.ref(model)
        self.root, self.revision = Path(root), revision
        self.references, self.prompts = OrderedDict(), OrderedDict()
        self.cache_bytes = 0
        self.cache_hit = False
        self.reference_source = 'none'
        self.reference_frames = 0
        self.compiled_depth = None
        self.compiled_key = None
        self.kernels_ready = None
        self.depth_kernels = OrderedDict()
        self.ready_kernels = set()
        self.packed_depth = None
        self.cpu_codec = None
        self.codec_pipeline = None
        self.pair_runtime = None
        self.prefills = OrderedDict()
        self.prefix_states = OrderedDict()
        self.prefill_bytes = 0
        self.prefill_entry_limit = 4
        self.prefill_byte_limit = 64*1048576
        from .breeze_backbone import Backbone
        self.backbone_decode = Backbone(model)

    def clear(self):
        if self.codec_pipeline is not None:
            try:
                self.codec_pipeline.finish(abort=True)
            except Exception:
                if self.codec_pipeline.thread.is_alive():
                    raise
            self.codec_pipeline = None
        self.cpu_codec = None
        self.pair_runtime = None
        self.references.clear()
        self.prompts.clear()
        self.cache_bytes = 0
        self.compiled_depth = self.compiled_key = None
        self.kernels_ready = None
        self.depth_kernels.clear()
        self.ready_kernels.clear()
        self.packed_depth = None
        self.prefills.clear()
        self.prefix_states.clear()
        self.prefill_bytes = 0
        self.backbone_decode.clear()
        model = self.owner()
        if model is not None:
            model.audio_tokenizer.decoder.reset_streaming_state()

    @staticmethod
    def _check(cancelled):
        if cancelled is not None and cancelled.is_set():
            raise _Cancelled()

    def _plan_prefills(self, guided):
        from .memory_usage import available_memory_mb, system_memory_pressure_level
        available, pressure = available_memory_mb(), system_memory_pressure_level()
        roomy = pressure == 1 and available is not None and available >= 4096
        encoder_released = getattr(self.owner(), '_vd_text_encoder_deferred', False)
        # Only immutable context, never generated speech. Eight original full
        # prefills remove third-and-later phrase work from prepared auditions.
        # An explicitly complete preview can spend at most 128 MiB of the
        # 1.2 GiB just released from its idle encoder, even at warning pressure.
        self.prefill_entry_limit = 8 if roomy or encoder_released else 4
        self.prefill_byte_limit = (192 if encoder_released else 128 if roomy else 64)*1048576
        self._trim_prefills()
        return self.prefill_entry_limit//(2 if guided else 1)

    def _trim_prefills(self):
        while (len(self.prefills) > self.prefill_entry_limit
                or self.prefill_bytes > self.prefill_byte_limit):
            _, removed = self.prefills.popitem(last=False)
            self.prefill_bytes -= removed['size']

    def _reference(self, path, transcript, cancelled):
        import mlx.core as mx
        import soundfile as sf
        model = self.owner()
        path = Path(path)
        if not transcript.strip():
            raise ValueError('Breeze 克隆需要参考录音的准确原文')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        identity = hashlib.sha256((self.revision+digest+transcript+'lufs18-v1'+ACTIVATION_POLICY).encode()).hexdigest()
        self.cache_hit = identity in self.references
        if self.cache_hit:
            self.references.move_to_end(identity)
            value = self.references[identity]
            self.reference_source = 'memory'
        else:
            self._check(cancelled)
            folder = self.root/'cache/tts-reference/tts-breeze'
            file = folder/(identity+'.safetensors')
            value = None
            if file.exists():
                try:
                    saved = mx.load(str(file))
                    codes, prefix = saved['codes'], saved['prefix']
                    if (codes.ndim == 3 and codes.shape[0] == 1 and codes.shape[2] == 16
                            and 1 <= codes.shape[1] <= 400 and prefix.ndim == 3
                            and prefix.shape[0] == 1 and prefix.shape[2] == model.config.backbone_hidden_size):
                        value = dict(codes=codes, prefix=prefix, identity=identity)
                        self.reference_source = 'disk'
                except (ValueError, KeyError, RuntimeError):
                    value = None
            if value is None:
                audio, rate = sf.read(str(path), dtype='float32', always_2d=True)
                audio = audio.mean(axis=1)
                if not .2 <= len(audio)/rate <= 30:
                    raise ValueError('Breeze 参考录音须为 0.2–30 秒；训练素材可以包含多段')
                if not np.all(np.isfinite(audio)) or float(np.max(np.abs(audio))) < 1e-5:
                    raise ValueError('参考录音没有有效声音')
                if rate != 24000:
                    from scipy.signal import resample_poly
                    from math import gcd
                    divisor = gcd(rate, 24000)
                    audio = resample_poly(audio, 24000//divisor, rate//divisor).astype(np.float32)
                # Normalize a private in-memory copy; never rewrite the source.
                if len(audio) >= 9600:
                    import pyloudnorm as pyln
                    loudness = pyln.Meter(24000).integrated_loudness(audio)
                    if np.isfinite(loudness):
                        gain = min(10**((-18-loudness)/20), .98/max(float(np.max(np.abs(audio))), 1e-8))
                        audio = audio*gain
                self._check(cancelled)
                codes = model._encode_reference(mx.array(audio))
                mx.eval(codes)
                self._check(cancelled)
                hidden = model.text_encoder(model._text_ids('[S0]'+transcript)[None, :])
                prefix = mx.concatenate([model.text_encoder_proj(hidden),
                    model.backbone_model.embed_tokens(codes),
                    model.backbone_model.embed_tokens(mx.full((1, 1, 16), model.config.codebook_eos_token_id))], axis=1)
                # Packed integer weights are not an activation dtype. The
                # checkpoint's acoustic RMSNorm is authoritative at inference;
                # encoding-only loads retain that dtype separately below.
                prefix = prefix.astype(getattr(model, '_vd_acoustic_dtype', mx.bfloat16))
                mx.eval(prefix)
                model._vd_text_encoder_deferred = False
                self._check(cancelled)
                folder.mkdir(parents=True, exist_ok=True)
                temporary = file.with_suffix('.partial.safetensors')
                mx.save_safetensors(str(temporary), {'codes': codes, 'prefix': prefix})
                temporary.replace(file)
                value = dict(codes=codes, prefix=prefix, identity=identity)
                self.reference_source = 'encoded'
                # Bounded on-disk reference cache, independent of original audio.
                for old in sorted(folder.glob('*.safetensors'), key=lambda x: x.stat().st_mtime, reverse=True)[8:]:
                    old.unlink(missing_ok=True)
            self.references[identity] = value
            while len(self.references) > 2:
                self.references.popitem(last=False)
        self.reference_frames = value['codes'].shape[1]
        return value

    def _prompt(self, target, reference, transcript, instruct, cancelled):
        import mlx.core as mx
        model = self.owner()
        ref = self._reference(reference, transcript, cancelled) if reference is not None else None
        identity = (ref['identity'] if ref else 'design', target, instruct)
        if identity in self.prompts:
            self.prompts.move_to_end(identity)
            return self.prompts[identity]
        self._check(cancelled)
        words = '[S0]'+(f'<ins_bos>{instruct}<ins_eos>' if instruct else '')+target
        hidden = model.text_encoder(model._text_ids(words)[None, :])
        prompt = model.text_encoder_proj(hidden)
        if ref:
            prompt = mx.concatenate([ref['prefix'], prompt], axis=1)
        dtype = getattr(model, '_vd_acoustic_dtype', None) or model.backbone_model.norm.weight.dtype
        prompt = prompt.astype(dtype)
        mx.eval(prompt)
        model._vd_text_encoder_deferred = False
        self._check(cancelled)
        self.prompts[identity] = prompt
        self.cache_bytes += prompt.nbytes
        while len(self.prompts) > 12 or self.cache_bytes > 32*1048576:
            _, removed = self.prompts.popitem(last=False)
            self.cache_bytes -= removed.nbytes
        return prompt

    def prepare(self, reference, transcript, options=None, cancelled=None, prompts=(), complete_preview=False):
        import mlx.core as mx
        options = validate(options)
        if options['mode'] == 'design':
            reference, transcript = None, ''
        try:
            adapted = self._select_adapter(reference, transcript, options)
            if reference is not None:
                self._reference(reference, transcript, cancelled)
            self._prepare_cpu_codec(cancelled)
            guided = bool(instruction(options)) and options['cfg_scale'] != 1
            warm_key = (options['temperature'], options['top_p'], options['top_k'], options['cfg_scale'] if guided else 1, guided)
            if warm_key not in self.ready_kernels:
                import mlx.core as mx
                self._check(cancelled)
                hidden = mx.zeros((1, self.owner().config.backbone_hidden_size), dtype=self.owner().backbone_model.norm.weight.dtype)
                uncond = hidden if instruction(options) and options['cfg_scale'] != 1 else None
                values = self._depth_frame(1, hidden, uncond, options, mx.random.key(options['seed']))
                mx.eval(values)
                self._check(cancelled)
                decoder = self.owner().audio_tokenizer.decoder
                try:
                    for count in (() if self.cpu_codec is not None else (1, 2, 3)):
                        self._check(cancelled)
                        decoder.reset_streaming_state()
                        mx.eval(decoder.streaming_step(mx.ones((1, 16, count), dtype=mx.int32)))
                        # The first packet initializes convolution/KV state.
                        # Only the following packet enters compile_streaming_wave;
                        # resetting after one call left its live shapes cold.
                        self._check(cancelled)
                        mx.eval(decoder.streaming_step(mx.ones((1, 16, count), dtype=mx.int32)))
                finally:
                    decoder.reset_streaming_state()
                self._check(cancelled)
                self.kernels_ready = warm_key
                self.ready_kernels.add(warm_key)
            for target in reversed(prompts[:8]):
                # Supervised adapters were trained on the exact reviewed
                # transcript. Do not introduce an unseen word-joiner token to
                # that conditioning path; the base clone keeps its readout cue.
                target = visible_text(target) if adapted else spoken_text(target)
                self._prompt(target, reference, transcript, instruction(options), cancelled)
                if instruction(options) and options['cfg_scale'] != 1:
                    self._prompt(target, reference, transcript, '', cancelled)
            if complete_preview and prompts and len(prompts) <= (4 if guided else 8):
                # Text conditions are already materialized. Release the encoder
                # before planning acoustic snapshots, so its old allocation
                # cannot make a complete four-phrase draft miss the RAM gate.
                self._check(cancelled)
                from .breeze_residency import defer_text_encoder
                defer_text_encoder(self.owner())
                self._check(cancelled)
            # Keep all admitted preview contexts ready, instead of rebuilding
            # every phrase after the second while its preceding audio drains.
            # Reverse order gives the earliest phrase precedence on eviction.
            warm_phrases = self._plan_prefills(guided)
            preview_contexts = []
            for target in reversed(prompts[:warm_phrases]):
                target = visible_text(target) if adapted else spoken_text(target)
                prompt = self._prompt(target, reference, transcript, instruction(options), cancelled)
                hidden, cache, _ = self._prefill(prompt, cancelled)
                identities = [id(prompt)]
                kernel_key = (cache[0].keys.shape[2], hidden.dtype, hidden.shape[0])
                if guided:
                    unprompt = self._prompt(target,reference,transcript,'',cancelled)
                    _,uncache,_=self._prefill(unprompt,cancelled)
                    identities.append(id(unprompt))
                    kernel_key=(max(cache[0].keys.shape[2],uncache[0].keys.shape[2]),hidden.dtype,2,'positions')
                if kernel_key not in self.backbone_decode.kernels:
                    self._check(cancelled)
                    warm = mx.zeros((1,1,hidden.shape[-1]),dtype=hidden.dtype)
                    mx.eval(self.backbone_decode.pair(warm,cache,uncache) if guided
                            else self.backbone_decode(warm,cache))
                    self._check(cancelled)
                preview_contexts.append(identities)
            contexts_ready = sum(all(key in self.prefills for key in identities)
                                 for identities in preview_contexts)
            return dict(prepared=True, reference_source=self.reference_source,
                        context_frames=self.reference_frames, prompt_cache_mb=round(self.cache_bytes/1048576, 2),
                        prefill_cache_mb=round(self.prefill_bytes/1048576, 2),
                        prefill_cache_entries=len(self.prefills),
                        prefill_cache_limit_mb=self.prefill_byte_limit/1048576,
                        preview_phrases_admitted=min(len(prompts), warm_phrases),
                        preview_contexts_ready=contexts_ready,
                        all_preview_contexts_ready=bool(prompts) and contexts_ready==len(prompts),
                        text_encoder_deferred=getattr(self.owner(), '_vd_text_encoder_deferred', False))
        except _Cancelled:
            return dict(prepared=False, deferred=True)

    def _prepare_cpu_codec(self, cancelled=None):
        import os
        if os.environ.get('VOICEDOCK_BREEZE_CPU_CODEC', '1') != '1' or self.cpu_codec is not None:
            return
        decoder = self.owner().audio_tokenizer.decoder
        if type(decoder).__name__ != 'Qwen3TTSSpeechTokenizerDecoder':
            return
        from .memory_usage import available_memory_mb, system_memory_pressure_level
        available = available_memory_mb()
        if system_memory_pressure_level() == 4 or available is None or available < 2048:
            return
        from .breeze_cpu_codec import CPUCodec
        self._check(cancelled)
        codec = CPUCodec(decoder)
        codec.torch.set_num_threads(1)
        for count in (1, 2, 3):
            self._check(cancelled)
            codec.reset()
            codec(np.ones((1, 16, count), dtype=np.int64))
            codec(np.ones((1, 16, count), dtype=np.int64))
        codec.reset()
        self._check(cancelled)
        self.cpu_codec = codec

    def _select_adapter(self, reference, transcript, options):
        from .breeze_lora import select
        changed, selected = select(self.owner(), reference, transcript, options['use_adapter'])
        if changed:
            self.pair_runtime = None
            self.prompts.clear()
            self.cache_bytes = 0
            self.compiled_depth = self.compiled_key = None
            self.kernels_ready = None
            self.depth_kernels.clear()
            self.ready_kernels.clear()
            self.packed_depth = None
            self.prefills.clear()
            self.prefill_bytes = 0
            self.backbone_decode.clear()
        return selected

    def prefix(self, reference, transcript, cancelled=None):
        """Key and length of the reference rows every sentence prompt starts with.
        Reusing their cache changes rounding (not precision) versus a full-prompt
        prefill, so sampled codes stop matching earlier builds bit for bit. It is
        opt-in (VOICEDOCK_BREEZE_PREFIX_CACHE=1) to keep reviewed outputs
        reproducible."""
        if reference is None or os.environ.get('VOICEDOCK_BREEZE_PREFIX_CACHE', '0') != '1':
            return None
        ref = self._reference(reference, transcript, cancelled)
        return ref['identity'], int(ref['prefix'].shape[1])

    def _prefix_states(self, prompt, prefix, cancelled):
        """Causal backbone keys/values of the shared reference rows, computed once.
        Later rows never change earlier ones, so each sentence reuses them."""
        import mlx.core as mx
        key, length = prefix
        if key not in self.prefix_states:
            cache = self.owner().backbone_model.make_cache()
            self.owner().backbone_model(input_embeddings=prompt[:, :length], cache=cache)
            states = tuple(tuple(mx.contiguous(value) for value in item.state) for item in cache)
            mx.eval(states)
            self._check(cancelled)
            self.prefix_states[key] = states
            while len(self.prefix_states) > 2:
                self.prefix_states.popitem(last=False)
        self.prefix_states.move_to_end(key)
        return self.prefix_states[key]

    def _prefill(self, prompt, cancelled, frames=32, prefix=None):
        """`frames` reserves decode positions so a long sentence keeps the
        compiled fixed-capacity decoder instead of overflowing mid-sentence.
        `prefix` (from `prefix()`) reuses the shared reference rows' cache."""
        import mlx.core as mx
        self._check(cancelled)
        identity = id(prompt)
        model = self.owner()
        if identity in self.prefills:
            self.prefills.move_to_end(identity)
            stored = self.prefills[identity]
            hidden, states = stored['hidden'], stored['states']
            hit = True
        else:
            cache = model.backbone_model.make_cache()
            if prefix is not None and 0 < prefix[1] < prompt.shape[1]:
                for item, (keys, values) in zip(cache, self._prefix_states(prompt, prefix, cancelled)):
                    item.keys, item.values, item.offset = keys, values, keys.shape[2]
                hidden = model.backbone_model(input_embeddings=prompt[:, prefix[1]:], cache=cache)[:, -1, :]
            else:
                hidden = model.backbone_model(input_embeddings=prompt, cache=cache)[:, -1, :]
            # Materialize compact immutable snapshots; slices alone would keep
            # each 256-position work buffer pinned behind a short prompt.
            states = tuple(tuple(mx.contiguous(value) for value in item.state) for item in cache)
            mx.eval(hidden, states)
            self._check(cancelled)
            size = mx.get_array_buffer_size(prompt, hidden, states)
            if size <= self.prefill_byte_limit:
                self.prefills[identity] = dict(prompt=prompt, hidden=hidden, states=states, size=size)
                self.prefill_bytes += size
                self._trim_prefills()
            hit = False
        cache = model.backbone_model.make_cache()
        for item, state in zip(cache, states):
            length = state[0].shape[2]
            capacity = ((length+max(32, frames)+255)//256)*256
            padding = [(0,0),(0,0),(0,capacity-length),(0,0)]
            item.keys, item.values = (mx.pad(value,padding) for value in state)
            item.offset = length
        return hidden, cache, hit

    def _sample(self, logits, options, key, allow_eos=False):
        import mlx.core as mx
        import mlx.nn as nn
        model = self.owner()
        valid = model.vocab_size+int(allow_eos)
        values = nn.log_softmax(model._mask_reserved_codec_logits(logits)[..., :valid], axis=-1)
        if options['temperature'] == 0:
            return mx.argmax(values, axis=-1), key
        if 0 < options['top_p'] < 1:
            probabilities = mx.exp(values)
            indices = mx.argsort(values, axis=-1)
            cumulative = mx.cumsum(mx.take_along_axis(probabilities, indices, axis=-1), axis=-1)
            inverse = mx.put_along_axis(mx.zeros_like(indices), indices,
                mx.arange(indices.shape[-1], dtype=indices.dtype), axis=-1)
            cumulative = mx.take_along_axis(cumulative, inverse, axis=-1)
            values = mx.where(cumulative > 1-options['top_p'], values, -float('inf'))
        count = min(options['top_k'], valid)
        if 0 < count < valid:
            mask = mx.argpartition(-values, kth=count-1, axis=-1)[..., count:]
            values = mx.put_along_axis(values, mask, mx.array(-float('inf'), values.dtype), axis=-1)
        pair = mx.random.split(key)
        return mx.random.categorical(values/options['temperature'], key=pair[1]), pair[0]

    def _depth_frame(self, first, hidden, unconditional, options, key):
        import mlx.core as mx
        from mlx_audio.lm.models.base import create_attention_mask
        from .qwen_stream import FrameCache
        if self.packed_depth is None:
            from .breeze_depth import DepthBlock
            self.packed_depth = tuple(DepthBlock(layer) for layer in self.owner().depth_decoder.model.layers)
        settings = (options['temperature'], options['top_p'], options['top_k'], options['cfg_scale'] if unconditional is not None else 1, unconditional is not None)
        if settings in self.depth_kernels:
            self.compiled_depth = self.depth_kernels[settings]
            self.compiled_key = settings
            self.depth_kernels.move_to_end(settings)
        if self.compiled_depth is None or self.compiled_key != settings:
            owner = self.owner
            def frame(states, token, random_key):
                model = owner()
                depth = model.depth_decoder.model
                cache = [FrameCache(mx) for _ in depth.layers]
                batch = states.shape[0]
                if depth.backbone_hidden_state_projector is not None:
                    states = depth.backbone_hidden_state_projector(states)
                def step(embeds):
                    value = depth.inputs_embeds_projector(embeds)
                    mask = create_attention_mask(value, cache[0])
                    for layer, state in zip(self.packed_depth, cache):
                        value = layer(value, mask, state)
                    return depth.norm(value)[:, -1, :]
                step(states[:, None, :])
                sampled = [token.reshape(1)]
                for head in range(15):
                    ids = mx.broadcast_to(token.reshape(1, 1), (batch, 1))+head*depth.vocab_size
                    value = step(depth.embed_tokens(ids).astype(depth.norm.weight.dtype))
                    logits = value @ model.depth_decoder.codebooks_head.weight[head]
                    if batch == 2:
                        logits = logits[1:2]+options['cfg_scale']*(logits[:1]-logits[1:2])
                    token, random_key = self._sample(logits, options, random_key)
                    sampled.append(token.reshape(1))
                return mx.concatenate(sampled), random_key
            self.compiled_depth = mx.compile(frame)
            self.compiled_key = settings
            self.depth_kernels[settings] = self.compiled_depth
            while len(self.depth_kernels) > 4:
                removed, _ = self.depth_kernels.popitem(last=False)
                self.ready_kernels.discard(removed)
        states = mx.concatenate([hidden, unconditional], axis=0) if unconditional is not None else hidden
        return self.compiled_depth(states, mx.array([first], dtype=mx.int32), key)

    def generate(self, target, reference, transcript, output, cancelled=None, speed=1., options=None):
        import mlx.core as mx
        from .tts import repeatable
        from .speech_onset import SpeechOnset
        options = validate(options)
        cancelled = cancelled or threading.Event()
        if not .5 <= speed <= 2:
            raise ValueError('语速须在 0.5–2 倍之间')
        target = visible_text(target)
        if not target:
            raise ValueError('没有可朗读的文字')
        model = self.owner()
        if options['mode'] == 'design':
            reference, transcript = None, ''
        onset, begun = SpeechOnset(), time.perf_counter()
        stage_seconds = dict(first=0., depth=0., codec=0., build=0., publish=0.)
        samples = chunks = 0
        peak = energy = 0.
        digest = hashlib.sha256()
        decoder = model.audio_tokenizer.decoder
        tempo = None
        if speed != 1:
            from .tempo import StreamingTempo
            tempo = StreamingTempo(speed, output, cancelled)
        def deliver(audio):
            nonlocal samples, chunks, peak, energy
            if audio.ndim != 1 or not np.all(np.isfinite(audio)):
                raise ValueError('Breeze 返回了无效声音')
            onset.feed(audio, (time.perf_counter()-begun)*1000)
            samples += audio.size
            chunks += 1
            peak = max(peak, float(np.max(np.abs(audio), initial=0)))
            energy += float(np.sum(audio.astype(np.float64)**2))
            if audio.size and not cancelled.is_set():
                stage_began = time.perf_counter()
                (tempo.feed if tempo else output)(audio, 24000)
                stage_seconds['publish'] += time.perf_counter()-stage_began
        pipeline = None
        def publish(frames):
            stage_began = time.perf_counter()
            packed = np.asarray(frames, dtype='<i4')[None, :, :]
            digest.update(packed.tobytes())
            if pipeline is not None:
                pipeline.submit(packed.transpose(0, 2, 1).astype(np.int64))
            else:
                codes = mx.array(packed, dtype=mx.int32)
                wave = model._audio_vector(decoder.streaming_step(mx.transpose(codes, (0, 2, 1))))
                mx.eval(wave)
                deliver(np.asarray(wave, dtype=np.float32))
            stage_seconds['codec'] += time.perf_counter()-stage_began
        frames, pending, ended = [], [], False
        prefill_hit = False
        guard = None
        try:
            self._check(cancelled)
            adapter = self._select_adapter(reference, transcript, options)
            if not adapter:
                target = spoken_text(target)
            instruct = instruction(options)
            prompt = self._prompt(target, reference, transcript, instruct, cancelled)
            from .breeze_pair import expected_frames
            room, shared = expected_frames(target), self.prefix(reference, transcript, cancelled)
            hidden, cache, prefill_hit = self._prefill(prompt, cancelled, frames=room, prefix=shared)
            uncache = unconditional = None
            if instruct and options['cfg_scale'] != 1:
                unprompt = self._prompt(target, reference, transcript, '', cancelled)
                unconditional, uncache, _ = self._prefill(unprompt, cancelled, frames=room, prefix=shared)
            decoder.reset_streaming_state()
            if self.codec_pipeline is not None:
                if self.codec_pipeline.thread.is_alive():
                    self.codec_pipeline.finish(abort=True)
                self.codec_pipeline = None
            if self.cpu_codec is not None:
                from .codec_pipeline import CodecPipeline
                pipeline = CodecPipeline(self.cpu_codec, deliver, cancelled)
                self.codec_pipeline = pipeline
            chunk_frames = max(1, round(options['chunk_ms']/80))
            from .breeze_guard import HoldGuard, end_bias
            guard = HoldGuard(target)
            with repeatable(mx, options['seed']):
                key = mx.random.key(options['seed'])
                for index in range(round(options['max_audio_seconds']*12.5)):
                    self._check(cancelled)
                    stage_began = time.perf_counter()
                    logits = model.lm_head(hidden)
                    if unconditional is not None:
                        unlogits = model.lm_head(unconditional)
                        logits = unlogits+options['cfg_scale']*(logits-unlogits)
                    logits = model._apply_repetition_penalty(logits, [x[0] for x in frames], options['repetition_penalty'])
                    logits = end_bias(logits, model.vocab_size, guard.bias(len(frames)))
                    sampled, key = self._sample(logits, options, key, allow_eos=True)
                    first = int(sampled.item())
                    stage_seconds['first'] += time.perf_counter()-stage_began
                    if first == model.vocab_size:
                        ended = True
                        break
                    stage_began = time.perf_counter()
                    codes, key = self._depth_frame(first, hidden, unconditional, options, key)
                    frame = codes.tolist()
                    stage_seconds['depth'] += time.perf_counter()-stage_began
                    frames.append(frame)
                    pending.append(frame)
                    if len(pending) >= (1 if index < 6 else chunk_frames):
                        publish(pending)
                        pending = []
                    stage_began = time.perf_counter()
                    codebooks = mx.array(frame, dtype=mx.int32)[None, None, :]
                    embeds = model.backbone_model.embed_tokens(codebooks).astype(model.backbone_model.norm.weight.dtype)
                    if uncache is None:
                        hidden = self.backbone_decode(embeds, cache)[:, -1, :]
                    else:
                        conditioned,unconditioned=self.backbone_decode.pair(embeds,cache,uncache)
                        hidden,unconditional=conditioned[:, -1, :],unconditioned[:, -1, :]
                    stage_seconds['build'] += time.perf_counter()-stage_began
                if pending and not cancelled.is_set():
                    publish(pending)
        except _Cancelled:
            pass
        finally:
            try:
                if pipeline is not None:
                    try:
                        pipeline.finish()
                    finally:
                        if not pipeline.thread.is_alive():
                            self.codec_pipeline = None
            finally:
                decoder.reset_streaming_state()
                if tempo:
                    tempo.close()
        if not samples and not cancelled.is_set():
            raise ValueError('Breeze 未生成有效声音，请核对参考与原文')
        if frames and not ended and not cancelled.is_set():
            raise ValueError('已达到单段时长上限，文字可能尚未读完；请提高上限或缩短片段')
        from .scheduling import current_thread_qos
        import sys
        return dict(policy='breeze-mlx-8bit-stream-v1', model='tts-breeze', seed=options['seed'], speed=speed,
                    generation_ms=round((time.perf_counter()-begun)*1000,2),
                    stages_ms={name:round(value*1000,2) for name,value in stage_seconds.items()},
                    owner_thread_qos=current_thread_qos(), torch_loaded='torch' in sys.modules,
                    codec_route='cpu-float32-parallel' if pipeline is not None else 'gpu-float32',
                    cpu_codec_ms=round(pipeline.decode_seconds*1000, 2) if pipeline is not None else 0.,
                    mode=options['mode'], emotion=options['emotion'], cfg_scale=options['cfg_scale'],
                    voice_adapter_sha256=getattr(model, '_vd_voice_adapter_sha256', None),
                    voice_adapter_voice_id=getattr(model, '_vd_voice_adapter_voice_id', None),
                    reference_conditioned=reference is not None, reference_source=self.reference_source,
                    reference_cache_hit=self.cache_hit, reference_tokens=self.reference_frames,
                    prefill_cache_hit=prefill_hit, prefill_cache_mb=round(self.prefill_bytes/1048576,2),
                    text_encoder_deferred=getattr(model, '_vd_text_encoder_deferred', False),
                    samples=samples, chunks=chunks, peak=peak, rms=float(np.sqrt(energy/max(samples, 1))),
                    codes_sha256=digest.hexdigest(), cancelled=cancelled.is_set(),
                    hold_guard=guard.metrics() if guard is not None else None, **onset.metrics())
