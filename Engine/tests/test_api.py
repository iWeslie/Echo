import json
import zipfile
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from jsonschema import validate
from echo.server import app, TOKEN
from echo import store, studio

client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
schema = json.loads(
    (Path(__file__).parents[2] / "Contracts/event.schema.json").read_text()
)


def test_all_http_requires_token():
    assert TestClient(app).get("/v1/health").status_code == 401
    assert client.get("/v1/health").json()["status"] == "ok"


def test_project_and_clip_persist_and_validate_trim():
    p = client.post("/v1/projects", json={"name": "Test project"}).json()
    assert p["id"] in [r["id"] for r in client.get("/v1/projects").json()]
    with store.project_db(p["id"]) as db:
        db.execute(
            "INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES(?,?,?,?,?,?)",
            ("test_clip", "test_media", 1000, 6000, "真实的参考文字", 5),
        )
    response = client.patch(
        "/v1/clips/test_clip",
        json={"project_id": p["id"], "status": "accepted", "start_ms": 7000},
    )
    assert response.status_code == 400
    response = client.patch(
        "/v1/clips/test_clip", json={"project_id": p["id"], "status": "accepted"}
    )
    assert response.status_code == 200 and response.json()["status"] == "accepted"


def test_asr_silence_contract_and_pcm_validation():
    with client.websocket_connect("/v1/asr/stream") as ws:
        ws.send_json({"type": "start", "sample_rate": 16000, "format": "pcm_s16le"})
        event = ws.receive_json()
        validate(event, schema)
        ws.send_bytes(b"\0" * 3200)
        ws.send_json({"type": "stop"})
        event = ws.receive_json()
        validate(event, schema)
        assert event["type"] == "final" and event["text"] == ""
    with client.websocket_connect("/v1/asr/stream") as ws:
        ws.send_json({"type": "start", "sample_rate": 44100})
        event = ws.receive_json()
        validate(event, schema)
        assert event["type"] == "error"


def test_missing_voice_errors_without_fake_audio():
    with client.websocket_connect("/v1/tts/stream") as ws:
        ws.send_json({"type": "start", "voice_id": "does-not-exist"})
        event = ws.receive_json()
        validate(event, schema)
        assert event["type"] == "error"


def test_voice_preparation_has_no_audio_and_defers_to_foreground_speech(monkeypatch):
    from echo import server, memory_usage
    from echo.models import models
    voice = dict(id="voice_prepare", name="Prepare", references=[dict(audio="ref.wav", text="参考声音")])
    store.save_voice(voice)
    calls = []
    def prepare(path, text, **kwargs):
        calls.append((path, text))
        return dict(prepared=True, prepare_ms=24)
    monkeypatch.setattr(models, "prepare_tts", prepare)
    monkeypatch.setattr(memory_usage, "available_memory_mb", lambda: 12000)
    monkeypatch.setattr(memory_usage, "system_memory_pressure_level", lambda: 1)
    monkeypatch.setattr(server.INTERACTIVE, "is_set", lambda: False)
    response = client.post("/v1/tts/prepare", json=dict(voice_id=voice["id"]))
    assert response.json()["prepared"] and response.json()["prepare_ms"] == 24
    assert len(calls) == 1 and calls[0][1] == "参考声音"
    monkeypatch.setattr(server.INTERACTIVE, "is_set", lambda: True)
    assert client.post("/v1/tts/prepare", json=dict(voice_id=voice["id"])).json() == dict(prepared=False, deferred=True)
    assert len(calls) == 1


@pytest.mark.parametrize('pressure,headroom,expected', [
    (1, 12000, []),
    (1, 8640, ['llm-local', 'aligner', 'overlap']),
    (1, 3000, ['llm-local', 'aligner', 'overlap', 'asr-standard']),
    (2, 16000, ['llm-local', 'aligner', 'overlap']),
    (4, 16000, ['llm-local', 'aligner', 'overlap', 'asr-standard']),
])
def test_standalone_tts_releases_only_competing_models_when_memory_is_tight(
    monkeypatch, pressure, headroom, expected
):
    import asyncio
    from echo import server, memory_usage

    loaded = {mid: object() for mid in
              ['asr-standard', 'tts-standard', 'vad', 'llm-local', 'aligner', 'overlap']}
    recognition = loaded['asr-standard']
    monkeypatch.setattr(server.models, 'active_tts', 'tts-standard')
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: headroom)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: pressure)

    def unload(mid):
        loaded.pop(mid)

    async def compute(function, *args):
        return function(*args)

    monkeypatch.setattr(server.models, 'unload', unload)
    monkeypatch.setattr(server, 'compute', compute)
    released = asyncio.run(server._release_competing_models_for_tts())

    assert released == expected
    assert 'tts-standard' in loaded and 'vad' in loaded
    assert ('asr-standard' in loaded) is ('asr-standard' not in expected)
    if 'asr-standard' in loaded:
        assert loaded['asr-standard'] is recognition, 'Preserve warm decoder/kernel identity'
    assert ('llm-local' in loaded) is (not expected)


@pytest.mark.parametrize('resident,headroom,pressure,retained', [
    (True, 4096, 1, True),
    (True, 4095, 1, False),
    (False, 7000, 1, True),
    (False, 6000, 1, False),
    (True, 4096, 2, True),
    (True, 4095, 2, False),
    (False, 7000, 2, True),
    (False, 6000, 2, False),
    (True, None, 2, False),
    (True, 7000, None, False),
    (True, 7000, 4, False),
])
def test_breeze_retains_warm_recognition_only_when_measured_budget_covers_it(
    monkeypatch, resident, headroom, pressure, retained
):
    import asyncio
    from echo import server, memory_usage
    recognition = object()
    loaded = {'asr-standard': recognition, 'vad': object()}
    if resident:
        loaded['tts-breeze'] = object()
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(server.models, 'active_tts', 'tts-breeze')
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: headroom)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: pressure)
    async def compute(function, *args):
        return function(*args)
    monkeypatch.setattr(server, 'compute', compute)
    monkeypatch.setattr(server.models, 'unload', lambda mid: loaded.pop(mid))
    asyncio.run(server._release_competing_models_for_tts())
    assert ('asr-standard' in loaded) is retained
    if retained:
        assert loaded['asr-standard'] is recognition
    assert 'vad' in loaded


