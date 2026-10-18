# Contract 1.0.0

`openapi.json` is generated from the implemented HTTP routes, with bearer security declared. `event.schema.json` validates server JSON events; binary audio frames have no JSON wrapper. `asyncapi.yaml` describes the four streaming channels. `sentence-cases.json` contains 200 golden cases used by Swift and Python tests.

All server events include `type`, `session_id`, monotonically increasing `seq` and monotonic milliseconds. ASR input is 16kHz mono PCM16 little-endian; TTS output is 24kHz mono PCM16 little-endian. LAN bridge negotiation currently supports PCM16 only. This contract describes current behavior; unsupported specification features are listed in docs/STATUS.md.
