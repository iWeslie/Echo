# Contract 1.0.0

`openapi.json` is generated from the implemented HTTP routes, with bearer security declared. `event.schema.json` validates server JSON events; binary audio frames have no JSON wrapper. `asyncapi.yaml` describes the four streaming channels. `sentence-cases.json` contains 218 golden cases used by Swift and Python tests.

All server events include `type`, `session_id`, monotonically increasing `seq` and monotonic milliseconds. ASR input is 16kHz mono PCM16 little-endian; TTS output is 24kHz mono PCM16 little-endian. LAN bridge negotiation currently supports PCM16 and Opus. This contract describes current behavior, including project relocation, per-project thresholds, calibration, batch seeds and self-test jobs; unsupported specification features are listed in docs/STATUS.md.
