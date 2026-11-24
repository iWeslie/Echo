import AppKit
import Darwin
import XCTest
@testable import VoiceDock

final class HotkeyTests: XCTestCase {
  @MainActor func testEmptyFinalSeparatesCaptureFailureAndExactZeroSignalFromSilence() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    for failed in [false, true] {
      diagnostics.begin(focus: "editable")
      diagnostics.bufferedAudio(frames: 30, peak: 0)
      let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
      defer { session.finishPriorityActivity() }
      if failed { session.fail("microphone_start_failed", errorCode: 560227702) }
      diagnostics.captureOutcome(session)
      diagnostics.processingSummary(["speech_detected": false])
      diagnostics.note("finished", characters: 0)
      let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
        directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
      XCTAssertEqual(state["no_text_reason"] as? String, failed ? "microphone_start_failed" : "microphone_zero_signal")
      XCTAssertEqual((state["capture_health"] as? [String: Int])?["capture_error_code"], failed ? 560227702 : 0)
    }
  }
  @MainActor func testRecoveredInitialFocusIsNotReportedAsARecognitionOrWriteFailure() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    diagnostics.begin(focus: "focus_query_-25212", application: "com.anthropic.claudefordesktop")
    diagnostics.partial(characters: 2, insertion: "waiting_for_focus", writeDurationMS: 1)
    diagnostics.editorObservation([:], focusRecovery: ["attempts": 2, "bridge_result": 0, "recovered": 1])
    diagnostics.partial(characters: 21, insertion: "keyboard_revision_verified", writeDurationMS: 1)
    diagnostics.note("finished", insertion: "keyboard_revision_verified", characters: 21)
    let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
      directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
    XCTAssertEqual((state["focus_recovery"] as? [String: Int])?["recovered"], 1)
    XCTAssertNotNil(state["first_verified_write_ms"])
    XCTAssertNil(state["first_write_issue"])
    XCTAssertNil(state["no_text_reason"])
  }
  @MainActor func testAudioProgressSeparatesComputeLagFromUnchangedWords() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    diagnostics.begin(focus: "editable")
    diagnostics.processingProgress(["audio_processed_ms": 320.0], capturedFrames: 50)
    diagnostics.processingProgress(["audio_processed_ms": 800.0], capturedFrames: 50)
    diagnostics.processingProgress(["audio_processed_ms": Double.nan], capturedFrames: 50)
    diagnostics.note("finished", insertion: "verified_unchanged", characters: 0)
    let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
      directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
    XCTAssertEqual(state["asr_audio_lag_ms"] as? Double, 200)
    XCTAssertEqual(state["asr_max_audio_lag_ms"] as? Double, 680)
    XCTAssertEqual(state["asr_progress_updates"] as? Int, 2)
    XCTAssertNil(state["received_partials"], "Progress must not manufacture words")
  }
  @MainActor func testEmptyFinalDistinguishesNoSpeechFromEmptyRecognition() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    for (speech, reason) in [(false, "no_speech_detected"), (true, "recognizer_empty_result")] {
      diagnostics.begin(focus: "editable")
      diagnostics.bufferedAudio(frames: 200, peak: 0.04)
      diagnostics.processingSummary(["speech_detected": speech])
      diagnostics.note("finished", insertion: "direct_write_sent", characters: 0)
      let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
        directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
      XCTAssertEqual(state["no_text_reason"] as? String, reason)
      XCTAssertEqual(state["insertion"] as? String, "no_text_to_insert")
      XCTAssertNil(state["first_verified_write_ms"])
    }
  }
  @MainActor func testFinalOnlyWriteFailureIsNotLostWhenNoPartialWasWritten() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    diagnostics.begin(focus: "editable")
    diagnostics.processingSummary(["speech_detected": true])
    diagnostics.note("finished", insertion: "target_value_changed", characters: 36)
    let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
      directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
    XCTAssertEqual(state["first_write_issue"] as? String, "target_value_changed")
    XCTAssertEqual(state["no_text_reason"] as? String, "editor_write_unconfirmed")
    XCTAssertEqual(state["recognized_characters"] as? Int, 36)
  }
  @MainActor func testEditorFailureEvidenceKeepsFirstCountsAndTargetApplicationAcrossArchive() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    diagnostics.begin(focus: "editable", application: "com.anthropic.claudefordesktop")
    diagnostics.editorObservation(["editor_read_max_ms": 45, "editor_read_count": 1])
    diagnostics.editorObservation(DictationWriteObservation.counts(
      expected: "private speech", actual: "private change", selection: NSRange(location: 2, length: 0)),
      preparationRefreshes: 2)
    diagnostics.editorObservation(["expected_utf16": 999])
    diagnostics.partial(characters: 14, insertion: "target_value_changed", writeDurationMS: 1)
    diagnostics.note("finished", insertion: "target_value_changed", characters: 14)
    let data = try Data(contentsOf: directory.appendingPathComponent("dictation-sessions.json"))
    let sessions = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [[String: Any]])
    let state = try XCTUnwrap(sessions.last)
    XCTAssertEqual(state["application_bundle_id"] as? String, "com.anthropic.claudefordesktop")
    XCTAssertEqual(state["editor_preparation_refreshes"] as? Int, 2)
    let counts = try XCTUnwrap(state["editor_write_observation"] as? [String: Int])
    XCTAssertEqual(counts["expected_utf16"], 14)
    XCTAssertEqual(counts["first_difference_utf16"], 8)
    XCTAssertNil(counts["editor_read_max_ms"])
    XCTAssertEqual((state["editor_write_timings"] as? [String: Int])?["editor_read_max_ms"], 45)
    XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("private speech"))
    XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("private change"))
    diagnostics.begin(focus: "new")
    diagnostics.note("finished", insertion: "verified_unchanged", characters: 2)
    let next = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
      directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
    XCTAssertNil(next["application_bundle_id"])
    XCTAssertNil(next["editor_write_observation"])
    XCTAssertNil(next["editor_preparation_refreshes"])
    XCTAssertNil(next["no_text_reason"])
  }
  @MainActor func testTestHostCannotAutomaticallyStartGlobalShortcutOrEngine() {
    XCTAssertTrue(VoiceDockApp.isRunningUnitTests,
      "The hosted test app must detect XCTest before its window starts services")
  }
  @MainActor func testRealCEventCallbackRunsOnBackgroundThreadWithoutActorTrap() async {
    let hotkey = HotkeyService()
    let result = await Task.detached {
      let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
      let ref = Unmanaged.passUnretained(hotkey).toOpaque()
      let physicalSource = CGEventSource(stateID: .privateState)!
      let ownSource = CGEventSource(stateID: .privateState)!
      ownSource.userData = VoiceDockInputEvent.tag
      var states: [Bool] = []
      for _ in 0..<20 {
        let event = CGEvent(keyboardEventSource: physicalSource, virtualKey: 63, keyDown: true)!
        event.type = .flagsChanged
        event.flags = .maskSecondaryFn
        _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, event, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
        let own = CGEvent(keyboardEventSource: ownSource, virtualKey: 0, keyDown: true)!
        _ = callback(OpaquePointer(bitPattern: 1)!, .keyDown, own, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
        let release = CGEvent(keyboardEventSource: physicalSource, virtualKey: 63, keyDown: false)!
        release.type = .flagsChanged
        release.flags = []
        _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, release, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
      }
      return (pthread_main_np() != 0, states, hotkey.fnAudioWindow.generation)
    }.value
    XCTAssertFalse(result.0)
    XCTAssertEqual(result.1, Array(repeating: [true, true, false], count: 20).flatMap { $0 })
    XCTAssertEqual(result.2, 20)
  }
  @MainActor func testPhysicalCallbackKeepsFastPressReleaseOrderWhenMainActorIsBusy() async {
    let hotkey = HotkeyService()
    hotkey.holdMs = 0
    var transitions: [String] = []
    hotkey.onDown = { transitions.append("down") }
    hotkey.onUp = { transitions.append("up") }
    await Task.detached {
      let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
      let ref = Unmanaged.passUnretained(hotkey).toOpaque()
      for _ in 0..<30 {
        for down in [true, false] {
          let event = CGEvent(keyboardEventSource: nil, virtualKey: 63, keyDown: down)!
          event.type = .flagsChanged
          event.flags = down ? .maskSecondaryFn : []
          _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, event, ref)
        }
      }
    }.value
    for _ in 0..<100 where transitions.count < 60 {
      try? await Task.sleep(for: .milliseconds(5))
    }
    XCTAssertEqual(transitions, Array(repeating: ["down", "up"], count: 30).flatMap { $0 })
  }
  @MainActor func testSessionHistoryRetainsBoundedNumericEvidenceAcrossSubsequentHolds() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    for index in 0..<120 {
      diagnostics.begin(focus: "editable")
      diagnostics.captureStarted(milliseconds: 20, targetReadyMS: 300)
      diagnostics.bufferedAudio(frames: 50, peak: 0.2)
      diagnostics.receivedPartial(text: "private speech \(index)")
      diagnostics.note("finished", insertion: "focus_changed", characters: index)
      diagnostics.note("finished")
    }
    let data = try Data(contentsOf: directory.appendingPathComponent("dictation-sessions.json"))
    let sessions = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [[String: Any]])
    XCTAssertEqual(sessions.count, 100)
    XCTAssertEqual(sessions.first?["recognized_characters"] as? Int, 20)
    XCTAssertEqual(sessions.last?["recognized_characters"] as? Int, 119)
    XCTAssertEqual(sessions.last?["capture_start_ms"] as? Int, 20)
    XCTAssertEqual(sessions.last?["target_ready_ms"] as? Int, 300)
    XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("private speech"))
  }
  @MainActor func testOwnDictationKeystrokesCannotCancelFnHold() async {
    let hotkey = HotkeyService()
    hotkey.holdMs = 0
    var started = 0
    var ended = 0
    var cancelled = 0
    hotkey.onDown = { started += 1 }
    hotkey.onUp = { ended += 1 }
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    for _ in 0..<400 {
      if started == 1 { break }
      try? await Task.sleep(for: .milliseconds(5))
    }
    hotkey.handle(type: .keyDown, code: 0, flags: 0, sourceTag: VoiceDockInputEvent.tag)
    hotkey.handle(type: .keyUp, code: 0, flags: 0, sourceTag: VoiceDockInputEvent.tag)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(started, 1)
    XCTAssertEqual(ended, 1)
    XCTAssertEqual(cancelled, 0)
  }
  @MainActor func testRealTypingStillCancelsFnHold() async {
    let hotkey = HotkeyService()
    hotkey.holdMs = 0
    var cancelled = 0
    var started = 0
    hotkey.onDown = { started += 1 }
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    for _ in 0..<400 {
      if started == 1 { break }
      try? await Task.sleep(for: .milliseconds(5))
    }
    XCTAssertEqual(started, 1)
    hotkey.handle(type: .keyDown, code: 0, flags: 0)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(cancelled, 1)
  }
  @MainActor func testFnStartsSynchronouslyWithoutHoldDelay() {
    let hotkey = HotkeyService()
    var count = 0
    hotkey.onDown = { count += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    XCTAssertEqual(count, 1)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
  }
  @MainActor func testInterruptedEventTapFinishesCurrentHoldAndAcceptsNextPress() {
    let hotkey = HotkeyService()
    var down = 0; var up = 0
    hotkey.onDown = { down += 1 }; hotkey.onUp = { up += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    hotkey.handle(type: .tapDisabledByTimeout, code: 0, flags: 0)
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(down, 2); XCTAssertEqual(up, 2)
  }
  @MainActor func testUnmatchedFnReleaseCannotCancelAnotherSession() {
    let hotkey = HotkeyService()
    var cancelled = 0
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(cancelled, 0)
  }
  @MainActor func testAnotherPressCannotRetargetPendingRecognition() {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: directory))
    store.recording = true
    store.insertion.appName = "original target"
    store.hotkey.onPress?()
    XCTAssertEqual(store.insertion.appName, "original target")
    XCTAssertFalse(store.hud.isPresented)
  }
  @MainActor func testReleasedHUDCannotReappearForLateCorrection() {
    let hud = HUDController()
    hud.show("正在聆听")
    XCTAssertTrue(hud.isPresented)
    XCTAssertTrue(hud.panel?.isVisible == true)
    XCTAssertEqual(hud.panel?.animationBehavior, NSWindow.AnimationBehavior.none)
    XCTAssertFalse(hud.panel?.hasShadow ?? true)
    XCTAssertFalse(hud.panel?.hidesOnDeactivate ?? true)
    XCTAssertFalse(hud.panel?.isOpaque ?? true)
    hud.hide()
    hud.offer("后到的修正", button: "替换") {}
    XCTAssertFalse(hud.isPresented)
    XCTAssertFalse(hud.panel?.isVisible ?? true)
  }
  @MainActor func testIdleFnReleaseCannotMarkAnotherSessionAsFinishing() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    let store = AppState(dictationDiagnostics: diagnostics)
    diagnostics.begin(focus: "test")
    store.hud.show("按下后尚未启动收音")
    XCTAssertTrue(store.hud.isPresented)
    let path = directory.appendingPathComponent("dictation-status.json")
    let before = try Data(contentsOf: path)
    store.hotkey.onUp?()
    store.hotkey.onUp?()
    XCTAssertEqual(try Data(contentsOf: path), before)
    XCTAssertFalse(store.recording)
    XCTAssertFalse(store.hud.isPresented)
  }
  @MainActor func testTerminalDiagnosticsSurviveLateEventsAndNextSessionCanBegin() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    let path = directory.appendingPathComponent("dictation-status.json")
    for terminal in ["finished", "cancelled", "recognition_error", "capture_or_connection_error"] {
      diagnostics.begin(focus: "test")
      diagnostics.note(terminal, characters: 7)
      let before = try Data(contentsOf: path)
      diagnostics.note("finishing")
      diagnostics.partial(characters: 3, insertion: "late", writeDurationMS: 1)
      XCTAssertEqual(try Data(contentsOf: path), before)
    }
    diagnostics.begin(focus: "next")
    let next = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: path)) as? [String: Any])
    XCTAssertEqual(next["stage"] as? String, "connecting")
    XCTAssertEqual(next["recognized_characters"] as? Int, 0)
  }
  @MainActor func testDirectInputDiagnosticDoesNotClaimClipboardFallbackOrConfirmedText() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    diagnostics.begin(focus: "test")
    diagnostics.partial(characters: 8, insertion: "direct_write_sent", writeDurationMS: 1)
    let state = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf:
      directory.appendingPathComponent("dictation-status.json"))) as? [String: Any])
    XCTAssertNil(state["first_write_issue"])
    XCTAssertNil(state["first_verified_write_ms"])
    XCTAssertEqual(state["insertion"] as? String, "direct_write_sent")
  }
}

