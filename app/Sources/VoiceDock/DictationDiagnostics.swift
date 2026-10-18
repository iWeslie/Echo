import Foundation

/// Last-session health only. Never persist speech, selected text, window titles or clipboard data.
@MainActor final class DictationDiagnostics {
  private var state: [String: Any] = [:]
  private var frames = 0
  private var peak = 0.0
  func begin(focus: String) {
    frames = 0
    peak = 0
    state = ["started_at": ISO8601DateFormatter().string(from: Date()),
             "partials": 0, "recognized_characters": 0, "focus": focus]
    note("connecting")
  }
  func audio(level: Double) {
    frames += 1
    peak = max(peak, level)
  }
  func partial(characters: Int, insertion: String) {
    state["partials"] = (state["partials"] as? Int ?? 0) + 1
    state["recognized_characters"] = characters
    note("recognizing", insertion: insertion)
  }
  func note(_ stage: String, insertion: String? = nil, characters: Int? = nil) {
    state["stage"] = stage
    state["audio_frames_20ms"] = frames
    state["peak_rms"] = peak
    if let insertion { state["insertion"] = insertion }
    if let characters { state["recognized_characters"] = characters }
    guard let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first,
          let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys])
    else { return }
    let directory = root.appendingPathComponent("VoiceDock")
    try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    try? data.write(to: directory.appendingPathComponent("dictation-status.json"), options: .atomic)
  }
}
