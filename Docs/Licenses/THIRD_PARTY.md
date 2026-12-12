# Third-party sources and packaging

The local build preserves Python package metadata and license files in `Contents/Resources/PythonPackages`. [`Engine/uv.lock`](../../Engine/uv.lock) pins exact distributions; [the dependency inventory](../Engineering/Platform/dependency-inventory.json) records installed versions and declared licenses. Declared metadata is not a substitute for a production license audit.

| Component | Source | Declared license / note |
|---|---|---|
| MLX Audio | https://github.com/Blaizzy/mlx-audio | MIT |
| Breeze TTS 2 MLX 8bit | https://huggingface.co/mlx-community/Breeze-TTS-2-mlx-8bit | Pinned revision `c6e4a2ff6ab9afba68b7853de802273ffe23fb49`; BreezeBlue Research and Non-Commercial License applies to weights, derivatives and self-hosted output; source runtime is MIT/Apache-2.0 separately. Model remains in the user's local cache. |
| Breeze cached depth decoding | https://github.com/Blaizzy/mlx-audio/pull/1010 | MIT, Prince Canuma and contributors; design follows commit `c072a6b6af94fe261b68f928798eb5c97f62eac0`. The integration uses the pinned mlx-audio architecture without changing its ASR or Qwen dependencies. |
| MLX | https://github.com/ml-explore/mlx | MIT |
| Qwen3 ASR / TTS / ForcedAligner | https://huggingface.co/Qwen | Apache-2.0; MLX conversions from mlx-community |
| Silero VAD | https://github.com/snakers4/silero-vad | MIT; official ONNX artifact |
| CAM++ | https://github.com/modelscope/3D-Speaker | Apache-2.0; ONNX artifact from official FunAudioLLM/CosyVoice3 model |
| audio-separator | https://github.com/nomadkaraoke/python-audio-separator | MIT; optional PyTorch backend |
| diffq 0.2.4 | [diffq](https://pypi.org/project/diffq/0.2.4/) | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The Python runtime includes this dependency and its license under `PythonPackages/diffq-0.2.4.dist-info/licenses/`. |
| Mel-Band weight | audio-separator model registry | The tested weight SHA-256 is `21b9d0958e35b8ebfbe2afe69bbd5444e5ffe2f5d80ae0d583b833d2f3c0d139`. A same-hash Hugging Face mirror was used after the primary download was slow. Verify upstream weight redistribution terms before publishing. |
| FFmpeg 8.0.1 | https://ffmpeg.org | Built from unmodified official source without GPL/nonfree/autodetected external libraries; dynamically linked LGPL-2.1-or-later. Exact source archive, SHA-256, configure command and license are included under Licenses. The old Homebrew GPL build is no longer packaged. |
| Python | https://www.python.org / python-build-standalone | Runtime includes its license files |
| MLX LM / Qwen3 Instruct | https://github.com/ml-explore/mlx-lm / https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507 | MIT runtime / Apache-2.0 model; entirely local inference |
| Pyannote segmentation ONNX | https://huggingface.co/onnx-community/pyannote-segmentation-3.0 | MIT; public model download, SHA-256 validated |
| Opus | https://opus-codec.org | BSD; COPYING included |

Historical synthetic test references are labelled as such. Echo also supports the user's locally reviewed reference recordings and model-specific local adaptation; these are separate from synthetic fixtures. No user recording is uploaded by the local inference or training backends.
