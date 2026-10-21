"""Local clone conditioning and punctuation-aware, repeatable readout.

Keep reference conditioning consistent without patching the installed package.
The fallback adapter below also covers the original pinned ICL streaming path.
"""
from contextlib import contextmanager
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import re
import threading
import unicodedata

from .text import CLOSERS, SentenceSplitter, clean_text
from .prosody import spoken_word_cues, word_safe_cut

POLICY = "reference-prosody-v6"
_history_lock = threading.Lock()
_history_loggers = {}
NUMBER = "〇零一二三四五六七八九十百千万两0123456789"
ATOM = re.compile(rf"(?:构建|版本|第)\s*[{NUMBER}]+(?:版|项|次)?|[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*|[{NUMBER}]+")
MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\((?:[^()\n]|\([^()\n]*\))*\)")


def spoken_links(text):
    # Keep the human-readable name, including local file links. Destinations
    # are navigation metadata, not something the speaker should read aloud.
    return MARKDOWN_LINK.sub(lambda match: match[1], text)


def chinese_integer(digits):
    value = int(digits)
    if value >= 10000:
        return digits
    if not value:
        return "零"
    result, zero = "", False
    for divisor, unit in [(1000, "千"), (100, "百"), (10, "十"), (1, "")]:
        n, value = divmod(value, divisor)
        if n:
            if zero:
                result += "零"
            result += "零一二三四五六七八九"[n] + unit
            zero = False
        elif result and value:
            zero = True
    return result[1:] if result.startswith("一十") else result


def speech_text(text):
    text = unicodedata.normalize("NFC", clean_text(spoken_links(text)))
    # Parenthetical status is spoken content; brackets are not spoken commands.
    text = re.sub(r"[（(]\s*([^()（）\n]+?)\s*[）)]", r"，\1，", text)
    # Only label integers, not decimals, version components, units or long IDs.
    text = re.sub(r"(构建\s*|版本\s*)([0-9]{1,4})(?![0-9.．])",
                  lambda m: m[1].rstrip() + chinese_integer(m[2]), text)
    text = re.sub(rf"((?:构建|版本)\s*[{NUMBER}]+)\s*[：:，,\s]*\s*(已(?:解锁|完成|通过|发布|验证))", r"\1，\2", text)
    text = re.sub(r"[，,]{2,}", "，", text)
    text = re.sub(r"[，,](?=[。！？!?；;])", "", text)
    return text.strip(" ，,")


def model_text(text):
    """Keep pronunciation cues inside inference, away from displayed text."""
    return spoken_word_cues(speech_text(text))


class SpeechSplitter(SentenceSplitter):
    """Wait for an actual phrase boundary; never flush an unfinished word on idle.

    Unpunctuated input is bounded at a safe atom boundary. Unlike the generic
    dialogue splitter, every explicit sentence ending is meaningful, even short
    labels such as ‘已解锁。’.
    """
    def __init__(self):
        super().__init__(max_zh=64, max_en=40)

    def boundary(self, i, final):
        # These characters are unambiguous sentence endings even when they
        # are the last character in the current LLM/network packet.
        if self.buffer[i] in "。！？；!?;\n":
            if not final:
                for opening, closing in [('“', '”'), ('‘', '’'), ('「', '」'), ('『', '』')]:
                    prefix = self.buffer[:i]
                    if prefix.count(opening) > prefix.count(closing) and closing not in self.buffer[i+1:]:
                        return False
            return True
        return super().boundary(i, final)

    def feed(self, delta="", final=False, now=None):
        self.buffer = spoken_links(self.buffer + delta)
        # A Markdown link can span packets. Do not split on punctuation inside
        # its label or emit its destination while waiting for the closing ')'.
        out = []
        while self.buffer:
            opening = self.buffer.rfind("[")
            pending_link = opening if opening >= 0 and not final else len(self.buffer)
            sentence_end = None
            for i in range(len(self.buffer)):
                if i >= pending_link:
                    break
                if self.boundary(i, final):
                    end = i + 1
                    while end < len(self.buffer) and (self.buffer[end] in CLOSERS or self.buffer[end] in "。！？；…!?;\n."):
                        end += 1
                    if end < len(self.buffer) or final or self.buffer[i] in "。！？；!?;\n":
                        sentence_end = end
                        break
            limits = []
            han = list(re.finditer(r"[\u3400-\u9fff]", self.buffer))
            words = list(re.finditer(r"\S+\s*", self.buffer))
            if len(han) > self.max_zh:
                limits.append(han[self.max_zh - 1].end())
            if len(words) > self.max_en:
                limits.append(words[self.max_en - 1].end())
            limit = min(limits) if limits else None
            if limit is not None and limit >= pending_link:
                limit = pending_link if pending_link > 0 else None
            if sentence_end is not None and (limit is None or sentence_end <= limit):
                cut = sentence_end
            elif limit is not None:
                boundaries = list(re.finditer(r"[，、,;；:：\s]", self.buffer[:limit]))
                cut = boundaries[-1].end() if boundaries and boundaries[-1].end() >= 12 else limit
                # Do not split 构建十三 / 13.2.1 / VoiceDock inside an atom.
                for match in ATOM.finditer(self.buffer):
                    if match.start() < cut < match.end():
                        cut = match.start() if match.start() > 0 else match.end()
                        break
                cut = word_safe_cut(self.buffer, cut)
            elif final:
                cut = len(self.buffer)
            else:
                break
            phrase, self.buffer = self.buffer[:cut].strip(), self.buffer[cut:].lstrip()
            phrase = speech_text(phrase)
            if phrase:
                out.append(phrase)
                self.emitted += 1
        return out