def test_tts_rechecks_actual_headroom_after_optional_chat_is_released(monkeypatch):
    import asyncio
    from echo import server, memory_usage
    recognition = object()
    loaded = {'asr-standard': recognition, 'tts-breeze': object(), 'llm-local': object()}
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(server.models, 'active_tts', 'tts-breeze')
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 3000 if 'llm-local' in loaded else 5500)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 1)
    async def compute(function, *args):
        return function(*args)
    monkeypatch.setattr(server, 'compute', compute)
    monkeypatch.setattr(server.models, 'unload', lambda mid: loaded.pop(mid))
    assert asyncio.run(server._release_competing_models_for_tts()) == ['llm-local']
    assert loaded['asr-standard'] is recognition


def test_tts_withdraws_asr_admission_if_pressure_becomes_critical_after_optional_release(monkeypatch):
    import asyncio
    from echo import server, memory_usage
    loaded={'asr-standard':object(),'tts-breeze':object(),'llm-local':object()}
    readings=iter((2,4))
    monkeypatch.setattr(server.models,'loaded',loaded)
    monkeypatch.setattr(server.models,'active_tts','tts-breeze')
    monkeypatch.setattr(memory_usage,'available_memory_mb',lambda:8000)
    monkeypatch.setattr(memory_usage,'system_memory_pressure_level',lambda:next(readings))
    async def compute(function,*args):return function(*args)
    monkeypatch.setattr(server,'compute',compute)
    monkeypatch.setattr(server.models,'unload',lambda mid:loaded.pop(mid))
    assert asyncio.run(server._release_competing_models_for_tts())==['llm-local','asr-standard']
    assert set(loaded)=={'tts-breeze'}


def test_preview_plans_complete_spoken_phrases_without_synthesizing(monkeypatch):
    from echo import server, memory_usage
    voice = dict(id="voice_preview", references=[dict(audio="ref.wav", text="参考声音")])
    store.save_voice(voice)
    calls = []
    def prepare(path, text, *, prompts, cancelled):
        calls.append((prompts, cancelled))
        return dict(prepared=True, prepared_prompts=len(prompts))
    monkeypatch.setattr(server.models, "prepare_tts", prepare)
    monkeypatch.setattr(server.models, "synthesize", lambda *a, **kw: pytest.fail('Preparation must not generate audio'))
    monkeypatch.setattr(memory_usage, "available_memory_mb", lambda: 12000)
    monkeypatch.setattr(memory_usage, "system_memory_pressure_level", lambda: 1)
    monkeypatch.setattr(server.INTERACTIVE, "is_set", lambda: False)
    monkeypatch.setattr(server, "_resident_tts_call",
                        lambda function, arguments, loop, **keywords: function(*arguments, **keywords))
    response = client.post('/v1/tts/prepare', json=dict(
        voice_id=voice['id'], preview_text='第一句。第二句。'))
    assert response.status_code == 200 and response.json()['prepared_prompts'] == 2
    assert calls == [(['第一句。', '第二句。'], server._TTS_WARM_GATE)]
    assert client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'], preview_text='字'*4001)).status_code == 400
    assert client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'], preview_text=42)).status_code == 400



@pytest.mark.parametrize("pressure,headroom,prepared", [
    (1, 4095, False), (1, 4096, True), (2, 5119, False),
    (2, 5120, True), (2, None, False), (4, 24000, False),
])
def test_voice_warmup_respects_real_headroom_under_memory_pressure(monkeypatch, pressure, headroom, prepared):
    from echo import server, memory_usage
    voice = dict(id="voice_headroom", name="Headroom", references=[dict(audio="ref.wav", text="参考声音")])
    store.save_voice(voice)
    calls = []
    def prepare(*args, **kwargs):
        calls.append(True)
        return dict(prepared=True)
    monkeypatch.setattr(server.models, "prepare_tts", prepare)
    monkeypatch.setattr(server.models, "loaded", {})
    monkeypatch.setattr(memory_usage, "available_memory_mb", lambda: headroom)
    monkeypatch.setattr(memory_usage, "system_memory_pressure_level", lambda: pressure)
    monkeypatch.setattr(server.INTERACTIVE, "is_set", lambda: False)
    response = client.post("/v1/tts/prepare", json=dict(voice_id=voice["id"]))
    assert response.status_code == 200 and response.json()["prepared"] is prepared
    assert bool(calls) is prepared


def test_pair_preview_warms_shapes_without_sampling_target_audio(monkeypatch):
    from echo import server, memory_usage
    store.save_voice(dict(id='pair_preview', references=[dict(audio='ref.wav', text='参考')]))
    calls = []
    monkeypatch.setattr(server.models, 'prepare_tts', lambda *a, **kw: dict(prepared=True))
    def prepare(path, ref_text, texts, cancelled):
        calls.append(texts)
        return dict(prepared=True)
    monkeypatch.setattr(server.models, 'prepare_tts_pair', prepare)
    monkeypatch.setattr(server.models, 'synthesize_pair', lambda *_: pytest.fail('No target audio during preparation'))
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 12000)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 1)
    monkeypatch.setattr(server, '_resident_tts_call', lambda f,a,loop,**kw: f(*a,**kw))
    response = client.post('/v1/tts/prepare', json=dict(voice_id='pair_preview', paired=True,
        preview_text='第一句。第二句。第三句。第四句。第五句。'))
    assert response.status_code == 200
    assert response.json()['prepared_pairs'] == 2
    assert calls == [['第四句。', '第五句。'], ['第二句。', '第三句。']]


