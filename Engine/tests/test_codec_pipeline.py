import threading

import numpy as np
import pytest

from voicedock.codec_pipeline import CodecPipeline


class FakeCodec:
    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1

    def __call__(self, packet):
        return np.asarray(packet, dtype=np.float32).reshape(1, 1, -1)


def test_all_packets_are_delivered_in_order_before_finish_returns():
    codec, output = FakeCodec(), []
    pipeline = CodecPipeline(codec, lambda audio: output.extend(audio.tolist()), threading.Event())
    for value in range(12):
        pipeline.submit([value])
    pipeline.finish()
    assert output == list(range(12))
    assert codec.resets == 2
    assert not pipeline.thread.is_alive()


def test_cancel_discards_inflight_and_queued_audio_and_unblocks_producer():
    entered, release, submitted, done = [threading.Event() for _ in range(4)]
    class SlowCodec(FakeCodec):
        def __call__(self, packet):
            entered.set()
            assert release.wait(2)
            return super().__call__(packet)
    codec, output, cancelled = SlowCodec(), [], threading.Event()
    pipeline = CodecPipeline(codec, lambda audio: output.append(audio), cancelled)
    try:
        pipeline.submit([1])
        assert entered.wait(1)
        pipeline.submit([2])
        pipeline.submit([3])
        def produce():
            submitted.set()
            pipeline.submit([4])
            done.set()
        producer = threading.Thread(target=produce)
        producer.start()
        assert submitted.wait(1)
        assert not done.is_set()
        cancelled.set()
        assert done.wait(1)
    finally:
        release.set()
        pipeline.finish()
    producer.join(1)
    assert output == []
    assert codec.resets == 2
    assert not pipeline.thread.is_alive()


def test_failed_output_reaches_owner_and_cannot_leave_a_blocked_producer():
    def reject(_audio):
        raise ValueError('consumer failed')
    pipeline = CodecPipeline(FakeCodec(), reject, threading.Event())
    pipeline.submit([1])
    with pytest.raises(ValueError, match='consumer failed'):
        pipeline.finish()
    assert not pipeline.thread.is_alive()
    with pytest.raises(ValueError, match='consumer failed'):
        pipeline.submit([2])


def test_aborted_session_does_not_leak_audio_or_state_into_the_next_session():
    codec, cancelled = FakeCodec(), threading.Event()
    cancelled.set()
    first = CodecPipeline(codec, lambda _audio: pytest.fail('cancelled output'), cancelled)
    first.submit([90])
    first.finish(abort=True)
    output = []
    second = CodecPipeline(codec, lambda audio: output.extend(audio.tolist()), threading.Event())
    second.submit([1])
    second.submit([2])
    second.finish()
    assert output == [1., 2.]
    assert codec.resets == 4


@pytest.mark.parametrize('chunks',[(1, 1, 1, 1, 1, 1), (1, 2, 3), (3, 3)])
def test_float32_cpu_codec_matches_original_causal_decoder_and_resets(chunks):
    import mlx.core as mx
    import torch
    from mlx_audio.tts.models.qwen3_tts.config import Qwen3TTSTokenizerDecoderConfig
    from mlx_audio.tts.models.qwen3_tts.speech_tokenizer import Qwen3TTSSpeechTokenizerDecoder
    from voicedock.breeze_cpu_codec import CPUCodec
    from voicedock.qwen_codec import repair_streaming_upsamples
    torch.set_num_threads(1)
    mx.random.seed(27191)
    config = Qwen3TTSTokenizerDecoderConfig(latent_dim=16, codebook_dim=16,
        codebook_size=32, decoder_dim=64, hidden_size=16, intermediate_size=32,
        head_dim=8, num_attention_heads=2, num_key_value_heads=1, num_hidden_layers=1,
        upsample_rates=[2, 2], upsampling_ratios=[2, 2])
    raw = Qwen3TTSSpeechTokenizerDecoder(config)
    repair_streaming_upsamples(raw)
    mx.eval(raw.parameters())
    codec = CPUCodec(raw)
    codes = np.random.default_rng(27191).integers(0, 32, size=(1, 16, 6))
    expected, actual, offset = [], [], 0
    for count in chunks:
        packet = codes[:, :, offset:offset+count]
        wave = raw.streaming_step(mx.array(packet, mx.int32))
        mx.eval(wave)
        expected.append(np.asarray(wave).copy())
        actual.append(codec(packet))
        offset += count
    np.testing.assert_allclose(np.concatenate(actual, axis=-1),
        np.concatenate(expected, axis=-1), rtol=2e-4, atol=2e-5)
    codec.reset()
    replay = codec(codes[:, :, :chunks[0]])
    np.testing.assert_array_equal(replay, actual[0])
    fork = codec.fork()
    assert fork.layers[0].conv.weight is codec.layers[0].conv.weight
    expected = fork(codes[:, :, :chunks[0]])
    np.testing.assert_array_equal(expected, actual[0])
    fork(codes[:, :, chunks[0]:chunks[0]+1])
    codec.reset()
    np.testing.assert_array_equal(codec(codes[:, :, :chunks[0]]), actual[0])


def test_future_sentence_is_bounded_and_never_precedes_current_audio():
    from voicedock.breeze_pair import _OrderedOutput
    output = []
    ordered = _OrderedOutput(lambda lane, audio, rate: output.append((lane, audio.tolist())), threading.Event(), 4)
    ordered.feed(1, np.array([2, 3], np.float32))
    ordered.feed(0, np.array([1], np.float32))
    assert output == [(0, [1.])]
    ordered.advance()
    ordered.feed(1, np.array([4], np.float32))
    assert output == [(0, [1.]), (1, [2., 3.]), (1, [4.])]
    assert ordered.held_samples == 0
    limited = _OrderedOutput(lambda *_: None, threading.Event(), 1)
    with pytest.raises(RuntimeError, match='audio budget'):
        limited.feed(1, np.zeros(2, np.float32))


def test_cancel_discards_lookahead_instead_of_emitting_it_on_advance():
    from voicedock.breeze_pair import _OrderedOutput
    output, cancelled = [], threading.Event()
    ordered = _OrderedOutput(lambda *values: output.append(values), cancelled, 10)
    ordered.feed(1, np.ones(3, np.float32))
    cancelled.set()
    ordered.advance()
    ordered.feed(0, np.ones(1, np.float32))
    assert output == [] and ordered.held_samples == 0