def readout_seed(text, reference, ref_text, model):
    # Voice-level seed: a sentence change must not select a new random voice.
    # Transcript changes still invalidate the conditioning cache independently.
    digest = hashlib.sha256()
    with open(reference, "rb") as source:
        for block in iter(lambda: source.read(65536), b""):
            digest.update(block)
    digest.update(model.encode("utf-8"))
    return int.from_bytes(digest.digest()[:4], "little")


def record_synthesis(root, record, preparation=False):
    """Bounded numeric diagnostics; no reference PCM or spoken text in logs."""
    path = root / "logs" / ("tts-preparation-history.log" if preparation else "synthesis-history.log")
    with _history_lock:
        logger = _history_loggers.get(path)
        if logger is None:
            logger = logging.Logger("voicedock-synthesis")
            logger.addHandler(RotatingFileHandler(path, maxBytes=1048576, backupCount=2, encoding="utf-8"))
            _history_loggers[path] = logger
        logger.info(json.dumps(record, ensure_ascii=False, allow_nan=False))


@contextmanager
def repeatable(mx, seed):
    state = list(mx.random.state)
    mx.eval(state)
    mx.random.seed(seed)
    try:
        yield
    finally:
        mx.random.state = state


class ReferenceDecoder:
    def __init__(self, decoder, context, mx):
        self.decoder, self.context, self.mx = decoder, context, mx
        self.primed = False

    def __getattr__(self, key):
        return getattr(self.decoder, key)

    def __call__(self, *args, **kwargs):
        return self.decoder(*args, **kwargs)

    def reset_streaming_state(self):
        self.primed = False
        self.decoder.reset_streaming_state()

    def streaming_step(self, codes):
        if not self.primed:
            reference = self.context.get("codes")
            if reference is None:
                raise RuntimeError("参考音色未进入流式解码上下文")
            # Decode reference privately and discard its PCM. Only new speech is
            # emitted. Evaluate before the next stateful decoder call.
            for start in range(0, reference.shape[-1], 50):
                self.mx.eval(self.decoder.streaming_step(reference[..., start:start + 50]))
            self.context["primed_tokens"] = int(reference.shape[-1])
            self.primed = True
        return self.decoder.streaming_step(codes)


@contextmanager
def reference_stream(model, mx):
    prepare = getattr(model, "_prepare_icl_generation_inputs", None)
    tokenizer = getattr(model, "speech_tokenizer", None)
    decoder = getattr(tokenizer, "decoder", None)
    if prepare is None or decoder is None:
        raise RuntimeError("当前合成模型缺少已验证的参考音色流式接口")
    context = {}

    def capture(*args, **kwargs):
        result = prepare(*args, **kwargs)
        context["codes"] = result[3]
        return result

    wrapped = ReferenceDecoder(decoder, context, mx)
    model._prepare_icl_generation_inputs = capture
    tokenizer.decoder = wrapped
    try:
        yield context
    finally:
        try:
            wrapped.reset_streaming_state()
        finally:
            tokenizer.decoder = decoder
            model._prepare_icl_generation_inputs = prepare
            context.pop("codes", None)