extension HotkeyTests {
  @MainActor func testRepeatedRecognitionSnapshotsCoalesceAndFlushKeepsLatestCounters() async throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    let path = directory.appendingPathComponent("dictation-status.json")
    diagnostics.begin(focus: "editable")
    diagnostics.partial(characters: 1, insertion: "keyboard_revision_verified", writeDurationMS: 1)
    let first = try Data(contentsOf: path)
    for characters in 2...100 {
      diagnostics.partial(characters: characters, insertion: "keyboard_revision_verified", writeDurationMS: 1)
    }
    XCTAssertEqual(try Data(contentsOf: path), first,
      "Repeated partials must not each synchronously rewrite the status file")
    await diagnostics.flush()
    let latest = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: path)) as? [String: Any])
    XCTAssertEqual(latest["recognized_characters"] as? Int, 100)
    XCTAssertEqual(latest["partials"] as? Int, 100)
    XCTAssertEqual(latest["stage"] as? String, "recognizing")
  }

  @MainActor func testRecognitionSnapshotTimerKeepsLatestProgressWhenSpeechPauses() async throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    let path = directory.appendingPathComponent("dictation-status.json")
    diagnostics.begin(focus: "editable")
    diagnostics.partial(characters: 1, insertion: "verified_unchanged", writeDurationMS: 1)
    diagnostics.partial(characters: 12, insertion: "verified_unchanged", writeDurationMS: 1)
    try await Task.sleep(for: .milliseconds(300))
    let latest = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: path)) as? [String: Any])
    XCTAssertEqual(latest["recognized_characters"] as? Int, 12)
    XCTAssertEqual(latest["partials"] as? Int, 2)
  }

  @MainActor func testStageGateAndTerminalSnapshotsAreImmediateAndCannotBeOverwrittenByOldTimer() async throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let diagnostics = DictationDiagnostics(directory: directory)
    let path = directory.appendingPathComponent("dictation-status.json")
    func stage() throws -> String? {
      (try JSONSerialization.jsonObject(with: Data(contentsOf: path)) as? [String: Any])?["stage"] as? String
    }
    for terminal in ["finished", "cancelled", "recognition_error", "capture_or_connection_error"] {
      diagnostics.begin(focus: "editable")
      XCTAssertEqual(try stage(), "connecting")
      diagnostics.note("listening")
      XCTAssertEqual(try stage(), "listening")
      diagnostics.partial(characters: 1, insertion: "verified_unchanged", writeDurationMS: 1)
      XCTAssertEqual(try stage(), "recognizing")
      diagnostics.partial(characters: 7, insertion: "verified_unchanged", writeDurationMS: 1)
      diagnostics.note("finishing")
      XCTAssertEqual(try stage(), "finishing")
      diagnostics.partial(characters: 8, insertion: "verified_unchanged", writeDurationMS: 1)
      diagnostics.partial(characters: 9, insertion: "verified_unchanged", writeDurationMS: 1)
      diagnostics.note(terminal, insertion: "verified_unchanged", characters: 10)
      XCTAssertEqual(try stage(), terminal)
      let final = try Data(contentsOf: path)
      try await Task.sleep(for: .milliseconds(250))
      XCTAssertEqual(try Data(contentsOf: path), final)
    }
    diagnostics.begin(focus: "previous")
    diagnostics.partial(characters: 1, insertion: "verified_unchanged", writeDurationMS: 1)
    diagnostics.partial(characters: 99, insertion: "verified_unchanged", writeDurationMS: 1)
    diagnostics.begin(focus: "next")
    let next = try Data(contentsOf: path)
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertEqual(try Data(contentsOf: path), next, "Previous-session progress must not overwrite a new busy gate")
    XCTAssertEqual(try stage(), "connecting")
  }

  @MainActor func testDisablingDebugPreventsPendingRecognitionSnapshotFromWriting() async throws {
    let suite = "VoiceDock.coalescing-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    DebugModePreferences.configure(defaults)
    let diagnostics = DictationDiagnostics(directory: directory, controls: defaults)
    let path = directory.appendingPathComponent("dictation-status.json")
    diagnostics.begin(focus: "editable")
    diagnostics.partial(characters: 1, insertion: "verified_unchanged", writeDurationMS: 1)
    let before = try Data(contentsOf: path)
    diagnostics.partial(characters: 10, insertion: "verified_unchanged", writeDurationMS: 1)
    defaults.set(false, forKey: DebugModePreferences.mode)
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertEqual(try Data(contentsOf: path), before)
  }

  @MainActor func testNumericSnapshotCoalescingPreservesEveryRecognizedIssuedAndConfirmedTraceEvent() async throws {
    let suite = "VoiceDock.coalescing-trace.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let traceDirectory = directory.appendingPathComponent("trace")
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: traceDirectory, defaults: defaults, enableIfUnconfigured: true)
    let diagnostics = DictationDiagnostics(directory: directory, textTrace: trace)
    diagnostics.begin(focus: "editable")
    for index in 1...20 {
      let text = "本次语音\(index)"
      let before = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
      let mutation = try XCTUnwrap(before.mutation(currentValue: "", replacement: text))
      let pending = PendingDictationWrite(before: before, mutation: mutation, issuedAt: 0)
      diagnostics.receivedPartial(text: text)
      diagnostics.writeEvent(.issued(text, method: "keyboard"))
      diagnostics.writeEvent(.confirmed(pending, method: "keyboard_readback"))
      diagnostics.partial(characters: text.count, insertion: "keyboard_revision_verified", writeDurationMS: 1)
    }
    diagnostics.note("finished", insertion: "verified_unchanged", characters: 6)
    await diagnostics.flush()
    let bytes = try Data(contentsOf: traceDirectory.appendingPathComponent("dictation-text.jsonl"))
    let rows = try String(decoding: bytes, as: UTF8.self).split(separator: "\n").map {
      try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
    }
    for event in ["recognized_partial", "write_issued", "write_confirmed"] {
      XCTAssertEqual(rows.filter { $0["event"] as? String == event }.count, 20)
    }
    XCTAssertEqual(rows.last?["event"] as? String, "finished")
  }

  @MainActor func testTextTraceEnabledOnceAndTurningItOffPersistsAcrossLaunches() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true)
    XCTAssertTrue(defaults.bool(forKey: DictationTextTrace.preferenceKey))
    defaults.set(false, forKey: DictationTextTrace.preferenceKey)
    trace.begin(application: "test")
    trace.record("recognized_partial", text: "must not persist")
    await trace.flush()
    let next = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true)
    next.begin(application: "test")
    next.record("recognized_final", text: "still disabled")
    await next.flush()
    XCTAssertFalse(defaults.bool(forKey: DictationTextTrace.preferenceKey))
    XCTAssertFalse(FileManager.default.fileExists(atPath: directory.path))
  }

  @MainActor func testTextTraceSeparatesRecognitionIssuedAndConfirmedWithoutExistingEditorText() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true)
    let diagnostics = DictationDiagnostics(directory: directory, textTrace: trace)
    diagnostics.begin(focus: "editable", application: "com.tencent.qq")
    diagnostics.receivedPartial(text: "本次语音")
    let before = try XCTUnwrap(TrackedTextRevision(value: "private-prefix private-suffix",
      range: NSRange(location: 15, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "本次语音"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0)
    diagnostics.writeEvent(.issued("本次语音", method: "keyboard"))
    if case .applied = pending.acknowledge(change.resultingValue) {
      diagnostics.writeEvent(.confirmed(pending, method: "keyboard_readback"))
    } else { XCTFail("Own text must be confirmed before emitting a confirmed event") }
    diagnostics.recognizedFinal("本次语音。")
    diagnostics.writeEvent(.blocked("focus_changed"))
    diagnostics.note("finished", insertion: "focus_changed", characters: 5)
    await trace.flush()
    let data = try Data(contentsOf: directory.appendingPathComponent("dictation-text.jsonl"))
    let rows = try String(decoding: data, as: UTF8.self).split(separator: "\n").map {
      try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
    }
    XCTAssertEqual(rows.compactMap { $0["event"] as? String },
      ["session_started", "recognized_partial", "write_issued", "write_confirmed", "recognized_final", "write_blocked", "finished"])
    XCTAssertEqual(rows[3]["text"] as? String, "本次语音")
    XCTAssertNil(rows[5]["text"])
    XCTAssertEqual(Set(rows.compactMap { $0["session_id"] as? String }).count, 1)
    XCTAssertEqual(rows[3]["application_bundle_id"] as? String, "com.tencent.qq")
    let raw = String(decoding: data, as: UTF8.self)
    XCTAssertFalse(raw.contains("private-prefix")); XCTAssertFalse(raw.contains("private-suffix"))
    let numeric = try String(contentsOf: directory.appendingPathComponent("dictation-sessions.json"), encoding: .utf8)
    XCTAssertFalse(numeric.contains("本次语音"))
    let permissions = try FileManager.default.attributesOfItem(atPath: directory.appendingPathComponent("dictation-text.jsonl").path)
    XCTAssertEqual((permissions[.posixPermissions] as? NSNumber)?.intValue, 0o600)
    trace.begin(application: "next-app")
    trace.record("recognized_final", text: "下一段")
    await trace.flush()
    let nextData = try Data(contentsOf: directory.appendingPathComponent("dictation-text.jsonl"))
    let nextRows = try String(decoding: nextData, as: UTF8.self).split(separator: "\n").map {
      try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
    }
    XCTAssertNotEqual(nextRows.last?["session_id"] as? String, rows.last?["session_id"] as? String)
  }

  @MainActor func testTextTraceDisabledMidHoldStopsNewEventsWithoutDeletingPreviousEvidence() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true)
    trace.begin(application: "test")
    trace.record("recognized_partial", text: "before switch")
    await trace.flush()
    let path = directory.appendingPathComponent("dictation-text.jsonl")
    let before = try Data(contentsOf: path)
    defaults.set(false, forKey: DictationTextTrace.preferenceKey)
    trace.record("recognized_final", text: "after switch")
    await trace.flush()
    XCTAssertEqual(try Data(contentsOf: path), before)
  }

  @MainActor func testTextTraceRotatesTwoBoundedValidJSONFiles() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true, fileLimit: 1024)
    trace.begin(application: "test")
    for index in 0..<20 {
      trace.record("recognized_partial", text: "\(index): " + String(repeating: "字", count: 100))
      await trace.flush()
    }
    let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
    XCTAssertEqual(Set(files.map(\.lastPathComponent)), ["dictation-text.jsonl", "dictation-text.previous.jsonl"])
    for path in files {
      let data = try Data(contentsOf: path)
      XCTAssertLessThanOrEqual(data.count, 1024)
      for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
        XCTAssertNoThrow(try JSONSerialization.jsonObject(with: Data(line.utf8)))
      }
    }
  }

  @MainActor func testTextTraceBoundsOneHugeUnicodeEventAndKeepsJSONNewlinesEscaped() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: directory) }
    let trace = DictationTextTrace(directory: directory, defaults: defaults, enableIfUnconfigured: true)
    trace.begin(application: "test")
    trace.record("recognized_final", text: "line\n\"quoted\"" + String(repeating: "👨‍👩‍👧‍👦", count: 30_000))
    await trace.flush()
    let data = try Data(contentsOf: directory.appendingPathComponent("dictation-text.jsonl"))
    let lines = String(decoding: data, as: UTF8.self).split(separator: "\n")
    XCTAssertEqual(lines.count, 2)
    let row = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(lines[1].utf8)) as? [String: Any])
    XCTAssertEqual(row["text_truncated"] as? Bool, true)
    XCTAssertEqual((row["text"] as? String)?.unicodeScalars.count, 16_384)
    XCTAssertLessThan(data.count, 128 * 1024)
  }

  @MainActor func testTextTraceDiskFailureCannotInterruptDictation() async throws {
    let suite = "VoiceDock.trace-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: path) }
    try Data("existing file".utf8).write(to: path)
    let trace = DictationTextTrace(directory: path, defaults: defaults, enableIfUnconfigured: true)
    trace.begin(application: "test")
    trace.record("recognized_final", text: "still works")
    await trace.flush()
    XCTAssertEqual(try String(contentsOf: path, encoding: .utf8), "existing file")
  }
}

