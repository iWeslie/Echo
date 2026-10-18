# ADR-0004: L1 is the default; remote SFT remains experimental

## Evidence
[Official Qwen3-TTS fine-tuning instructions](https://github.com/QwenLM/Qwen3-TTS/tree/main/finetuning) specify audio/text/ref_audio JSONL, preparation with the 12Hz tokenizer, and the single-speaker SFT script. The current source revision is pinned in training.py. It is not a validated model release.

## Decision
Implement generic SSH preflight, explicit dataset upload acknowledgement, rsync, the official SFT commands, streamed logs, checkpoint download and the installed MLX conversion entry point. Use SFT rather than an unverified third-party LoRA implementation. Dataset paths are rewritten to their destination and commands are quoted/validated.

Do not register or activate converted checkpoints automatically. A converted weight directory alone does not prove quality or inference compatibility. L1 remains the default while quality evaluation and the full remote round trip are unverified.

## Consequences
The remote workflow cannot be accepted without an authorized CUDA host. Automatic selection of the best checkpoint and L1/L2 quality rollback remain open work rather than simulated successes.
