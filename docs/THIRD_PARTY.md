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
| FFmpeg 8.0.1 | https://ffmpeg.org | Built from unmodified official source without GPL/nonfree/autodetected external libraries; dynamically linked LGPL-2.1-or-later. Exact source archive, SHA-256, configure command and license are included under Licenses. The old Homebrew GPL build is no longer packaged. |
| Python | https://www.python.org / python-build-standalone | Runtime includes its license files |
| MLX LM / Qwen3 Instruct | https://github.com/ml-explore/mlx-lm / https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507 | MIT runtime / Apache-2.0 model; entirely local inference |
| Pyannote segmentation ONNX | https://huggingface.co/onnx-community/pyannote-segmentation-3.0 | MIT; public model download, SHA-256 validated |
| Opus | https://opus-codec.org | BSD; COPYING included |

Test reference audio was generated locally using the macOS system voice and is clearly labeled as test material. The reported voice-cloning result does not represent a trained third-party actor's voice. No user recording was uploaded.
