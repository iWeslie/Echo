import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from voicedock.tts import SpeechSplitter, speech_text, readout_seed, reference_stream, repeatable


@pytest.mark.parametrize("source,expected", [
    ("**构建13（已解锁）**。", "构建十三，已解锁。"),
    ("构建十三已解锁。", "构建十三，已解锁。"),
    ("版本13.2.1 已发布。", "版本13.2.1 已发布。"),
    ("构建101，已完成。", "构建一百零一，已完成。"),
    ("构建10001 已通过。", "构建10001，已通过。"),
    ("今天（特别是下午）请留意消息。", "今天，特别是下午，请留意消息。"),
])
def test_spoken_labels_and_parentheses(source, expected):
    assert speech_text(source) == expected
    assert speech_text(expected) == expected


def test_tts_waits_for_the_rest_of_a_number_through_long_idle():
    splitter = SpeechSplitter()
    assert splitter.feed("构建十", now=0) == []
    assert splitter.feed(now=5) == []
    assert splitter.feed("三，已解锁。", now=6) == ["构建十三，已解锁。"]
    assert splitter.feed(final=True) == []


def test_explicit_sentence_end_does_not_wait_for_another_text_packet():
    splitter = SpeechSplitter()
    assert splitter.feed('你好。') == ['你好。']
    assert splitter.feed(now=9) == []


def test_a_closing_quote_does_not_become_a_second_spoken_fragment():
    splitter = SpeechSplitter()
    assert splitter.feed('他说：“你好。') == []
    assert splitter.feed('”接下来。') == ['他说：“你好。”', '接下来。']
    assert splitter.feed(final=True) == []


def test_short_sentences_and_packet_boundaries_preserve_phrasing():
    text = "构建13，已解锁。好！版本13.2.1，测试通过。"
    expected = SpeechSplitter().feed(text, final=True)
    splitter = SpeechSplitter()
    actual = []
    for char in text:
        actual += splitter.feed(char)
    assert actual + splitter.feed(final=True) == expected
    assert expected == ["构建十三，已解锁。", "好！", "版本13.2.1，测试通过。"]


def test_breeze_interjection_merges_with_following_clause():
    splitter = SpeechSplitter(merge_short_interjections=True)
    assert splitter.feed("嗯！就这么办！", final=True) == ["嗯！就这么办！"]
    assert splitter.feed("啊？真的吗？", final=True) == ["啊？真的吗？"]
    assert splitter.feed("什么？！怎么可能！", final=True) == ["什么？！怎么可能！"]
    assert splitter.feed("耶！", final=True) == ["耶！"]


def test_bounded_phrase_never_splits_label_or_technical_atom():
    for suffix in ["构建一千三百二十三，已解锁", "VoiceDock-13.2.1", "一千三百二十三"]:
        text = "春" * 62 + suffix + "继续检查" * 20
        phrases = SpeechSplitter().feed(text, final=True)
        assert suffix.split("，")[0] in " ".join(phrases)
        assert "".join(phrases) == speech_text(text)
        assert max(map(len, phrases)) < 95


def test_seed_uses_reference_bytes_not_file_path(tmp_path):
    first, second = tmp_path / "a.wav", tmp_path / "b.wav"
    first.write_bytes(b"reference"); second.write_bytes(b"reference")
    a = readout_seed("构建13。", first, "reference transcript", "quality")
    assert a == readout_seed("构建十三。", second, "reference transcript", "quality")
    second.write_bytes(b"changed")
    assert a != readout_seed("构建13。", second, "reference transcript", "quality")


def test_sentence_changes_do_not_select_another_voice_seed(tmp_path):
    reference = tmp_path / 'ref.wav'
    reference.write_bytes(b'one speaker')
    assert readout_seed('第一句话。', reference, '参考', 'quality') == readout_seed(
        '完全不同的第二句。', reference, '参考', 'quality')
    assert readout_seed('第一句话。', reference, '参考', 'quality') != readout_seed(
        '第一句话。', reference, '参考', 'standard')


def test_streamed_markdown_file_link_never_reads_destination():
    text = '已更新到 [VoiceDock.app](/Applications/VoiceDock.app)。接下来继续。'
    expected = ['已更新到 VoiceDock.app。', '接下来继续。']
    assert SpeechSplitter().feed(text, final=True) == expected
    stream = SpeechSplitter()
    output = []
    for char in text:
        output += stream.feed(char)
    assert output + stream.feed(final=True) == expected
    assert speech_text('[下载](https://example.com/file.zip)。') == '下载。'
    assert speech_text('[报告](</Users/me/My Report.pdf>)。') == '报告。'