extension HotkeyTests {
  @MainActor func testDebugMasterSwitchStopsAllOptionalWritersAndSurvivesRestart() async throws {
    let suite = "VoiceDock.debug-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let folder = root.appendingPathComponent("DictationDebug")
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: root) }
    DebugModePreferences.configure(defaults)
    let trace = DictationTextTrace(directory: folder, defaults: defaults)
    let diagnostic = DictationDiagnostics(directory: root, textTrace: trace, controls: defaults)
    let debug = DebugModeController(defaults: defaults, directory: folder)
    diagnostic.begin(focus: "test")
    diagnostic.receivedPartial(text: "enabled text")
    diagnostic.note("finished", insertion: "verified_unchanged", characters: 12)
    debug.applySettings()
    debug.sample(delayMS: 25); debug.record("engine_connected")
    await trace.flush(); await debug.flush()
    let files = [folder.appendingPathComponent("dictation-text.jsonl"), folder.appendingPathComponent("performance.jsonl"),
      folder.appendingPathComponent("lifecycle.jsonl"), root.appendingPathComponent("dictation-status.json"), root.appendingPathComponent("dictation-sessions.json")]
    let before = try files.map { try Data(contentsOf: $0) }
    defaults.set(false, forKey: DebugModePreferences.mode)
    diagnostic.begin(focus: "disabled"); diagnostic.receivedPartial(text: "disabled text")
    diagnostic.note("finished", insertion: "verified_unchanged", characters: 13)
    debug.sample(delayMS: 99); debug.record("should_not_be_written")
    await trace.flush(); await debug.flush()
    XCTAssertEqual(try files.map { try Data(contentsOf: $0) }, before)
    DebugModePreferences.configure(defaults)
    XCTAssertFalse(DebugModePreferences.enabled(defaults))
    defaults.set(true, forKey: DebugModePreferences.mode)
    diagnostic.begin(focus: "new enabled")
    diagnostic.note("finished", insertion: "preview_only", characters: 0)
    let history = try String(contentsOf: root.appendingPathComponent("dictation-sessions.json"), encoding: .utf8)
    XCTAssertFalse(history.contains("disabled"), "Do not backfill a hold that started with debugging off")
    debug.finish(); await debug.flush()
  }

  @MainActor func testDebugPerformanceSampleContainsMetricsAndMasterOffDoesNotChangeFiles() async throws {
    let suite = "VoiceDock.debug-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: folder) }
    DebugModePreferences.configure(defaults)
    let debug = DebugModeController(defaults: defaults, directory: folder)
    debug.sample(delayMS: 125)
    await debug.flush()
    let data = try Data(contentsOf: folder.appendingPathComponent("performance.jsonl"))
    let row = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    XCTAssertEqual(row["main_actor_delay_ms"] as? Double, 125)
    XCTAssertGreaterThan(row["ui_footprint_mb"] as? Double ?? 0, 0)
    XCTAssertNil(row["text"])
    defaults.set(false, forKey: DebugModePreferences.performance)
    debug.sample(delayMS: 500)
    await debug.flush()
    XCTAssertEqual(try Data(contentsOf: folder.appendingPathComponent("performance.jsonl")), data)
  }

  @MainActor func testDebugRunMarkerDistinguishesUncleanFromNormalExitWithoutCallingItCrash() async throws {
    let suite = "VoiceDock.debug-test.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: folder) }
    DebugModePreferences.configure(defaults)
    defaults.set(false, forKey: DebugModePreferences.performance)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let marker = folder.appendingPathComponent("run-state.json")
    try Data("{\"clean_exit\":false}".utf8).write(to: marker)
    let debug = DebugModeController(defaults: defaults, directory: folder)
    debug.applySettings()
    XCTAssertTrue(debug.previousUnclean)
    debug.finish(); await debug.flush()
    let clean = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: marker)) as? [String: Any])
    XCTAssertEqual(clean["clean_exit"] as? Bool, true)
    let next = DebugModeController(defaults: defaults, directory: folder)
    next.applySettings()
    XCTAssertFalse(next.previousUnclean)
    next.finish(); await next.flush()
  }

  func testDebugCrashSummaryReadsOnlyOwnHeaderAndExcludesPayload() throws {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: folder) }
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    try Data("{\"app_name\":\"VoiceDock\",\"timestamp\":\"2026-10-19\",\"app_version\":\"0.1\",\"private\":\"secret\"}\nprivate stack payload".utf8)
      .write(to: folder.appendingPathComponent("VoiceDock-2026.ips"))
    try Data("{\"app_name\":\"Other\",\"timestamp\":\"private\"}\n".utf8)
      .write(to: folder.appendingPathComponent("VoiceDock-foreign.ips"))
    let summary = DebugReportArchive.crashHeaders(in: folder)
    XCTAssertEqual(summary.count, 1)
    XCTAssertEqual(summary.first?["timestamp"], "2026-10-19")
    XCTAssertNil(summary.first?["private"])
    XCTAssertFalse(String(decoding: try JSONSerialization.data(withJSONObject: summary), as: UTF8.self).contains("payload"))
  }

  func testDebugExportDefaultsToMetricsAndTextRequiresExplicitInclusion() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let source = root.appendingPathComponent("DictationDebug")
    let crashes = root.appendingPathComponent("crashes")
    defer { try? FileManager.default.removeItem(at: root) }
    try FileManager.default.createDirectory(at: source, withIntermediateDirectories: true)
    try FileManager.default.createDirectory(at: crashes, withIntermediateDirectories: true)
    try Data("{\"text\":\"own speech\"}\n".utf8).write(to: source.appendingPathComponent("dictation-text.jsonl"))
    try Data("{\"ui_footprint_mb\":30}\n".utf8).write(to: source.appendingPathComponent("performance.jsonl"))
    try Data("do not export".utf8).write(to: source.appendingPathComponent("unknown-secret.txt"))
    try Data("{\"stage\":\"finished\",\"recognized_characters\":5,\"text\":\"must not escape\",\"token\":\"secret\"}".utf8)
      .write(to: root.appendingPathComponent("dictation-status.json"))
    func unzip(_ archive: URL, _ arguments: [String]) throws -> (Int32, String) {
      let process = Process(); let pipe = Pipe()
      process.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
      process.arguments = arguments + [archive.path]
      process.standardOutput = pipe; process.standardError = FileHandle.nullDevice
      try process.run(); let bytes = pipe.fileHandleForReading.readDataToEndOfFile(); process.waitUntilExit()
      return (process.terminationStatus, String(decoding: bytes, as: UTF8.self))
    }
    let metrics = try DebugReportArchive.build(source: source, manifest: Data("{}".utf8), memory: nil,
      includeText: false, crashDirectory: crashes)
    let listing = try unzip(metrics, ["-Z1"])
    XCTAssertEqual(listing.0, 0); XCTAssertTrue(listing.1.contains("performance.jsonl"))
    XCTAssertFalse(listing.1.contains("dictation-text")); XCTAssertFalse(listing.1.contains("unknown-secret"))
    let contents = try unzip(metrics, ["-p"])
    XCTAssertFalse(contents.1.contains("own speech")); XCTAssertFalse(contents.1.contains("must not escape"))
    XCTAssertFalse(contents.1.contains("secret"))
    let withText = try DebugReportArchive.build(source: source, manifest: Data("{}".utf8), memory: nil,
      includeText: true, crashDirectory: crashes)
    XCTAssertTrue(try unzip(withText, ["-p"]).1.contains("own speech"))
  }
}

