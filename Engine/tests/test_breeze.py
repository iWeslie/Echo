import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from fastapi.testclient import TestClient
from voicedock.breeze_options import DEFAULTS, REVISION, instruction, text, validate
from voicedock.tts import SpeechSplitter


@pytest.mark.parametrize('options', [
    {'temperature': float('nan')}, {'cfg_scale': float('inf')}, {'top_k': 1.5},
    {'seed': True}, {'chunk_ms': 0}, {'max_audio_seconds': 121}, {'use_adapter': 1},
    {'mode': 'other'}, {'emotion': 'other'}, {'unknown': 1},
    {'mode': 'design', 'voice_description': '  '}, {'instruction': 'x'*1001},
])
def test_invalid_controls_fail_before_loading_a_model(options):
    with pytest.raises(ValueError):
        validate(options)


def test_clone_cannot_accidentally_become_voice_design():
    assert instruction({'mode': 'clone', 'emotion': 'happy', 'instruction': 'another speaker'}) == ''
    assert instruction({'mode': 'direction', 'emotion': 'reference'}) == ''
    assert '同一说话人' in instruction({'mode': 'direction', 'emotion': 'happy'})
    assert '新声音' in instruction({'mode': 'design', 'voice_description': '新声音'})
    assert '同一说话人' not in instruction({'mode': 'design'})


def test_readout_cues_preserve_visible_words_and_native_events():
    from voicedock.breeze_options import model_text
    value = '(sigh) 现在先生成草稿，再继续修改。'
    assert text(value) == value
    assert model_text(value) == '(sigh) 现在先\u2060生成草稿，再继续修改。'
    assert model_text('张先生成功了。') == '张先生成功了。'


def test_native_vocal_events_survive_every_network_packet_boundary():
    value = '(sigh) Please wait. [笑] 太好了！(clears throat) 继续。'
    expected = SpeechSplitter(normalizer=text).feed(value, final=True)
    for split in range(len(value)+1):
        stream = SpeechSplitter(normalizer=text)
        actual = stream.feed(value[:split])+stream.feed(value[split:], final=True)
        assert actual == expected
    assert '(sigh)' in ''.join(expected) and '(clears throat)' in ''.join(expected)
    assert '[笑]' in ''.join(expected)
    assert 'sigh' in text('(sigh) 你好。')
    assert '（' not in text('构建13（已解锁）。')
    assert SpeechSplitter().feed('(sigh) 你好。', final=True) != expected


@pytest.fixture
def breeze_api(monkeypatch, tmp_path):
    from voicedock import server
    monkeypatch.setattr(server.models, 'active_tts', 'tts-breeze')
    config = {**server.CONFIG, 'tts_model': 'tts-breeze', 'breeze': dict(DEFAULTS)}
    monkeypatch.setattr(server, 'CONFIG', config)
    monkeypatch.setattr(server, 'CONFIG_PATH', tmp_path/'settings.json')
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    return server, TestClient(server.app, headers={'Authorization': 'Bearer '+server.TOKEN})


def test_model_and_controls_persist_without_changing_recognition(breeze_api):
    server, client = breeze_api
    before = server.CONFIG['asr_model']
    controls = validate({'emotion': 'gentle', 'cfg_scale': 2.5})
    response = client.post('/v1/config', json={'tts_model': 'tts-breeze', 'breeze': controls})
    assert response.status_code == 200
    assert json.loads(server.CONFIG_PATH.read_text())['breeze'] == controls
    assert client.get('/v1/config').json()['asr_model'] == before
    before = server.CONFIG_PATH.read_bytes()
    assert client.post('/v1/config', json={'breeze': {'seed': -1}}).status_code == 400
    assert server.CONFIG_PATH.read_bytes() == before


def test_voice_design_streams_without_a_reference_voice(breeze_api, monkeypatch):
    server, client = breeze_api
    calls = []
    def synthesize(words, reference, transcript, output, cancelled, speed, options):
        calls.append((words, reference, transcript, options))
        output(np.full(4800, .02, dtype=np.float32), 24000)
        return {'policy': 'test-breeze'}
    monkeypatch.setattr(server.models, 'synthesize', synthesize)
    with client.websocket_connect('/v1/tts/stream') as socket:
        socket.send_json({'type': 'start', 'breeze': {'mode': 'design', 'emotion': 'happy'}})
        socket.send_json({'type': 'text', 'delta': '(sigh) Hello.'})
        socket.send_json({'type': 'end'})
        chunks, done = 0, None
        for _ in range(30):
            packet = socket.receive()
            if packet.get('bytes'):
                chunks += 1
            elif packet.get('text'):
                event = json.loads(packet['text'])
                assert event['type'] != 'error', event
                if event['type'] == 'done':
                    done = event
                    break
        assert done is not None and chunks > 0
    assert calls[0][0] == '(sigh) Hello.'
    assert calls[0][1:3] == (None, '')
    assert calls[0][3]['emotion'] == 'happy'


