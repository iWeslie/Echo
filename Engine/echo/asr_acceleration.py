"""Exact greedy replay of the previous streaming hypothesis.

The same target model evaluates every candidate with causal attention. A cache
and logit slice may be reused only after the actual greedy token matches it.
No draft model, reduced context, token budget change or approximate KV format.
"""
import weakref
import unicodedata
from collections import OrderedDict


class ExactConvStemCache:
    """Reuse only byte-identical, independent convolution chunks.

    The upstream encoder still performs its original padding, projection,
    positional embeddings and complete bidirectional attention. Normalization,
    STFT-edge or chunk-width changes necessarily produce a different key.
    This proxy belongs to one stream; weights are neither copied nor modified.
    """
    MAX_CHUNKS = 32

    def __init__(self, base):
        self.base = base
        self.entries = OrderedDict()
        self.hits = self.misses = 0
        self._full_batch = None

    def __getattr__(self, name):
        return getattr(self.base, name)

    def __call__(self, *args, **kwargs):
        return self.base(*args, **kwargs)

    def encode_frames(self, mel):
        if mel.ndim != 2 or not mel.shape[1]:
            return self.base.encode_frames(mel)
        # Rebind only this call to the proxy, preserving the upstream forward
        # algorithm. Never monkeypatch the shared model or third-party module.
        width = self.config.n_window * 2
        if mel.shape[1] < width:
            return self.base.encode_frames(mel)
        # The encoder batches all full chunks before processing the growing
        # padded tail. Only the full batch can be reused on the next refresh.
        self._full_batch = True
        try:
            return type(self.base)._encode_single(self, mel, width, self.config.n_window_infer)
        finally:
            self._full_batch = None

    def _apply_conv_stem(self, x):
        if self._full_batch is False:
            return self.base._apply_conv_stem(x)
        if self._full_batch:
            self._full_batch = False
        import numpy as np
        import mlx.core as mx
        array = np.asarray(x)
        keys = [(str(x.dtype), tuple(x.shape[1:]), row.tobytes()) for row in array]
        missing = [i for i, key in enumerate(keys) if key not in self.entries]
        computed = None
        if missing:
            computed = self.base._apply_conv_stem(x if len(missing) == len(keys) else x[mx.array(missing)])
        fresh = {index: computed[j:j+1] for j, index in enumerate(missing)}
        outputs = []
        for index, key in enumerate(keys):
            if index in fresh:
                self.misses += 1
                self.entries[key] = fresh[index]
            else:
                self.hits += 1
            self.entries.move_to_end(key)
            outputs.append(self.entries[key])
        while len(self.entries) > self.MAX_CHUNKS:
            self.entries.popitem(last=False)
        if len(missing) == len(keys):
            return computed
        return outputs[0] if len(outputs) == 1 else mx.concatenate(outputs, axis=0)


class _VerifiedReplay:
    """Share causal candidate verification between live and whole-clip decoding."""
    def __init__(self, base):
        self.base = base
        self.carry_prefills = self.carry_verified = 0
        self.clear_replay()
        self.verified = self.mismatches = self.prefills = self.proposed = self.fallbacks = 0
        self.disabled = False

    def __getattr__(self, name):
        return getattr(self.base, name)

    def clear_replay(self):
        self._cache = self._prepared = self._logits = None
        self._draft = []
        self._cursor = self._offset = 0
        self._using_carry = False

    @staticmethod
    def _adopt(destination, prepared, length):
        keys = [k[..., :length, :] if k is not None else None for k in prepared.keys]
        values = [v[..., :length, :] if v is not None else None for v in prepared.values]
        destination.keys, destination.values, destination.offset = keys, values, length

    def _verify_candidates(self, input_ids, audio_features, position_ids, cache, draft, *, carry=False):
        import mlx.core as mx
        length = cache.offset + int(input_ids.shape[1])
        positions = mx.arange(length, length + len(draft), dtype=position_ids.dtype)[None, :]
        positions = mx.stack([positions, positions, positions], axis=1)
        prepared = cache.fork()
        logits = self.base.prefill_tail(
            mx.concatenate([input_ids, mx.array([draft], dtype=input_ids.dtype)], axis=1),
            audio_features, mx.concatenate([position_ids, positions], axis=2), prepared,
            output_tail=len(draft) + 1)
        mx.eval(logits, *[k for k in prepared.keys if k is not None],
                *[v for v in prepared.values if v is not None])
        if logits.ndim != 3 or logits.shape[1] != len(draft) + 1:
            raise ValueError('Unexpected target-model replay logits')
        initial_logits = logits[:, :1, :]
        self._adopt(cache, prepared, length)
        self._cache, self._prepared, self._logits = cache, prepared, logits
        self._offset, self._draft = length, draft
        self._using_carry = carry
        if self._using_carry: self.carry_prefills += 1
        self.prefills += 1
        self.proposed += len(draft)
        return initial_logits

    def step(self, input_ids, position_ids, cache, *, validate_input_ids=True):
        if cache is self._cache and self._cursor < len(self._draft):
            token = input_ids.tolist()[0]
            expected_position = self._offset + self._cursor
            if (token == [self._draft[self._cursor]] and cache.offset == expected_position
                    and position_ids.tolist() == [[[expected_position]] * 3]):
                self._cursor += 1
                self._adopt(cache, self._prepared, self._offset + self._cursor)
                self.verified += 1
                if self._using_carry: self.carry_verified += 1
                return self._logits[:, self._cursor:self._cursor + 1, :]
            self.mismatches += 1
        self.clear_replay()
        return self.base.step(input_ids, position_ids, cache, validate_input_ids=validate_input_ids)