@pytest.mark.parametrize('headroom,expected', [(2047, False), (2048, True)])
def test_resident_voice_can_prepare_bounded_text_under_warning(monkeypatch, headroom, expected):
    from echo import server, memory_usage
    voice = dict(id='voice_resident', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    monkeypatch.setattr(server.models, 'loaded', {server.models.active_tts: object()})
    monkeypatch.setattr(server.models, 'prepare_tts', lambda *a, **kw: dict(prepared=True))
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: headroom)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 2)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    assert client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'])).json()['prepared'] is expected


def test_optional_correction_yields_before_warmup_admission(monkeypatch):
    from echo import server, memory_usage
    voice = dict(id='voice_yield_first', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    released = []
    async def close(): released.append(True)
    monkeypatch.setattr(server.correction_worker, 'close', close)
    monkeypatch.setattr(server.models, 'loaded', {})
    monkeypatch.setattr(server.models, 'prepare_tts', lambda *a, **kw: dict(prepared=True))
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 6000 if released else 3000)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 2)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    assert client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'])).json()['prepared']
    assert released == [True]


def test_preparation_ready_time_includes_yielding_background_worker(monkeypatch):
    import asyncio
    from echo import server, memory_usage
    voice = dict(id='voice_total_ready', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    async def close(): await asyncio.sleep(.03)
    monkeypatch.setattr(server.correction_worker, 'close', close)
    monkeypatch.setattr(server.models, 'prepare_tts', lambda *a, **kw: dict(prepared=True, prepare_ms=1))
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 12000)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 1)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    result = client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'])).json()
    assert result['prepare_ms'] == 1 and result['ready_ms'] >= 30


@pytest.mark.parametrize('level,headroom,leased,active,kept', [
    ('warning', 3000, True, 0, True), ('warning', 2047, True, 0, False),
    ('warning', 3000, False, 0, False), ('critical', 10000, True, 0, False),
    ('warning', 3000, False, 1, True), ('warning', 2047, False, 1, False),
    ('critical', 10000, False, 1, False),
])
def test_pressure_preserves_short_voice_lease_but_critical_always_wins(monkeypatch, level, headroom, leased, active, kept):
    import time, threading
    from echo import server, memory_usage
    loaded = {mid: object() for mid in ['asr-standard', 'vad', 'tts-quality', 'aligner']}
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(server.models, 'active_tts', 'tts-quality')
    monkeypatch.setattr(server.models, 'unload', lambda mid: loaded.pop(mid))
    monkeypatch.setattr(server, '_TTS_WARM_UNTIL', time.monotonic() + (45 if leased else -1))
    monkeypatch.setattr(server, '_TTS_ACTIVE', active)
    monkeypatch.setattr(server, '_TTS_WARM_CANCELLED', threading.Event())
    monkeypatch.setattr(server.correction_worker, 'memory_pressure', False)
    monkeypatch.setattr(server.correction_worker, 'healthy_decodes', 0)
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: headroom)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    result = client.post('/v1/system/memory-pressure', json=dict(level=level))
    assert result.status_code == 200
    assert ('tts-quality' in loaded) is kept
    assert 'asr-standard' in loaded and 'vad' in loaded and 'aligner' not in loaded
    assert server._TTS_WARM_GATE.is_set() is (level == 'critical')


def test_active_voice_lease_counts_overlapping_work_and_releases_after_cancellation(monkeypatch):
    import asyncio
    from echo import server
    monkeypatch.setattr(server, '_TTS_ACTIVE', 0)
    monkeypatch.setattr(server, '_TTS_WARM_UNTIL', 0)
    async def check():
        async with server._active_tts_lease():
            assert server._TTS_ACTIVE == 1
            try:
                async with server._active_tts_lease():
                    assert server._TTS_ACTIVE == 2
                    raise asyncio.CancelledError()
            except asyncio.CancelledError:
                pass
            assert server._TTS_ACTIVE == 1
        assert server._TTS_ACTIVE == 0
        assert 44 < server._TTS_WARM_UNTIL-server.time.monotonic() <= 45
    asyncio.run(check())


@pytest.mark.parametrize('active', [0, 1])
def test_critical_releases_tts_even_when_the_shared_interactive_flag_is_set(monkeypatch, active):
    import threading
    from echo import server, memory_usage
    loaded = {mid: object() for mid in ['asr-standard', 'vad', 'tts-quality']}
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(server.models, 'active_tts', 'tts-quality')
    monkeypatch.setattr(server.models, 'unload', lambda mid: loaded.pop(mid))
    monkeypatch.setattr(server, '_TTS_ACTIVE', active)
    monkeypatch.setattr(server, '_TTS_WARM_CANCELLED', threading.Event())
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: True)
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 12000)
    monkeypatch.setattr(server.correction_worker, 'memory_pressure', False)
    result = client.post('/v1/system/memory-pressure', json=dict(level='critical'))
    assert result.status_code == 200 and result.json()['released'] == ['tts-quality']
    assert 'asr-standard' in loaded and 'vad' in loaded


def test_unknown_pressure_cannot_clear_critical_preparation_stop(monkeypatch):
    import threading
    from echo import server, memory_usage
    stopped = threading.Event(); stopped.set()
    monkeypatch.setattr(server, '_TTS_WARM_CANCELLED', stopped)
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 12000)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: None)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    monkeypatch.setattr(server.models, 'prepare_tts', lambda *a, **kw: pytest.fail('Unknown is not recovery'))
    assert client.post('/v1/tts/prepare', json=dict(voice_id='unused')).json() == dict(prepared=False, deferred=True)
    assert stopped.is_set()


