import sys

import pytest

from voicedock import prosody
from voicedock.tts import SpeechSplitter, speech_text, model_text


@pytest.mark.parametrize('text,expected', [
    ('先生成。', '先 生成。'),
    ('请先生成音频文件，确认完成后再播放。', '请先 生成音频文件，确认完成后再播放。'),
    ('试听改为先生成、再连续播放。', '试听改为先 生成、再连续播放。'),
    ('在 English 界面下，我们先生成声音。', '在 English 界面下，我们先 生成声音。'),
    ('张先生成功了。', '张先生成功了。'),
    ('先生成为了老师。', '先生成为了老师。'),
    ('先生成绩很好。', '先生成绩很好。'),
    ('王先生成了主角。', '王先生成了主角。'),
    ('先生成年以后再次来访。', '先生成年以后再次来访。'),
    ('先 生成音频，然后播放。', '先 生成音频，然后播放。'),
])
def test_action_boundary_is_idempotent_and_does_not_damage_titles(text, expected):
    assert model_text(text) == expected
    assert model_text(expected) == expected
    assert ''.join(text.split()) == ''.join(expected.split())


def test_pronunciation_cues_do_not_leak_into_displayed_or_queued_sentences():
    text = '请先生成声音，再播放。'
    assert speech_text(text) == text
    assert SpeechSplitter().feed(text, final=True) == [text]
    assert model_text(text) == '请先 生成声音，再播放。'


def test_length_cut_cannot_turn_the_generation_action_into_mister(monkeypatch):
    # Reproduce the native dictionary's wrong 先生 / 成 analysis explicitly.
    monkeypatch.setattr(prosody, 'word_spans', lambda text: [(62, 64), (64, 65)])
    text = '春' * 61 + '请先生成音频文件，完成后再播放。'
    parts = SpeechSplitter().feed(text, final=True)
    assert ''.join(parts) == speech_text(text)
    assert all(not part.endswith(('先', '先生')) for part in parts)
    assert any('先生成' in part for part in parts)


def test_unavailable_native_tokenizer_keeps_protected_action_and_every_character(monkeypatch):
    monkeypatch.setattr(prosody, '_word_api', lambda: None)
    text = '春' * 61 + '请先生成音频文件。'
    splitter = SpeechSplitter()
    parts = []
    for char in text:
        parts += splitter.feed(char)
    parts += splitter.feed(final=True)
    assert ''.join(parts) == speech_text(text)
    assert all(not part.endswith(('先', '先生')) for part in parts)


@pytest.mark.skipif(sys.platform != 'darwin', reason='Real macOS word tokenizer')
def test_native_utf16_word_ranges_do_not_shift_after_non_bmp_character():
    text = '😀去银行工作。'
    spans = prosody.word_spans(text)
    assert (2, 4) in spans
    assert all(0 <= start < end <= len(text) for start, end in spans)
    assert prosody.word_safe_cut(text, 3) == 2


@pytest.mark.skipif(sys.platform != 'darwin', reason='Real macOS word tokenizer')
def test_native_long_sentence_cut_preserves_a_polyphonic_word():
    text = '春' * 63 + '银行行长重新核对记录。'
    parts = SpeechSplitter().feed(text, final=True)
    assert ''.join(parts) == text
    assert all(not part.endswith('银') for part in parts)
    assert any('银行' in part for part in parts)


def test_failed_locale_creation_releases_allocated_native_strings(monkeypatch):
    from types import SimpleNamespace
    released = []
    allocated = iter([11, 12])
    api = SimpleNamespace(
        CFStringCreateWithBytes=lambda *args: next(allocated),
        CFLocaleCreate=lambda *args: None,
        CFRelease=lambda value: released.append(value),
    )
    monkeypatch.setattr(prosody, '_word_api', lambda: api)
    assert prosody.word_spans('生成') == []
    assert released == [12, 11]