extension HotkeyTests {
  @MainActor func testPhysicalFnDiagnosticsWorkBeforeASRStartsAndStopWithDebugMasterSwitch() async throws {
    let suite = "VoiceDock.physical-trace.\(UUID().uuidString)"
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { TestDefaults.remove(defaults, suite: suite); try? FileManager.default.removeItem(at: folder) }
    DebugModePreferences.configure(defaults)
    let debug = DebugModeController(defaults: defaults, directory: folder)
    let hotkey = HotkeyService()
    debug.attach(to: hotkey)
    let run = { @Sendable () async in
      await Task.detached {
        let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
        let ref = Unmanaged.passUnretained(hotkey).toOpaque()
        for down in [true, false] {
          let event = CGEvent(keyboardEventSource: nil, virtualKey: 63, keyDown: down)!
          event.type = .flagsChanged; event.flags = down ? .maskSecondaryFn : []
          _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, event, ref)
        }
      }.value
    }
    await run(); await debug.flush()
    let path = folder.appendingPathComponent("lifecycle.jsonl")
    let before = try Data(contentsOf: path)
    let rows = try String(decoding: before, as: UTF8.self).split(separator: "\n").map {
      try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])
    }
    XCTAssertEqual(rows.compactMap { $0["event"] as? String }, ["physical_fn_down", "physical_fn_up"])
    XCTAssertNil(rows[0]["text"])
    defaults.set(false, forKey: DebugModePreferences.mode)
    await run(); await debug.flush()
    XCTAssertEqual(try Data(contentsOf: path), before)
  }

  @MainActor func testPhysicalMouseInvalidatesCaretOwnershipWithoutEndingHeldAudioAndOwnKeysDoNot() async {
    let hotkey = HotkeyService()
    let result = await Task.detached {
      let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
      let ref = Unmanaged.passUnretained(hotkey).toOpaque()
      let press = CGEvent(keyboardEventSource: nil, virtualKey: 63, keyDown: true)!
      press.type = .flagsChanged; press.flags = .maskSecondaryFn
      _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, press, ref)
      let before = DictationCaretInteractions.shared.generation
      let mouse = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown,
        mouseCursorPosition: .zero, mouseButton: .left)!
      _ = callback(OpaquePointer(bitPattern: 1)!, .leftMouseDown, mouse, ref)
      let afterClick = DictationCaretInteractions.shared.generation
      let heldAfterClick = hotkey.fnAudioWindow.isHeld
      let own = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)!
      own.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
      _ = callback(OpaquePointer(bitPattern: 1)!, .keyDown, own, ref)
      let afterOwn = DictationCaretInteractions.shared.generation
      let heldAfterOwn = hotkey.fnAudioWindow.isHeld
      _ = callback(OpaquePointer(bitPattern: 1)!, .tapDisabledByTimeout, own, ref)
      // Use an untagged event: our tagged inputs must always remain ignored.
      _ = callback(OpaquePointer(bitPattern: 1)!, .tapDisabledByTimeout, mouse, ref)
      return (before, afterClick, afterOwn, heldAfterClick, heldAfterOwn,
        DictationCaretInteractions.shared.generation, hotkey.fnAudioWindow.isHeld)
    }.value
    XCTAssertEqual(result.1, result.0 + 1)
    XCTAssertEqual(result.2, result.1)
    XCTAssertTrue(result.3); XCTAssertTrue(result.4)
    XCTAssertEqual(result.5, result.2 + 1); XCTAssertFalse(result.6)
  }
}

