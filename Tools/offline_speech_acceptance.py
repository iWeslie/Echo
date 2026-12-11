"""Real cached long dictation and audio barge-in, with external connections forbidden."""

import json
import os
from pathlib import Path
import sys
import threading
import time
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(VOICEDOCK_DATA=str(ROOT / "Build/TestData"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
sys.path.insert(0, str(ROOT / "Engine"))
blocked = []

def audit(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ["127.0.0.1", "::1", "localhost"]:
        blocked.append(str(args[1][0]))
        raise RuntimeError("External network prohibited")

sys.addaudithook(audit)
from fastapi.testclient import TestClient
from voicedock.server import app, TOKEN, CONFIG_PATH
import atexit
original_settings = CONFIG_PATH.read_bytes() if CONFIG_PATH.exists() else None
def restore_settings():
    if original_settings is None: CONFIG_PATH.unlink(missing_ok=True)
    else: CONFIG_PATH.write_bytes(original_settings)
atexit.register(restore_settings)
from voicedock.models import models

models.active_asr = "asr-light"
x, sr = sf.read(ROOT / "Artifacts/qa/reference16.wav", dtype="float32")
pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
packet = pcm + b"\0" * 32000
report_path = ROOT / "Artifacts/qa/offline-speech-report.json"
report = json.loads(report_path.read_text()) if "--barge-only" in sys.argv and report_path.exists() else {}
report["external_connections"] = blocked
with TestClient(app, headers={"Authorization": "Bearer " + TOKEN}) as client:
    if "--barge-only" not in sys.argv:
        with client.websocket_connect("/v1/asr/stream") as ws:
            ws.send_json(dict(type="start", sample_rate=16000, two_pass=False, context=dict(hotwords=["VoiceDock"])))
            assert ws.receive_json()["backend"] == "mlx-qwen3-asr-cached"
            started = time.monotonic()
            # More than 60 seconds, streamed in valid packets, to exercise multiple commits.
            for _ in range(13):
                for i in range(0, len(packet), 640):
                    frame = packet[i:i+640]
                    ws.send_bytes(frame)
            ws.send_json(dict(type="stop"))
            partials = 0
            while True:
                event = ws.receive_json()
                if event["type"] == "error": raise RuntimeError(event)
                if event["type"] == "partial": partials += 1
                if event["type"] == "final":
                    assert event["text"].count("VoiceDock") >= 11, event["text"]
                    assert len(event["cache_metrics"]) >= 10
                    report["long_asr"] = dict(input_s=len(packet)*13/32000, wall_s=time.monotonic()-started, partials=partials, **event)
                    print(json.dumps(report["long_asr"], ensure_ascii=False), flush=True)
                    break
    vid = json.loads((ROOT / "Build/TestData/qa-state.json").read_text())["voice"]
    with client.websocket_connect("/v1/converse") as ws:
        ws.send_json(dict(type="start", voice_id=vid))
        assert ws.receive_json()["type"] == "ready"
        ws.send_json(dict(type="user_text", text="请讲一个两百字的故事。"))
        while True:
            message = ws.receive()
            if "bytes" in message: break
            event = json.loads(message["text"])
            if event["type"] == "error": raise RuntimeError(event)
        started = time.monotonic()
        sender_error = []
        def send_audio():
            try:
                for i in range(0, len(packet), 640):
                    ws.send_bytes(packet[i:i+640].ljust(640, b"\0"))
                    time.sleep(0.02)
            except Exception as e:
                sender_error.append(str(e))
        sender = threading.Thread(target=send_audio)
        sender.start()
        interrupted = None
        heard = None
        while True:
            message = ws.receive()
            if "text" not in message: continue
            event = json.loads(message["text"])
            if event["type"] == "error": raise RuntimeError(event)
            if event["type"] == "barge_in" and interrupted is None:
                interrupted = (time.monotonic() - started)*1000
                print("BARGE_IN_MS", interrupted, flush=True)
            if event["type"] == "user_final":
                heard = event["text"]
                break
        sender.join(timeout=10)
        assert not sender_error, sender_error
        assert interrupted is not None and interrupted < 1500
        assert "voice" in heard.lower(), heard
        report["audio_conversation"] = dict(barge_in_ms=interrupted, recognized=heard)
        ws.send_json(dict(type="end"))
assert not blocked
report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
print("PASS: >60s cached dictation and automatic local speech interruption", flush=True)
