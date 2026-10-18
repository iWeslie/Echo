# Third-party sources and packaging

The local build preserves Python package metadata and license files in `Contents/Resources/PythonPackages`. `engine/uv.lock` pins exact distributions; `docs/dependency-inventory.json` records installed versions and declared licenses. Declared metadata is not a substitute for a production license audit.

| Component | Source | Declared license / note |
|---|---|---|
| MLX Audio | https://github.com/Blaizzy/mlx-audio | MIT |
| MLX | https://github.com/ml-explore/mlx | MIT |
| Qwen3 ASR / TTS / ForcedAligner | https://huggingface.co/Qwen | Apache-2.0; MLX conversions from mlx-community |
| Silero VAD | https://github.com/snakers4/silero-vad | MIT; official ONNX artifact |
| CAM++ | https://github.com/modelscope/3D-Speaker | Apache-2.0; ONNX artifact from official FunAudioLLM/CosyVoice3 model |
| audio-separator | https://github.com/nomadkaraoke/python-audio-separator | MIT; optional PyTorch backend |
| Mel-Band weight | audio-separator model registry | The tested weight SHA-256 is `21b9d0958e35b8ebfbe2afe69bbd5444e5ffe2f5d80ae0d583b833d2f3c0d139`. A same-hash Hugging Face mirror was used after the primary download was slow. Verify upstream weight redistribution terms before publishing. |
| FFmpeg | https://ffmpeg.org | Bundled Homebrew build reports GPL-3.0-or-later. COPYING and installation receipt are included. Production redistribution requires corresponding-source compliance. |
| Python | https://www.python.org / python-build-standalone | Runtime includes its license files |
| Claude | https://platform.claude.com/docs/en/build-with-claude/streaming | Cloud API used only after user configures credentials. Current default model ID is `claude-haiku-5-5`, checked against official migration documentation. |

Test reference audio was generated locally using the macOS system voice and is clearly labeled as test material. The reported voice-cloning result does not represent a trained third-party actor's voice. No user recording was uploaded.