final class DictationCommitWindowTests: XCTestCase {
  private func key(_ code: CGKeyCode, down: Bool) -> CGEvent {
    CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down)!
  }

  func testReturnAfterReleaseWaitsForFinalTextAndKeepsLaterKeysInOrder() {
    let window = DictationCommitWindow()
    var replayed: [(Int64, CGEventType)] = []
    window.replay = { events in replayed += events.map { ($0.getIntegerValueField(.keyboardEventKeycode), $0.type) } }
    // Before a release nothing is held.
    XCTAssertFalse(window.hold(key(36, down: true), type: .keyDown))
    window.begin()
    // An ordinary key before any Return passes through and still counts as typing.
    XCTAssertFalse(window.hold(key(0, down: true), type: .keyDown))
    XCTAssertFalse(window.defers(type: .keyDown, code: 0))
    XCTAssertTrue(window.defers(type: .keyDown, code: 36))
    XCTAssertTrue(window.hold(key(36, down: true), type: .keyDown))
    XCTAssertTrue(window.hold(key(36, down: false), type: .keyUp))
    // Once a Return is held, later keys queue behind it instead of overtaking it.
    XCTAssertTrue(window.hold(key(1, down: true), type: .keyDown))
    XCTAssertTrue(window.defers(type: .keyDown, code: 1))
    XCTAssertTrue(replayed.isEmpty)
    window.end()
    XCTAssertEqual(replayed.map(\.0), [36, 36, 1])
    XCTAssertEqual(replayed.map(\.1), [.keyDown, .keyUp, .keyDown])
    // Closed again: nothing more is held.
    XCTAssertFalse(window.hold(key(36, down: true), type: .keyDown))
  }

  func testHeldKeysAreReplayedWithinTheLimitWithoutAFinal() {
    let window = DictationCommitWindow()
    let replayed = expectation(description: "replayed by the time limit")
    let ownership = DictationCaretInteractions.shared.generation
    window.replay = { events in XCTAssertEqual(events.count, 1); replayed.fulfill() }
    window.begin()
    XCTAssertTrue(window.hold(key(76, down: true), type: .keyDown))
    XCTAssertEqual(DictationCaretInteractions.shared.generation, ownership)
    wait(for: [replayed], timeout: DictationCommitWindow.limit + 1)
    XCTAssertNotEqual(DictationCaretInteractions.shared.generation, ownership)
  }

  func testOwnReplayedEventsAreNeverHeldAgain() {
    let window = DictationCommitWindow()
    window.replay = { _ in }
    window.begin()
    let own = key(36, down: true)
    own.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
    XCTAssertFalse(window.hold(own, type: .keyDown))
    window.end()
  }
}