class Decoder:
    def __init__(self):
        self.calls = []

    def streaming_step(self, codes):
        self.calls.append(codes.copy())
        return codes * 2

    def reset_streaming_state(self):
        self.calls.append("reset")


def fixture_model():
    decoder = Decoder()
    prepare = lambda: (None, None, None, np.ones((1, 16, 75)))
    model = SimpleNamespace(speech_tokenizer=SimpleNamespace(decoder=decoder), _prepare_icl_generation_inputs=prepare)
    mx = SimpleNamespace(eval=lambda *args: None)
    return model, decoder, prepare, mx


def test_reference_pcm_is_private_and_state_is_restored_after_error():
    model, decoder, prepare, mx = fixture_model()
    with pytest.raises(RuntimeError, match="cancel"):
        with reference_stream(model, mx):
            model._prepare_icl_generation_inputs()
            wrapped = model.speech_tokenizer.decoder
            wrapped.reset_streaming_state()
            result = wrapped.streaming_step(np.full((1, 16, 6), 3))
            np.testing.assert_array_equal(result, np.full((1, 16, 6), 6))
            wrapped.streaming_step(np.full((1, 16, 6), 4))
            assert [x.shape[-1] for x in decoder.calls if isinstance(x, np.ndarray)] == [50, 25, 6, 6]
            raise RuntimeError("cancel")
    assert model.speech_tokenizer.decoder is decoder
    assert model._prepare_icl_generation_inputs is prepare
    assert decoder.calls[-1] == "reset"


def test_missing_reference_context_does_not_silently_emit_unconditioned_audio():
    model, decoder, _, mx = fixture_model()
    with reference_stream(model, mx):
        with pytest.raises(RuntimeError, match="参考音色"):
            model.speech_tokenizer.decoder.streaming_step(np.ones((1, 16, 6)))
    assert decoder.calls == ["reset"]


def test_random_state_restored_on_interruption():
    rng = SimpleNamespace(state=[19])
    rng.seed = lambda n: setattr(rng, "state", [n])
    mx = SimpleNamespace(random=rng, eval=lambda *args: None)
    with pytest.raises(RuntimeError):
        with repeatable(mx, 73):
            assert rng.state == [73]
            raise RuntimeError()
    assert rng.state == [19]


@pytest.mark.parametrize("audio,rate", [(np.array([float("nan")]), 24000), (np.zeros((1, 4)), 24000), (np.ones(4), 16000)])
def test_invalid_generated_audio_is_not_forwarded(monkeypatch, tmp_path, audio, rate):
    from voicedock.models import Models
    model, _, prepare, mx = fixture_model()
    mx.random = SimpleNamespace(state=[19], seed=lambda n: None)
    monkeypatch.setitem(sys.modules, "mlx.core", mx)
    def generate(text, ref_audio, ref_text, stream=False, streaming_interval=1, lang_code="auto"):
        model._prepare_icl_generation_inputs()
        yield SimpleNamespace(audio=audio, sample_rate=rate)
    model.generate = generate
    adapter = Models()
    adapter.loaded[adapter.active_tts] = model
    monkeypatch.setattr(adapter, "load", lambda mid: None)
    reference = tmp_path / "ref.wav"; reference.write_bytes(b"reference")
    emitted = []
    with pytest.raises(ValueError, match="格式异常"):
        adapter.synthesize("测试内容。", reference, "参考", lambda *args: emitted.append(args))
    assert not emitted
    assert model._prepare_icl_generation_inputs is prepare


def test_numeric_synthesis_history_contains_no_reference_or_spoken_text(tmp_path):
    from voicedock.tts import record_synthesis
    (tmp_path / "logs").mkdir()
    row = dict(session="one", seed=34, peak=0.8, duration_s=3.2)
    record_synthesis(tmp_path, row)
    assert json.loads((tmp_path / "logs/synthesis-history.log").read_text()) == row


