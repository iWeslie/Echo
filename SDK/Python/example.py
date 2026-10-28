"""VOICEDOCK_URL, VOICEDOCK_TOKEN, VOICEDOCK_VOICE_ID must come from your private local handshake."""

import asyncio
import os
import wave
from voicedock_client import VoiceDock


async def main():
    client = VoiceDock(
        os.environ["VOICEDOCK_URL"],
        os.environ["VOICEDOCK_TOKEN"],
        os.environ["VOICEDOCK_VOICE_ID"],
        robot=os.environ.get("VOICEDOCK_ROBOT") == "1",
        audio_format=os.environ.get("VOICEDOCK_AUDIO_FORMAT", "pcm_s16le"),
        play_on="robot",
    )

    async def phrases():
        yield "你好，这是机器人的第一句话。"
        yield "第二句话会接着合成。"

    with wave.open("robot-speech.wav", "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(24000)
        async for pcm in client.stream_say(phrases()):
            output.writeframesraw(pcm)


if __name__ == "__main__":
    asyncio.run(main())