def test_clone_still_requires_real_reference_and_bad_options_emit_no_audio(breeze_api, monkeypatch):
    server, client = breeze_api
    calls = []
    monkeypatch.setattr(server.models, 'synthesize', lambda *args: calls.append(args))
    for payload in ({'breeze': {'mode': 'clone'}, 'voice_id': 'missing'}, {'breeze': {'cfg_scale': 6}}):
        with client.websocket_connect('/v1/tts/stream') as socket:
            socket.send_json({'type': 'start', **payload})
            assert socket.receive_json()['type'] == 'error'
    assert not calls


def test_qwen_does_not_receive_breeze_controls(breeze_api, monkeypatch):
    server, _ = breeze_api
    monkeypatch.setattr(server.models, 'active_tts', 'tts-quality')
    assert server._speech_options({'breeze': {'mode': 'design'}}) is None
    assert server._speech_splitter().feed('(sigh) 你好。', final=True) == ['sigh， 你好。']


def test_training_reservation_prevents_competing_models_and_speech(breeze_api, monkeypatch):
    server, client = breeze_api
    monkeypatch.setattr(server.studio, 'JOBS', {'training': dict(kind='breeze-training', state='running')})
    assert client.post('/v1/models/tts-breeze/load', json={}).status_code == 409
    assert client.post('/v1/config', json={'tts_model': 'tts-quality'}).status_code == 409
    result = client.post('/v1/tts/prepare', json={'voice_id': 'anything'}).json()
    assert result['deferred'] and result['reason'] == 'background_training'
    with client.websocket_connect('/v1/tts/stream') as socket:
        socket.send_json({'type': 'start', 'breeze': {'mode': 'design'}})
        assert socket.receive_json()['type'] == 'error'


def test_model_identity_changes_only_after_serial_preparation_drains(breeze_api, monkeypatch):
    import asyncio
    import threading
    server, _ = breeze_api
    monkeypatch.setattr(server, '_TTS_WARM_CANCELLED', threading.Event())
    async def run():
        queued, drained = asyncio.Event(), asyncio.Event()
        async def compute(function, *arguments):
            queued.set()
            await drained.wait()
            return function(*arguments)
        monkeypatch.setattr(server, 'compute', compute)
        task = asyncio.create_task(server.configure({'tts_model': 'tts-quality'}))
        await queued.wait()
        assert server._TTS_WARM_CANCELLED.is_set()
        assert server.models.active_tts == 'tts-breeze'
        assert server.CONFIG['tts_model'] == 'tts-breeze'
        drained.set()
        result = await task
        assert result['tts_model'] == server.models.active_tts == 'tts-quality'
    asyncio.run(run())


