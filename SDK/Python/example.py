"""ECHO_URL, ECHO_TOKEN, ECHO_VOICE_ID must come from your private local handshake."""

import asyncio
import os
import wave
from echo_client import Echo


async def main():
    client = Echo(
        os.environ["ECHO_URL"],
        os.environ["ECHO_TOKEN"],
        os.environ["ECHO_VOICE_ID"],
        robot=os.environ.get("ECHO_ROBOT") == "1",
        audio_format=os.environ.get("ECHO_AUDIO_FORMAT", "pcm_s16le"),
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
