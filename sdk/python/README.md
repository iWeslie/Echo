# Local voice client

Install with `pip install -e .`. The speech methods are `say`, `stream_say`, `listen` and `converse`.

For the authenticated local engine, `await client.prepare_voice()` prepares the selected voice before text arrives. It generates no utterance and returns `prepared`, `prepare_ms`, and the model. Preparation can return `deferred: true` while dictation is active or memory is constrained. Account for this cold preparation separately from per-sentence streaming latency. The native audition page prepares automatically while it is open; memory pressure can release the model. This method uses the local engine URL, not the independently authenticated robot bridge URL.

If the text is already known, `await client.prepare_voice(preview_text=text)` can also prepare its complete text context. Text planning samples no target acoustic codes and decodes no target audio. Separate kernel warm-up uses dummy tensors/reference codes and sends no audio. This optional volatile cache holds at most 16 phrases / 96 MiB, is cleared on model unload/reference change, and never writes text or target audio to disk. The response reports `prepared_prompts` and `prompt_cache_mb`; the full preparation time still counts separately. New streamed sentences use normal full-context inference without dropping words. The audition page debounces edits before this preparation and yields optional planning when a live Fn/Play request arrives.

A separate KV work buffer is capped at 64 MiB (`kv_workspace_mb`). Valid context is copied into it before use; position bounds exclude previous contents. It avoids reallocating every layer just after the first audio packet. `kv_workspace_reused` identifies actual reuse. `ready_ms` includes releasing optional background weights and waiting for the model owner; `prepare_ms` measures model work alone. `max_pcm_supply_gap_ms` tracks the stream's maximum virtual PCM supply gap, including waits for further input text; it measures supply, not acoustic speaker onset. Active preparation is renewed for 45 seconds, while critical pressure cancels it and drains late allocations. Unused voices retain the ordinary idle-unload policy.

For the independently authenticated robot bridge, construct `VoiceDock(base_url, token, voice_id, robot=True)`. Playback defaults to the Mac running VoiceDock. The native app must be open; completion is acknowledged after its audio engine finishes playback. `say` returns empty bytes on this route.

Use `play_on="robot"` to receive audio for a robot or another client to play. Output is always yielded as decoded 24 kHz mono PCM16. Input microphone chunks are 16 kHz mono PCM16. Set `audio_format="opus"` with `robot=True` for 20 ms Opus transport; the SDK handles framing and decoding. The default transport is `pcm_s16le`.

`stream_say` yields PCM as it arrives on the client playback route. `listen` yields ASR events. `converse` accepts an async iterator of text, microphone bytes or control dictionaries, and yields response events plus PCM when client playback is selected. Event callbacks receive the versioned JSON envelope. Connections retry before transmitting data; interrupted text is never automatically replayed.

`example.py` writes a playable WAV using the client route. Set `VOICEDOCK_ROBOT=1` when its URL points to the bridge; set `VOICEDOCK_AUDIO_FORMAT=opus` to exercise Opus. Keep tokens in a private runtime environment, not source control.

Real acceptance covers local Qwen speech synthesis, recognition and open-source LLM conversation over PCM and Opus, plus native Mac speaker playback callbacks. No cloud API key or remote training host is used. Physical robot hardware remains a separate acceptance condition.