def test_critical_during_warm_load_releases_model_missed_by_initial_snapshot(monkeypatch):
    import threading
    from echo import server, memory_usage
    voice = dict(id='voice_critical_race', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    stopped = threading.Event(); loaded = {}
    def prepare(*args, **kwargs):
        loaded[server.models.active_tts] = object()
        stopped.set()
        return dict(prepared=False, deferred=True)
    monkeypatch.setattr(server, '_TTS_WARM_CANCELLED', stopped)
    monkeypatch.setattr(server.models, 'loaded', loaded)
    monkeypatch.setattr(server.models, 'prepare_tts', prepare)
    monkeypatch.setattr(server.models, 'unload', lambda mid: loaded.pop(mid))
    monkeypatch.setattr(memory_usage, 'available_memory_mb', lambda: 12000)
    monkeypatch.setattr(memory_usage, 'system_memory_pressure_level', lambda: 1)
    monkeypatch.setattr(server.INTERACTIVE, 'is_set', lambda: False)
    result = client.post('/v1/tts/prepare', json=dict(voice_id=voice['id'])).json()
    assert result['released_after_critical'] and not result['prepared'] and not loaded


def test_multiple_tts_sentences_do_not_cancel_after_first(monkeypatch):
    from echo import server
    from echo.models import models

    voice = dict(
        id="voice_test",
        name="Test",
        references=[dict(audio="ref.wav", text="测试参考")],
    )
    store.save_voice(voice)

    def generate(text, reference, ref_text, output, cancelled, speed):
        output(np.zeros(2400, dtype=np.float32), 24000)

    async def no_memory_release():
        return []

    monkeypatch.setattr(models, "synthesize", generate)
    monkeypatch.setattr(server, "_release_competing_models_for_tts", no_memory_release)
    monkeypatch.setattr(server, "_resident_tts_call",
                        lambda function, arguments, loop, **keywords: function(*arguments, **keywords))
    with client.websocket_connect("/v1/tts/stream") as ws:
        ws.send_json(dict(type="start", voice_id="voice_test"))
        ws.send_json(dict(type="text", delta="今天我们一起工作。明天我们继续努力。"))
        ws.send_json(dict(type="end"))
        segments = []
        binary = 0
        while True:
            message = ws.receive()
            if "bytes" in message:
                binary += len(message["bytes"])
            else:
                event = json.loads(message["text"])
                validate(event, schema)
                if event["type"] == "segment":
                    segments.append(event["text"])
                if event["type"] == "done":
                    break
        assert segments == ["今天我们一起工作。", "明天我们继续努力。"]
        assert binary == 10560  # Existing 100ms + 100ms quiet, add only missing 20ms.


@pytest.mark.parametrize('final', [True, False])
def test_final_text_announces_sentence_count_before_audio(monkeypatch, final):
    """高级试听 buffers the whole take: one final text gives the total up front."""
    from echo import server
    from echo.models import models
    store.save_voice(dict(id="voice_plan", name="Plan", references=[dict(audio="ref.wav", text="测试参考")]))
    monkeypatch.setattr(models, "synthesize",
                        lambda text, reference, ref_text, output, cancelled, speed: output(np.zeros(2400, dtype=np.float32), 24000))
    async def no_memory_release():
        return []
    monkeypatch.setattr(server, "_release_competing_models_for_tts", no_memory_release)
    monkeypatch.setattr(server, "_resident_tts_call",
                        lambda function, arguments, loop, **keywords: function(*arguments, **keywords))
    with client.websocket_connect("/v1/tts/stream") as ws:
        ws.send_json(dict(type="start", voice_id="voice_plan", paired=False))
        text = "第一句。第二句。第三句。第四句。第五句。第六句。第七句。"
        ws.send_json(dict(type="text", delta=text, final=True) if final else dict(type="text", delta=text))
        ws.send_json(dict(type="end"))
        order, binary = [], 0
        while True:
            message = ws.receive()
            if "bytes" in message:
                binary += len(message["bytes"])
                order.append("pcm")
                continue
            event = json.loads(message["text"])
            validate(event, schema)
            order.append(event["type"])
            if event["type"] == "segment_plan":
                assert event["total"] == 7
            if event["type"] == "done":
                break
        assert order.count("segment") == 7 and binary > 0
        if final:
            assert order.count("segment_plan") == 1
            assert order.index("segment_plan") < order.index("segment") < order.index("pcm")
        else:
            assert "segment_plan" not in order



@pytest.mark.parametrize('paired,speed,unsupported', [(True, 1, False), (False, 1, False), (True, .8, False), (True, 1, True)])
def test_pair_candidate_preserves_events_order_fallback_and_scalar_first(monkeypatch, paired, speed, unsupported):
    from echo import server
    from echo.qwen_pair import PairUnavailable
    voice = dict(id='pair_api_voice', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    calls = []
    def scalar(text, reference, ref_text, output, cancelled, speed):
        calls.append(('scalar', text))
        output(np.full(1200, .1, np.float32), 24000)
        return {}
    def pair(texts, reference, ref_text, output, cancelled):
        calls.append(('pair', list(texts)))
        if unsupported:
            raise PairUnavailable('not prepared')
        output(0, np.full(1200, .2, np.float32), 24000)
        output(1, np.full(1200, .3, np.float32), 24000)
        return dict(lanes=[{}, {}])
    async def release(): return []
    monkeypatch.setattr(server.models, 'synthesize', scalar)
    monkeypatch.setattr(server.models, 'synthesize_pair', pair)
    monkeypatch.setattr(server, '_release_competing_models_for_tts', release)
    monkeypatch.setattr(server, '_resident_tts_call', lambda f,a,loop,**kw: f(*a,**kw))
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json(dict(type='start', voice_id=voice['id'], paired=paired, speed=speed))
        ws.send_json(dict(type='text', delta='第一句。第二句。第三句。'))
        ws.send_json(dict(type='end'))
        segments, sample_counts, current = [], [0, 0, 0], None
        while True:
            message = ws.receive()
            if 'bytes' in message:
                assert current is not None
                sample_counts[current] += len(message['bytes'])//2
            else:
                event = json.loads(message['text']); validate(event, schema)
                assert event['type'] != 'error', event
                if event['type'] == 'segment':
                    current = event['index']; segments.append(event['text'])
                if event['type'] == 'done':
                    assert event['segments'] == 3
                    break
        assert segments == ['第一句。', '第二句。', '第三句。']
        assert sample_counts == [1200, 6480, 6480]
    assert calls[0] == ('scalar', '第一句。')
    assert any(kind=='pair' for kind,_ in calls) is (paired and speed==1)
    assert len([c for c in calls if c[0]=='scalar']) == (3 if unsupported or not paired or speed!=1 else 1)


def test_single_available_sentence_is_not_held_for_lookahead(monkeypatch):
    from echo import server
    store.save_voice(dict(id='pair_first_now', references=[dict(audio='ref.wav', text='参考')]))
    def scalar(text, reference, ref_text, output, cancelled, speed):
        output(np.ones(1920, np.float32)*.1, 24000)
        return {}
    async def release(): return []
    monkeypatch.setattr(server.models, 'synthesize', scalar)
    monkeypatch.setattr(server.models, 'synthesize_pair', lambda *_: pytest.fail('Only one sentence is available'))
    monkeypatch.setattr(server, '_release_competing_models_for_tts', release)
    monkeypatch.setattr(server, '_resident_tts_call', lambda f,a,loop,**kw: f(*a,**kw))
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json(dict(type='start', voice_id='pair_first_now', paired=True))
        ws.send_json(dict(type='text', delta='这句话需要立刻说出来。'))
        # End-of-input and a second sentence have not been sent.
        while True:
            message = ws.receive()
            if 'bytes' in message:
                if not any(message['bytes']):
                    continue  # Observe real speech, not inserted punctuation quiet.
                assert len(message['bytes']) == 3840
                break
            assert json.loads(message['text'])['type'] != 'error'
        # A later isolated sentence must also start without waiting for a mate.
        ws.send_json(dict(type='text', delta='这一句也不能等待下一句。'))
        while True:
            message = ws.receive()
            if 'bytes' in message:
                if not any(message['bytes']):
                    continue
                assert len(message['bytes']) == 3840
                break
            assert json.loads(message['text'])['type'] != 'error'
        ws.send_json(dict(type='end'))
        while ws.receive_json()['type'] != 'done':
            pass


@pytest.mark.parametrize('opening,closing',[('“','”'),('"','"'),('「','」')])
def test_quoted_passage_starts_pcm_before_final_quote_or_input_end(monkeypatch,opening,closing):
    import asyncio
    from echo import server
    store.save_voice(dict(id='quoted_stream_voice',references=[dict(audio='ref.wav',text='参考')]))
    generated=[]
    def synthesize(text,reference,ref_text,output,cancelled,speed):
        generated.append(text);output(np.full(1920,.1,np.float32),24000);return {}
    async def release():return []
    monkeypatch.setattr(server.models,'synthesize',synthesize)
    monkeypatch.setattr(server,'_release_competing_models_for_tts',release)
    monkeypatch.setattr(server,'_resident_tts_call',lambda f,a,loop,**kw:f(*a,**kw))
    async def check():
        class Socket:
            def __init__(self):self.incoming=asyncio.Queue();self.outgoing=asyncio.Queue()
            async def receive_json(self):return await self.incoming.get()
            async def send_json(self,value):await self.outgoing.put(value)
            async def send_bytes(self,value):await self.outgoing.put(value)
        ws=Socket();events=server.Events(ws)
        task=asyncio.create_task(server.tts_session(ws,events,dict(type='start',voice_id='quoted_stream_voice')))
        try:
            await ws.incoming.put(dict(type='text',delta=f'他说：{opening}第一句话。第二句还没结束'))
            while True:
                event=await asyncio.wait_for(ws.outgoing.get(),2)
                if isinstance(event,bytes) and any(event):break
                if isinstance(event,dict):validate(event,schema)
            assert generated==[f'他说：{opening}第一句话。']
            assert not task.done()
            await ws.incoming.put(dict(type='text',delta='。'+closing))
            await ws.incoming.put(dict(type='end'))
            while True:
                event=await asyncio.wait_for(ws.outgoing.get(),2)
                if isinstance(event,dict) and event['type']=='done':break
            await asyncio.wait_for(task,2)
            assert generated==[f'他说：{opening}第一句话。','第二句还没结束。'+closing]
        finally:
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(check())


def test_invalid_tts_stream_message_reaches_consumer_instead_of_hanging(monkeypatch):
    from echo import server
    store.save_voice(dict(id='tts_invalid_message', references=[dict(audio='ref.wav', text='参考')]))
    async def release(): return []
    monkeypatch.setattr(server, '_release_competing_models_for_tts', release)
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json(dict(type='start', voice_id='tts_invalid_message', paired=True))
        ws.send_json(['not an object'])
        while True:
            event = ws.receive_json()
            if event['type'] == 'error':
                assert 'JSON 对象' in event['message']
                break


def test_tts_failure_terminal_cannot_leave_a_second_drain_waiting_forever(monkeypatch):
    import asyncio
    import threading
    from types import SimpleNamespace
    from echo import server
    store.save_voice(dict(id='tts_failure_terminal', references=[dict(audio='ref.wav', text='参考')]))
    def failure(text, reference, ref_text, output, cancelled, speed):
        output(np.ones(1920, np.float32)*.1, 24000)
        raise ValueError('test model failure')
    async def send(*a, **kw): pass
    monkeypatch.setattr(server.models, 'synthesize', failure)
    monkeypatch.setattr(server, '_resident_tts_call', lambda f,a,loop,**kw: f(*a,**kw))
    async def check():
        events = SimpleNamespace(sid='failed_terminal', send=send, ws=SimpleNamespace(send_bytes=send))
        with pytest.raises(ValueError, match='test model failure'):
            await server.synthesize_segment(events, '失败测试。', 'tts_failure_terminal', 0, threading.Event())
        await asyncio.sleep(0)
        assert not [task for task in asyncio.all_tasks()
                    if task is not asyncio.current_task() and task.get_coro().__qualname__.endswith('.drain')]
    asyncio.run(check())


def test_zip_traversal_rejected(tmp_path):
    archive = tmp_path / "bad.voicepack"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("../escape", "bad")
    with pytest.raises(ValueError, match="无效路径"):
        studio.import_voice(archive)


def test_positive_negative_speaker_scoring():
    same = studio.match_score([1, 0], [[1, 0]], [[0, 1]])
    penalized = studio.match_score([1, 0], [[1, 0]], [[1, 0]])
    other = studio.match_score([0, 1], [[1, 0]])
    assert (
        same == pytest.approx(1)
        and penalized == pytest.approx(0.5)
        and other == pytest.approx(0)
    )


def test_local_configuration_rejects_cloud_credentials():
    result = client.post("/v1/config", json={"claude_key": "private-test-key"})
    assert result.status_code == 400
    result = client.get("/v1/config")
    assert result.json()["deployment"] == "local"
    assert "private-test-key" not in result.text
    assert "claude_key_present" not in result.json()


def test_third_party_ack_required(tmp_path):
    with pytest.raises(ValueError, match="确认"):
        studio.create_voice(dict(third_party_media=True, audio_path="no-file"))


def test_remote_training_is_unavailable():
    assert client.post("/v1/training/preflight", json={}).status_code == 410
    assert client.post("/v1/training/jobs", json={}).status_code == 410


def test_robot_listener_stays_disabled_by_default():
    assert client.get("/v1/robot/config").json()["enabled"] is False


def test_robot_audio_upload_uses_independent_auth(monkeypatch):
    from echo.bridge import robot_app

    monkeypatch.setenv("ECHO_ROBOT_TOKEN", "robot-token-for-internal-test-only")
    bridge = TestClient(
        robot_app,
        headers={"Authorization": "Bearer robot-token-for-internal-test-only"},
    )
    with bridge.websocket_connect("/robot/v1") as ws:
        ws.send_json(
            {
                "type": "start",
                "mode": "listen",
                "sample_rate": 16000,
                "format": "pcm_s16le",
            }
        )
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(b"\0" * 640)
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["text"] == ""

def test_profile_includes_endpoint_detector_and_blocks_active_switch():
    from echo.models import INTERACTIVE,models
    result=client.post('/v1/profile',json={'profile':'standard'})
    assert 'vad' in result.json()['models']
    INTERACTIVE.set()
    try:
        assert client.post('/v1/profile',json={'profile':'low'}).status_code==409
        assert client.post('/v1/models/asr-standard/unload').status_code==409
    finally: INTERACTIVE.clear()


@pytest.mark.parametrize('active', [False, True])
def test_memory_pressure_keeps_asr_and_vad_available(active, monkeypatch):
    from echo import server
    from echo.models import INTERACTIVE, models
    loaded={mid:object() for mid in ['asr-standard','vad','llm-local','aligner','tts-standard']}
    monkeypatch.setattr(models,'loaded',loaded)
    monkeypatch.setattr(server,'_TTS_WARM_UNTIL',0)
    monkeypatch.setattr(models,'unload',lambda mid:loaded.pop(mid))
    monkeypatch.setattr(server.studio,'JOBS',{})
    monkeypatch.setattr(server.correction_worker,'cooldown_until',0)
    monkeypatch.setattr(server.correction_worker,'memory_pressure',False)
    monkeypatch.setattr(server.correction_worker,'healthy_decodes',0)
    closed=[]
    async def close(): closed.append(True)
    monkeypatch.setattr(server.correction_worker,'close',close)
    if active: INTERACTIVE.set()
    try:
        result=client.post('/v1/system/memory-pressure').json()
        assert result['background_paused'] and closed==[True]
        assert 'asr-standard' in loaded and 'vad' in loaded
        assert 'aligner' not in loaded
        assert ('llm-local' in loaded)==active
        assert ('tts-standard' in loaded)==active
    finally:
        if active: INTERACTIVE.clear()

def test_out_of_bounds_trim_preserves_saved_range():
    import soundfile as sf
    project=store.create_project('range validation')
    folder=store.ROOT/'projects'/project['id']/'media'/'test_media';folder.mkdir(parents=True)
    sf.write(folder/'analysis.flac',np.zeros(16000,dtype='float32'),16000)
    with store.project_db(project['id']) as db:
        db.execute('INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES(?,?,?,?,?,?)',('out_of_bounds','test_media',0,1000,'original',1))
    result=client.patch('/v1/clips/out_of_bounds',json=dict(project_id=project['id'],end_sample=90000,text='changed'))
    assert result.status_code==400
    with store.project_db(project['id']) as db: saved=dict(db.execute('SELECT * FROM candidates WHERE id=?',('out_of_bounds',)).fetchone())
    assert saved['end_ms']==1000 and saved['text']=='original'


def test_invalid_robot_update_preserves_working_listener(monkeypatch):
    from types import SimpleNamespace
    from echo.server import ROBOT
    current = SimpleNamespace(should_exit=False)
    monkeypatch.setitem(ROBOT, "server", current)
    monkeypatch.setitem(ROBOT, "port", 8765)
    monkeypatch.setitem(ROBOT, "host", "127.0.0.1")
    assert client.post('/v1/robot/config', json=dict(enabled=True,token='short')).status_code==400
    assert current.should_exit is False
    assert ROBOT['server'] is current
    assert client.post('/v1/robot/config', json=dict(enabled=True,token='valid-token-for-robot-tests',port=80)).status_code==400
    assert current.should_exit is False


def test_manual_selection_uses_vocals_and_measures_quality(monkeypatch):
    import soundfile as sf
    from echo.models import models
    from echo import analysis
    project=store.create_project('manual sample selection')
    folder=store.ROOT/'projects'/project['id']/'media'/'selection_media'
    folder.mkdir(parents=True)
    signal=np.sin(np.arange(16000)*2*np.pi*440/16000).astype('float32')
    sf.write(folder/'analysis.flac',signal*0.5,16000)
    sf.write(folder/'vocals16.flac',signal*0.2,16000)
    with store.project_db(project['id']) as db:
        db.execute('INSERT INTO media VALUES(?,?,?)',('selection_media','unused-source',json.dumps({})))
    recognized=[]
    def transcribe(audio):
        recognized.append(audio)
        return 'Selected vocal recording'
    monkeypatch.setattr(models,'transcribe',transcribe)
    monkeypatch.setattr(analysis,'embedding',lambda audio:np.array([1.,0.]))
    monkeypatch.setattr(analysis,'overlap_ratio',lambda audio:0.)
    response=client.post(f"/v1/projects/{project['id']}/media/selection_media/clips",json=dict(start=0.1000625,end=0.9000625,seed=True))
    assert response.status_code==200,response.text
    clip=response.json()
    assert clip['start_sample']==1601 and clip['end_sample']==14401
    assert clip['text']=='Selected vocal recording' and clip['seed']==1
    assert -30<clip['lufs']<-10 and clip['overlap']==0 and json.loads(clip['embedding'])==[1.,0.]
    assert np.max(np.abs(recognized[0]))<0.201


def test_deleted_clip_is_recoverable_and_not_matched_or_exported():
    project=store.create_project('undo visibility')
    with store.project_db(project['id']) as db:
        db.execute('INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s,seed) VALUES(?,?,?,?,?,?,?)',('recoverable_clip','media',0,4000,'recoverable',4,1))
    result=client.patch('/v1/clips/recoverable_clip',json=dict(project_id=project['id'],deleted=1))
    assert result.status_code==200
    assert client.get(f"/v1/projects/{project['id']}/candidates").json()==[]
    result=client.patch('/v1/clips/recoverable_clip',json=dict(project_id=project['id'],deleted=0))
    assert result.status_code==200
    assert len(client.get(f"/v1/projects/{project['id']}/candidates").json())==1
    result=client.patch('/v1/clips/recoverable_clip',json=dict(project_id=project['id'],status='rejected'))
    assert result.json()['seed']==0


def test_download_source_rejects_credentials_and_preserves_valid_configuration():
    before=client.get('/v1/config').json()
    for endpoint in ['http://example.com','https://user:secret@example.com','https://example.com?token=private']:
        response=client.post('/v1/config',json={'download_endpoint':endpoint})
        assert response.status_code==400
        assert client.get('/v1/config').json()['download_endpoint']==before['download_endpoint']
    result=client.post('/v1/config',json=dict(download_endpoint='https://example.com/mirror/',asr_model='bad-model'))
    assert result.status_code==400
    assert client.get('/v1/config').json()['download_endpoint']==before['download_endpoint']


def test_project_threshold_persists_and_insufficient_labels_are_explained():
    project=store.create_project('calibration preferences')
    response=client.post(f"/v1/projects/{project['id']}/preferences",json={'threshold':0.537})
    assert response.status_code==200
    assert client.get(f"/v1/projects/{project['id']}/preferences").json()['threshold']==0.537
    response=client.post(f"/v1/projects/{project['id']}/calibration",json={})
    assert response.status_code==400 and '种子' in response.text


def test_batch_seed_updates_are_atomic():
    project=store.create_project('atomic seeds')
    with store.project_db(project['id']) as db:
        for index in range(2):
            db.execute('INSERT INTO candidates(id,media_id,start_ms,end_ms,dur_s) VALUES(?,?,?,?,?)',(f'batch_seed_{index}','media',0,4000,4))
    route=f"/v1/projects/{project['id']}/seeds"
    result=client.post(route,json=dict(clip_ids=['batch_seed_0','missing'],seed=1))
    assert result.status_code==400
    assert all(row['seed']==0 for row in client.get(f"/v1/projects/{project['id']}/candidates").json())
    result=client.post(route,json=dict(clip_ids=['batch_seed_0','batch_seed_1'],seed=1))
    assert result.status_code==200 and all(row['seed']==1 for row in result.json())


def test_project_migration_blocks_writes_but_allows_cancel():
    from echo.project_location import MOVING
    studio.JOBS['moving-fixture']=dict(id='moving-fixture',state='running')
    MOVING.set()
    try:
        assert client.post('/v1/projects',json=dict(name='blocked')).status_code==503
        assert client.get('/v1/projects/location').json()['moving'] is True
        assert client.post('/v1/jobs/moving-fixture/pause',json={}).status_code==200
        assert studio.JOBS['moving-fixture']['cancel'] is True
    finally: MOVING.clear(); studio.JOBS.pop('moving-fixture')


def test_migration_rejects_voice_or_running_jobs_and_invalid_destination():
    from echo.models import INTERACTIVE
    INTERACTIVE.set()
    try: assert client.post('/v1/projects/location',json=dict(path='/tmp/unused')).status_code==409
    finally: INTERACTIVE.clear()
    assert client.post('/v1/projects/location',json={}).status_code==400


def test_asr_prepare_warms_without_capturing_and_respects_active_speech(monkeypatch):
    from echo import asr
    from echo.models import INTERACTIVE
    calls = []
    monkeypatch.setattr(asr, 'prepare', lambda: calls.append(True) or {'prepared': True})
    assert client.post('/v1/asr/prepare').json()['prepared']
    assert not INTERACTIVE.is_set()
    INTERACTIVE.set()
    try:
        assert client.post('/v1/asr/prepare').json()['reason'] == 'interactive_session_active'
        assert calls == [True]
    finally:
        INTERACTIVE.clear()


def test_context_review_can_be_disabled_without_loading_or_recording(monkeypatch):
    from echo import server, asr
    calls=[]
    monkeypatch.setattr(asr,'prepare',lambda:{'prepared':True})
    async def close():calls.append('closed')
    monkeypatch.setattr(server.correction_worker,'close',close)
    monkeypatch.setattr(server.correction_worker,'enabled',True)
    assert client.post('/v1/asr/prepare',json={'contextual_revision':False}).json()['prepared']
    assert calls==['closed'] and not server.correction_worker.enabled
    state=client.get('/v1/health').json()['context_correction']
    assert set(state)=={'ready','available','paused','idle'}
    assert isinstance(state['idle'],bool)


def test_memory_history_is_authenticated_and_readable_without_models(tmp_path,monkeypatch):
    from echo import server
    from echo.memory_usage import MemoryHistory
    memory=MemoryHistory(tmp_path/'memory.sqlite')
    memory.record()
    monkeypatch.setattr(server,'MEMORY_HISTORY',memory)
    assert TestClient(app).get('/v1/system/memory').status_code==401
    response=client.get('/v1/system/memory?limit=1')
    assert response.status_code==200
    assert len(response.json()['points'])==1
    assert response.json()['interval_seconds']==10


def test_memory_storage_failure_does_not_stop_speech_engine_health(monkeypatch):
    from echo import server
    monkeypatch.setattr(server,'MEMORY_HISTORY',None)
    def unavailable(*args):raise OSError('No space')
    monkeypatch.setattr(server,'MemoryHistory',unavailable)
    assert client.get('/v1/system/memory').status_code==503
    assert client.get('/v1/health').status_code==200


@pytest.mark.parametrize('unsupported', [False, True])
def test_breeze_lane_stream_keeps_sentence_order_events_and_fallback(monkeypatch, unsupported):
    from echo import server
    from echo.breeze_pair import WAIT
    from echo.qwen_pair import PairUnavailable
    voice = dict(id='lane_api_voice', references=[dict(audio='ref.wav', text='参考')])
    store.save_voice(voice)
    calls = []
    def scalar(text, reference, ref_text, output, cancelled, speed, options=None):
        calls.append(('scalar', text))
        output(np.full(1200, .1, np.float32), 24000)
        return {}
    def stream(source, reference, ref_text, output, cancelled, options=None):
        if unsupported:
            source(True)
            raise PairUnavailable('not prepared')
        texts = []
        while True:
            text = source(not texts)
            if text is WAIT:
                continue
            if text is None:
                break
            texts.append(text)
        calls.append(('lanes', texts))
        # Later sentences may finish first; output order is still by sentence.
        for seq in range(len(texts)):
            output(seq, np.full(1200, .2, np.float32), 24000)
        return dict(sentences=[{} for _ in texts], rtf=.5)
    async def release(): return []
    monkeypatch.setattr(server.models, 'active_tts', 'tts-breeze')
    monkeypatch.setattr(server.models, 'synthesize', scalar)
    monkeypatch.setattr(server.models, 'synthesize_stream', stream)
    monkeypatch.setattr(server, '_release_competing_models_for_tts', release)
    monkeypatch.setattr(server, '_resident_tts_call', lambda f,a,loop,**kw: f(*a,**kw))
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json(dict(type='start', voice_id=voice['id']))
        ws.send_json(dict(type='text', delta='第一句。第二句。第三句。'))
        ws.send_json(dict(type='end'))
        segments, kinds, current, counts = [], [], None, {}
        while True:
            message = ws.receive()
            if 'bytes' in message:
                assert current is not None
                counts[current] = counts.get(current, 0) + len(message['bytes'])//2
                continue
            event = json.loads(message['text']); validate(event, schema)
            assert event['type'] != 'error', event
            kinds.append(event['type'])
            if event['type'] == 'segment':
                current = event['index']; segments.append(event['text'])
            if event['type'] == 'done':
                assert event['segments'] == 3
                break
    assert segments == ['第一句。', '第二句。', '第三句。']
    assert kinds.index('playback_plan') < kinds.index('segment')
    assert kinds.count('segment_done') == 3
    assert sorted(counts) == [0, 1, 2]
    if unsupported:
        assert [c for c in calls if c[0] == 'scalar'] == [('scalar', t) for t in segments]
    else:
        assert calls == [('lanes', segments)]


def test_asr_model_choice_is_saved_and_reported_in_health(monkeypatch):
    """设置 → 听写识别: the choice persists in settings.json and health names the active model."""
    from echo import server
    before = client.get('/v1/config').json()['asr_model']
    monkeypatch.setattr(server.models, 'active_asr', before)
    try:
        assert client.post('/v1/config', json={'asr_model': 'asr-light'}).status_code == 200
        assert client.get('/v1/health').json()['active_asr'] == 'asr-light'
        assert json.loads(server.CONFIG_PATH.read_text())['asr_model'] == 'asr-light'
        assert client.post('/v1/config', json={'asr_model': 'not-a-model'}).status_code == 400
        assert client.get('/v1/health').json()['active_asr'] == 'asr-light'
    finally:
        client.post('/v1/config', json={'asr_model': before})


def test_recognition_language_is_saved_and_applied():
    from echo import asr_language, server
    before = client.get('/v1/config').json()
    assert before['asr_language'] == 'zh'
    try:
        assert client.post('/v1/config', json={'asr_language': 'en'}).status_code == 200
        assert client.get('/v1/config').json()['asr_language'] == 'en'
        assert json.loads(server.CONFIG_PATH.read_text())['asr_language'] == 'en'
        assert asr_language.forced_language() == 'English'
        assert client.post('/v1/config', json={'asr_language': 'fr'}).status_code == 400
        assert asr_language.selected() == 'en'
    finally:
        client.post('/v1/config', json={'asr_language': before['asr_language']})
    assert asr_language.forced_language() == 'Chinese'


def test_health_lists_the_english_recognition_models_as_not_downloaded():
    listed = {item['id']: item for item in client.get('/v1/health').json()['models']}
    for mid in ['asr-parakeet-en', 'asr-whisper-turbo', 'asr-whisper-large']:
        assert listed[mid]['role'] == 'asr' and listed[mid]['state'] == 'missing'
        assert client.post('/v1/config', json={'asr_model': mid}).status_code == 200
    assert client.post('/v1/config', json={'asr_model': 'asr-standard'}).status_code == 200
