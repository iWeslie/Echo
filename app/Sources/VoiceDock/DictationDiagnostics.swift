import Foundation

/// Bounded session health only. Never persist speech, selected text, window titles or clipboard data.
@MainActor final class DictationDiagnostics {
  private let directory: URL?
  init(directory: URL? = nil) { self.directory = directory }
  private var state: [String: Any] = [:]
  private var archived = false
  private var frames = 0
  private var peak = 0.0
  private var started = 0.0
  private var finishing: Double?
  private var lastPartial: Double?
  private var revisionMetrics = DictationRevisionMetrics()
  func begin(focus: String, beganAt: Double? = nil, application: String = "") {
    archiveSession()
    archived = false
    started = beganAt ?? ProcessInfo.processInfo.systemUptime
    finishing = nil
    lastPartial = nil
    frames = 0
    peak = 0
    revisionMetrics = DictationRevisionMetrics()
    state = ["started_at": ISO8601DateFormatter().string(from: Date()),
             "partials": 0, "recognized_characters": 0, "focus": focus]
    if !application.isEmpty { state["application_bundle_id"] = String(application.prefix(200)) }
    note("connecting")
  }
  func audio(level: Double) {
    frames += 1
    peak = max(peak, level)
  }
  func bufferedAudio(frames: Int, peak: Double) {
    self.frames = frames
    self.peak = peak
  }
  func processingSummary(_ event: [String: Any]) {
    for key in ["refinement_failures", "cleanup_failed", "refinement_budget_exhausted",
                "filler_cleanup_enabled", "filler_cleanup_updates", "filler_removed_characters", "speech_detected"] {
      if let value = event[key] as? NSNumber { state[key] = value }
    }
    for (group, keys) in ["performance": ["max_decode_ms", "max_inbox_packets"],
                          "latency_ms": ["tail", "second_pass"]] {
      guard let values = event[group] as? [String: Any] else { continue }
      for key in keys {
        if let value = values[key] as? NSNumber { state[group + "_" + key] = value }
      }
    }
  }
  func captureStarted(milliseconds: Double, targetReadyMS: Double) {
    state["capture_start_ms"] = milliseconds
    state["target_ready_ms"] = targetReadyMS
  }
  func captureOutcome(_ session: HeldDictationSession) {
    state["capture_id"] = session.id.uuidString
    state["capture_cancelled"] = session.isCancelled
    state["capture_failure"] = session.failure ?? "none"
    state["capture_start_ms"] = session.captureStarted > 0 ? (session.captureStarted - session.began) * 1000 : -1
  }
  func queuedFor(milliseconds: Double) { state["capture_queue_wait_ms"] = milliseconds }
  func receivedPartial(text: String, contextualReview: Bool = false) {
    let characters = text.count
    revisionMetrics.observe(text)
    state["recognition_correction_events"] = revisionMetrics.corrections
    state["maximum_revised_characters"] = revisionMetrics.maximumRevisedCharacters
    state["recognized_whitespace_characters"] = revisionMetrics.whitespaceCharacters
    if contextualReview {
      state["context_review_updates"] = (state["context_review_updates"] as? Int ?? 0) + 1
    }
    let now = ProcessInfo.processInfo.systemUptime
    state["received_partials"] = (state["received_partials"] as? Int ?? 0) + 1
    if characters > 0 && state["first_partial_ms"] == nil {
      state["first_partial_ms"] = (now - started) * 1000
    }
    if let lastPartial {
      state["max_partial_gap_ms"] = max(state["max_partial_gap_ms"] as? Double ?? 0, (now - lastPartial) * 1000)
    }
    lastPartial = now
  }
  func languagePolicy(_ summary: [String: Any]?) {
    if let rejected = summary?["rejected_updates"] as? Int {
      state["language_rejected_updates"] = rejected
    }
  }
  func contextReview(_ summary: [String: Any]?) {
    guard let summary else { return }
    for key in ["available", "attempts", "accepted", "failures", "warm_started", "warm_ready",
                "cancelled_at_release", "deferred_busy", "deferred_short", "deferred_unchanged",
                "deferred_growth", "deferred_audio"] {
      if let value = summary[key] as? NSNumber { state["context_review_" + key] = value }
    }
  }
  func editorObservation(_ counts: [String: Int], preparationRefreshes: Int = 0) {
    if preparationRefreshes > 0 { state["editor_preparation_refreshes"] = preparationRefreshes }
    guard !counts.isEmpty else { return }
    // Only the first failed write in this hold. The type enforces numeric values.
    if state["editor_write_observation"] == nil { state["editor_write_observation"] = counts }
  }
  func partial(characters: Int, insertion: String, writeDurationMS: Double) {
    if state["first_write_issue"] == nil,
      !["paste_revision_verified", "keyboard_revision_verified", "ax_write_verified", "verified_unchanged", "waiting_for_editor", "fallback_write_sent", "direct_write_sent", "copied"].contains(insertion) {
      state["first_write_issue"] = insertion
    }
    state["max_write_ms"] = max(state["max_write_ms"] as? Double ?? 0, writeDurationMS)
    if characters > 0 && ["paste_revision_verified", "keyboard_revision_verified", "ax_write_verified"].contains(insertion)
      && state["first_verified_write_ms"] == nil {
      state["first_verified_write_ms"] = (ProcessInfo.processInfo.systemUptime - started) * 1000
    }
    state["partials"] = (state["partials"] as? Int ?? 0) + 1
    state["recognized_characters"] = characters
    note("recognizing", insertion: insertion)
  }
  func note(_ stage: String, insertion: String? = nil, characters: Int? = nil) {
    if let previous = state["stage"] as? String,
      ["finished", "cancelled", "recognition_error", "capture_or_connection_error"].contains(previous) { return }
    if stage == "finishing" && finishing == nil { finishing = ProcessInfo.processInfo.systemUptime }
    if stage == "finished", let finishing {
      state["release_to_final_ms"] = (ProcessInfo.processInfo.systemUptime - finishing) * 1000
    }
    state["stage"] = stage
    state["audio_frames_20ms"] = frames
    state["peak_rms"] = peak
    if let insertion { state["insertion"] = insertion }
    if let characters { state["recognized_characters"] = characters }
    if stage == "finished" {
      let count = state["recognized_characters"] as? Int ?? 0
      let method = state["insertion"] as? String ?? ""
      if count == 0 {
        if let speech = state["speech_detected"] as? Bool {
          state["no_text_reason"] = speech ? "recognizer_empty_result" : "no_speech_detected"
        } else {
          state["no_text_reason"] = "empty_result_speech_unknown"
        }
        state["insertion"] = "no_text_to_insert"
      } else if !["keyboard_revision_verified", "ax_write_verified", "paste_revision_verified",
                   "verified_unchanged", "direct_write_sent", "preview_only"].contains(method) {
        state["no_text_reason"] = "editor_write_unconfirmed"
        if state["first_write_issue"] == nil { state["first_write_issue"] = method }
      }
    }
    guard let directory = directory ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?.appendingPathComponent("VoiceDock"),
          let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys])
    else { return }
    try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    try? data.write(to: directory.appendingPathComponent("dictation-status.json"), options: .atomic)
    if ["finished", "cancelled", "recognition_error", "capture_or_connection_error"].contains(stage) {
      archiveSession()
    }
  }
  private func archiveSession() {
    guard !archived, !state.isEmpty,
      let directory = directory ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?.appendingPathComponent("VoiceDock") else { return }
    let path = directory.appendingPathComponent("dictation-sessions.json")
    var sessions = (try? Data(contentsOf: path)).flatMap {
      try? JSONSerialization.jsonObject(with: $0) as? [[String: Any]]
    } ?? []
    sessions.append(state)
    guard let data = try? JSONSerialization.data(withJSONObject: Array(sessions.suffix(100)), options: [.sortedKeys]) else { return }
    try? data.write(to: path, options: .atomic)
    archived = true
  }
}
