# ADR-0002: Model adapters and dependency window

## Evidence
[MLX Audio](https://github.com/Blaizzy/mlx-audio), [Qwen3 ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B), [Qwen3 TTS](https://github.com/QwenLM/Qwen3-TTS), [ForcedAligner](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B), [Silero](https://github.com/snakers4/silero-vad), [3D-Speaker](https://github.com/modelscope/3D-Speaker).

## Decision
Pin mlx-audio 0.5.7. Lock all dependencies with the exclusion date 2026-10-04T00:00:00Z. Hub 2.1.1 was initially selected but the older compatible Tokenizers release requires Hub <2; use Hub 1.33.0 and the resulting uv.lock. Optional audio-separator requires onnx-weekly, locked to its 2026-09-28 build; the app does not select the newest weekly build.

Use mlx-qwen3-asr 0.4.4 for cached streaming ASR, mlx-lm 0.32.0 for local Qwen3 Instruct replies, and MLX Audio for TTS/forced alignment. Streaming ASR bounds acoustic re-encoding blocks and reuses decoder-prefix state; it is not described as a fully incremental acoustic encoder. Context is capped and adapted through the library's supported `context` hint.

Use Silero ONNX for streaming VAD and official CosyVoice3 CAM++ ONNX for speaker embeddings with native Kaldi filterbanks. A public SHA-256-verified Pyannote segmentation ONNX provides overlap detection without a gated account. Centroid clustering itself is not an overlap detector.

MiMo is not enabled before its exact model, license and streaming behavior have been verified. No unverified vendor benchmark is used as an acceptance result. Both ASR sizes, all three TTS profiles, the local LLM, ForcedAligner, Silero, CAM++ and the overlap model were exercised locally. Evidence and remaining quality limits are in ACCEPTANCE.md.
