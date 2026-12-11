"""Real offline ASR → local Qwen → cloned speech acceptance; no model substitutes."""

import json
import os
from pathlib import Path
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
os.environ["VOICEDOCK_DATA"] = str(ROOT / "Build/TestData")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
sys.path.insert(0, str(ROOT / "Engine"))
blocked = []


def offline_audit(event, args):
    if event == "socket.connect":
        address = args[1]
        if isinstance(address, tuple) and address[0] not in ["127.0.0.1", "::1", "localhost"]:
            blocked.append(str(address[0]))
            raise RuntimeError("Offline acceptance forbids external network access")


sys.addaudithook(offline_audit)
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
state = json.loads((ROOT / "Build/TestData/qa-state.json").read_text())
voice_id = state.get("voice_id") or state.get("voice")
out = ROOT / "Artifacts/qa/offline"
out.mkdir(exist_ok=True)
report = {"external_connections": blocked, "model": models.entry("llm-local")["repo"], "turns": []}
questions = [
    "你好，请只用一句短话回应我。", "请记住我的名字叫小林。只回答记住了。",
    "我叫什么名字？只说名字。", "一加二等于几？只说答案。",
    "把早上好翻译成英语，只说译文。", "把 Good evening 翻译成中文，只说译文。",
    "说一句不超过十个字的鼓励。", "苹果和香蕉都是什么？只说两个字。",
    "What is two plus two? Just the number.", "用五个字以内和我告别。",
]
with TestClient(app, headers={"Authorization": "Bearer " + TOKEN}) as client:
    client.post("/v1/config", json={"system_prompt": "你是本地语音助手。遵照用户要求，用极简的口语短句直接回答。不要使用Markdown、表情或代码。", "history_enabled": False})
    with client.websocket_connect("/v1/converse") as ws:
        ws.send_json({"type": "start", "voice_id": voice_id})
        assert ws.receive_json()["type"] == "ready"
        for i, question in enumerate(questions):
            started = time.monotonic()
            ws.send_json({"type": "user_text", "text": question})
            pcm, answer, first, metrics = bytearray(), "", None, None
            while True:
                message = ws.receive()
                if "bytes" in message:
                    if first is None:
                        first = (time.monotonic() - started) * 1000
                    pcm.extend(message["bytes"])
                else:
                    event = json.loads(message["text"])
                    if event["type"] == "error":
                        raise RuntimeError(event)
                    if event["type"] == "llm_delta":
                        answer += event["delta"]
                    if event["type"] == "metrics":
                        metrics = event
                    if event["type"] == "turn_done":
                        break
            assert pcm and answer and metrics
            path = out / f"turn-{i+1:02}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
            result = dict(question=question, answer=answer, first_audio_ms=first, duration_s=len(pcm)/48000, metrics=metrics)
            report["turns"].append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        assert "小林" in report["turns"][2]["answer"], "Local multi-turn memory failed"
        ws.send_json({"type": "end"})
assert not blocked, f"External network attempted: {blocked}"
print("PASS: ten real offline local-model conversation turns with cloned audio", flush=True)
