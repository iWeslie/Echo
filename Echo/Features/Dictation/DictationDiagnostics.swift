import Foundation
import AppKit
import Darwin

/// Only Echo's own hypothesis/replacement may cross this boundary. Never
/// pass a complete editor value, selected text, a title, or clipboard contents.
struct DictationWriteEvent: Sendable {
  enum Kind: String, Sendable { case issued = "write_issued", confirmed = "write_confirmed", blocked = "write_blocked" }
  let kind: Kind
  let text: String?
  let status: String
  static func issued(_ text: String, method: String) -> Self {
    Self(kind: .issued, text: text, status: method)
  }
  static func confirmed(_ pending: PendingDictationWrite, method: String) -> Self {
    Self(kind: .confirmed, text: pending.mutation.replacement, status: method)
  }
  static func blocked(_ reason: String) -> Self { Self(kind: .blocked, text: nil, status: reason) }
}

/// Explicitly enabled local text tracing, separate from the numeric diagnostics.
@MainActor final class DictationTextTrace {
  nonisolated static let preferenceKey = "dictationTextTraceEnabled"
  static var folder: URL {
    AppPaths.dataDirectory.appendingPathComponent("DictationDebug", isDirectory: true)
  }
  private let defaults: UserDefaults
  private let writer: DictationTraceWriter
  private var session = ""
  private var application = ""
  private var started = 0.0
  init(directory: URL? = nil, defaults: UserDefaults = .standard,
       enableIfUnconfigured: Bool = false, fileLimit: Int = 4 * 1024 * 1024) {
    self.defaults = defaults
    writer = DictationTraceWriter(directory: directory ?? Self.folder, limit: fileLimit)
    if enableIfUnconfigured { DebugModePreferences.configure(defaults) }
  }
  func begin(application: String) {
    session = UUID().uuidString
    self.application = String(application.prefix(200))
    started = ProcessInfo.processInfo.systemUptime
    record("session_started")
  }
  func record(_ event: String, text: String? = nil, status: String? = nil) {
    guard !session.isEmpty, DebugModePreferences.enabled(defaults), defaults.bool(forKey: Self.preferenceKey) else { return }
    var row: [String: Any] = ["session_id": session, "event": event,
      "timestamp": ISO8601DateFormatter().string(from: Date()),
      "elapsed_ms": Int((ProcessInfo.processInfo.systemUptime - started) * 1000),
      "application_bundle_id": application]
    if let status { row["status"] = String(status.prefix(200)) }
    if let text {
      // Bound both each event and the writer's pending memory independently.
      let bounded = String(String.UnicodeScalarView(text.unicodeScalars.prefix(16_384)))
      row["text"] = bounded
      row["text_truncated"] = bounded.utf16.count != text.utf16.count
    }
    guard var data = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { return }
    data.append(0x0A)
    writer.append(data)
  }
  func flush() async { await writer.flush() }
}

/// Disk work never runs on the input/animation actor. One scheduled drain and at
/// most 64 bounded events prevent a slow disk from building an unbounded queue.
final class DictationTraceWriter: @unchecked Sendable {
  private let directory: URL
  private let limit: Int
  private let name: String
  private let queue = DispatchQueue(label: "Echo.dictation-text-trace", qos: .utility)
  private let lock = NSLock()
  private var pending: [Data] = []
  private var scheduled = false
  private var dropped = 0
  init(directory: URL, limit: Int, name: String = "dictation-text") {
    self.directory = directory; self.limit = max(1024, limit); self.name = name
  }
  func append(_ data: Data) {
    lock.lock()
    if pending.count == 64 { pending.removeFirst(); dropped += 1 }
    pending.append(data)
    let needsDrain = !scheduled
    scheduled = true
    lock.unlock()
    if needsDrain { queue.async { self.drain() } }
  }
  private func drain() {
    while true {
      lock.lock()
      guard !pending.isEmpty else { scheduled = false; lock.unlock(); return }
      let batch = pending; pending.removeAll(keepingCapacity: true)
      let lost = dropped; dropped = 0
      lock.unlock()
      if lost > 0 { write(Data("{\"event\":\"trace_events_dropped\",\"count\":\(lost)}\n".utf8)) }
      for data in batch { write(data) }
    }
  }
  private func write(_ data: Data) {
    let manager = FileManager.default
    let current = directory.appendingPathComponent(name + ".jsonl")
    let previous = directory.appendingPathComponent(name + ".previous.jsonl")
    do {
      try manager.createDirectory(at: directory, withIntermediateDirectories: true,
        attributes: [.posixPermissions: 0o700])
      let size = (try? manager.attributesOfItem(atPath: current.path)[.size] as? NSNumber)?.intValue ?? 0
      guard data.count <= limit else { return }
      if size + data.count > limit {
        if manager.fileExists(atPath: previous.path) { try manager.removeItem(at: previous) }
        try manager.moveItem(at: current, to: previous)
      }
      if !manager.fileExists(atPath: current.path) {
        guard manager.createFile(atPath: current.path, contents: nil,
          attributes: [.posixPermissions: 0o600]) else { return }
      }
      let file = try FileHandle(forWritingTo: current)
      defer { try? file.close() }
      try file.seekToEnd(); try file.write(contentsOf: data)
    } catch { /* Text tracing must never interrupt recording or writing. */ }
  }
  func flush() async {
    await withCheckedContinuation { continuation in
      queue.async { continuation.resume() }
    }
  }
}

