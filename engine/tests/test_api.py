import json
import zipfile
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from jsonschema import validate
from voicedock.server import app, TOKEN
from voicedock import store, studio

client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
schema = json.loads(
    (Path(__file__).parents[2] / "contracts/event.schema.json").read_text()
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


def test_multiple_tts_sentences_do_not_cancel_after_first(monkeypatch):
    from voicedock.models import models

    voice = dict(
        id="voice_test",
        name="Test",
        references=[dict(audio="ref.wav", text="测试参考")],
    )
    store.save_voice(voice)

    def generate(text, reference, ref_text, output, cancelled, speed):
        output(np.zeros(2400, dtype=np.float32), 24000)

    monkeypatch.setattr(models, "synthesize", generate)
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
        assert binary == 9600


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


def test_secrets_never_returned():
    client.post("/v1/config", json={"claude_key": "private-test-key"})
    result = client.get("/v1/config")
    assert result.json()["claude_key_present"] is True
    assert "private-test-key" not in result.text


def test_third_party_ack_required(tmp_path):
    with pytest.raises(ValueError, match="确认"):
        studio.create_voice(dict(third_party_media=True, audio_path="no-file"))


def test_no_shell_injection_in_ssh_host():
    assert (
        client.post(
            "/v1/training/preflight",
            json={"host": "-oProxyCommand=evil", "user": "root"},
        ).status_code
        == 400
    )


def test_training_script_rejects_directory_injection():
    from voicedock.training import remote_script

    with pytest.raises(ValueError):
        remote_script("/tmp/hello; touch /tmp/escape")
    with pytest.raises(ValueError):
        remote_script("/tmp/../escape")
    with pytest.raises(ValueError):
        remote_script("/tmp/job", epochs=1000)
    assert "qwen-tts==0.1.1" in remote_script("/tmp/voicedock-job")


def test_robot_listener_stays_disabled_by_default():
    assert client.get("/v1/robot/config").json()["enabled"] is False


def test_robot_audio_upload_uses_independent_auth(monkeypatch):
    from voicedock.bridge import robot_app

    monkeypatch.setenv("VOICEDOCK_ROBOT_TOKEN", "robot-token-for-internal-test-only")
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
