"""Incremental speech segmentation and conservative text commitment."""

import re
import time
from dataclasses import dataclass, field

ABBREVIATIONS = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "vs",
    "etc",
    "e.g",
    "i.e",
    "u.s",
    "u.k",
}
CLOSERS = set("”’」』）)]}\"'")


def clean_text(text: str) -> str:
    text = re.sub(r"https?://\S+", "链接", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}|[-*+] |\d+\. )", "", text)
    text = re.sub(r"[`*_#]", "", text)
    return re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF]", "", text).strip()


@dataclass
class SentenceSplitter:
    min_zh: int = 6
    min_en: int = 3
    max_zh: int = 40
    max_en: int = 25
    timeout_ms: int = 600
    buffer: str = ""
    emitted: int = 0
    last_feed: float = field(default_factory=time.monotonic)

    def enough(self, text: str) -> bool:
        zh = len(re.findall(r"[\u3400-\u9fff]", text))
        return (
            zh >= (4 if not self.emitted else self.min_zh)
            or len(re.findall(r"[A-Za-z]+", text)) >= self.min_en
        )

    def boundary(self, i: int, final: bool) -> bool:
        c = self.buffer[i]
        if c not in "。！？；…!?;\n.":
            return False
        if i + 1 == len(self.buffer) and not final:
            return False
        if c == ".":
            prev = self.buffer[i - 1 : i]
            nxt = self.buffer[i + 1 : i + 2]
            if prev.isdigit() and nxt.isdigit():
                return False
            word = re.search(r"([\w.]+)$", self.buffer[:i])
            if word and word[1].lower() in ABBREVIATIONS:
                return False
            if nxt and nxt.isalnum():
                return False
            token = re.split(r"\s", self.buffer[: i + 1])[-1]
            if "@" in token or "://" in token:
                return False
        return True

    def feed(self, delta: str = "", final: bool = False) -> list[str]:
        if delta:
            self.buffer += delta
            self.last_feed = time.monotonic()
        out = []
        while self.buffer:
            cut = None
            for i in range(len(self.buffer)):
                if self.boundary(i, final):
                    end = i + 1
                    while end < len(self.buffer) and (
                        self.buffer[end] in CLOSERS or self.buffer[end] in ".…"
                    ):
                        end += 1
                    if self.enough(self.buffer[:end]):
                        cut = end
                        break
            if cut is None:
                # Force a bounded phrase at a natural separator.
                prefix = (
                    self.buffer[: self.max_zh + 1]
                    if len(re.findall(r"[\u3400-\u9fff]", self.buffer)) > self.max_zh
                    else None
                )
                words = list(re.finditer(r"\S+\s*", self.buffer))
                if len(words) > self.max_en:
                    prefix = self.buffer[: words[self.max_en - 1].end()]
                if prefix:
                    boundaries = list(re.finditer(r"[，、,:：\s]", prefix))
                    cut = boundaries[-1].end() if boundaries else len(prefix)
            if cut is None and (
                final
                or (
                    self.enough(self.buffer)
                    and (time.monotonic() - self.last_feed) * 1000 >= self.timeout_ms
                )
            ):
                cut = len(self.buffer)
            if cut is None:
                break
            phrase, self.buffer = self.buffer[:cut].strip(), self.buffer[cut:].lstrip()
            if phrase:
                out.append(phrase)
                self.emitted += 1
        return out


class StablePrefix:
    def __init__(self, k=2, margin=2):
        self.k, self.margin, self.history, self.committed = k, margin, [], ""

    def update(self, hypothesis: str) -> str:
        self.history = (self.history + [hypothesis])[-self.k :]
        if len(self.history) < self.k:
            return ""
        import os

        prefix = os.path.commonprefix(self.history)
        tokens = list(re.finditer(r"[A-Za-z0-9]+|[^A-Za-z0-9]", prefix))
        stable = (
            prefix[: tokens[-self.margin].start()]
            if self.margin and len(tokens) > self.margin
            else (prefix if not self.margin else "")
        )
        if stable.startswith(self.committed):
            delta = stable[len(self.committed) :]
            self.committed = stable
            return delta
        return ""