/// Installed only at real app boot (or with isolated test defaults). The C
/// event tap can report Fn edges without waiting for the UI actor or probing apps.
final class PhysicalDictationTrace: @unchecked Sendable {
  private let lock = NSLock()
  private var writer: DictationTraceWriter?
  private var defaults: UserDefaults?
  fileprivate func configure(writer: DictationTraceWriter, defaults: UserDefaults) {
    lock.lock(); self.writer = writer; self.defaults = defaults; lock.unlock()
  }
  func record(_ stage: String, session: HeldDictationSession?, timestamp: Double, pending: Int) {
    lock.lock(); let writer = writer; let defaults = defaults; lock.unlock()
    guard let writer, let defaults, DebugModePreferences.enabled(defaults) else { return }
    var row: [String: Any] = ["event": stage, "unix_time": Date().timeIntervalSince1970, "event_uptime": timestamp,
      "recorded_uptime": ProcessInfo.processInfo.systemUptime, "pending_holds": pending]
    if let session { row["capture_id"] = session.id.uuidString }
    guard var bytes = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { return }
    bytes.append(10); writer.append(bytes)
  }
}

/// Bounded session health only. Never persist speech, selected text, window titles or clipboard data.
@MainActor final class DictationDiagnostics {
  private let directory: URL?
  private let textTrace: DictationTextTrace?
  private let controls: UserDefaults?
  init(directory: URL? = nil, textTrace: DictationTextTrace? = nil, controls: UserDefaults? = nil) {
    self.directory = directory
    self.textTrace = textTrace
    self.controls = controls
  }
  func flush() async {
    if pendingStatusWrite != nil {
      cancelPendingStatusWrite()
      persistStatus()
    }
    await textTrace?.flush()
  }
  func writeEvent(_ event: DictationWriteEvent) {
    if event.kind == .confirmed, started > 0, state["first_verified_write_ms"] == nil {
      state["first_verified_write_ms"] = (ProcessInfo.processInfo.systemUptime - started) * 1000
    }
    textTrace?.record(event.kind.rawValue, text: event.text, status: event.status)
  }
  func recognizedFinal(_ text: String) { textTrace?.record("recognized_final", text: text) }
  private var state: [String: Any] = [:]
  private var archived = false
  private var persistsSession = true
  private var frames = 0
  private var peak = 0.0
  private var started = 0.0
  private var finishing: Double?
  private var lastPartial: Double?
  private var revisionMetrics = DictationRevisionMetrics()
  private var pendingStatusWrite: Task<Void, Never>?
  private var statusWriteGeneration: UInt64 = 0
  func begin(focus: String, beganAt: Double? = nil, application: String = "", preparation: [String: Int] = [:]) {
    cancelPendingStatusWrite()
    archiveSession()
    textTrace?.begin(application: application)
    persistsSession = controls.map(DebugModePreferences.enabled) != false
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
    if !preparation.isEmpty { state["target_preparation"] = preparation }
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
    for key in ["refinement_failures", "cleanup_failed", "cleanup_deferred", "refinement_budget_exhausted",
                "filler_cleanup_enabled", "filler_cleanup_updates", "filler_removed_characters", "speech_detected",
                "realtime_priority_active", "refinement_skipped_for_latency"] {
      if let value = event[key] as? NSNumber { state[key] = value }
    }
    for (group, keys) in ["performance": ["max_decode_ms", "max_inbox_packets", "max_finish_ms", "max_decoder_init_ms", "max_owner_wait_ms", "speech_residency_mb", "coalesced_audio_packets", "first_decode_ms", "first_decode_pageins", "first_decode_disk_read_mb", "idle_asr_retained"],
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
  func processingProgress(_ event: [String: Any], capturedFrames: Int) {
    guard let processed = event["audio_processed_ms"] as? Double,
      processed.isFinite, processed >= 0 else { return }
    let lag = max(0, Double(capturedFrames) * 20 - processed)
    state["asr_audio_lag_ms"] = lag
    state["asr_max_audio_lag_ms"] = max(state["asr_max_audio_lag_ms"] as? Double ?? 0, lag)
    state["asr_progress_updates"] = (state["asr_progress_updates"] as? Int ?? 0) + 1
    // Keep these in memory until the normal partial/final snapshot. A pause
    // or cleaned filler must not create extra disk writes or UI invalidations.
  }
  func captureOutcome(_ session: HeldDictationSession) {
    state["capture_id"] = session.id.uuidString
    state["capture_cancelled"] = session.isCancelled
    state["capture_failure"] = session.failure ?? "none"
    state["capture_health"] = session.captureHealth
    state["capture_start_ms"] = session.captureStarted > 0 ? (session.captureStarted - session.began) * 1000 : -1
  }
  func queuedFor(milliseconds: Double) { state["capture_queue_wait_ms"] = milliseconds }
  func receivedPartial(text: String, contextualReview: Bool = false) {
    textTrace?.record("recognized_partial", text: text,
      status: contextualReview ? "context_review" : "acoustic")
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
  func editorObservation(_ counts: [String: Int], preparationRefreshes: Int = 0,
                         focusRecovery: [String: Int] = [:]) {
    if !focusRecovery.isEmpty { state["focus_recovery"] = focusRecovery }
    if preparationRefreshes > 0 { state["editor_preparation_refreshes"] = preparationRefreshes }
    let timings = counts.filter { key, _ in
      ["editor_read_", "write_guard_", "keyboard_post_"].contains(where: key.hasPrefix)
    }
    if !timings.isEmpty { state["editor_write_timings"] = timings }
    let failures = counts.filter { timings[$0.key] == nil }
    guard !failures.isEmpty else { return }
    // Only the first failed write in this hold. The type enforces numeric values.
    if state["editor_write_observation"] == nil { state["editor_write_observation"] = failures }
  }
  func partial(characters: Int, insertion: String, writeDurationMS: Double) {
    if state["first_write_issue"] == nil,
      !["paste_revision_verified", "keyboard_revision_verified", "ax_write_verified", "verified_unchanged", "waiting_for_editor", "waiting_for_focus", "waiting_for_final", "fallback_write_sent", "direct_write_sent", "copied", CaretOwnedDictationWriter.unconfirmedFinalStatus].contains(insertion) {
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
    let previous = state["stage"] as? String
    if let previous,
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
        if let failure = state["capture_failure"] as? String, failure != "none" {
          state["no_text_reason"] = failure
        } else if frames > 0 && peak == 0 {
          state["no_text_reason"] = "microphone_zero_signal"
        } else if let speech = state["speech_detected"] as? Bool {
          state["no_text_reason"] = speech ? "recognizer_empty_result" : "no_speech_detected"
        } else {
          state["no_text_reason"] = "empty_result_speech_unknown"
        }
        state["insertion"] = "no_text_to_insert"
      } else if !["keyboard_revision_verified", "ax_write_verified", "paste_revision_verified",
                   "verified_unchanged", "direct_write_sent", "preview_only",
                   CaretOwnedDictationWriter.unconfirmedFinalStatus].contains(method) {
        state["no_text_reason"] = "editor_write_unconfirmed"
        if state["first_write_issue"] == nil { state["first_write_issue"] = method }
      }
    }
    guard persistsSession, controls.map(DebugModePreferences.enabled) != false else {
      cancelPendingStatusWrite()
      return
    }
    // The engine uses stage changes as a realtime busy/idle gate. Persist those
    // immediately; only repeated numeric snapshots within recognition can wait.
    // Keep a fixed deadline, so continuous speech cannot postpone it forever.
    if stage == "recognizing" && previous == "recognizing" {
      scheduleStatusWrite()
      return
    }
    cancelPendingStatusWrite()
    persistStatus()
    if ["finished", "cancelled", "recognition_error", "capture_or_connection_error"].contains(stage) {
      textTrace?.record(stage, status: insertion ?? stage)
      archiveSession()
    }
  }
  private func cancelPendingStatusWrite() {
    statusWriteGeneration &+= 1
    pendingStatusWrite?.cancel()
    pendingStatusWrite = nil
  }
  private func scheduleStatusWrite() {
    guard persistsSession, controls.map(DebugModePreferences.enabled) != false,
      pendingStatusWrite == nil else { return }
    let generation = statusWriteGeneration
    pendingStatusWrite = Task { [weak self] in
      do { try await Task.sleep(for: .milliseconds(200)) } catch { return }
      guard let self, !Task.isCancelled, self.statusWriteGeneration == generation else { return }
      self.pendingStatusWrite = nil
      self.persistStatus()
    }
  }
  private func persistStatus() {
    guard persistsSession, controls.map(DebugModePreferences.enabled) != false else { return }
    guard let directory = directory ?? Optional(AppPaths.dataDirectory),
          let data = try? JSONSerialization.data(withJSONObject: state, options: [.prettyPrinted, .sortedKeys])
    else { return }
    try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    try? data.write(to: directory.appendingPathComponent("dictation-status.json"), options: .atomic)
  }
  private func archiveSession() {
    guard persistsSession, controls.map(DebugModePreferences.enabled) != false else { return }
    guard !archived, !state.isEmpty,
      let directory = directory ?? Optional(AppPaths.dataDirectory) else { return }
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

/// One persisted switch controls optional debug writers; no UI-tree probes.
enum DebugModePreferences {
  static let mode = "debugModeEnabled"
  static let performance = "debugPerformanceEnabled"
  static func enabled(_ defaults: UserDefaults) -> Bool {
    defaults.object(forKey: mode) == nil || defaults.bool(forKey: mode)
  }
  static func configure(_ defaults: UserDefaults) {
    if defaults.object(forKey: mode) == nil { defaults.set(true, forKey: mode) }
    if defaults.object(forKey: performance) == nil { defaults.set(true, forKey: performance) }
    if defaults.object(forKey: DictationTextTrace.preferenceKey) == nil {
      defaults.set(true, forKey: DictationTextTrace.preferenceKey)
    }
  }
}

@MainActor final class DebugModeController: ObservableObject {
  @Published private(set) var collecting = false
  @Published private(set) var residentMB = 0.0
  @Published private(set) var mainDelayMS = 0.0
  @Published private(set) var previousUnclean = false
  private let defaults: UserDefaults
  let directory: URL
  private let performance: DictationTraceWriter
  private let events: DictationTraceWriter
  private var monitor: Task<Void, Never>?
  private var terminationObserver: NSObjectProtocol?
  private var activeRun = false
  private weak var engine: EngineClient?
  init(defaults: UserDefaults = .standard, directory: URL = DictationTextTrace.folder) {
    self.defaults = defaults; self.directory = directory
    performance = DictationTraceWriter(directory: directory, limit: 2 * 1024 * 1024, name: "performance")
    events = DictationTraceWriter(directory: directory, limit: 2 * 1024 * 1024, name: "lifecycle")
  }
  func start(engine: EngineClient) {
    self.engine = engine
    DebugModePreferences.configure(defaults)
    engine.onDebugEvent = { [weak self] event, values in self?.record(event, values: values) }
    if terminationObserver == nil {
      terminationObserver = NotificationCenter.default.addObserver(
        forName: NSApplication.willTerminateNotification, object: nil, queue: .main) { [weak self] _ in
          MainActor.assumeIsolated { self?.finish() }
        }
    }
    applySettings()
  }
  func applySettings() {
    monitor?.cancel(); monitor = nil
    collecting = DebugModePreferences.enabled(defaults)
    guard collecting else { finishRun(); return }
    if !activeRun {
      let marker = directory.appendingPathComponent("run-state.json")
      let previous = (try? Data(contentsOf: marker)).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
      previousUnclean = previous?["clean_exit"] as? Bool == false
      activeRun = true
      saveRun(clean: false)
      record(previousUnclean ? "previous_run_unclean" : "debug_started")
    }
    guard defaults.bool(forKey: DebugModePreferences.performance) else { return }
    monitor = Task { [weak self] in
      var previous = ProcessInfo.processInfo.systemUptime
      while !Task.isCancelled {
        do { try await Task.sleep(for: .seconds(2)) } catch { return }
        guard let self, !Task.isCancelled else { return }
        let now = ProcessInfo.processInfo.systemUptime
        self.sample(delayMS: max(0, now - previous - 2) * 1000)
        previous = now
      }
    }
  }
  func sample(delayMS: Double) {
    guard DebugModePreferences.enabled(defaults), defaults.bool(forKey: DebugModePreferences.performance) else { return }
    residentMB = Self.footprintMB()
    mainDelayMS = delayMS
    var row: [String: Any] = ["event": "performance", "timestamp": ISO8601DateFormatter().string(from: Date()),
      "ui_footprint_mb": residentMB, "main_actor_delay_ms": delayMS]
    if let health = engine?.health {
      row["engine_memory_mb_cached"] = health.memory_mb
      row["loaded_model_count_cached"] = health.models.filter { $0.state == "loaded" }.count
    }
    append(row, to: performance)
  }
  func attach(to hotkey: HotkeyService) {
    hotkey.physicalTrace.configure(writer: events, defaults: defaults)
  }
  func record(_ event: String, values: [String: Int] = [:], capture: UUID? = nil) {
    guard activeRun, DebugModePreferences.enabled(defaults) else { return }
    var row: [String: Any] = ["event": event, "timestamp": ISO8601DateFormatter().string(from: Date()), "metrics": values]
    if let capture { row["capture_id"] = capture.uuidString }
    append(row, to: events)
  }
  private func append(_ row: [String: Any], to writer: DictationTraceWriter) {
    guard var data = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { return }
    data.append(10); writer.append(data)
  }
  private static func footprintMB() -> Double {
    var info = task_vm_info_data_t()
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let result = withUnsafeMutablePointer(to: &info) { pointer in
      pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
        task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
      }
    }
    return result == KERN_SUCCESS ? Double(info.phys_footprint) / 1_048_576 : 0
  }
  private func saveRun(clean: Bool) {
    let row: [String: Any] = ["pid": ProcessInfo.processInfo.processIdentifier,
      "updated_at": ISO8601DateFormatter().string(from: Date()), "clean_exit": clean]
    guard let data = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { return }
    try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let path = directory.appendingPathComponent("run-state.json")
    try? data.write(to: path, options: .atomic)
    try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
  }
  private func finishRun() {
    guard activeRun else { return }
    saveRun(clean: true); activeRun = false
  }
  func finish() {
    record("app_normal_exit"); finishRun(); monitor?.cancel(); monitor = nil
    if let terminationObserver { NotificationCenter.default.removeObserver(terminationObserver) }
    terminationObserver = nil
  }
  func flush() async { await events.flush(); await performance.flush() }
  func export(includeText: Bool, memory: Data? = nil) async throws -> URL {
    await flush()
    var manifest: [String: Any] = ["created_at": ISO8601DateFormatter().string(from: Date()),
      "app_version": Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown",
      "os_version": ProcessInfo.processInfo.operatingSystemVersionString,
      "debug_mode": DebugModePreferences.enabled(defaults), "includes_dictation_text": includeText,
      "editor_structure_probes": false, "audio_included": false,
      "previous_unclean_exit": previousUnclean, "memory_history_included": memory != nil,
      "unclean_exit_note": "An unclean exit may also be a forced quit or shutdown; it is not proof of a crash."]
    manifest["models"] = engine?.health?.models.map { ["id": $0.id, "state": $0.state] } ?? []
    let bytes = try JSONSerialization.data(withJSONObject: manifest, options: [.prettyPrinted, .sortedKeys])
    let source = directory
    return try await Task.detached(priority: .utility) {
      try DebugReportArchive.build(source: source, manifest: bytes, memory: memory, includeText: includeText)
    }.value
  }
}

enum DebugReportArchive {
  static func build(source: URL, manifest: Data, memory: Data?, includeText: Bool, crashDirectory: URL? = nil) throws -> URL {
    let manager = FileManager.default
    let exports = source.deletingLastPathComponent().appendingPathComponent("DebugExports")
    try manager.createDirectory(at: exports, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let id = UUID().uuidString
    let staging = exports.appendingPathComponent("." + id)
    try manager.createDirectory(at: staging, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    defer { try? manager.removeItem(at: staging) }
    try manifest.write(to: staging.appendingPathComponent("manifest.json"))
    if let memory { try memory.write(to: staging.appendingPathComponent("memory-history.json")) }
    var names = ["performance.jsonl", "performance.previous.jsonl", "lifecycle.jsonl", "lifecycle.previous.jsonl", "run-state.json"]
    if includeText { names += ["dictation-text.jsonl", "dictation-text.previous.jsonl"] }
    for name in names {
      let file = source.appendingPathComponent(name)
      guard let size = (try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize, size <= 4 * 1024 * 1024 else { continue }
      let snapshot = try Data(contentsOf: file)
      guard snapshot.count <= 4 * 1024 * 1024 else { continue }
      if name.hasSuffix(".jsonl") {
        // Concurrent appends must not leave an incomplete JSON line in a report.
        guard let end = snapshot.lastIndex(of: 10) else { continue }
        try snapshot.prefix(through: end).write(to: staging.appendingPathComponent(name))
      } else {
        try snapshot.write(to: staging.appendingPathComponent(name))
      }
    }
    for name in ["dictation-status.json", "dictation-sessions.json"] {
      let file = source.deletingLastPathComponent().appendingPathComponent(name)
      guard let size = (try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize, size <= 2 * 1024 * 1024,
        let bytes = try? Data(contentsOf: file), let object = try? JSONSerialization.jsonObject(with: bytes) else { continue }
      let filtered = sanitize(object)
      try JSONSerialization.data(withJSONObject: filtered, options: [.sortedKeys]).write(to: staging.appendingPathComponent(name))
    }
    let reports = crashDirectory ?? manager.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/DiagnosticReports")
    let crashes = crashHeaders(in: reports)
    try JSONSerialization.data(withJSONObject: crashes, options: [.sortedKeys]).write(to: staging.appendingPathComponent("crash-summary.json"))
    let destination = exports.appendingPathComponent("Echo-Debug-" + id + ".zip")
    let process = Process(); process.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
    process.arguments = ["-c", "-k", "--norsrc", staging.path, destination.path]
    process.standardOutput = FileHandle.nullDevice; process.standardError = FileHandle.nullDevice
    try process.run(); process.waitUntilExit()
    guard process.terminationStatus == 0 else { throw CocoaError(.fileWriteUnknown) }
    try manager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: destination.path)
    return destination
  }
  static func sanitize(_ object: Any) -> Any {
    if let rows = object as? [Any] { return rows.map(sanitize) }
    guard let row = object as? [String: Any] else { return NSNull() }
    let stringKeys: Set<String> = ["started_at", "stage", "insertion", "capture_id", "capture_failure", "no_text_reason", "first_write_issue", "application_bundle_id", "focus"]
    var result: [String: Any] = [:]
    for (key, value) in row {
      if let value = value as? NSNumber { result[key] = value }
      else if stringKeys.contains(key), let value = value as? String { result[key] = String(value.prefix(200)) }
      else if let counts = value as? [String: NSNumber] { result[key] = counts }
    }
    return result
  }
  static func crashHeaders(in directory: URL) -> [[String: String]] {
    let files = ((try? FileManager.default.contentsOfDirectory(at: directory,
      includingPropertiesForKeys: nil)) ?? []).filter { $0.lastPathComponent.hasPrefix("Echo-") && $0.pathExtension == "ips" }
      .sorted { $0.lastPathComponent > $1.lastPathComponent }.prefix(20)
    return files.compactMap { file in
      guard let handle = try? FileHandle(forReadingFrom: file) else { return nil }
      defer { try? handle.close() }
      guard let data = try? handle.read(upToCount: 4096), let first = data.split(separator: 10).first,
        let header = try? JSONSerialization.jsonObject(with: Data(first)) as? [String: Any],
        header["app_name"] as? String == "Echo" else { return nil }
      var row = ["report": file.lastPathComponent]
      for key in ["timestamp", "app_version", "bug_type", "bundleID"] {
        if let value = header[key] as? String { row[key] = String(value.prefix(200)) }
      }
      return row
    }
  }
}
