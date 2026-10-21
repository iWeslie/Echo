"""Bounded, reference-conditioned Qwen Base streaming on the serial Metal owner.

Uses the pinned mlx-audio Qwen architecture (Prince Canuma and contributors,
MIT), including its full 16-codebook precision and ICL repetition policy.
Reference-only states are immutable snapshots; target speech is never cached.
"""
# Qwen architecture: Copyright (c) 2025 Prince Canuma and contributors, MIT.
import hashlib
from pathlib import Path
import weakref


class QwenStream:
    def __init__(self, model, mx):
        self.owner = weakref.ref(model)
        self.mx = mx
        self.key = None
        self.reference = None
        self.cache_hit = False
        self.compiled = None

    def clear(self):
        self.key = self.reference = None
        self.cache_hit = False
        self.compiled = None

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
        key = (hashlib.sha256(Path(path).read_bytes()).digest(), transcript, language)
        self.cache_hit = key == self.key
        if self.cache_hit:
            return
        self.key = self.reference = None
        audio = load_audio(str(path), sample_rate=model.sample_rate)
        t, cfg = model.talker, model.config.talker_config
        codes = model.speech_tokenizer.encode(audio[None, None, :])
        speaker = model.extract_speaker_embedding(audio)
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
        language_id = (cfg.codec_language_id or {}).get(language.lower())
        tokens = [cfg.codec_nothink_id, cfg.codec_think_bos_id, cfg.codec_think_eos_id] if language_id is None else [
            cfg.codec_think_id, cfg.codec_think_bos_id, language_id, cfg.codec_think_eos_id]
        prefix = t.get_input_embeddings()(mx.array([tokens]))
        prefix = mx.concatenate([prefix, speaker.astype(prefix.dtype).reshape(1, 1, -1),
                                t.get_input_embeddings()(mx.array([[cfg.codec_pad_id]]))], axis=1)
        prefix = prefix + mx.concatenate([mx.broadcast_to(pad, (1, prefix.shape[1]-1, pad.shape[-1])), bos], axis=1)
        role_ids = mx.array(model.tokenizer.encode('<|im_start|>assistant\n'))[None, :3]
        role = t.text_projection(t.get_text_embeddings()(role_ids))
        prefix = mx.concatenate([role, prefix], axis=1)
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
                              eos=eos, pad=pad, decoder=snapshot)
        self.key = key
        # Do not retain the package's unbounded waveform-sum ICL cache.
        model._icl_cache.clear()

    def _residual(self):
        if self.compiled is not None:
            return self.compiled
        mx, model = self.mx, self.owner()
        talker, groups = model.talker, model.config.talker_config.num_code_groups

        def residual(hidden, first):
            cache = talker.code_predictor.make_cache()
            codes = [first]
            for i in range(groups - 1):
                embed = talker.get_input_embeddings()(first) if i == 0 else talker.code_predictor.codec_embedding[i-1](codes[-1])
                inputs = mx.concatenate([hidden, embed], axis=1) if i == 0 else embed
                logits, cache, _ = talker.code_predictor(inputs, cache=cache, generation_step=i)
                codes.append(model._sample_token(logits, temperature=0.9, top_k=50, top_p=1))
            embedding = talker.get_input_embeddings()(first)
            for i, code in enumerate(codes[1:]):
                embedding = embedding + talker.code_predictor.codec_embedding[i](code)
            return mx.concatenate(codes, axis=1), embedding

        self.compiled = mx.compile(residual, inputs=mx.random.state, outputs=mx.random.state)
        return self.compiled

    def generate(self, text, reference, transcript, language, cancelled=None):
        from types import SimpleNamespace
        mx, model = self.mx, self.owner()
        self._reference(reference, transcript, language, cancelled)
        if cancelled and cancelled.is_set():
            return
        r, t = self.reference, model.talker
        cfg = model.config.talker_config
        ids = mx.array(model.tokenizer.encode(
            f'<|im_start|>assistant\n{text}<|im_end|>\n<|im_start|>assistant\n'))[None, 3:-5]
        target = t.text_projection(t.get_text_embeddings()(ids))
        text_emb = mx.concatenate([r['text'], target, r['eos']], axis=1)
        pad = r['pad']
        # Preserve the verified full-text ICL prompt, while streaming PCM.
        # Overlapping reference/target text with audio shortened prefill in a
        # trial, but changed several sentences' speaker identity, so is not used.
        icl = mx.concatenate([text_emb + t.get_input_embeddings()(mx.array([[cfg.codec_pad_id]])),
                              r['codec'] + pad], axis=1)
        trailing = pad
        emb = mx.concatenate([r['prefix'], icl], axis=1)
        self._restore_decoder(model.speech_tokenizer.decoder.reset_streaming_state.__self__)
        raw = model.speech_tokenizer.decoder.reset_streaming_state.__self__
        cache = t.make_cache()
        residual = self._residual()
        generated, pending, emitted = [], [], False
        suppress = [i for i in range(cfg.vocab_size-1024, cfg.vocab_size) if i != cfg.codec_eos_token_id]
        try:
            # Keep the upstream cap; do not trade completeness for low latency.
            for step in range(4096):
                if cancelled and cancelled.is_set():
                    return
                logits, hidden = t(emb, cache=cache)
                first = model._sample_token(logits, temperature=0, top_k=50, top_p=1,
                    repetition_penalty=1.5, generated_tokens=generated or None, suppress_tokens=suppress)
                is_eos = first[0, 0] == cfg.codec_eos_token_id
                codes, codec = residual(hidden[:, -1:, :], first)
                emb = codec + (trailing[:, step:step+1] if step < trailing.shape[1] else pad)
                mx.eval(emb, codes, is_eos)
                if is_eos.item():
                    break
                generated.append(int(first[0, 0]))
                pending.append(codes)
                # Emit an early packet, then amortize decoder work. The server
                # and native player keep playing already queued audio while the
                # next sentence is generated; nothing waits for a complete file.
                if len(pending) >= (3 if emitted else 1):
                    wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)[0]
                    mx.eval(wave)
                    pending.clear()
                    emitted = True
                    yield SimpleNamespace(audio=wave, sample_rate=model.sample_rate)
            else:
                raise ValueError("合成达到长度上限但没有自然结束，请分段重试")
            if pending and not (cancelled and cancelled.is_set()):
                wave = raw.streaming_step(mx.transpose(mx.stack(pending, axis=1), (0, 2, 1))).squeeze(1)[0]
                mx.eval(wave)
                yield SimpleNamespace(audio=wave, sample_rate=model.sample_rate)
        finally:
            raw.reset_streaming_state()