def test_training_is_reserved_before_async_model_release(breeze_api, monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from voicedock import breeze_training
    server, _ = breeze_api
    monkeypatch.setattr(server.studio, 'JOBS', {})
    monkeypatch.setattr(server.store, 'voice', lambda vid: {'id': vid})
    monkeypatch.setattr(server.models, 'catalog', lambda: [dict(id='tts-breeze', state='installed')])
    monkeypatch.setattr(server.models, 'loaded', {'tts-breeze': object()})
    monkeypatch.setattr(breeze_training, 'run_job', lambda vid, epochs, jid: server.studio.JOBS[jid].update(state='done'))
    async def run():
        released, proceed = asyncio.Event(), asyncio.Event()
        async def compute(*args):
            released.set()
            await proceed.wait()
        monkeypatch.setattr(server, 'compute', compute)
        first = await server.train_breeze_voice('voice', {})
        await asyncio.wait_for(released.wait(), 1)
        with pytest.raises(HTTPException) as failure:
            await server.train_breeze_voice('voice', {})
        assert failure.value.status_code == 409
        assert len(server.studio.JOBS) == 1
        proceed.set()
        for _ in range(100):
            if first['state'] == 'done':
                break
            await asyncio.sleep(.01)
        assert first['state'] == 'done'
    asyncio.run(run())


def test_breeze_model_is_pinned_and_has_a_complete_download_manifest():
    from voicedock.models import Models
    from voicedock.downloads import manifest
    entry = Models().entry('tts-breeze')
    saved = manifest('tts-breeze')
    assert entry['revision'] == REVISION == saved['revision']
    assert saved['files']['model.safetensors']['size'] > 3_000_000_000
    assert saved['files']['audio_tokenizer/model.safetensors']['size'] > 600_000_000
    assert {'clone', 'direction', 'design', 'vocal_events', 'streaming'} <= set(entry['capabilities'])


@pytest.mark.parametrize('quantized', [False, True])
def test_cached_depth_retains_all_codebooks_and_matches_full_greedy_model(tmp_path, quantized):
    import mlx.core as mx
    import mlx.nn as nn
    from mlx_audio.tts.models.breeze_tts.breeze_tts import _DepthDecoder
    from mlx_audio.tts.models.breeze_tts.config import ModelConfig
    from voicedock.breeze_stream import BreezeStream
    config = ModelConfig(hidden_size=64, audio_embed_size=64, num_codebooks=16, vocab_size=67,
        depth_decoder_config=dict(vocab_size=67, num_codebooks=16, audio_embed_size=64,
                                  backbone_hidden_size=64, hidden_size=32, intermediate_size=64,
                                  num_attention_heads=2, num_key_value_heads=1, head_dim=16,
                                  num_hidden_layers=2, max_position_embeddings=33))
    depth = _DepthDecoder(config)
    if quantized:
        from mlx_lm.tuner.lora import LoRALinear
        depth.set_dtype(mx.bfloat16)
        nn.quantize(depth, group_size=32, bits=8, mode='mxfp8')
        for name in ('q_proj', 'v_proj'):
            attention = depth.model.layers[-1].self_attn
            wrapper = LoRALinear.from_base(getattr(attention, name), r=2, scale=2, dropout=0)
            wrapper.lora_b = mx.random.normal(wrapper.lora_b.shape)*.01
            setattr(attention, name, wrapper)
    class Tiny:
        depth_decoder = depth
        vocab_size = 67
        config = SimpleNamespace(codec_vocab_size=64)
        def _mask_reserved_codec_logits(self, logits):
            return logits.at[..., 64:67].add(-mx.inf)
    model = Tiny()
    runtime = BreezeStream(model, tmp_path, REVISION)
    options = validate({'temperature': 0})
    hidden = mx.ones((1, 64))*.02
    if quantized:
        hidden = hidden.astype(mx.bfloat16)
    expected = [1]
    for _ in range(15):
        tokens = mx.array([[0, *expected]], dtype=mx.int32)
        logits = model._mask_reserved_codec_logits(depth.next_logits(tokens, hidden))
        expected.append(int(mx.argmax(logits[..., :67], axis=-1).item()))
    actual, _ = runtime._depth_frame(1, hidden, None, options, mx.random.key(42))
    assert actual.tolist() == expected
    assert len(expected) == 16
    runtime.compiled_depth = None


def test_breeze_adapter_is_never_read_when_disabled(tmp_path):
    from voicedock.breeze_lora import configuration
    reference = tmp_path/'not-a-voice.wav'
    reference.write_bytes(b'reference')
    assert configuration(reference, 'reference', enabled=False) is None


def test_real_training_loss_supervises_last_codebook_and_has_finite_lora_gradients():
    import mlx.core as mx
    import mlx.nn as nn
    from mlx.utils import tree_flatten
    from mlx_lm.tuner.lora import LoRALinear
    from mlx_audio.tts.models.breeze_tts.breeze_tts import _Backbone, _DepthDecoder
    from mlx_audio.tts.models.breeze_tts.config import ModelConfig
    from voicedock.breeze_training import acoustic_loss
    config = ModelConfig(hidden_size=64, intermediate_size=128, num_hidden_layers=2,
        num_attention_heads=4, num_key_value_heads=2, head_dim=16, audio_embed_size=64,
        num_codebooks=16, vocab_size=67,
        depth_decoder_config=dict(vocab_size=67, num_codebooks=16, audio_embed_size=64,
            backbone_hidden_size=64, hidden_size=32, intermediate_size=64,
            num_attention_heads=2, num_key_value_heads=1, head_dim=16, num_hidden_layers=2))
    class Small(nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone_model = _Backbone(config)
            self.depth_decoder = _DepthDecoder(config)
            self.lm_head = nn.Linear(64, 68, bias=False)
            self.vocab_size = 67
    model = Small()
    model.freeze()
    parent = model.backbone_model.layers[-1].self_attn
    parent.q_proj = LoRALinear.from_base(parent.q_proj, r=2, scale=2, dropout=0)
    parent.q_proj.linear.freeze()
    prompt = mx.random.normal((1, 4, 64))*.1
    codes = mx.random.randint(1, 63, (1, 3, 16))
    value, grads = nn.value_and_grad(model, lambda data: acoustic_loss(model, data))((prompt, codes))
    mx.eval(value, grads)
    assert np.isfinite(float(value))
    assert all(np.all(np.isfinite(np.asarray(grad))) for _, grad in tree_flatten(grads))
    assert any(np.any(np.asarray(grad) != 0) for _, grad in tree_flatten(grads))
    changed = codes.at[:, :, 15].add(1)
    assert abs(float(acoustic_loss(model, (prompt, changed)))-float(value)) > 1e-6
    with pytest.raises(ValueError, match='16'):
        acoustic_loss(model, (prompt, codes[:, :, :1]))


def test_foreign_training_candidate_cannot_replace_voice(breeze_api, tmp_path):
    from voicedock import store
    from voicedock.breeze_training import install, write_json
    voice = dict(id='voice_breeze_install', name='voice', source={},
                 references=[dict(audio='ref/calm.wav', text='reference')])
    folder = store.ROOT/'voices'/voice['id']/'ref'
    folder.mkdir(parents=True)
    (folder/'calm.wav').write_bytes(b'original')
    store.save_voice(voice)
    (tmp_path/'adapter.safetensors').write_bytes(b'candidate')
    write_json(tmp_path/'manifest.json', dict(model='tts-quality', voice_id=voice['id'],
        validation_improved=True, reference_unchanged=True, frozen_bases_unchanged=True))
    before = store.voice(voice['id'])
    with pytest.raises(ValueError, match='验证'):
        install(voice['id'], tmp_path)
    assert store.voice(voice['id']) == before
