"""Application metadata must never become an acoustic recognition prompt."""
from voicedock.models import context_hint


def test_application_and_window_metadata_are_not_recognition_hints():
    assert context_hint({'app': 'WeChat', 'window_title': '聊天 · 工程控制台'}) == ''
    assert context_hint({'app': 'QQ', 'hotwords': ['Siri Glass', '麦克风']}) == 'Siri Glass 麦克风'


def test_explicit_vocabulary_and_opted_in_text_context_are_preserved():
    assert context_hint({'hotwords': ['Qwen', 'MLX', 'SwiftUI', 'VoiceDock'],
                         'before_text': '专名解释', 'recent': ['后文'], 'app': 'WeChat'}) == 'Qwen MLX SwiftUI VoiceDock 专名解释 后文'


def test_missing_or_malformed_fields_are_not_serialized_as_debug_text():
    assert context_hint(None) == ''
    assert context_hint('application: WeChat') == ''
    assert context_hint({'app': 'WeChat', 'hotwords': 'Qwen, MLX', 'before_text': None, 'recent': None}) == ''
