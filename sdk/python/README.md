# Local voice client

Install with `pip install -e .`. The four async methods are `say`, `stream_say`, `listen` and `converse`.

For the independently authenticated robot bridge, construct `VoiceDock(base_url, token, voice_id, robot=True)`. Playback defaults to the Mac running VoiceDock. The native app must be open; completion is acknowledged after its audio engine finishes playback. `say` returns empty bytes on this route.

Use `play_on="robot"` to receive audio for a robot or another client to play. Output is always yielded as decoded 24 kHz mono PCM16. Input microphone chunks are 16 kHz mono PCM16. Set `audio_format="opus"` with `robot=True` for 20 ms Opus transport; the SDK handles framing and decoding. The default transport is `pcm_s16le`.

`stream_say` yields PCM as it arrives on the client playback route. `listen` yields ASR events. `converse` accepts an async iterator of text, microphone bytes or control dictionaries, and yields response events plus PCM when client playback is selected. Event callbacks receive the versioned JSON envelope. Connections retry before transmitting data; interrupted text is never automatically replayed.

`example.py` writes a playable WAV using the client route. Set `VOICEDOCK_ROBOT=1` when its URL points to the bridge; set `VOICEDOCK_AUDIO_FORMAT=opus` to exercise Opus. Keep tokens in a private runtime environment, not source control.

Real acceptance covers local Qwen speech synthesis, recognition and open-source LLM conversation over PCM and Opus, plus native Mac speaker playback callbacks. No cloud API key or remote training host is used. Physical robot hardware remains a separate acceptance condition.
