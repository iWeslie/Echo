import json
from pathlib import Path
import pytest
from voicedock.text import SentenceSplitter, StablePrefix, clean_text

CASES = json.loads(
    (Path(__file__).parents[2] / "contracts/sentence-cases.json").read_text()
)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_shared_sentences(case):
    splitter = SentenceSplitter()
    actual = []
    for token in case["text"]:
        actual += splitter.feed(token)
    actual += splitter.feed(final=True)
    assert actual == case["expected"]


def test_stable_never_deletes_committed():
    stable = StablePrefix(k=2, margin=2)
    assert stable.update("今天我们一起写代码") == ""
    assert stable.update("今天我们一起写代码。") == "今天我们一起写"
    committed = stable.committed
    assert stable.update("明天再一起写代码") == ""
    assert stable.committed == committed


def test_timeout_flush():
    splitter = SentenceSplitter(timeout_ms=600)
    assert splitter.feed("今天我们一起工作") == []
    splitter.last_feed -= 1
    assert splitter.feed() == ["今天我们一起工作"]


def test_long_unpunctuated_phrase_is_bounded():
    splitter = SentenceSplitter()
    text = "春" * 100
    result = splitter.feed(text, final=True)
    assert "".join(result) == text
    assert max(map(len, result)) <= 41


def test_no_corruption_of_url_email_or_version():
    text = "Visit https://example.com/path and email team@example.com for v1.2."
    result = SentenceSplitter().feed(text, final=True)
    assert "".join(result) == text
    assert "链接" in clean_text(text)


def test_idle_ticks_flushes_while_model_is_stalled():
    import asyncio
    from voicedock.text import idle_ticks
    async def run():
        closed = []
        async def model():
            try:
                yield "今天一起出发"
                await asyncio.sleep(0.08)
                yield "，明天继续努力。"
            finally:
                closed.append(True)
        splitter = SentenceSplitter(timeout_ms=20)
        phrases=[]
        async for delta in idle_ticks(model(), interval=0.01):
            phrases.extend(splitter.feed(delta or ""))
        phrases.extend(splitter.feed(final=True))
        assert phrases==["今天一起出发", "，明天继续努力。"]
        assert closed==[True]
    asyncio.run(run())


def test_cancel_idle_ticks_closes_pending_generator():
    import asyncio
    from voicedock.text import idle_ticks
    async def run():
        started=asyncio.Event()
        closed=[]
        async def model():
            try:
                started.set()
                await asyncio.sleep(10)
                yield "unreachable"
            finally: closed.append(True)
        async def consume():
            async for _ in idle_ticks(model(),interval=0.01): pass
        task=asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        assert closed==[True]
    asyncio.run(run())


def test_clean_links_keep_sentence_boundary_and_remove_emoji_joiners():
    assert clean_text("请打开 https://example.com/path。然后继续。") == "请打开 链接。然后继续。"
    assert clean_text("See https://example.com/path. Then continue.") == "See 链接. Then continue."
    assert clean_text("你好👩‍💻！") == "你好！"
