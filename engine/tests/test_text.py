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
