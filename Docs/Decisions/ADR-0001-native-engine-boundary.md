# ADR-0001: Native app and local engine

## Context
The specification requires macOS system integration and replaceable local speech models.

## Decision
Use Swift 6 / SwiftUI / AppKit for the app and Python 3.12 / FastAPI for inference. The engine binds to 127.0.0.1 on a random port. A private process pipe transfers a new token for each start; all HTTP and WebSocket routes require bearer authentication. The optional robot listener exposes only its streaming route, on a separate port and token.

## Alternatives
An embedded web UI cannot provide the native HUD and accessibility behavior requested. A fully Swift MLX engine would reduce packaging weight but requires a separate model integration effort. Keep that option replaceable through the contracts.

## Consequences
The Python engine owns SQLite writes. The app does not read project databases directly. Voice and media files remain local. Model inference uses local ASR, Qwen3 Instruct and TTS. The user explicitly excluded cloud inference and remote training.
