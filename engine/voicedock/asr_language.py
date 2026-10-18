"""Chinese/English ASR policy, with shared weights and a cached vocabulary mask."""
import regex

# Keep Latin names/accents, all Han extensions, digits, punctuation, math and emoji.
# Kana, Thai, Hangul, Cyrillic, Arabic, etc. must never reach a dictation field.
_FOREIGN = regex.compile(r'(?V1)[[\p{L}\p{M}\p{N}]--[\p{sc=Han}\p{sc=Latin}\p{sc=Common}\p{sc=Inherited}]]')
FORCED_LANGUAGE = 'Chinese'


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
        return self._filter(self._base.prefill(*args,**kwargs))

    def step(self, *args, **kwargs):
        return self._filter(self._base.step(*args,**kwargs))
