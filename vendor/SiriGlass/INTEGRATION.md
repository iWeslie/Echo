# SiriGlass integration

User-provided source copied from `/Users/iweslie/Documents/Claude/Siri9/files/SiriGlass.zip`.
Original archive SHA-256: `543f1819d644d99f1095f53fbf9d1502ebeb6044302339d8661402dfce5957e8`.
`SiriGlass.zip` is byte-identical; `original/` preserves the source, README and build metadata. Prebuilt app and Finder metadata are retained only inside the original archive, not executed or bundled into VoiceDock.

Production files are under `app/Sources/VoiceDock/SiriGlass/`. Wave model, shaders, glow, EDR, display timing, envelope-driven variable blur and performance controls are reused. Swift 6 actor annotations, isolated resource cleanup and macOS 15 availability guards adapt the Swift 5 standalone source to this project. The standalone App and AudioLevelMonitor are not linked. VoiceDock's existing gated microphone RMS drives the same -55/-12 dBFS mapping; no extra microphone or permission request is created. The HUD uses the provided 640x168 pt canvas, remains nonactivating/click-through and immediately hides on Fn release. Metal's unavailable path uses the existing waveform fallback.

The provided variable blur uses private Core Animation classes and preserves the original pure-light fallback when unavailable. This is the existing local build, not an App Store submission.
