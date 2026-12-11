"""Real loopback HTTP/WS and SDK benchmark; all model output is actual local inference."""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import wave
import httpx
from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "SDK/Python"))
from voicedock_client import VoiceDock


async def main():
    env = dict(
        os.environ,
        VOICEDOCK_DATA=str(ROOT / "Build/TestData"),
        PYTHONPATH=str(ROOT / "Engine"),
    )
    log = (ROOT / "Artifacts/qa/engine-bench.log").open("w")
    process = subprocess.Popen(
        [str(ROOT / "Engine/.venv/bin/python"), "-m", "voicedock"],
        cwd=ROOT / "Engine",
        env=env,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
    )
    try:
        handshake = json.loads(await asyncio.to_thread(process.stdout.readline))
        base = f"http://127.0.0.1:{handshake['port']}"
        headers = {"Authorization": f"Bearer {handshake['token']}"}
        async with httpx.AsyncClient(
            base_url=base, headers=headers, timeout=180
        ) as http:
            for _ in range(30):
                try:
                    if (await http.get("/v1/health")).status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                await asyncio.sleep(0.2)
            assert (
                await http.get(
                    "/v1/health", headers={"Authorization": "Bearer invalid"}
                )
            ).status_code == 401
            await http.post("/v1/config", json={"asr_model": "asr-light"})
            voice = json.loads((ROOT / "Build/TestData/qa-state.json").read_text())["voice"]
            events = []
            client = VoiceDock(base, handshake["token"], voice, on_event=events.append)
            records = []
            for trial in range(3):
                events.clear()
                began = time.monotonic()
                first = None
                chunks = []

                async def phrases():
                    yield "你好，欢迎来到声音工作室。"
                    if trial == 2:
                        yield "我们可以用自然的声音，继续交流新的想法。"

                async for pcm in client.stream_say(phrases()):
                    if first is None:
                        first = (time.monotonic() - began) * 1000
                    assert len(pcm) % 2 == 0
                    chunks.append(pcm)
                total = time.monotonic() - began
                audio = b"".join(chunks)
                duration = len(audio) / 48000
                assert duration > 1
                with wave.open(
                    str(ROOT / f"Artifacts/qa/sdk-trial-{trial}.wav"), "wb"
                ) as out:
                    out.setnchannels(1)
                    out.setsampwidth(2)
                    out.setframerate(24000)
                    out.writeframes(audio)
                records.append(
                    dict(
                        trial=trial,
                        kind="cold" if trial == 0 else "warm",
                        first_audio_ms=first,
                        rtf=total / duration,
                        duration_s=duration,
                        segments=[x for x in events if x["type"] == "segment_done"],
                    )
                )
                print(json.dumps(records[-1], ensure_ascii=False), flush=True)

            async def frames():
                # ffmpeg is only used to prepare the known test file, not to synthesize speech.
                raw = subprocess.check_output(
                    [
                        "/opt/homebrew/bin/ffmpeg",
                        "-v",
                        "error",
                        "-i",
                        str(ROOT / "Artifacts/qa/reference.wav"),
                        "-ar",
                        "16000",
                        "-ac",
                        "1",
                        "-f",
                        "s16le",
                        "-",
                    ]
                )
                for i in range(0, len(raw), 640):
                    yield raw[i : i + 640]

            transcript = []
            async for event in client.listen(frames(), context={"app":"SDK 验收 · 系统语音", "hotwords":["VoiceDock"]}):
                if event["type"] == "final":
                    transcript.append(event["text"])
            assert transcript and "local" in transcript[-1].lower()
            project = json.loads((ROOT / "Build/TestData/qa-state.json").read_text())[
                "project"
            ]
            clips = (await http.get(f"/v1/projects/{project}/candidates")).json()
            candidate = clips[-1]["id"]
            await http.patch(
                f"/v1/clips/{candidate}",
                json={"project_id": project, "status": "pending", "seed": 0},
            )
            match = await http.post(
                f"/v1/projects/{project}/match", json={"threshold": 0.5}
            )
            assert match.status_code == 200, match.text
            assert any(c["id"] == candidate for c in match.json()), (
                "A held-out real CAM++ embedding did not match its speaker"
            )
            await http.patch(
                f"/v1/clips/{candidate}",
                json={"project_id": project, "status": "accepted"},
            )
            result = dict(
                tts=records,
                asr_final=transcript[-1],
                sdk="passed",
                auth="passed",
                speaker_match="passed",
                note="Test material generated with macOS system voice. Robot hardware and Claude not exercised.",
            )
            (ROOT / "Artifacts/qa/benchmark.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2)
            )
            print("ASR final:", transcript[-1], flush=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


if __name__ == "__main__":
    asyncio.run(main())
