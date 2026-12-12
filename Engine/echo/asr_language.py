"""Chinese/English ASR policy, with shared weights and a cached vocabulary mask."""
import regex
import contextlib
import time


class DecodeBudgetExceeded(TimeoutError):
    """Stop optional decoding on its owner thread between token steps."""

# Keep Latin names/accents, all Han extensions, digits, punctuation, math and emoji.
# Kana, Thai, Hangul, Cyrillic, Arabic, etc. must never reach a dictation field.
_FOREIGN = regex.compile(r'(?V1)[[\p{L}\p{M}\p{N}]--[\p{sc=Han}\p{sc=Latin}\p{sc=Common}\p{sc=Inherited}]]')
FORCED_LANGUAGE = 'Chinese'
# What the person dictates in: Chinese with English mixed in, or English. Qwen3-ASR is told
# the language; the other recognition models read English either way.
LANGUAGES = {'zh': 'Chinese', 'en': 'English'}
_selected = 'zh'


def select(code):
    """Set the dictation language from a stored setting; an unknown value is refused."""
    global _selected
    if code not in LANGUAGES:
        raise ValueError('无效的识别语言')
    _selected = code


def selected():
    return _selected


def forced_language():
    return LANGUAGES[_selected]


def supported(text):
    return '\ufffd' not in text and _FOREIGN.search(text) is None


class SnapshotGuard:
    def __init__(self):
        self.text = ''
        self.rejected = 0

    def accept(self, text):
        if supported(text):
            self.text = text
        else:
            self.rejected += 1
        return self.text


def vocabulary_mask(vocab, decode, eos):
    allowed = [False] * (max(vocab.values()) + 1)
    for piece, token in vocab.items():
        if piece.startswith('<|') and piece.endswith('|>'):
            allowed[token] = token in eos
            continue
        # Byte-level BPE can split a Chinese character. Allow incomplete bytes;
        # SnapshotGuard checks the assembled Unicode before anything is emitted.
        text = decode([token]).replace('\ufffd', '')
        allowed[token] = supported(text)
    for token in eos:
        if token < len(allowed):
            allowed[token] = True
    return allowed


class BilingualASRModel:
    """Delegate the encoder/cache unchanged; mask only text-decoder scores.

    No weight copy, global monkeypatch, extra encoder pass, or per-token tokenizer scan.
    Both the streaming and offline decoders call prefill/step on this object.
    """
    def __init__(self, model, model_path):
        from mlx_qwen3_asr.tokenizer import Tokenizer
        self._base = model
        tokenizer = Tokenizer(str(model_path))
        self._allowed = vocabulary_mask(tokenizer._tokenizer.get_vocab(),tokenizer.decode,tokenizer.EOS_TOKEN_IDS)
        self._score_masks = {}
        self._decode_deadline = None
        self._decode_cancelled = None

    @contextlib.contextmanager
    def decode_budget(self, deadline=None, cancelled=None):
        previous = self._decode_deadline, self._decode_cancelled
        self._decode_deadline, self._decode_cancelled = deadline, cancelled
        try:
            yield
        finally:
            self._decode_deadline, self._decode_cancelled = previous

    def _check_budget(self):
        if ((self._decode_deadline is not None and time.monotonic() >= self._decode_deadline)
            or (self._decode_cancelled is not None and self._decode_cancelled.is_set())):
            raise DecodeBudgetExceeded('Optional recognition review reached its time budget')

    def __getattr__(self, name):
        return getattr(self._base,name)

    def _filter(self, logits):
        import mlx.core as mx
        width = int(logits.shape[-1])
        if width not in self._score_masks:
            flags = self._allowed[:width] + [False] * max(0,width-len(self._allowed))
            self._score_masks[width] = mx.array(flags)
        return mx.where(self._score_masks[width],logits,float('-inf'))

    def prefill(self, *args, **kwargs):
        if self.supports_verified_replay:
            return self.prefill_tail(*args, **kwargs, output_tail=1)
        self._check_budget()
        return self._filter(self._base.prefill(*args,**kwargs))

    @property
    def supports_verified_replay(self):
        return type(self._base).__module__ == 'mlx_qwen3_asr.model'

    def prefill_tail(self, input_ids, audio_features, position_ids, cache, *, output_tail):
        """One causal target-model pass, including candidates to verify later.

        MLX's causal mask aligns lower-right, including an existing KV prefix.
        Token/audio validation, original weights and bilingual score mask stay.
        """
        self._check_budget()
        base = self._base
        if audio_features is None:
            # Text-only verification of the new word and old punctuation.
            # Check both IDs together without two separate GPU reductions.
            size = int(base.config.text_config.vocab_size)
            if input_ids.shape != (1, 2) or any(
                    not 0 <= t < size or t == base.audio_token_id for t in input_ids.tolist()[0]):
                raise ValueError("Invalid text continuation")
        embeds = base._embed_tokens(input_ids, validate_input_ids=audio_features is not None)
        if audio_features is not None:
            embeds = base._inject_audio_features(embeds, audio_features, input_ids == base.audio_token_id)
        hidden = base.model(inputs_embeds=embeds, position_ids=position_ids,
                            attention_mask='causal', cache=cache)
        return self._filter(base.lm_head(hidden[:, -output_tail:, :]))

    def step(self, *args, **kwargs):
        self._check_budget()
        return self._filter(self._base.step(*args,**kwargs))
