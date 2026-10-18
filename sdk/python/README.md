# Robot client

Install with `pip install -e .`. `VoiceDock(base_url, token, voice_id, robot=False)` exposes `say`, `stream_say`, `listen` and `converse`. Set `robot=True` for the independent LAN bridge. Receive PCM16 mono at 24kHz; send microphone frames as PCM16 mono at 16kHz. Audio device playback belongs to the robot application.

`stream_say` yields audio as it arrives. Connection attempts retry before transmitting any text, but an interrupted utterance is not automatically replayed, which could repeat physical speech. Event callbacks receive the versioned JSON envelope. `example.py` writes a playable WAV.

The SDK was tested against the real local Qwen engine using the benchmark tool. Physical robot playback and a live Claude conversation are not yet verified. Do not put tokens in source control or shared screenshots.
