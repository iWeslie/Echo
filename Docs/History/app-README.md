# Native app

Swift 6, macOS 14+, arm64. Generate the Xcode project with `xcodegen generate`. The app uses SwiftUI, AppKit HUD panels, a listen-only CGEvent tap, AVAudioEngine, AX text insertion, Keychain and Swift Charts. Root UI state lives on MainActor; audio converter callbacks use a dedicated sendable wrapper.

Run `xcodebuild -project VoiceDock.xcodeproj -scheme VoiceDock CODE_SIGNING_ALLOWED=NO test`. Tests include the shared 200-case sentence corpus and conservative stable-text behavior. Permissions must be granted by the user in system settings; build success does not prove global insertion. See `../docs/STATUS.md` for missing integration behavior.
