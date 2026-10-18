# ADR-0003: Embed the verified Python runtime for the local application

## Context
The specification proposes first-launch uv installation. Repeating a network installation would make the runnable local deliverable less reproducible and require dependency installation before any UI function works.

## Decision
Use uv and uv.lock during development, then embed the verified Python 3.12 runtime and packages in the application. Bundle ffmpeg, ffprobe and their non-system dylib closure, rewriting loader paths. Build LGPL FFmpeg from the included unmodified source with GPL/nonfree/autodetected external libraries disabled. Include its exact source, configuration and license, plus the Opus license. This does not imply Developer ID notarization.

The current-machine development root reuses already downloaded models and test projects. The bundled engine runs independently of that root. If the source checkout is absent on another machine, persistence defaults to `~/Library/Application Support/VoiceDock` and models must be downloaded in the app.

## Consequences
The app is larger, approximately 1.4GB before compression. A DMG is provided. Only ad-hoc signatures are available because this machine has no valid Developer ID identity. Production still requires nested Developer ID signing, notarization, complete dependency/license review and clean-machine verification.