class VerifiedStreamingModel(_VerifiedReplay):
    MAX_REPLAY_TOKENS = 16
    MAX_CARRY_REPLAY_TOKENS = 32

    def __init__(self, base, state):
        super().__init__(base)
        self._state = weakref.ref(state)
        self.audio_tower = ExactConvStemCache(base.audio_tower) if hasattr(base, 'audio_tower') else None
        self.on_partial = None
        self._live_ids = []
        self._live_committed = ''
        self._live_min_chars = 0
        self._precut_ids = None

    @classmethod
    def retained_suffix(cls, full, cut, tokenizer):
        """Predict carried text from an exact prefix or unique recent anchor.

        A cut may change trailing punctuation. Never estimate a token index
        from audio duration or force old text into the new window's prompt.
        """
        def punctuation(token):
            piece = tokenizer.decode([token])
            return bool(piece) and all(c.isspace() or unicodedata.category(c).startswith('P') for c in piece)
        cut = list(cut)
        while cut and full[:len(cut)] != cut and punctuation(cut[-1]): cut.pop()
        if not cut: return []
        if full[:len(cut)] == cut:
            end = len(cut)
        else:
            # Finalizing the cut can correct an earlier word. A unique exact
            # suffix still locates its end, without assuming unchanged text or
            # using an audio/token-rate estimate. Ambiguous anchors opt out.
            if '\ufffd' in tokenizer.decode(cut): return []
            end = None
            for size in range(min(8,len(cut)),3,-1):
                anchor=cut[-size:]
                matches=[i for i in range(size,len(full))
                    if full[i-size:i]==anchor and abs(i-len(cut))<=8
                    and len(full)-i<=cls.MAX_CARRY_REPLAY_TOKENS]
                if len(matches)==1:
                    end=matches[0];break
            if end is None: return []
        suffix = full[end:]
        while suffix and punctuation(suffix[0]): suffix = suffix[1:]
        return suffix

    def prefill(self, input_ids, audio_features, position_ids, cache):
        self.clear_replay()
        state = self._state()
        carry_draft = []
        if state is not None:
            if (self._precut_ids is not None and state._window_chunk_id == 0
                    and not state._window_raw_ids):
                carry_draft = self.retained_suffix(self._precut_ids,self._live_ids,state._tokenizer)
                self._precut_ids = None
            if getattr(state,'_commit_extra_rollback',0) > 0:
                self._precut_ids = list(state._window_raw_ids)
            if state._window_chunk_id < state.unfixed_chunk_num:
                self._live_ids = []
            else:
                from mlx_qwen3_asr.streaming import _rollback_prefix_ids
                self._live_ids = _rollback_prefix_ids(state._window_raw_ids,
                    state.unfixed_token_num + state._commit_extra_rollback, state._tokenizer)
            if self.on_partial is not None:
                self._live_committed = state.committed_text
                self._live_min_chars = len(state.text)
        if not self.disabled:
            try:
                result = self._prefill_replay(input_ids, audio_features, position_ids, cache, carry_draft)
                if result is not None: return result
            except (AttributeError, TypeError, ValueError, RuntimeError):
                # The original cache has not been changed: all optional work
                # happens on a fork. Disable only this utterance's accelerator.
                self.fallbacks += 1
                self.disabled = True
                self.clear_replay()
        return self.base.prefill(input_ids, audio_features, position_ids, cache)

    def _prefill_replay(self, input_ids, audio_features, position_ids, cache, carry_draft=()):
        state = self._state()
        if state is None or cache.max_seq_len is not None:
            return None
        old = state._window_raw_ids
        if state._window_chunk_id < state.unfixed_chunk_num:
            prefix = []
        else:
            from mlx_qwen3_asr.streaming import _rollback_prefix_ids
            prefix = _rollback_prefix_ids(old, state.unfixed_token_num + state._commit_extra_rollback, state._tokenizer)
        draft = (carry_draft[:self.MAX_CARRY_REPLAY_TOKENS] if carry_draft else
                 old[len(prefix):len(prefix) + self.MAX_REPLAY_TOKENS])
        if len(draft) < 2:
            return None
        # Do not infer a forced prefix from a different caller's prompt.
        if prefix and input_ids.tolist()[0][-len(prefix):] != prefix:
            return None
        return self._verify_candidates(input_ids, audio_features, position_ids, cache, draft,
                                       carry=bool(carry_draft))

    def step(self, input_ids, position_ids, cache, *, validate_input_ids=True):
        self._live_ids.extend(input_ids.tolist()[0])
        if self.on_partial is not None:
            from mlx_qwen3_asr.streaming import parse_asr_output, _join_texts
            state = self._state()
            _, text = parse_asr_output(state._tokenizer.decode(self._live_ids), user_language=state._window_language)
            whole = _join_texts(self._live_committed, text, state.language)
            # Do not visibly erase the rollback suffix while regenerating it.
            # This is an actual greedy target-model token, never a draft guess.
            if len(whole) >= self._live_min_chars:
                self.on_partial(whole, len(self._live_committed))
        # A new word often occupies the position of the previous full stop.
        # Evaluate that word and the old punctuation together on a fork. The
        # real next token must still match before we adopt the punctuation.
        if (cache is self._cache and self._cursor == len(self._draft) - 1
                and self._cursor > 0 and not self._using_carry
                and self._live_ids[-1] != self._draft[-1]):
            state = self._state()
            mark = self._draft[-1]
            if (state is not None and hasattr(state, '_tokenizer')
                    and state._tokenizer.decode([mark]) in {'.', '。', '?', '？', '!', '！'}
                    and cache.offset == self._offset + self._cursor
                    and position_ids.tolist() == [[[cache.offset]] * 3]):
                self.mismatches += 1
                self.clear_replay()
                try:
                    return self._verify_candidates(input_ids, None, position_ids, cache, [mark])
                except (AttributeError, TypeError, ValueError, RuntimeError):
                    self.fallbacks += 1
                    self.clear_replay()
        return super().step(input_ids, position_ids, cache, validate_input_ids=validate_input_ids)

    def metrics(self):
        return dict(replay_prefills=self.prefills, replay_proposed_tokens=self.proposed,
                    replay_verified_tokens=self.verified, replay_mismatches=self.mismatches, replay_fallbacks=self.fallbacks,
                    carry_replay_prefills=self.carry_prefills,carry_replay_verified_tokens=self.carry_verified,
                    stem_cache_hits=self.audio_tower.hits if self.audio_tower else 0,
                    stem_cache_misses=self.audio_tower.misses if self.audio_tower else 0)


