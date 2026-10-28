# Local engine

Python 3.12, `uv sync --frozen --extra studio`. Run `uv run python -m voicedock`. The first stdout line is a private JSON handshake carrying the random port and bearer token; do not copy it into shared logs. Set `VOICEDOCK_DATA` to isolate development data. The app uses a private process pipe.

Run `uv run pytest -q`. True model inference requires an Apple Silicon GPU session; protocol tests run without loading models. ASR and TTS use a single Metal executor. Studio processing runs in a background thread and submits MLX operations to that executor. The current scheduler only pauses between inference units, not inside a model call.

The optional LAN bridge is disabled by default. Enable it in app settings or provide `--robot-port` and `VOICEDOCK_ROBOT_TOKEN` (at least 24 characters). Only `/robot/v1` is exposed there, not administrative or file APIs. Only PCM16 is implemented. Remote training requires an explicit job with an upload acknowledgement; it is experimental.
