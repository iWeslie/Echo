# Protocol fixture engine

The real app always starts the real engine. For protocol development, tests in `engine/tests/test_api.py` substitute the MLX synth adapter with deterministic PCM while exercising the actual WebSocket transport and JSON schemas. That fixture is explicitly a test substitute and is never copied into the production model path.

Run `../engine/.venv/bin/python -m pytest ../engine/tests/test_api.py -q` from this directory. The separate pre-recorded UI mock service described in the product specification has not been implemented; real local services were used for the native UI integration instead.
