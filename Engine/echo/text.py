"""Incremental speech segmentation and conservative text commitment."""

import asyncio
import contextlib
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


async def idle_ticks(source, interval=0.1):
    """Keep a pending model read alive while allowing the speech buffer to flush."""
    iterator = aiter(source)
    pending = None
    try:
        while True:
            if pending is None:
                pending = asyncio.create_task(anext(iterator))
            done, _ = await asyncio.wait([pending], timeout=interval)
            if not done:
                yield None
                continue
            try:
                value = pending.result()
            except StopAsyncIteration:
                return
            pending = None
            yield value
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        close = getattr(iterator, "aclose", None)
        if close:
            with contextlib.suppress(asyncio.CancelledError):
                await close()


def clean_text(text: str) -> str:
    def link(match):
        value=match[0]
        trailing=re.search(r"[.,!?;:]+$",value)
        return "链接"+(trailing[0] if trailing else "")
    text=re.sub(r"https?://[^\s<>“”「」『』（）)。！？；…]+",link,text)
    text=re.sub(r"(?m)^\s*(?:#{1,6}|[-*+] |\d+\. )","",text)
    text=re.sub(r"[`*_#]","",text)
    return re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\u200d\ufe0f]","",text).strip()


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

    def feed(self, delta: str = "", final: bool = False, now=None) -> list[str]:
        now=time.monotonic() if now is None else now
        if delta:
            self.buffer += delta
            self.last_feed = now
        out = []
        while self.buffer:
            cut = None
            for i in range(len(self.buffer)):
                if self.boundary(i, final):
                    end = i + 1
                    while end < len(self.buffer) and (
                        self.buffer[end] in CLOSERS or self.buffer[end] in "。！？；…!?;\n."
                    ):
                        end += 1
                    if end == len(self.buffer) and not final:
                        continue
                    if self.enough(self.buffer[:end]):
                        cut = end
                        break
            if cut is None:
                limits=[]
                chinese=list(re.finditer(r"[\u3400-\u9fff]",self.buffer))
                if len(chinese)>self.max_zh: limits.append(chinese[self.max_zh-1].end())
                words=list(re.finditer(r"\S+\s*",self.buffer))
                if len(words)>self.max_en: limits.append(words[self.max_en-1].end())
                if limits:
                    prefix=self.buffer[:min(limits)]
                    boundaries=list(re.finditer(r"[，、,;；:：\s]",prefix))
                    cut=boundaries[-1].end() if boundaries else len(prefix)
            if cut is None and (
                final
                or (
                    self.enough(self.buffer)
                    and (now - self.last_feed) * 1000 >= self.timeout_ms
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