class VerifiedRefinementModel(_VerifiedReplay):
    """Offer one live hypothesis to the full second pass, without forcing a prefix.

    The upstream decoder still encodes the complete audio and chooses each
    token, including EOS. Only a matching token may reuse the next KV slice.
    """
    MAX_DRAFT = 32

    @classmethod
    def wrap(cls, base, draft_ids):
        if (not isinstance(draft_ids, (list, tuple)) or not 2 <= len(draft_ids) <= cls.MAX_DRAFT
                or not getattr(base, 'supports_verified_replay', False)):
            return base
        allowed = getattr(base, '_allowed', ())
        if not callable(getattr(base, '_check_budget', None)):
            return base
        if any(type(token) is not int or not 0 <= token < len(allowed)
               or not allowed[token] or token == getattr(base, 'audio_token_id', None) for token in draft_ids):
            return base
        return cls(base, tuple(draft_ids))

    def __init__(self, base, draft):
        super().__init__(base)
        self._candidates = draft

    def create_cache(self, max_seq_len=None):
        # Preallocated KV buffers must never expose unverified positions.
        # Use the same forkable dynamic cache as streaming for the first chunk.
        if self._candidates:
            return self.base.create_cache()
        return self.base.create_cache(max_seq_len=max_seq_len)

    def prefill(self, input_ids, audio_features, position_ids, cache):
        self.clear_replay()
        draft, self._candidates = self._candidates, ()
        if draft and cache.offset == 0 and cache.max_seq_len is None:
            try:
                result = self._verify_candidates(input_ids, audio_features, position_ids, cache, draft)
            except (AttributeError, TypeError, ValueError, RuntimeError):
                # The optional prefill only writes a fork. DecodeBudgetExceeded
                # is a TimeoutError and must propagate to the session.
                self.fallbacks += 1
                self.clear_replay()
            else:
                self.base._check_budget()
                return result
        return self.base.prefill(input_ids, audio_features, position_ids, cache)

    def step(self, input_ids, position_ids, cache, *, validate_input_ids=True):
        # A cache hit bypasses BilingualASRModel.step, including its timeout.
        self.base._check_budget()
        return super().step(input_ids, position_ids, cache, validate_input_ids=validate_input_ids)


class DecodePacing:
    """Follow measured compute cost instead of permanently slowing long speech."""
    def __init__(self):
        self.cost_ms = 160.0

    @property
    def chunk_samples(self):
        return 5120 if self.cost_ms <= 275 else 7680 if self.cost_ms <= 425 else 10240

    def observe(self, milliseconds):
        actual = max(0,milliseconds)
        # A cached block or fresh window can become fast immediately. Recover
        # promptly instead of carrying a slow boundary's 480/640 ms batching
        # through several already cheap updates. Grow the batch cautiously.
        weight = .6 if actual < self.cost_ms else .25
        self.cost_ms = self.cost_ms * (1-weight) + actual * weight