def test_frame_diagnostics_cannot_turn_completed_audio_into_an_error(monkeypatch, tmp_path):
    from voicedock.models import Models
    model, _, _, mx = fixture_model()
    monkeypatch.setitem(sys.modules, 'mlx.core', mx)
    model.generate = lambda text: None
    trace = [[1.25, 32.5], [3.0, 35.0]]
    runtime = SimpleNamespace(
        reference={'codes': np.zeros((1, 16, 36))}, cache_hit=True,
        reference_source='memory', codes_digest='abc', prompt_hit=True,
        workspace_reused=True, timings={'frames_ms': 66.1234, 'first_frame_trace_ms': trace},
        generate=lambda *args, **kwargs: (value for value in [
            SimpleNamespace(audio=np.ones(1920, dtype=np.float32)*.1, sample_rate=24000)]))
    adapter = Models(); adapter.loaded[adapter.active_tts] = model
    monkeypatch.setattr(adapter, 'load', lambda mid: None)
    monkeypatch.setattr(adapter, '_tts_runtime', lambda *args: runtime)
    reference = tmp_path/'ref.wav'; reference.write_bytes(b'reference')
    emitted = []
    result = adapter.synthesize('测试。', reference, '参考', lambda y, sr: emitted.append(y))
    assert len(emitted) == 1 and result['samples'] == 1920
    assert json.loads(json.dumps(result))['timings'] == {
        'frames_ms': 66.12, 'first_frame_trace_ms': trace}


@pytest.mark.parametrize('failing', [False, True])
def test_tts_owner_lease_is_balanced_even_when_generation_fails(monkeypatch, failing):
    from voicedock import server, asr
    calls=[];armed=[]
    lease=SimpleNamespace(limit=6144*1048576,
        acquire=lambda value:calls.append(('acquire',value)),
        release=lambda:(calls.append(('release',)),7)[1],
        restore_if_idle=lambda generation:None)
    monkeypatch.setattr(asr,'speech_memory',lease)
    loop=SimpleNamespace(is_closed=lambda:False,
        call_soon_threadsafe=lambda callback:callback(),
        call_later=lambda delay,callback:armed.append((delay,callback)))
    def generate(value):
        if failing: raise RuntimeError('interrupted')
        return dict(samples=value)
    if failing:
        with pytest.raises(RuntimeError,match='interrupted'):
            server._resident_tts_call(generate,(1920,),loop)
    else:
        assert server._resident_tts_call(generate,(1920,),loop)==dict(
            samples=1920,speech_residency_mb=6144)
    assert calls==[('acquire',6144),('release',)]
    assert len(armed)==1 and armed[0][0]==45


def test_even_failed_decoder_cleanup_restores_original_model():
    model, decoder, prepare, mx = fixture_model()
    decoder.reset_streaming_state = lambda: (_ for _ in ()).throw(RuntimeError("reset failure"))
    with pytest.raises(RuntimeError, match="reset failure"):
        with reference_stream(model, mx):
            model._prepare_icl_generation_inputs()
    assert model.speech_tokenizer.decoder is decoder
    assert model._prepare_icl_generation_inputs is prepare


def test_cancelling_stream_closes_generator_and_discards_reference_context(monkeypatch, tmp_path):
    import threading
    from voicedock.models import Models
    model, decoder, prepare, mx = fixture_model()
    mx.random = SimpleNamespace(state=[19], seed=lambda n: None)
    monkeypatch.setitem(sys.modules, "mlx.core", mx)
    cancelled = threading.Event()
    closed, emitted = [], []
    def generate(text, ref_audio, ref_text, stream=False):
        try:
            model._prepare_icl_generation_inputs()
            model.speech_tokenizer.decoder.reset_streaming_state()
            for _ in range(4):
                model.speech_tokenizer.decoder.streaming_step(np.ones((1, 16, 6)))
                yield SimpleNamespace(audio=np.ones(2400, dtype=np.float32) * 0.1, sample_rate=24000)
        finally:
            closed.append(True)
    model.generate = generate
    adapter = Models(); adapter.loaded[adapter.active_tts] = model
    monkeypatch.setattr(adapter, "load", lambda mid: None)
    reference = tmp_path / "ref.wav"; reference.write_bytes(b"reference")
    def output(audio, rate):
        emitted.append(audio.copy()); cancelled.set()
    metric = adapter.synthesize("测试内容。", reference, "参考", output, cancelled)
    assert len(emitted) == 1 and closed == [True]
    assert metric["reference_tokens"] == 75
    assert model._prepare_icl_generation_inputs is prepare
    assert model.speech_tokenizer.decoder is decoder
