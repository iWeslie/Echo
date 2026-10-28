"""Bounded, reference-conditioned Qwen Base streaming on the serial Metal owner.

Uses the pinned mlx-audio Qwen architecture (Prince Canuma and contributors,
MIT), including its full 16-codebook precision and ICL repetition policy.
Reference and optional draft-prefill states are immutable snapshots. No target
audio is generated during preparation or retained by this runtime.
"""
# Qwen architecture: Copyright (c) 2025 Prince Canuma and contributors, MIT.
import hashlib
import json
from collections import OrderedDict
from pathlib import Path
import time
import weakref


class FrameCache:
    """A residual predictor visits only 16 positions, not 256-token blocks."""
    def __init__(self, mx):
        self.mx = mx
        self.keys = self.values = None
        self.offset = 0

    def update_and_fetch(self, keys, values):
        self.keys = keys if self.keys is None else self.mx.concatenate([self.keys, keys], axis=2)
        self.values = values if self.values is None else self.mx.concatenate([self.values, values], axis=2)
        self.offset += keys.shape[2]
        return self.keys, self.values


class QwenStream:
    def __init__(self, model, mx, cache_path=None, identity="", window=None):
        self.owner = weakref.ref(model)
        self.mx = mx
        self.key = None
        self.reference = None
        self.cache_hit = False
        self.compiled = None
        self.cache_path = cache_path
        self.identity = identity
        self.reference_source = "none"
        self.timings = {}
        self.window = window
        self.prefix_states = None
        self.prefix_variants = {}
        self.base_key = None
        self.codes_digest = None
        self.kernels_ready = False
        self.prompt_cache = OrderedDict()
        self.prompt_bytes = 0
        self.prompt_hit = False
        self.kv_workspace = None
        self.workspace_bytes = 0
        self.workspace_reused = False
        self.pair_runtime = None

    def clear(self):
        if self.pair_runtime is not None:
            self.pair_runtime.clear()
            self.pair_runtime = None
        self.key = self.reference = None
        self.cache_hit = False
        self.compiled = None
        self.reference_source = "none"
        self.timings = {}
        self.prefix_states = None
        self.prefix_variants.clear()
        self.base_key = None
        self.codes_digest = None
        self.kernels_ready = False
        self._clear_prompts()

    def _clear_prompts(self):
        self.prompt_cache.clear()
        self.prompt_bytes = 0
        self.prompt_hit = False
        self.kv_workspace = None
        self.workspace_bytes = 0
        self.workspace_reused = False

    def _cache_from_states(self, states, reserve=64):
        """Restore immutable conditions into reusable, separate work buffers.

        Packed snapshots have no spare capacity. Without a work buffer the
        first generated frame forces every KV layer to allocate a larger block.
        Offset slicing still hides all unwritten positions on every attention.
        """
        mx, t = self.mx, self.owner().talker
        cache = t.make_cache()
        workspace, self.kv_workspace = self.kv_workspace, None
        self.workspace_bytes = 0
        valid = workspace is not None and len(workspace) == len(states)
        if valid:
            valid = all(old.shape[:2] == value.shape[:2] and old.shape[-1] == value.shape[-1]
                        and old.shape[2] >= value.shape[2] + reserve and old.dtype == value.dtype
                        for pair, state in zip(workspace, states) for old, value in zip(pair, state))
        self.workspace_reused = bool(valid)
        start = mx.array([0], mx.int32) if valid else None
        for index, (item, state) in enumerate(zip(cache, states)):
            item.state = tuple(mx.array(value) for value in state)
            if valid:
                item.keys = mx.slice_update(workspace[index][0], item.keys, start, [2])
                item.values = mx.slice_update(workspace[index][1], item.values, start, [2])
        return cache

    def keep_workspace(self, cache):
        """Keep one bounded block allocation; snapshots never alias this pool."""
        if not cache or any(item.keys is None or item.values is None for item in cache):
            return
        size = sum(item.keys.nbytes + item.values.nbytes for item in cache)
        if size > 64 * 1048576:
            return
        values = [(item.keys, item.values) for item in cache]
        # Drain lazy updates even after a first-packet cancellation; otherwise
        # repeated cancellations could retain an ever-growing graph chain.
        try:
            self.mx.eval(values)
        except (RuntimeError, MemoryError, OSError):
            self.kv_workspace, self.workspace_bytes = None, 0
            return  # Optional reuse must not discard successfully spoken audio.
        self.kv_workspace, self.workspace_bytes = values, size

    def _prefix(self, speaker, bos, pad, language):
        mx, model = self.mx, self.owner()
        t, cfg = model.talker, model.config.talker_config
        language_id = (cfg.codec_language_id or {}).get(language.lower())
        tokens = [cfg.codec_nothink_id, cfg.codec_think_bos_id, cfg.codec_think_eos_id] if language_id is None else [
            cfg.codec_think_id, cfg.codec_think_bos_id, language_id, cfg.codec_think_eos_id]
        prefix = t.get_input_embeddings()(mx.array([tokens]))
        prefix = mx.concatenate([prefix, speaker.astype(prefix.dtype).reshape(1, 1, -1),
            t.get_input_embeddings()(mx.array([[cfg.codec_pad_id]]))], axis=1)
        prefix = prefix + mx.concatenate([mx.broadcast_to(pad, (1, prefix.shape[1]-1, pad.shape[-1])), bos], axis=1)
        role = t.text_projection(t.get_text_embeddings()(mx.array(
            model.tokenizer.encode('<|im_start|>assistant\n'))[None, :3]))
        return mx.concatenate([role, prefix], axis=1)

    def _snapshot_decoder(self, decoder):
        mx = self.mx
        buffers = [(module, name, mx.array(getattr(module, name)))
                   for _, module in decoder.named_modules()
                   for name in ("_buffer", "_overflow")
                   if getattr(module, name, None) is not None]
        caches = [tuple(mx.array(x) for x in cache.state)
                  for cache in decoder._transformer_cache]
        mx.eval([value for _, _, value in buffers], [value for pair in caches for value in pair])
        return buffers, caches

    def _restore_decoder(self, decoder):
        mx = self.mx
        decoder.reset_streaming_state()
        buffers, states = self.reference["decoder"]
        for module, name, value in buffers:
            setattr(module, name, mx.array(value))
        decoder._transformer_cache = decoder.pre_transformer.make_cache()
        for cache, state in zip(decoder._transformer_cache, states):
            cache.state = tuple(mx.array(value) for value in state)

    def _reference(self, path, transcript, language, cancelled):
        from mlx_audio.utils import load_audio
        mx, model = self.mx, self.owner()
        # Content identity prevents reusing a stale reference at the same path.
        key = (hashlib.sha256(Path(path).read_bytes()).digest(), transcript, language,
               json.dumps(self.window, sort_keys=True))
        self.cache_hit = key == self.key
        if self.cache_hit:
            self.reference_source = "memory"
            return
        base = (key[0], key[1], key[3])
        if self.base_key == base and self.reference is not None:
            r = self.reference
            r['prefix'] = self._prefix(r['speaker'], r['bos'], r['pad'], language)
            self.prefix_states = self.prefix_variants.get(language)
            self.cache_hit = True
            self.reference_source = "memory-language"
            self.key = key
            return
        self.key = self.reference = None
        self.kernels_ready = False
        self.prefix_states = None
        self.prefix_variants.clear()
        self._clear_prompts()
        self.base_key = base
        from . import qwen_reference
        # Revision plus loader/conditioning version makes old caches ineligible.
        digest = hashlib.sha256(json.dumps(["qwen-reference-v4", self.identity,
            key[0].hex(), transcript, self.window], ensure_ascii=False).encode()).hexdigest()
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        cached = qwen_reference.restore(mx, self.cache_path, digest, raw)
        if cached is not None:
            self.reference, self.key = cached, key
            cached['prefix'] = self._prefix(cached['speaker'], cached['bos'], cached['pad'], language)
            self.cache_hit = True
            self.reference_source = "disk"
            return
        self.reference_source = "computed"
        audio = load_audio(str(path), sample_rate=model.sample_rate)
        t, cfg = model.talker, model.config.talker_config
        codes = model.speech_tokenizer.encode(audio[None, None, :])
        speaker = model.extract_speaker_embedding(audio)
        # The x-vector above always sees the complete original recording.
        if self.window:
            codes = codes[..., :self.window["frames"]]
            transcript = self.window["text"]
        ref_ids = mx.array(model.tokenizer.encode(
            f"<|im_start|>assistant\n{transcript}<|im_end|>\n"))[None, 3:-2]
        special = t.text_projection(t.get_text_embeddings()(mx.array([[
            model.config.tts_bos_token_id, model.config.tts_eos_token_id,
            model.config.tts_pad_token_id]])))
        bos, eos, pad = special[:, :1], special[:, 1:2], special[:, 2:3]
        ref_text = t.text_projection(t.get_text_embeddings()(ref_ids))
        codec = t.get_input_embeddings()(codes[:, 0, :])
        for i in range(cfg.num_code_groups - 1):
            codec = codec + t.code_predictor.codec_embedding[i](codes[:, i + 1, :])
        codec = mx.concatenate([t.get_input_embeddings()(mx.array([[cfg.codec_bos_id]])), codec], axis=1)
        prefix = self._prefix(speaker, bos, pad, language)
        mx.eval(codes, ref_text, codec, prefix, eos, pad)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        raw.reset_streaming_state()
        try:
            for start in range(0, codes.shape[-1], 50):
                if cancelled and cancelled.is_set():
                    return
                mx.eval(raw.streaming_step(codes[..., start:start + 50]))
            snapshot = self._snapshot_decoder(raw)
        finally:
            raw.reset_streaming_state()
        self.reference = dict(codes=codes, text=ref_text, codec=codec, prefix=prefix,
                              eos=eos, pad=pad, bos=bos, speaker=speaker.reshape(1, 1, -1), decoder=snapshot)
        self.key = key
        qwen_reference.save(mx, self.cache_path, digest, raw, self.reference)
        # Do not retain the package's unbounded waveform-sum ICL cache.
        model._icl_cache.clear()

    def prepare(self, reference, transcript, language, cancelled=None):
        self._reference(reference, transcript, language, cancelled)
        if (cancelled and cancelled.is_set()) or not self.window or self.prefix_states is not None:
            return
        mx, model = self.mx, self.owner()
        r, t = self.reference, model.talker
        common = mx.concatenate([r['prefix'], r['text'] + t.get_input_embeddings()(
            mx.array([[model.config.talker_config.codec_pad_id]]))], axis=1)
        length = common.shape[1]
        if length > 64:
            return  # Keep full prefill for an unusually token-dense reference.
        cache = t.make_cache()
        hidden = t.model(mx.concatenate([common,
            mx.zeros((1, 64-length, common.shape[-1]), common.dtype)], axis=1), cache=cache)
        mx.eval(hidden)
        self.prefix_states = [tuple(mx.array(v[..., :length, :]) for v in item.state) for item in cache]
        mx.eval(self.prefix_states)
        if len(self.prefix_variants) >= 2:
            self.prefix_variants.pop(next(iter(self.prefix_variants)))
        self.prefix_variants[language] = self.prefix_states

    def _residual(self):
        if self.compiled is not None:
            return self.compiled
        mx, model = self.mx, self.owner()
        talker, groups = model.talker, model.config.talker_config.num_code_groups

        def residual(hidden, first, key):
            cache = [FrameCache(mx) for _ in talker.code_predictor.model.layers]
            codes = [first]
            for i in range(groups - 1):
                embed = talker.get_input_embeddings()(first) if i == 0 else talker.code_predictor.codec_embedding[i-1](codes[-1])
                inputs = mx.concatenate([hidden, embed], axis=1) if i == 0 else embed
                logits, cache, _ = talker.code_predictor(inputs, cache=cache, generation_step=i)
                logits = logits[:, -1, :] / 0.9
                # Same top-50 distribution and key split sequence as MLX's
                # default sampler, with no process/thread-global RNG binding.
                mask = mx.argpartition(-logits, kth=49, axis=-1)[..., 50:]
                logits = mx.put_along_axis(logits, mask, mx.array(-float('inf'), logits.dtype), axis=-1)
                pair = mx.random.split(key)
                key = pair[0]
                codes.append(mx.random.categorical(logits, key=pair[1])[:, None])
            embedding = talker.get_input_embeddings()(first)
            for i, code in enumerate(codes[1:]):
                embedding = embedding + talker.code_predictor.codec_embedding[i](code)
            return mx.concatenate(codes, axis=1), embedding, key

        self.compiled = mx.compile(residual)
        return self.compiled

    def _prefill(self, emb, cache):
        mx, t = self.mx, self.owner().talker
        # Tile computation, never the spoken sentence. Every target token is
        # present in the final context before the first acoustic code.
        while emb.shape[1] > 64:
            length = min(64, emb.shape[1] - 64)
            part, emb = emb[:, :length, :], emb[:, length:, :]
            offset = cache[0].offset
            mask = mx.where(mx.arange(offset+length)[None, :] <=
                (offset+mx.arange(length))[:, None], 0., -float('inf')).astype(part.dtype)
            t.model(part, cache=cache, mask=mask)
            # Preserve the original small-query arithmetic. A tiny overflow
            # can stay in the graph consumed by the final tile, avoiding an
            # unnecessary CPU/GPU round trip. Flush bulk tiles to bound memory.
            if length >= 32:
                mx.eval([item.state for item in cache])
        offset, length = cache[0].offset, emb.shape[1]
        mask = mx.where(mx.arange(offset+length)[None, :] <=
            (offset+mx.arange(length))[:, None], 0., -float('inf')).astype(emb.dtype)
        hidden = t.model(emb, cache=cache, mask=mask)[:, -1:, :]
        return t.codec_head(hidden), hidden

    def _prompt_key(self, text, language):
        # Private text stays in volatile memory only, never a disk cache/log.
        return hashlib.sha256(repr((self.base_key, language, text)).encode()).digest()

    def _prompt(self, text):
        mx, model = self.mx, self.owner()
        r, t = self.reference, model.talker
        cfg = model.config.talker_config
        ids = mx.array(model.tokenizer.encode(
            f'<|im_start|>assistant\n{text}<|im_end|>\n<|im_start|>assistant\n'))[None, 3:-5]
        target = t.text_projection(t.get_text_embeddings()(ids))
        text_emb = mx.concatenate([r['text'], target, r['eos']], axis=1)
        icl = mx.concatenate([text_emb + t.get_input_embeddings()(mx.array([[cfg.codec_pad_id]])),
                              r['codec'] + r['pad']], axis=1)
        emb = mx.concatenate([r['prefix'], icl], axis=1)
        cache = t.make_cache()
        if self.prefix_states is not None:
            cache = self._cache_from_states(self.prefix_states)
            emb = emb[:, r['prefix'].shape[1] + r['text'].shape[1]:, :]
        return emb, cache

    def prepare_prompt(self, text, reference, transcript, language):
        """Plan already-available text; do not sample codes or decode audio.

        At most 16 entries / 96 MiB. Each entry is an immutable packed snapshot
        of the same complete ICL prefill used by ordinary streaming generation.
        An uncached/new streamed sentence always retains the full normal path.
        """
        self.prepare(reference, transcript, language)
        key = self._prompt_key(text, language)
        if key in self.prompt_cache:
            self.prompt_cache.move_to_end(key)
            return True
        mx, model = self.mx, self.owner()
        emb, cache = self._prompt(text)
        if emb.shape[1] > 256:
            return False  # Do not admit a large draft into the optional cache.
        if self.prefix_states is not None:
            logits, hidden = self._prefill(emb, cache)
        else:
            logits, hidden = model.talker(emb, cache=cache)
            logits, hidden = logits[:, -1:, :], hidden[:, -1:, :]
        # KVCache uses larger allocation blocks. Pack slices so the byte bound
        # measures retained buffers, rather than just their smaller views.
        def pack(value):
            # contiguous() alone may retain a contiguous last-row view into a
            # larger allocation. Gather into an owned buffer without rounding.
            return mx.contiguous(mx.take(value, mx.arange(value.shape[-1]), axis=-1))
        states = [tuple(pack(value) for value in item.state) for item in cache]
        logits, hidden = pack(logits), pack(hidden)
        mx.eval(states, logits, hidden)
        size = sum(value.nbytes for pair in states for value in pair) + logits.nbytes + hidden.nbytes
        if size > 96 * 1048576:
            return False
        while self.prompt_cache and (len(self.prompt_cache) >= 16 or self.prompt_bytes + size > 96 * 1048576):
            _, previous = self.prompt_cache.popitem(last=False)
            self.prompt_bytes -= previous['bytes']
        self.prompt_cache[key] = dict(states=states, logits=logits, hidden=hidden, bytes=size)
        self.prompt_bytes += size
        self.keep_workspace(cache)
        return True

    def generate(self, text, reference, transcript, language, cancelled=None, seed=0, packet_frames=1):
        from types import SimpleNamespace
        from .qwen_sampling import first_codebook
        mx, model = self.mx, self.owner()
        self.codes_digest = None
        self.workspace_reused = False
        self.timings = dict(reference_ms=0.0, first_pipeline_ms=0.0, frames_ms=0.0, decode_ms=0.0,
                            max_frame_ms=0.0, max_decode_ms=0.0, frames=0,
                            first_frame_trace_ms=[])
        started = time.perf_counter()
        self.prepare(reference, transcript, language, cancelled)
        self.timings["reference_ms"] = (time.perf_counter() - started) * 1000
        if cancelled and cancelled.is_set():
            return
        r, t = self.reference, model.talker
        cfg = model.config.talker_config
        pad = r['pad']
        # Preserve the verified full-text ICL prompt, while streaming PCM.
        # Overlapping reference/target text with audio shortened prefill in a
        # trial, but changed several sentences' speaker identity, so is not used.
        trailing = pad
        self._restore_decoder(model.speech_tokenizer.decoder.reset_streaming_state.__self__)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        key_id = self._prompt_key(text, language)
        planned = self.prompt_cache.get(key_id)
        self.prompt_hit = planned is not None
        if planned is not None:
            self.prompt_cache.move_to_end(key_id)
            cache = self._cache_from_states(planned['states'], reserve=1)
            emb = None
        else:
            emb, cache = self._prompt(text)
        residual = self._residual()
        key = mx.random.key(seed)
        from .speech_packets import PacketSchedule
        schedule = PacketSchedule(minimum_frames=packet_frames)
        generated, pending = [], []
        acoustic_codes = []  # At most 4096 * 16 codes; discarded after this call.
        suppress = [i for i in range(cfg.vocab_size-1024, cfg.vocab_size) if i != cfg.codec_eos_token_id]
        try:
            # Keep the upstream cap; do not trade completeness for low latency.
            for step in range(4096):
                if cancelled and cancelled.is_set():
                    return
                started = time.perf_counter()
                if step == 0 and planned is not None:
                    logits, hidden = planned['logits'], planned['hidden']
                elif step == 0 and self.prefix_states is not None:
                    logits, hidden = self._prefill(emb, cache)
                else:
                    logits, hidden = t(emb, cache=cache)
                first, key = first_codebook(mx, logits, generated, suppress, key)
                is_eos = first[0, 0] == cfg.codec_eos_token_id
                codes, codec, key = residual(hidden[:, -1:, :], first, key)
                emb = codec + (trailing[:, step:step+1] if step < trailing.shape[1] else pad)
                first_wave = None
                submitted = time.perf_counter()
                if step == 0 and packet_frames == 1:
                    # Decode the first complete frame in the same lazy graph.
                    # Waiting on its codes first introduced another host/GPU
                    # round trip on the latency-critical first packet. EOS is
                    # still checked before publishing any audio.
                    # EOS is a talker token, not a valid tokenizer code. Keep
                    # the speculative decoder gather in range; its private
                    # waveform is discarded when EOS is true below.
                    safe_codes = mx.where(is_eos, mx.zeros_like(codes), codes)
                    first_wave = raw.streaming_step(safe_codes[:, :, None]).squeeze(1)[0]
                    mx.eval(emb, codes, is_eos, key, first_wave)
                else:
                    mx.eval(emb, codes, is_eos, key)
                frame_ms = (time.perf_counter() - started) * 1000
                if step < 32:
                    self.timings['first_frame_trace_ms'].append([
                        round((submitted-started)*1000, 2),
                        round((time.perf_counter()-submitted)*1000, 2)])
                self.timings["first_pipeline_ms" if step == 0 else "frames_ms"] += frame_ms
                if step > 0:
                    self.timings["max_frame_ms"] = max(self.timings["max_frame_ms"], frame_ms)
                    schedule.computed(frame_ms)
                self.timings["frames"] += 1
                if is_eos.item():
                    break
                generated.append(int(first[0, 0]))
                acoustic_codes.append(codes)
                if first_wave is not None:
                    # First-frame decoding is part of the combined measurement;
                    # keep the conservative decoder estimate until a later
                    # packet supplies a separate timing.
                    schedule.sent(first_wave.size, time.perf_counter(), schedule.decode_ms)
                    yield SimpleNamespace(audio=first_wave, sample_rate=model.sample_rate)
                    continue
                pending.append(codes)
                # Do not wait for three frames while the first 80ms is already
                # playing. Build actual lead before amortizing decoder work.
                if schedule.ready(len(pending), time.perf_counter()):
                    started = time.perf_counter()
                    wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)[0]
                    mx.eval(wave)
                    decode_ms = (time.perf_counter() - started) * 1000
                    self.timings["decode_ms"] += decode_ms
                    self.timings["max_decode_ms"] = max(self.timings["max_decode_ms"], decode_ms)
                    schedule.sent(wave.size, time.perf_counter(), decode_ms)
                    pending.clear()
                    yield SimpleNamespace(audio=wave, sample_rate=model.sample_rate)
            else:
                raise ValueError("合成达到长度上限但没有自然结束，请分段重试")
            if pending and not (cancelled and cancelled.is_set()):
                started = time.perf_counter()
                wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)[0]
                mx.eval(wave)
                self.timings["decode_ms"] += (time.perf_counter() - started) * 1000
                yield SimpleNamespace(audio=wave, sample_rate=model.sample_rate)
            if acoustic_codes and not (cancelled and cancelled.is_set()):
                import numpy as np
                values = mx.concatenate(acoustic_codes, axis=0).astype(mx.uint16)
                self.codes_digest = hashlib.sha256(np.asarray(values).tobytes()).hexdigest()
        finally:
            raw.reset_streaming_state()
            self.keep_workspace(cache)
