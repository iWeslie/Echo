# ADR-0002: Model adapters and dependency window

## Evidence
[MLX Audio](https://github.com/Blaizzy/mlx-audio), [Qwen3 ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B), [Qwen3 TTS](https://github.com/QwenLM/Qwen3-TTS), [ForcedAligner](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B), [Silero](https://github.com/snakers4/silero-vad), [3D-Speaker](https://github.com/modelscope/3D-Speaker).

## Decision
Pin mlx-audio 0.5.7. Lock all dependencies with the exclusion date 2026-10-04T00:00:00Z. Hub 2.1.1 was initially selected but the older compatible Tokenizers release requires Hub <2; use Hub 1.33.0 and the resulting uv.lock. Optional audio-separator requires onnx-weekly, locked to its 2026-09-28 build; the app does not select the newest weekly build.

The verified Qwen3 ASR adapter uses `hotwords` and `system_prompt`, not a `context` keyword. The transport keeps a context object and converts it at the adapter boundary. The current incoming-audio implementation repeatedly decodes a buffered window; it is not a KV-cache streaming decoder. That limitation is visible in STATUS.md.

Use Silero ONNX for offline VAD and the official CosyVoice3 CAM++ ONNX for learned speaker embeddings, with native Kaldi filterbanks. This avoids pyannote's gated token path in the default studio workflow. Online centroid clustering does not detect overlapping speakers. Keep the pyannote path optional.

MiMo is not enabled before its exact model, license and streaming behavior have been verified. No unverified vendor benchmark is used as an acceptance result. Both 0.6B and 1.7B Qwen ASR, 0.6B TTS, ForcedAligner, Silero and CAM++ were exercised locally.
