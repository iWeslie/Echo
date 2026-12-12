import XCTest
import AppKit
import Combine

@testable import Echo

final class LiveDictationTests: XCTestCase {
  func testAccessibilityBridgeSupportsStandardElectronAndRenamedCodexFramework() {
    XCTAssertTrue(DictationAccessibilityBridge.shouldEnable(
      application: "com.anthropic.claudefordesktop",
      frameworkNames: ["Electron Framework.framework"]))
    XCTAssertTrue(DictationAccessibilityBridge.shouldEnable(
      application: "com.openai.codex", frameworkNames: ["Codex Framework.framework"]))
    XCTAssertTrue(DictationAccessibilityBridge.shouldEnable(
      application: "com.openai.codex", frameworkNames: ["Renamed Framework.framework"],
      frameworkIdentifiers: ["com.openai.codex.framework"]))
  }
  func testAccessibilityBridgeDoesNotOptInOrdinaryNativeAppsOrUnidentifiedHosts() {
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(
      application: "com.apple.TextEdit", frameworkNames: []))
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(
      application: "com.apple.TextEdit", frameworkNames: ["Codex Framework.framework"],
      frameworkIdentifiers: ["com.openai.codex.framework"]))
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(
      application: "com.openai.codex", frameworkNames: ["SwiftUI.framework"],
      frameworkIdentifiers: ["com.apple.SwiftUI"]))
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(
      application: "com.openai.codex", frameworkNames: []))
  }
  @MainActor func testFocusRecoveryContinuesWithoutAnotherRecognitionUpdate() async {
    var attempts = 0
    let began = ProcessInfo.processInfo.systemUptime
    await DictationFocusRetry.run(finalizing: false) {
      attempts += 1
      return attempts < 3
    }
    XCTAssertEqual(attempts, 3, "One recognition update must drive recovery through transient misses")
    XCTAssertGreaterThanOrEqual(ProcessInfo.processInfo.systemUptime - began, 0.19)
  }
  @MainActor func testFinalFocusRecoveryDoesNotDelayForAnotherRetryAndCancelStopsBurst() async {
    var finals = 0
    await DictationFocusRetry.run(finalizing: true) { finals += 1; return true }
    XCTAssertEqual(finals, 1)
    var attempts = 0
    let task = Task { @MainActor in
      await DictationFocusRetry.run(finalizing: false) { attempts += 1; return true }
    }
    while attempts == 0 { await Task.yield() }
    task.cancel()
    await task.value
    XCTAssertEqual(attempts, 1, "Cancellation during retry delay must not query or write again")
  }
  @MainActor func testFocusProbeIsSingleHoldScopedToApplicationAndExpires() {
    let probe = DictationFocusProbe()
    XCTAssertNil(probe.take(bundle: "Claude", now: 1))
    probe.arm(bundle: "Claude", now: 1)
    XCTAssertNil(probe.take(bundle: "QQ", now: 2))
    var fault = probe.take(bundle: "Claude", now: 3)
    XCTAssertFalse(probe.armed)
    XCTAssertNotNil(fault)
    XCTAssertNil(probe.take(bundle: "Claude", now: 4))
    for _ in 0..<3 { XCTAssertTrue(fault!.consume()) }
    XCTAssertFalse(fault!.consume())
    XCTAssertEqual(fault!.injected, 3)
    probe.arm(bundle: "Claude", now: 10)
    XCTAssertNil(probe.take(bundle: "Claude", now: 190))
    XCTAssertFalse(probe.armed)
  }
  @MainActor func testFocusProbeCancelAndFaultBudgetNeverLeakIntoFollowingHolds() {
    let probe = DictationFocusProbe()
    probe.arm(bundle: "Claude", failures: 999, now: 1)
    var fault = probe.take(bundle: "Claude", now: 2)!
    for _ in 0..<13 { XCTAssertTrue(fault.consume()) }
    XCTAssertFalse(fault.consume())
    probe.arm(bundle: "Claude", now: 3)
    probe.cancel()
    XCTAssertNil(probe.take(bundle: "Claude", now: 4))
    var noFault = DictationFocusFault(failures: -1)
    XCTAssertFalse(noFault.consume())
  }
  func testMissingInitialFocusCanRetryWithoutFollowingAnotherApplicationOrCaret() {
    var recovery = DictationFocusRecovery(pid: 42, caretGeneration: 7)
    XCTAssertTrue(recovery.reserve(now: 0, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: false))
    XCTAssertFalse(recovery.reserve(now: 0.05, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: false))
    XCTAssertTrue(recovery.reserve(now: 0.2, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: false))
    XCTAssertFalse(recovery.reserve(now: 1, frontPID: 43, caret: 7, wrote: false, secure: false, finalizing: true))
    XCTAssertFalse(recovery.reserve(now: 1, frontPID: 42, caret: 8, wrote: false, secure: false, finalizing: true))
    XCTAssertEqual(recovery.attempts, 2)
  }
  func testMissingFocusRetriesAreBoundedButFinalResultGetsOneLastOpportunity() {
    var recovery = DictationFocusRecovery(pid: 42, caretGeneration: 7)
    for index in 0..<12 {
      XCTAssertTrue(recovery.reserve(now: Double(index), frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: false))
    }
    XCTAssertFalse(recovery.reserve(now: 20, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: false))
    XCTAssertTrue(recovery.reserve(now: 20, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: true))
    XCTAssertFalse(recovery.reserve(now: 21, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: true))
    XCTAssertEqual(recovery.attempts, 13)
  }
  func testMissingFocusRecoveryNeverRetriesAfterWritingOrInSecureInput() {
    var recovery = DictationFocusRecovery(pid: 42, caretGeneration: 7)
    XCTAssertFalse(recovery.reserve(now: 0, frontPID: 42, caret: 7, wrote: true, secure: false, finalizing: false))
    XCTAssertFalse(recovery.reserve(now: 0, frontPID: 42, caret: 7, wrote: false, secure: true, finalizing: true))
    XCTAssertEqual(recovery.attempts, 0)
    XCTAssertTrue(recovery.reserve(now: 1, frontPID: 42, caret: 7, wrote: false, secure: false, finalizing: true))
  }
  @MainActor func testAudioMeterDoesNotInvalidateTheWorkstation() {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: directory))
    var workstationChanges = 0, meterChanges = 0
    let workstation = store.objectWillChange.sink { workstationChanges += 1 }
    let meter = store.dictationPresentation.level.objectWillChange.sink { meterChanges += 1 }
    for frame in 0..<100 { store.rms = Double(frame) / 100 }
    XCTAssertEqual(store.rms, 0.99)
    XCTAssertEqual(meterChanges, 100)
    XCTAssertEqual(workstationChanges, 0)
    store.transcript = "持续出词"
    store.hypothesis = DictationHypothesis(text: "持续出词", stableScalars: 2)
    XCTAssertEqual(store.transcript, "持续出词")
    XCTAssertEqual(store.hypothesis, DictationHypothesis(text: "持续出词", stableScalars: 2))
    XCTAssertEqual(workstationChanges, 0, "Live words must not rebuild the workstation either")
    withExtendedLifetime((workstation, meter)) {}
  }
  func testSystemPressureFlagsUseExportedDispatchValues() {
    XCTAssertEqual(DictationSystemPressure.level(forSystemFlags: 1), "normal")
    XCTAssertEqual(DictationSystemPressure.level(forSystemFlags: 2), "warning")
    XCTAssertEqual(DictationSystemPressure.level(forSystemFlags: 4), "critical")
    for unknown in [UInt32(0), 3, 5, 999] {
      XCTAssertNil(DictationSystemPressure.level(forSystemFlags: unknown))
    }
  }

  func testSystemPressureIsRetainedUntilEngineCanReceiveIt() {
    var pressure = DictationSystemPressure()
    XCTAssertNil(pressure.level)
    pressure.record(.warning)
    XCTAssertEqual(pressure.level, "warning")
    pressure.record([])
    XCTAssertEqual(pressure.level, "warning")
    pressure.record([.normal, .warning, .critical])
    XCTAssertEqual(pressure.level, "critical")
    pressure.record(.normal)
    XCTAssertEqual(pressure.level, "normal")
  }

  func testDirectUnicodeEventsCarryIdenticalTextOnDownAndUpWithoutModifiers() {
    let text = String(repeating: "中", count: 19) + "😀，Hello QQ。🇨🇳e\u{301}\n末尾"
    var events: [CGEvent] = []
    XCTAssertTrue(DictationUnicodeInput.send(text) { events.append($0) })
    XCTAssertGreaterThan(events.count, 2)
    XCTAssertEqual(events.count % 2, 0)
    func units(_ event: CGEvent) -> [UniChar] {
      var count = 0
      var buffer = [UniChar](repeating: 0, count: 20)
      event.keyboardGetUnicodeString(maxStringLength: buffer.count, actualStringLength: &count, unicodeString: &buffer)
      return Array(buffer.prefix(count))
    }
    var delivered: [UniChar] = []
    for index in stride(from: 0, to: events.count, by: 2) {
      let down = events[index], up = events[index + 1]
      XCTAssertEqual(down.type, .keyDown)
      XCTAssertEqual(up.type, .keyUp)
      let payload = units(down)
      XCTAssertEqual(units(up), payload, "Key-up must not carry the physical A key's default text")
      XCTAssertFalse(payload.isEmpty)
      XCTAssertLessThanOrEqual(payload.count, 20)
      XCTAssertEqual(Array(String(decoding: payload, as: UTF16.self).utf16), payload,
        "A Unicode event must not split a surrogate pair")
      for event in [down, up] {
        XCTAssertEqual(event.flags, [])
        XCTAssertEqual(event.getIntegerValueField(.eventSourceUserData), EchoInputEvent.tag)
      }
      delivered.append(contentsOf: payload)
    }
    XCTAssertEqual(delivered, Array(text.utf16))
  }
  func testEmptyDirectUnicodeUpdateNeverEmitsAnAKey() {
    var events = 0
    XCTAssertTrue(DictationUnicodeInput.send("") { _ in events += 1 })
    XCTAssertEqual(events, 0)
  }

  func testMeterBacklogIsBoundedWhileMainActorIsStalled() {
    let gate = DictationUIUpdateGate()
    XCTAssertTrue(gate.schedule(at: 0))
    for index in 1...10_000 { XCTAssertFalse(gate.schedule(at: Double(index))) }
    gate.complete()
    XCTAssertTrue(gate.schedule(at: 10_001))
    gate.complete()
    XCTAssertFalse(gate.schedule(at: 10_001.05))
    XCTAssertTrue(gate.schedule(at: 10_001.2))
  }
  @MainActor func testSlowEditorReadbackQueueLeavesMainActorResponsive() async throws {
    var heartbeats = 0
    let reading = Task {
      await DictationReadbackQueue.shared.perform {
        XCTAssertFalse(Thread.isMainThread)
        Thread.sleep(forTimeInterval: 0.3)
        return .value("当前输入")
      }
    }
    let heartbeat = Task {
      while !Task.isCancelled {
        try? await Task.sleep(for: .milliseconds(20))
        heartbeats += 1
      }
    }
    let snapshot = await reading.value
    heartbeat.cancel()
    XCTAssertGreaterThanOrEqual(heartbeats, 3)
    guard case .value(let value) = snapshot else { return XCTFail("Expected readback") }
    XCTAssertEqual(value, "当前输入")
  }
  @MainActor func testReturnAfterFullyWrittenTextIsNotReportedAsAFailedFinal() async throws {
    let editor = CaretEditorFixture()
    let generation = editor.interactions.generation
    let revision = try XCTUnwrap(TrackedTextRevision(value: editor.value, range: NSRange(location: editor.caret, length: 0)))
    let writer = CaretOwnedDictationWriter(revision: revision,
      allowed: { editor.interactions.generation == generation },
      read: { .value(editor.value) },
      type: { editor.type($0) }, delete: { editor.delete($0) }, event: { editor.events.append($0) })
    let written = await writer.update("已经写完")
    XCTAssertTrue(written)
    // The user presses Return right after release; the final equals what is confirmed.
    editor.interactions.invalidate()
    let finished = await writer.update("已经写完", finalizing: true)
    XCTAssertTrue(finished)
    XCTAssertEqual(writer.status, "verified_unchanged")
    // A final that still needs words is blocked rather than typed after Return.
    let blocked = await writer.update("已经写完了", finalizing: true)
    XCTAssertFalse(blocked)
    XCTAssertEqual(writer.status, "caret_or_focus_changed")
  }
  @MainActor func testPhysicalInteractionDuringAsyncReadCannotIssueAStaleWrite() async throws {
    let editor = CaretEditorFixture()
    let generation = editor.interactions.generation
    let revision = try XCTUnwrap(TrackedTextRevision(value: editor.value, range: NSRange(location: editor.caret, length: 0)))
    let writer = CaretOwnedDictationWriter(revision: revision,
      allowed: { editor.interactions.generation == generation },
      read: { try? await Task.sleep(for: .milliseconds(60)); return .value(editor.value) },
      type: { editor.type($0) }, delete: { editor.delete($0) }, event: { editor.events.append($0) })
    let task = Task { await writer.update("不能错写") }
    try await Task.sleep(for: .milliseconds(10))
    editor.interactions.invalidate()
    let updated = await task.value
    XCTAssertFalse(updated)
    XCTAssertEqual(editor.sends, 0)
    XCTAssertEqual(editor.deletions, 0)
  }
  func testInitialCaretCanSettleWithoutValueChangeButSharesTheSameBoundedBudget() throws {
    let value = "前文\n\n"
    let before = try XCTUnwrap(TrackedTextRevision(value: value, range: NSRange(location: 4, length: 0)))
    var preparation = InitialDictationPreparation()
    let settled = try XCTUnwrap(preparation.refresh(before, value: value,
      selection: NSRange(location: 2, length: 0), writesIssued: false, sameTarget: true))
    XCTAssertEqual(settled.mutation(currentValue: value, replacement: "完整语音")?.resultingValue, "前文完整语音\n\n")
    XCTAssertNil(preparation.refresh(settled, value: value, selection: NSRange(location: 0, length: 2),
      writesIssued: false, sameTarget: true))
    XCTAssertNil(preparation.refresh(settled, value: value, selection: NSRange(location: 2, length: 0),
      writesIssued: true, sameTarget: true))
    XCTAssertNotNil(preparation.refresh(settled, value: value + "\n", selection: NSRange(location: 2, length: 0),
      writesIssued: false, sameTarget: true))
    XCTAssertNil(preparation.refresh(settled, value: value, selection: NSRange(location: 2, length: 0),
      writesIssued: false, sameTarget: true))
    XCTAssertEqual(preparation.refreshes, 2)
  }
  func testInitialPreparationRebasesBeforeSendingAndKeepsAllExistingText() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "先前文字\n", range: NSRange(location: 4, length: 0)))
    var preparation = InitialDictationPreparation()
    let settled = "先前文字\n\n"
    let refreshed = try XCTUnwrap(preparation.refresh(before, value: settled,
      selection: NSRange(location: 4, length: 0), writesIssued: false, sameTarget: true))
    let mutation = try XCTUnwrap(refreshed.mutation(currentValue: settled, replacement: "喂喂喂你好"))
    XCTAssertEqual(mutation.resultingValue, "先前文字喂喂喂你好\n\n")
    XCTAssertEqual(preparation.refreshes, 1)
  }
  func testInitialPreparationNeverRebasesAfterSendingOrAcrossFocusAndSelectionChanges() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "原来的文字", range: NSRange(location: 5, length: 0)))
    var preparation = InitialDictationPreparation()
    XCTAssertNil(preparation.refresh(before, value: "原来的文字首词", selection: NSRange(location: 7, length: 0), writesIssued: true, sameTarget: true))
    XCTAssertNil(preparation.refresh(before, value: "另一个输入框", selection: NSRange(location: 6, length: 0), writesIssued: false, sameTarget: false))
    XCTAssertNil(preparation.refresh(before, value: "用户选中的文字", selection: NSRange(location: 0, length: 7), writesIssued: false, sameTarget: true))
    let selected = try XCTUnwrap(TrackedTextRevision(value: "保留选中的字", range: NSRange(location: 0, length: 3)))
    XCTAssertNil(preparation.refresh(selected, value: "异步改变的内容", selection: NSRange(location: 7, length: 0), writesIssued: false, sameTarget: true))
    XCTAssertEqual(preparation.refreshes, 0)
  }
  func testUnstableInitialSnapshotHasBoundedRetriesAndCanStillSettleForNextUpdate() throws {
    var before = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    var preparation = InitialDictationPreparation()
    for value in ["\n", "\n\n"] {
      before = try XCTUnwrap(preparation.refresh(before, value: value,
        selection: NSRange(location: 0, length: 0), writesIssued: false, sameTarget: true))
    }
    XCTAssertNil(preparation.refresh(before, value: "\n\n\n", selection: NSRange(location: 0, length: 0), writesIssued: false, sameTarget: true))
    XCTAssertEqual(preparation.refreshes, 2)
    XCTAssertEqual(before.mutation(currentValue: "\n\n", replacement: "整句文字")?.resultingValue, "整句文字\n\n")
  }
  func testNumericWriteObservationFindsSameLengthDifferenceWithoutRetainingText() throws {
    let expected = "前文：我去吃饭\n\n"
    let actual = "前文：\n我去吃饭\n"
    let counts = DictationWriteObservation.counts(expected: expected, actual: actual,
      selection: NSRange(location: 7, length: 0))
    XCTAssertEqual(counts["expected_utf16"], counts["actual_utf16"])
    XCTAssertEqual(counts["value_mismatch"], 1)
    XCTAssertEqual(counts["first_difference_utf16"], 3)
    XCTAssertEqual(counts["common_suffix_utf16"], 1)
    XCTAssertEqual(counts["selection_location"], 7)
    let data = try JSONSerialization.data(withJSONObject: counts)
    let serialized = String(decoding: data, as: UTF8.self)
    XCTAssertFalse(serialized.contains("吃饭"))
    XCTAssertFalse(serialized.contains("前文"))
    let unchanged = DictationWriteObservation.counts(expected: expected, actual: expected, selection: nil)
    XCTAssertEqual(unchanged["value_mismatch"], 0)
    XCTAssertEqual(unchanged["first_difference_utf16"], -1)
    XCTAssertEqual(unchanged["expected_changed_utf16"], 0)
  }
  func testNumericObservationSeparatesSpaceRepresentationFromActualTextChange() {
    let spacing = DictationWriteObservation.counts(expected: "VoiceDock 在本地", actual: "VoiceDock\u{00A0}在本地", selection: nil)
    XCTAssertEqual(spacing["value_mismatch"], 1)
    XCTAssertEqual(spacing["same_after_nbsp_normalization"], 1)
    let changed = DictationWriteObservation.counts(expected: "👩🏽‍💻去吃饭", actual: "👩🏽‍💻去吃面", selection: nil)
    XCTAssertEqual(changed["first_difference_utf16"], "👩🏽‍💻去吃".utf16.count)
    XCTAssertEqual(changed["same_after_nbsp_normalization"], 0)
  }
  func testLegacyDemoHotwordsAreRemovedOnceAndCustomVocabularySurvives() throws {
    let suite = "com.weslie.echo.hotword-test." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    defaults.set("Qwen, MLX, SwiftUI, VoiceDock", forKey: "hotwords")
    DictationHotwords.removeLegacyDemo(from: defaults)
    XCTAssertNil(defaults.string(forKey: "hotwords"))
    defaults.set("Qwen, MLX, SwiftUI, VoiceDock", forKey: "hotwords")
    DictationHotwords.removeLegacyDemo(from: defaults)
    XCTAssertEqual(defaults.string(forKey: "hotwords"), "Qwen, MLX, SwiftUI, VoiceDock")
    defaults.removeObject(forKey: "removedDemoHotwordsV1")
    defaults.set("Siri Glass, 项目专名", forKey: "hotwords")
    DictationHotwords.removeLegacyDemo(from: defaults)
    XCTAssertEqual(defaults.string(forKey: "hotwords"), "Siri Glass, 项目专名")
  }
  @MainActor func testMissingEditorAndFailedReplacementNeverChangeClipboard() {
    let pb = NSPasteboard(name: .init("Echo-no-auto-copy-" + UUID().uuidString))
    defer { pb.releaseGlobally() }
    let item = NSPasteboardItem()
    let custom = NSPasteboard.PasteboardType("com.weslie.echo.original-binary")
    item.setString("用户原来的复制内容", forType: .string)
    item.setData(Data([0, 255, 1, 0]), forType: custom)
    pb.writeObjects([item])
    let changeCount = pb.changeCount
    let systemChangeCount = NSPasteboard.general.changeCount
    let insertion = TextInsertion(pasteboard: pb)
    XCTAssertNotNil(insertion.insert("完整识别结果"))
    XCTAssertFalse(insertion.replaceInserted(with: "上下文修正后的完整结果"))
    XCTAssertEqual(pb.changeCount, changeCount, "Failed input must not even temporarily replace the clipboard")
    XCTAssertEqual(pb.string(forType: .string), "用户原来的复制内容")
    XCTAssertEqual(pb.data(forType: custom), Data([0, 255, 1, 0]))
    XCTAssertEqual(NSPasteboard.general.changeCount, systemChangeCount)
  }
  func testProvisionalTextCanCorrectEarlierWords() {
    let first = DictationHypothesis(text: "今天测试 VoiceDog", stableScalars: 4)
    let next = DictationHypothesis(text: "今天测试 VoiceDock。", stableScalars: 4)
    XCTAssertEqual(first.stable, "今天测试")
    XCTAssertEqual(next.stable, first.stable)
    XCTAssertEqual(next.provisional, " VoiceDock。")
  }
  func testStableBoundaryDoesNotSplitCombiningOrEmojiCharacters() {
    let combined = DictationHypothesis(text: "e\u{301}👩🏽‍💻你好", stableScalars: 1)
    XCTAssertEqual(combined.stable, "")
    XCTAssertEqual(combined.provisional, "e\u{301}👩🏽‍💻你好")
    let emoji = DictationHypothesis(text: "e\u{301}👩🏽‍💻你好", stableScalars: 3)
    XCTAssertEqual(emoji.stable, "e\u{301}")
    XCTAssertEqual(emoji.provisional, "👩🏽‍💻你好")
  }
  func testRevisionCorrectsOnlyOwnedSpanAndKeepsSurroundingText() throws {
    var revision = try XCTUnwrap(
      TrackedTextRevision(value: "前文：旧词；后文", range: NSRange(location: 3, length: 2)))
    let first = try XCTUnwrap(revision.mutation(currentValue: "前文：旧词；后文", replacement: "你好 👩🏽‍💻"))
    revision.accept(first)
    XCTAssertEqual(revision.expectedValue, "前文：你好 👩🏽‍💻；后文")
    let final = try XCTUnwrap(
      revision.mutation(currentValue: revision.expectedValue, replacement: "你好，VoiceDock。"))
    revision.accept(final)
    XCTAssertEqual(revision.expectedValue, "前文：你好，VoiceDock。；后文")
  }
  func testStreamingUpdatesAppendOnlyNewTailAndFinalCorrectsOwnedText() throws {
    var revision = try XCTUnwrap(TrackedTextRevision(value: "前文：；后文", range: NSRange(location: 3, length: 0)))
    var current = "前文：；后文"
    for hypothesis in ["今天", "今天测试", "今天测试 VoiceDog", "今天测试 VoiceDock。", "今天测试 VoiceDock。"] {
      let mutation = try XCTUnwrap(revision.mutation(currentValue: current, replacement: hypothesis))
      let edit = try XCTUnwrap(Range(mutation.editRange, in: current))
      current.replaceSubrange(edit, with: mutation.editReplacement)
      XCTAssertEqual(current, mutation.resultingValue)
      revision.accept(mutation)
    }
    XCTAssertEqual(current, "前文：今天测试 VoiceDock。；后文")
    let shortened = try XCTUnwrap(revision.mutation(currentValue: current, replacement: "今天测试"))
    XCTAssertEqual(shortened.editReplacement, "")
    XCTAssertEqual(shortened.editRange, NSRange(location: 7, length: 11))
  }
  func testMinimalEditNeverSplitsEmojiOrCombiningSequence() throws {
    let value = "前👩🏽‍💻e\u{301}错后"
    let revision = try XCTUnwrap(TrackedTextRevision(value: value,
      range: NSRange(location: 1, length: "👩🏽‍💻e\u{301}错".utf16.count)))
    let mutation = try XCTUnwrap(revision.mutation(currentValue: value, replacement: "👩🏽‍💻e\u{301}对"))
    XCTAssertEqual(mutation.editRange.length, 1)
    XCTAssertEqual(mutation.editReplacement, "对")
    XCTAssertNotNil(Range(mutation.editRange, in: value))
  }
  func testEarlierMixedLanguageWordCorrectionPreservesLongCorrectSuffix() throws {
    let suffix = "，这里是后面已经正确的长段文字 👩🏽‍💻 e\u{301} " + String(repeating: "持续说话。", count: 80)
    let text = "VoiceDog" + suffix
    let before = try XCTUnwrap(TrackedTextRevision(value: "前文：" + text + "后文", range: NSRange(location: 3, length: text.utf16.count)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "VoiceDock" + suffix))
    XCTAssertEqual(change.editRange, NSRange(location: 10, length: 1))
    XCTAssertEqual(change.editReplacement, "ck")
    var edited = before.expectedValue
    edited.replaceSubrange(try XCTUnwrap(Range(change.editRange, in: edited)), with: change.editReplacement)
    XCTAssertEqual(edited, change.resultingValue)
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0,
      allowsIntermediateKeyboardInput: true)
    guard case .waiting = pending.acknowledge("前文：VoiceDo" + suffix + "后文") else { return XCTFail("Wait for the interior deletion without retyping the suffix") }
    guard case .applied = pending.acknowledge(edited) else { return XCTFail("Reconcile the minimal correction") }
  }
  func testEditorWithoutRangeSetterCanStillReviseFromItsExistingEndCaret() throws {
    let old = "VoiceDog 后面正确的文字"
    let revision = try XCTUnwrap(TrackedTextRevision(value: "保留：" + old + "，外部文字", range: NSRange(location: 3, length: old.utf16.count)))
    let change = try XCTUnwrap(revision.mutation(currentValue: revision.expectedValue,
      replacement: "VoiceDock 后面正确的文字", preserveSuffix: false))
    XCTAssertEqual(change.editRange.location + change.editRange.length, 3 + old.utf16.count)
    XCTAssertEqual(change.editReplacement, "ck 后面正确的文字")
    XCTAssertEqual(change.resultingValue, "保留：VoiceDock 后面正确的文字，外部文字")
  }
  func testInteriorCorrectionKeepsComposedCharactersInUnchangedSuffix() throws {
    let old = "错误 👩🏽‍💻 e\u{301} 后续"
    let before = try XCTUnwrap(TrackedTextRevision(value: old, range: NSRange(location: 0, length: old.utf16.count)))
    let change = try XCTUnwrap(before.mutation(currentValue: old, replacement: "正确 👩🏽‍💻 e\u{301} 后续"))
    XCTAssertEqual(change.editRange, NSRange(location: 0, length: 2))
    XCTAssertEqual(change.editReplacement, "正确")
  }
  func testRevisionMetricsDistinguishAppendFromEarlierCorrectionWithoutPersistingText() {
    var stats = DictationRevisionMetrics()
    stats.observe("VoiceDog")
    stats.observe("VoiceDog 进行分类，后面提供更多上下文")
    XCTAssertEqual(stats.corrections, 0)
    stats.observe("VoiceDock 进行分类，后面提供更多上下文")
    XCTAssertEqual(stats.corrections, 1)
    XCTAssertGreaterThan(stats.maximumRevisedCharacters, 10)
    XCTAssertEqual(stats.whitespaceCharacters, 1)
  }
  func testInitialCollapsedCaretCanRefreshWithoutReplacingExistingContent() throws {
    let locked = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    let refreshed = try XCTUnwrap(locked.startingAtCurrentCaret(value: "\n", selection: NSRange(location: 0, length: 0)))
    XCTAssertEqual(refreshed.mutation(currentValue: "\n", replacement: "现在说话")?.resultingValue, "现在说话\n")
    XCTAssertNil(locked.startingAtCurrentCaret(value: "原有内容", selection: NSRange(location: 0, length: 4)))
    let selected = try XCTUnwrap(TrackedTextRevision(value: "旧词", range: NSRange(location: 0, length: 2)))
    XCTAssertNil(selected.startingAtCurrentCaret(value: "新词", selection: NSRange(location: 2, length: 0)))
  }
  @MainActor func testSlowEditorReceivesNewestHypothesisWithoutObsoleteQueue() async {
    var applied: [String] = []
    var release: CheckedContinuation<Void, Never>?
    let writer = LatestDictationWriter { update in
      applied.append(update.text)
      if applied.count == 1 { await withCheckedContinuation { release = $0 } }
    }
    writer.submit(text: "第一词", stableScalars: 0)
    for _ in 0..<100 {
      if release != nil { break }
      try? await Task.sleep(for: .milliseconds(2))
    }
    writer.submit(text: "第一词 过时结果", stableScalars: 0)
    writer.submit(text: "第一词 最新修正", stableScalars: 2)
    release?.resume()
    await writer.flush()
    XCTAssertEqual(applied, ["第一词", "第一词 最新修正"])
  }
  @MainActor func testFinalDropsQueuedPartialButWaitsForAlreadyPostedEdit() async {
    var applied: [String] = []
    var release: CheckedContinuation<Void, Never>?
    let writer = LatestDictationWriter { update in
      applied.append(update.text)
      await withCheckedContinuation { release = $0 }
    }
    writer.submit(text: "已在写入", stableScalars: 0)
    for _ in 0..<100 where release == nil { try? await Task.sleep(for: .milliseconds(2)) }
    writer.submit(text: "过时的部分结果", stableScalars: 0)
    var finished = false
    let final = Task { await writer.flush(droppingPending: true); finished = true }
    await Task.yield()
    XCTAssertFalse(finished)
    release?.resume()
    await final.value
    XCTAssertEqual(applied, ["已在写入"])
    XCTAssertTrue(finished)
  }
  func testEditorTerminalNewlineDoesNotStopAfterFirstTwoCharacters() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    let first = try XCTUnwrap(before.mutation(currentValue: "", replacement: "测试"))
    let pending = PendingDictationWrite(before: before, mutation: first, issuedAt: 0)
    guard case .applied(var revision) = pending.acknowledge("测试\n") else { return XCTFail("Editor newline should be acknowledged") }
    XCTAssertEqual(revision.range, NSRange(location: 0, length: 2))
    for text in ["测试语音", "测试语音输入", "测试实时语音输入。"] {
      let change = try XCTUnwrap(revision.mutation(currentValue: revision.expectedValue, replacement: text))
      let next = PendingDictationWrite(before: revision, mutation: change, issuedAt: 0)
      guard case .applied(let confirmed) = next.acknowledge(text + "\n") else { return XCTFail("Continuous correction should survive newline") }
      revision = confirmed
    }
    XCTAssertEqual(revision.expectedValue, "测试实时语音输入。\n")
  }
  func testDelayedAcknowledgementWaitsWithoutResendingAndRejectsForeignChanges() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "保留：", range: NSRange(location: 3, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "你好"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0)
    guard case .waiting = pending.acknowledge("保留：") else { return XCTFail("Wait for editor; do not send again") }
    guard case .applied(let confirmed) = pending.acknowledge("保留：你好\r\n") else { return XCTFail("Late write should be reconciled") }
    XCTAssertEqual(confirmed.range, NSRange(location: 3, length: 2))
    guard case .diverged = pending.acknowledge("保留：用户手动修改") else { return XCTFail("Foreign content must not be adopted") }
    guard case .diverged = pending.acknowledge("保留：你好你好") else { return XCTFail("Duplicate write must not be treated as confirmation") }
  }
  func testDirectKeyboardChunksWaitForCompleteTextWithoutResendingOrAcceptingForeignEdits() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "前文：；后文", range: NSRange(location: 3, length: 0)))
    let text = "现在测试连续直接输入，VoiceDock 👩🏽‍💻 e\u{301}，保留完整结果。"
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: text))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0,
      allowsIntermediateKeyboardInput: true)
    for count in 0..<text.count {
      guard case .waiting = pending.acknowledge("前文：" + String(text.prefix(count)) + "；后文") else {
        return XCTFail("An own keyboard prefix is still in flight")
      }
    }
    guard case .applied = pending.acknowledge("前文：" + text + "；后文") else { return XCTFail("Confirm the entire direct write") }
    guard case .diverged = pending.acknowledge("前文：用户自己输入；后文") else { return XCTFail("Never claim manual changes") }
    guard case .diverged = pending.acknowledge("前文：现在测试连续直接输入，用户改了后文") else { return XCTFail("Never ignore changes outside the owned span") }
  }
  func testOnlyDocumentTerminalNewlineCanNormalize() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "前文后文", range: NSRange(location: 2, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "你好"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0)
    guard case .diverged = pending.acknowledge("前文你好\n后文") else { return XCTFail("Interior changes are not document normalization") }
    guard case .diverged = pending.acknowledge("前文你好后文 ") else { return XCTFail("Do not trim ordinary spaces") }
    guard case .applied = pending.acknowledge("前文你好后文\n") else { return XCTFail("Only a terminal newline may be added") }
  }
  @MainActor func testOnlyExplicitCopyChangesTheClipboard() {
    let pb = NSPasteboard(name: .init("Echo-manual-copy-" + UUID().uuidString))
    defer { pb.releaseGlobally() }
    let insertion = TextInsertion(pasteboard: pb)
    let before = pb.changeCount
    insertion.copyByUser("用户主动复制的结果")
    XCTAssertGreaterThan(pb.changeCount, before)
    XCTAssertEqual(pb.string(forType: .string), "用户主动复制的结果")
  }
  func testLegacyPasteRulesMigrateToDirectInput() {
    let legacy = AppRule(id: "com.tencent.qq", name: "QQ", method: "paste", readContext: false)
    XCTAssertEqual(legacy.directInput.method, "unicode")
    XCTAssertEqual(legacy.directInput.id, legacy.id)
    XCTAssertFalse(legacy.directInput.readContext)
    for method in ["auto", "ax", "unicode"] {
      XCTAssertEqual(AppRule(id: "test", name: "test", method: method).directInput.method, method)
    }
    XCTAssertEqual(AppRules.rule("com.apple.Terminal").method, "unicode")
  }
  @MainActor func testFailedQueuedResultsStayInAppWithoutChangingClipboard() {
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: temporary))
    let systemChangeCount = NSPasteboard.general.changeCount
    store.retainUnwrittenDictation("第一段完整结果", issue: "输入区已变化")
    let issue = "输入未完成"
    store.retainUnwrittenDictation("第二段上下文修正结果", issue: issue)
    XCTAssertEqual(store.unwrittenDictation, "第一段完整结果\n\n第二段上下文修正结果")
    XCTAssertEqual(NSPasteboard.general.changeCount, systemChangeCount)
    XCTAssertEqual(store.dictationQueueNotice, String(localized: "\(issue)，完整结果留在听写页，剪贴板没有改动。"))
  }
  func testPlaceholderValueIsNotCountedAsExistingDocumentText() throws {
    let placeholder = "Type your reply..."
    let value = EditorTextValue.actual(placeholder, placeholder: placeholder)
    XCTAssertEqual(value, "")
    let before = try XCTUnwrap(TrackedTextRevision(value: value, range: NSRange(location: 0, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: value, replacement: "现在测试"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0)
    guard case .applied(let confirmed) = pending.acknowledge("现在测试") else { return XCTFail("Placeholder must disappear without invalidating first write") }
    XCTAssertEqual(confirmed.expectedValue, "现在测试")
    XCTAssertEqual(EditorTextValue.actual("已有正文", placeholder: placeholder), "已有正文")
    XCTAssertEqual(EditorTextValue.actual("没有占位属性", placeholder: nil), "没有占位属性")
  }
  func testFirstWriteCanConfirmOnlyItsOwnVisibleTextAfterStaleInitialValueDisappears() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "Old presentation value", range: NSRange(location: 22, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "现在测试"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0, allowsInitialValueRefresh: true)
    guard case .applied(let confirmed) = pending.acknowledge("现在测试") else { return XCTFail("Own visible first text must be confirmed") }
    XCTAssertEqual(confirmed.range, NSRange(location: 0, length: 4))
    let next = try XCTUnwrap(confirmed.mutation(currentValue: "现在测试", replacement: "现在测试连续输入"))
    XCTAssertEqual(next.resultingValue, "现在测试连续输入")
    guard case .diverged = pending.acknowledge("用户的其他内容现在测试") else { return XCTFail("Never adopt unrelated or partially matching content") }
  }
  func testFirstWriteNeverClaimsUnchangedExistingTextAsItsOwn() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "相同内容", range: NSRange(location: 4, length: 0)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "相同内容"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0, allowsInitialValueRefresh: true)
    guard case .waiting = pending.acknowledge("相同内容") else { return XCTFail("Ignored write must not claim original text") }
    let strict = PendingDictationWrite(before: before, mutation: change, issuedAt: 0)
    guard case .diverged = strict.acknowledge("相同内容\n") else { return XCTFail("Reset is allowed only for the initial write") }
  }
  func testSelectionFreeCorrectionWaitsForOwnTailDeletionThenConfirmsInput() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "前文：VoiceDog；后文", range: NSRange(location: 3, length: 8)))
    let change = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "VoiceDock"))
    let pending = PendingDictationWrite(before: before, mutation: change, issuedAt: 0,
      allowsIntermediateKeyboardInput: true)
    guard case .waiting = pending.acknowledge("前文：VoiceDo；后文") else { return XCTFail("Wait during own suffix deletion") }
    guard case .applied(let final) = pending.acknowledge("前文：VoiceDock；后文") else { return XCTFail("Confirm completed direct input") }
    XCTAssertEqual(final.range, NSRange(location: 3, length: 9))
    guard case .diverged = pending.acknowledge("用户修改：VoiceDo；后文") else { return XCTFail("Foreign prefix edits are not intermediate input") }
  }
  func testRevisionRejectsManualEditsAndInvalidUnicodeRange() throws {
    let revision = try XCTUnwrap(
      TrackedTextRevision(value: "保留原文", range: NSRange(location: 2, length: 0)))
    XCTAssertNil(revision.mutation(currentValue: "用户手动改了原文", replacement: "识别结果"))
    XCTAssertNil(TrackedTextRevision(value: "👩🏽‍💻", range: NSRange(location: 1, length: 1)))
    XCTAssertNil(TrackedTextRevision(value: "你好", range: NSRange(location: 8, length: 1)))
    let combining = try XCTUnwrap(
      TrackedTextRevision(value: "e\u{301}，原文", range: NSRange(location: 3, length: 2)))
    XCTAssertNil(combining.mutation(currentValue: "é，原文", replacement: "更新"))
  }
  func testEditorObservedCaretAndCanonicalEndAreAcceptedButManualMoveIsNot() throws {
    var revision = try XCTUnwrap(TrackedTextRevision(value: "前文", range: NSRange(location: 2, length: 0)))
    let mutation = try XCTUnwrap(revision.mutation(currentValue: "前文", replacement: "你好"))
    revision.accept(mutation)
    XCTAssertTrue(revision.acceptsSelection(NSRange(location: 2, length: 0), observed: NSRange(location: 2, length: 0)))
    XCTAssertTrue(revision.acceptsSelection(NSRange(location: 4, length: 0), observed: NSRange(location: 2, length: 0)))
    XCTAssertFalse(revision.acceptsSelection(NSRange(location: 0, length: 0), observed: NSRange(location: 2, length: 0)))
    XCTAssertFalse(revision.acceptsSelection(NSRange(location: 3, length: 1), observed: NSRange(location: 2, length: 0)))
  }
  func testSuccessfulAPIReturnStillNeedsActualTextConfirmation() {
    XCTAssertEqual(TextWriteConfirmation.classify(before: "旧内容", after: "新内容", expected: "新内容"), .applied)
    XCTAssertEqual(TextWriteConfirmation.classify(before: "旧内容", after: "旧内容", expected: "新内容"), .unchanged)
    XCTAssertEqual(TextWriteConfirmation.classify(before: "旧内容", after: "用户编辑", expected: "新内容"), .diverged)
    XCTAssertEqual(TextWriteConfirmation.classify(before: "", after: "é", expected: "e\u{301}"), .diverged)
  }

}

final class SiriWaveIOS9Tests: XCTestCase {
  func testUpstreamAttenuationIsSymmetricAndFadesAtEdges() {
    XCTAssertEqual(SiriWaveIOS9Simulation.attenuation(0), 1)
    XCTAssertEqual(SiriWaveIOS9Simulation.attenuation(-4), SiriWaveIOS9Simulation.attenuation(4))
    XCTAssertLessThan(SiriWaveIOS9Simulation.attenuation(25), 0.00001)
  }
  func testSilentCurvesNeverCreateSpeechAmplitude() {
    var curve = SiriWaveIOS9Simulation.Curve()
    curve.amplitude = 0
    XCTAssertEqual(SiriWaveIOS9Simulation.relativeHeight(0, curves: [curve, curve]), 0)
  }
}

@MainActor private final class CaretEditorFixture {
  var value: String
  var caret: Int
  var selectionLength = 0
  var focused = true
  let interactions = DictationCaretInteractions()
  var sends = 0
  var deletions = 0
  var ignoresBackspaces = false
  var acknowledge = true
  var delayReads = 0
  var pendingText = ""
  var unavailableReads = 0
  var focusMovesAfterSend = false
  var typed: [String] = []
  var events: [DictationWriteEvent] = []
  init(prefix: String = "原文：", suffix: String = "。后文") {
    value = prefix + suffix; caret = prefix.utf16.count
  }
  func type(_ text: String) -> Bool {
    sends += 1
    typed.append(text)
    guard acknowledge else { return true }
    if delayReads > 0 {
      let first = String(text.prefix(2)); pendingText = String(text.dropFirst(2))
      return insert(first)
    }
    return insert(text)
  }
  private func insert(_ text: String) -> Bool {
    guard let range = Range(NSRange(location: caret, length: selectionLength), in: value) else { return false }
    value.replaceSubrange(range, with: text); caret += text.utf16.count; selectionLength = 0; return true
  }
  func delete(_ count: Int) -> Bool {
    if ignoresBackspaces { deletions += count; return true }
    guard let end = Range(NSRange(location: caret, length: 0), in: value)?.lowerBound else { return false }
    let prefix = String(value[..<end])
    guard count <= prefix.count else { return false }
    let removed = prefix.suffix(count)
    let start = value.index(end, offsetBy: -count)
    value.removeSubrange(start..<end); caret -= removed.utf16.count; deletions += count; return true
  }
  func writer(predictedCaret: Int? = nil, predictedSelectionLength: Int = 0,
              application: String = "", acceptsUnconfirmedFinal: Bool = false,
              finalConfirmationWindow: TimeInterval = 1.2) throws -> CaretOwnedDictationWriter {
    let generation = interactions.generation
    let revision = try XCTUnwrap(TrackedTextRevision(value: value,
      range: NSRange(location: predictedCaret ?? caret, length: predictedSelectionLength)))
    return CaretOwnedDictationWriter(revision: revision,
      commitsFinalOnly: acceptsUnconfirmedFinal
        || DictationKeyboardCompatibility.commitsFinalOnly(application: application),
      acceptsUnconfirmedFinal: acceptsUnconfirmedFinal, finalConfirmationWindow: finalConfirmationWindow,
      allowed: { self.focused && self.interactions.generation == generation },
      read: {
        if self.focusMovesAfterSend && self.sends > 0 { return .focusChanged }
        if self.unavailableReads > 0 { self.unavailableReads -= 1; return .unavailable }
        if !self.pendingText.isEmpty {
          self.delayReads -= 1
          if self.delayReads <= 0 { let text = self.pendingText; self.pendingText = ""; _ = self.insert(text) }
        }
        return .value(self.value)
      }, type: { self.type($0) }, delete: { self.delete($0) }, event: { self.events.append($0) })
  }
}

extension LiveDictationTests {
  @MainActor func testLateInitialCapitalKeepsWritingOnlyTheNewTail() async throws {
    let editor = CaretEditorFixture(prefix: "前文。 ", suffix: " 后文")
    let writer = try editor.writer()
    let started = await writer.update("move the")
    XCTAssertTrue(started)
    // TextEdit may capitalize the first word after it already confirmed the edit.
    editor.value = "前文。 Move the 后文"
    let continued = await writer.update("move the design")
    XCTAssertTrue(continued)
    let finished = await writer.update("Move the design review.", finalizing: true)
    XCTAssertTrue(finished)
    XCTAssertEqual(editor.typed, ["move the", " design", " review."])
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertEqual(editor.value, "前文。 Move the design review. 后文")
  }

  @MainActor func testInitialCapitalDuringAcknowledgementDoesNotResendTheDraft() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    let revision = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    let writer = CaretOwnedDictationWriter(revision: revision, allowed: { true },
      read: { .value(editor.value) }, type: { text in
        let sent = editor.type(text)
        if editor.value == "did you" { editor.value = "Did you" }
        return sent
      }, delete: { editor.delete($0) }, event: { editor.events.append($0) })
    let start = await writer.update("did")
    let second = await writer.update("did you")
    XCTAssertTrue(start && second)
    XCTAssertEqual(writer.revision.expectedValue, "Did you")
    let end = await writer.update("did you bring")
    let final = await writer.update("Did you bring it?", finalizing: true)
    XCTAssertTrue(end && final)
    XCTAssertEqual(editor.value, "Did you bring it?")
    XCTAssertEqual(editor.typed, ["did", " you", " bring", " it?"])
    XCTAssertEqual(editor.deletions, 0)
  }

  @MainActor func testFinalLowercaseHypothesisDoesNotEraseAnAutoCapitalizedSentence() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    let writer = try editor.writer()
    let start = await writer.update("remind me")
    editor.value = "Remind me"
    let continued = await writer.update("remind me to")
    let last = await writer.update("remind me to call.")
    let final = await writer.update("remind me to call.", finalizing: true)
    XCTAssertTrue(start && continued && last && final)
    XCTAssertEqual(editor.value, "Remind me to call.")
    XCTAssertEqual(editor.typed, ["remind me", " to", " call."])
    XCTAssertEqual(editor.deletions, 0)
  }

  @MainActor func testDifferentFirstWordDoesNotInheritTheCapital() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    let writer = try editor.writer()
    let started = await writer.update("move the")
    editor.value = "Move the"
    let revised = await writer.update("move the app")
    let final = await writer.update("macOS apps", finalizing: true)
    XCTAssertTrue(started && revised && final)
    XCTAssertEqual(editor.value, "macOS apps")
  }

  @MainActor func testCapitalizationCannotExcuseAnUnrelatedEdit() async throws {
    for changed in ["X go now!", "x go Now!", "x Go now?", "x GO now!", "x Go later!", "x go now! "] {
      let editor = CaretEditorFixture(prefix: "x ", suffix: "!")
      let writer = try editor.writer()
      let started = await writer.update("go now")
      XCTAssertTrue(started)
      editor.value = changed
      let result = await writer.update("Go now please", finalizing: true)
      XCTAssertFalse(result, changed)
      XCTAssertEqual(editor.value, changed)
      XCTAssertEqual(editor.deletions, 0)
      XCTAssertEqual(editor.sends, 1)
    }
  }

  @MainActor func testManualCapitalizationStillInvalidatesTheCaret() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    let writer = try editor.writer()
    let started = await writer.update("send me")
    XCTAssertTrue(started)
    editor.interactions.invalidate()
    editor.value = "Send me"
    let final = await writer.update("Send me the report.", finalizing: true)
    XCTAssertFalse(final)
    XCTAssertEqual(writer.status, "caret_or_focus_changed")
    XCTAssertEqual(editor.value, "Send me")
    XCTAssertEqual(editor.sends, 1)
    XCTAssertEqual(editor.deletions, 0)
  }

  func testCapitalAcknowledgementRequiresKeyboardInputAndARealChange() throws {
    let old = try XCTUnwrap(TrackedTextRevision(value: "Move", range: NSRange(location: 0, length: 4)))
    let mutation = try XCTUnwrap(old.mutation(currentValue: "Move", replacement: "move"))
    let pending = PendingDictationWrite(before: old, mutation: mutation, issuedAt: 0, allowsIntermediateKeyboardInput: true)
    guard case .waiting = pending.acknowledge("Move") else { return XCTFail("Unchanged selection") }
    let empty = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    let insert = try XCTUnwrap(empty.mutation(currentValue: "", replacement: "move"))
    let direct = PendingDictationWrite(before: empty, mutation: insert, issuedAt: 0)
    guard case .diverged = direct.acknowledge("Move") else { return XCTFail("Non-keyboard write") }
  }
}

extension LiveDictationTests {
  @MainActor func testGeminiFinishesAnUtteranceInOneVerifiedWriteWhenBackspacesAreIgnored() async throws {
    let editor = CaretEditorFixture(prefix: "已有的草稿：", suffix: "。后文仍然保留")
    editor.ignoresBackspaces = true
    let oldWriter = try editor.writer()
    let first = await oldWriter.update("开头")
    XCTAssertTrue(first)
    let stalled = await oldWriter.update("修正后的完整段落", finalizing: true)
    XCTAssertFalse(stalled)
    XCTAssertEqual(oldWriter.status, "target_value_diverged")
    XCTAssertGreaterThan(editor.deletions, 0)

    let gemini = CaretEditorFixture(prefix: "已有的草稿：", suffix: "。后文仍然保留")
    gemini.ignoresBackspaces = true
    gemini.delayReads = 5
    let writer = try gemini.writer(application: "com.google.GeminiMacOS")
    for partial in ["开头", "开头有几个字", "修正后的内容"] {
      let waiting = await writer.update(partial)
      XCTAssertTrue(waiting)
    }
    XCTAssertEqual(writer.status, "waiting_for_final")
    XCTAssertEqual(gemini.value, "已有的草稿：。后文仍然保留")
    XCTAssertEqual(gemini.sends, 0)

    let text = "修正后的完整段落，插入中文、English 和表情 👋，长度超过一次 Unicode 事件"
    let final = await writer.update(text, finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(writer.status, "keyboard_revision_verified")
    XCTAssertEqual(gemini.value, "已有的草稿：" + text + "。后文仍然保留")
    XCTAssertEqual(gemini.events.filter { $0.kind == .confirmed }.map(\.text), [text])
    XCTAssertEqual(gemini.sends, 1)
    XCTAssertEqual(gemini.deletions, 0)
    let late = await writer.update("迟到的第二份结果", finalizing: true)
    XCTAssertFalse(late)
    XCTAssertEqual(gemini.sends, 1)
    XCTAssertEqual(gemini.deletions, 0)
  }

  @MainActor func testGeminiFinalCommitDoesNotFollowAUserCaretMove() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer(application: "com.google.GeminiMacOS")
    let partial = await writer.update("部分听写")
    XCTAssertTrue(partial)
    editor.interactions.invalidate()
    let final = await writer.update("说完之后的完整文本", finalizing: true)
    XCTAssertFalse(final)
    XCTAssertEqual(writer.status, "caret_or_focus_changed")
    XCTAssertEqual(editor.sends, 0)
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertEqual(editor.value, "原文：。后文")
  }

  @MainActor func testTransientEditorReadFailureKeepsLatestWholeHypothesisWithoutResending() async throws {
    let editor = CaretEditorFixture(); editor.unavailableReads = 2
    let writer = try editor.writer()
    let first = await writer.update("先说几个字")
    let second = await writer.update("先说几个字，继续说")
    XCTAssertTrue(first && second)
    XCTAssertEqual(editor.sends, 0)
    let final = await writer.update("先说几个字，继续说完整句子", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(editor.value, "原文：先说几个字，继续说完整句子。后文")
    XCTAssertEqual(editor.sends, 1)
  }
  func testQQKeyboardCompatibilityDoesNotDependOnAnInitialCollapsedSelection() {
    XCTAssertTrue(DictationKeyboardCompatibility.usesOwnedCaret(application: "com.tencent.qq", method: "auto"))
    XCTAssertTrue(DictationKeyboardCompatibility.usesOwnedCaret(application: "com.tencent.qq", method: "unicode"))
    XCTAssertFalse(DictationKeyboardCompatibility.usesOwnedCaret(application: "com.tencent.qq", method: "ax"))
    XCTAssertTrue(DictationKeyboardCompatibility.usesOwnedCaret(application: "other.editor", method: "auto"))
  }
  @MainActor func testQQFirstInputReplacesRealSelectionWithoutBackspacingOrDroppingCommonPrefix() async throws {
    let editor = CaretEditorFixture(prefix: "保留：", suffix: "测试旧词。后文")
    editor.selectionLength = 4
    let writer = try editor.writer(predictedSelectionLength: 4)
    let first = await writer.update("测试新词")
    XCTAssertTrue(first)
    XCTAssertEqual(editor.value, "保留：测试新词。后文")
    XCTAssertEqual(editor.deletions, 0)
    let second = await writer.update("测试正确的新词", finalizing: true)
    XCTAssertTrue(second)
    XCTAssertEqual(editor.value, "保留：测试正确的新词。后文")
  }
  @MainActor func testQQStaleNonemptySelectionUsesActualCaretAndPreservesEntireOriginalText() async throws {
    let editor = CaretEditorFixture(prefix: "原文：", suffix: "。后文")
    let writer = try editor.writer(predictedCaret: 0, predictedSelectionLength: 3)
    let first = await writer.update("完整听写")
    XCTAssertTrue(first)
    XCTAssertEqual(editor.value, "原文：完整听写。后文")
    XCTAssertEqual(editor.deletions, 0)
    let second = await writer.update("完整且连续的听写", finalizing: true)
    XCTAssertTrue(second)
    XCTAssertEqual(editor.value, "原文：完整且连续的听写。后文")
  }
  @MainActor func testQQEmptyFirstHypothesisKeepsSelectedTextAndEqualReplacementStillOwnsItsSpan() async throws {
    let editor = CaretEditorFixture(prefix: "保留：", suffix: "太牛。后文")
    editor.selectionLength = 2
    let writer = try editor.writer(predictedSelectionLength: 2)
    let empty = await writer.update("")
    XCTAssertTrue(empty)
    XCTAssertEqual(editor.value, "保留：太牛。后文")
    XCTAssertEqual(editor.sends, 0)
    let first = await writer.update("太牛")
    XCTAssertTrue(first)
    XCTAssertEqual(editor.sends, 1)
    XCTAssertTrue(writer.hasConfirmed)
    let second = await writer.update("太牛了，简直！", finalizing: true)
    XCTAssertTrue(second)
    XCTAssertEqual(editor.value, "保留：太牛了，简直！。后文")
    XCTAssertEqual(editor.deletions, 0)
  }
  @MainActor func testQQStaleSelectionWaitsForChunkedInsertionWithoutResending() async throws {
    let editor = CaretEditorFixture(); editor.delayReads = 5
    let writer = try editor.writer(predictedCaret: 0, predictedSelectionLength: 3)
    let first = await writer.update("连续完整的一句话")
    XCTAssertTrue(first)
    let final = await writer.update("连续完整的一句话", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(editor.value, "原文：连续完整的一句话。后文")
    XCTAssertEqual(editor.sends, 1)
    XCTAssertEqual(editor.deletions, 0)
  }
  @MainActor func testQQCaretWriterWritesWholeSentenceWithoutSelectionAPIsAndReanchorsFirstCaret() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer(predictedCaret: 0)
    let outcome1 = await writer.update("太牛")
    XCTAssertTrue(outcome1)
    XCTAssertEqual(editor.value, "原文：太牛。后文")
    XCTAssertEqual(writer.revision.range.location, 3)
    let outcome2 = await writer.update("太牛逼了，简直！", finalizing: true)
    XCTAssertTrue(outcome2)
    XCTAssertEqual(editor.value, "原文：太牛逼了，简直！。后文")
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertEqual(editor.sends, 2)
    XCTAssertEqual(editor.events.filter { $0.kind == .confirmed }.last?.text, "太牛逼了，简直！")
  }
  @MainActor func testQQCaretWriterCorrectsEarlierWordsAndPreservesDocumentAroundItsSpan() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer()
    let outcome3 = await writer.update("分类是classfication，继续说")
    XCTAssertTrue(outcome3)
    let outcome4 = await writer.update("分类是classification，继续说完了", finalizing: true)
    XCTAssertTrue(outcome4)
    XCTAssertEqual(editor.value, "原文：分类是classification，继续说完了。后文")
    XCTAssertGreaterThan(editor.deletions, 0)
    XCTAssertLessThan(editor.deletions, "分类是classfication，继续说".count)
    XCTAssertTrue(writer.hasConfirmed)
  }
  @MainActor func testQQCaretWriterDeletesWholeGraphemesAndPreservesEmojiAndCombiningCharacters() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer()
    let outcome5 = await writer.update("你好👨‍👩‍👧‍👦e\u{301}")
    XCTAssertTrue(outcome5)
    let outcome6 = await writer.update("您好👨‍👩‍👧‍👦é English", finalizing: true)
    XCTAssertTrue(outcome6)
    XCTAssertEqual(editor.value, "原文：您好👨‍👩‍👧‍👦é English。后文")
    XCTAssertEqual(editor.deletions, 4)
  }
  @MainActor func testQQCaretWriterStopsAfterPhysicalInteractionIncludingCancellationRollback() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer()
    let outcome7 = await writer.update("已经写入")
    XCTAssertTrue(outcome7)
    let prior = editor.value
    editor.interactions.invalidate()
    let outcome8 = await writer.update("不能继续改写", finalizing: true)
    XCTAssertFalse(outcome8)
    let outcome9 = await writer.update("", cancelling: true)
    XCTAssertFalse(outcome9)
    XCTAssertEqual(editor.value, prior)
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertEqual(writer.status, "caret_or_focus_changed")
  }
  @MainActor func testQQCaretWriterStopsOnForeignValueOrFocusChangeWithoutDeletingAnything() async throws {
    for changeFocus in [false, true] {
      let editor = CaretEditorFixture(); let writer = try editor.writer()
      let outcome10 = await writer.update("自己的文字")
      XCTAssertTrue(outcome10)
      if changeFocus { editor.focused = false } else { editor.value = "应用另外改变了内容" }
      let prior = editor.value
      let outcome11 = await writer.update("新的识别文字", finalizing: true)
      XCTAssertFalse(outcome11)
      XCTAssertEqual(editor.value, prior); XCTAssertEqual(editor.deletions, 0); XCTAssertEqual(editor.sends, 1)
    }
  }
  @MainActor func testQQCaretWriterWaitsForChunkedFirstInputAtDifferentCaretWithoutResending() async throws {
    let editor = CaretEditorFixture(); editor.delayReads = 5
    let writer = try editor.writer(predictedCaret: 0)
    let outcome12 = await writer.update("喂喂喂你好一二三四")
    XCTAssertTrue(outcome12)
    XCTAssertFalse(writer.hasConfirmed)
    let outcome13 = await writer.update("喂喂喂你好一二三四", finalizing: true)
    XCTAssertTrue(outcome13)
    XCTAssertEqual(editor.value, "原文：喂喂喂你好一二三四。后文")
    XCTAssertEqual(editor.sends, 1)
    XCTAssertTrue(writer.hasConfirmed)
  }
  @MainActor func testQQCaretWriterNeverResendsUnconfirmedInputAndReportsTimeout() async throws {
    let editor = CaretEditorFixture(); editor.acknowledge = false
    let writer = try editor.writer()
    let outcome14 = await writer.update("暂未确认的内容")
    XCTAssertTrue(outcome14)
    let outcome15 = await writer.update("暂未确认的内容", finalizing: true)
    XCTAssertFalse(outcome15)
    let outcome16 = await writer.update("后面还有更多", finalizing: true)
    XCTAssertFalse(outcome16)
    XCTAssertEqual(editor.sends, 1); XCTAssertEqual(editor.deletions, 0)
    XCTAssertEqual(writer.status, "editor_write_timeout")
    XCTAssertFalse(editor.events.contains { $0.kind == .confirmed })
  }
  func testQQFirstCaretRelocationDoesNotAcceptForeignEditsOrAmbiguousRepeatedText() throws {
    let before = try XCTUnwrap(TrackedTextRevision(value: "baaa", range: NSRange(location: 0, length: 0)))
    let mutation = try XCTUnwrap(before.mutation(currentValue: before.expectedValue, replacement: "a"))
    let pending = PendingDictationWrite(before: before, mutation: mutation, issuedAt: 0,
      allowsOwnedCaretRelocation: true)
    if case .diverged = pending.acknowledge("baaaa") {} else { XCTFail("More than one matching insertion span must not be adopted") }
    if case .diverged = pending.acknowledge("bcaaa") {} else { XCTFail("Foreign edits must remain blocked") }
  }
}


extension LiveDictationTests {
  @MainActor func testQQCaretWriterKeepsUpdatingAfterFirstWordMatchesRepeatedExistingText() async throws {
    let editor = CaretEditorFixture(prefix: "太牛", suffix: "")
    let writer = try editor.writer(predictedCaret: 0)
    let first = await writer.update("太牛")
    XCTAssertTrue(first)
    XCTAssertEqual(editor.value, "太牛太牛")
    let second = await writer.update("太牛逼了，简直！")
    XCTAssertTrue(second)
    XCTAssertEqual(editor.value, "太牛太牛逼了，简直！")
    XCTAssertEqual(writer.revision.range.location, 2)
    let third = await writer.update("太牛了，继续测试", finalizing: true)
    XCTAssertTrue(third)
    XCTAssertEqual(editor.value, "太牛太牛了，继续测试")
  }
}

extension LiveDictationTests {
  @MainActor func testClaudeFirstWriteWaitsForShorterTransientSnapshotWithoutResending() async throws {
    try await checkTransientClaudeSnapshot(prefixLength:161,suffix:"tail",transientTail:"中间读数值")
  }
  @MainActor func testClaudeFirstWriteWaitsForEqualLengthTransientSnapshotWithoutResending() async throws {
    try await checkTransientClaudeSnapshot(prefixLength:163,suffix:"end",transientTail:"异值xnd")
  }
  @MainActor private func checkTransientClaudeSnapshot(prefixLength:Int,suffix:String,transientTail:String) async throws {
    let prefix=String(repeating:"x",count:prefixLength)
    let editor=CaretEditorFixture(prefix:prefix,suffix:suffix)
    let revision=try XCTUnwrap(TrackedTextRevision(value:editor.value,range:NSRange(location:editor.caret,length:0)))
    var intermediateReads=0
    let writer=CaretOwnedDictationWriter(revision:revision,allowed:{ editor.focused },read:{
      if editor.sends == 1,intermediateReads < 5 { intermediateReads+=1;return .value(prefix+transientTail) }
      return .value(editor.value)
    },type:{ editor.type($0) },delete:{ editor.delete($0) },event:{ editor.events.append($0) })
    let started=await writer.update("嗯。")
    XCTAssertTrue(started,"A first mismatching AX snapshot must not permanently abort the hold")
    let finished=await writer.update("你说的这两个改动，主会话已经提交。",finalizing:true)
    XCTAssertTrue(finished)
    XCTAssertEqual(editor.value,prefix+"你说的这两个改动，主会话已经提交。"+suffix)
    XCTAssertEqual(editor.sends,2,"Never resend an input that has already been posted")
    XCTAssertFalse(editor.events.contains { $0.kind == .blocked })
    XCTAssertTrue(writer.hasConfirmed)
  }
}

extension LiveDictationTests {
  @MainActor func testPersistentDivergenceRemainsBoundedAndNeverResendsOrDeletes() async throws {
    let editor=CaretEditorFixture()
    let revision=try XCTUnwrap(TrackedTextRevision(value:editor.value,range:NSRange(location:editor.caret,length:0)))
    let writer=CaretOwnedDictationWriter(revision:revision,allowed:{ true },read:{
      editor.sends == 0 ? .value(editor.value) : .value("应用持续显示另一份内容")
    },type:{ editor.type($0) },delete:{ editor.delete($0) },event:{ editor.events.append($0) })
    let live=await writer.update("嗯。")
    XCTAssertTrue(live)
    let value=editor.value,started=ProcessInfo.processInfo.systemUptime
    let final=await writer.update("完整的识别结果",finalizing:true)
    XCTAssertFalse(final)
    XCTAssertLessThan(ProcessInfo.processInfo.systemUptime-started,1.8)
    XCTAssertEqual(writer.status,"target_value_diverged")
    XCTAssertEqual(editor.value,value)
    XCTAssertEqual(editor.sends,1);XCTAssertEqual(editor.deletions,0)
    XCTAssertEqual(editor.events.filter { $0.kind == .blocked }.count,1)
    XCTAssertFalse(editor.events.contains { $0.kind == .confirmed })
    let retry=await writer.update("后续也不能重发",finalizing:true)
    XCTAssertFalse(retry);XCTAssertEqual(editor.sends,1)
  }
  @MainActor func testPhysicalInteractionWhileReadbackIsSettlingPreventsFurtherEdits() async throws {
    let editor=CaretEditorFixture();let generation=editor.interactions.generation
    let revision=try XCTUnwrap(TrackedTextRevision(value:editor.value,range:NSRange(location:editor.caret,length:0)))
    let writer=CaretOwnedDictationWriter(revision:revision,allowed:{ editor.interactions.generation == generation },read:{
      editor.sends == 0 ? .value(editor.value) : .value("临时读数")
    },type:{ editor.type($0) },delete:{ editor.delete($0) },event:{ editor.events.append($0) })
    let live=await writer.update("已经发送")
    XCTAssertTrue(live)
    editor.interactions.invalidate()
    let before=editor.value
    let final=await writer.update("禁止覆盖用户正在输入的内容",finalizing:true)
    XCTAssertFalse(final);XCTAssertEqual(writer.status,"caret_or_focus_changed")
    XCTAssertEqual(editor.value,before);XCTAssertEqual(editor.sends,1);XCTAssertEqual(editor.deletions,0)
  }
}

/// Canvas editors such as Figma focus a hidden input whose accessibility value
/// is not the document. A write to them can never be confirmed by readback.
extension LiveDictationTests {
  @MainActor func testLiveWritingToAnEditorThatNeverShowsTheTextStopsAfterTheFirstWords() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    editor.acknowledge = false
    let writer = try editor.writer()
    let first = await writer.update("不是")
    XCTAssertTrue(first)
    let second = await writer.update("缩略图删掉")
    XCTAssertTrue(second)
    XCTAssertEqual(editor.sends, 1, "Unconfirmed words are never followed by more words or deletions")
    XCTAssertFalse(writer.hasConfirmed)
    XCTAssertNotNil(writer.unconfirmedWriteAge)
    let final = await writer.update("缩略图删掉吧。", finalizing: true)
    XCTAssertFalse(final)
    XCTAssertEqual(editor.sends, 1)
    XCTAssertEqual(editor.deletions, 0)
  }

  @MainActor func testAnEditorThatNeverShowsTheTextReceivesTheWholeResultOnceAtRelease() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    editor.acknowledge = false
    let writer = try editor.writer(acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2)
    for partial in ["不是", "缩略图", "缩略图删掉吧"] {
      let waiting = await writer.update(partial)
      XCTAssertTrue(waiting)
    }
    XCTAssertEqual(editor.sends, 0, "Nothing is typed before release, so nothing needs deleting")
    XCTAssertEqual(writer.status, "waiting_for_final")
    let final = await writer.update("缩略图删掉吧。", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(writer.status, CaretOwnedDictationWriter.unconfirmedFinalStatus)
    XCTAssertEqual(editor.typed, ["缩略图删掉吧。"])
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertFalse(writer.hasConfirmed)
    XCTAssertFalse(editor.events.contains { $0.kind == .blocked })
    let repeated = await writer.update("缩略图删掉吧。", finalizing: true)
    XCTAssertTrue(repeated)
    let late = await writer.update("迟到的另一份结果", finalizing: true)
    XCTAssertFalse(late)
    XCTAssertEqual(editor.typed, ["缩略图删掉吧。"], "The result is typed exactly once")
    XCTAssertEqual(editor.deletions, 0)
  }

  @MainActor func testAnEditorThatShowsSomethingElseStillReceivesTheWholeResultOnce() async throws {
    let editor = CaretEditorFixture(prefix: "", suffix: "")
    let generation = editor.interactions.generation
    let revision = try XCTUnwrap(TrackedTextRevision(value: "", range: NSRange(location: 0, length: 0)))
    let writer = CaretOwnedDictationWriter(revision: revision, commitsFinalOnly: true,
      acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2,
      allowed: { editor.interactions.generation == generation },
      read: { editor.sends == 0 ? .value("") : .value("输入框自己的内容") },
      type: { editor.type($0) }, delete: { editor.delete($0) }, event: { editor.events.append($0) })
    let final = await writer.update("这一排全部删掉。", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(writer.status, CaretOwnedDictationWriter.unconfirmedFinalStatus)
    XCTAssertEqual(editor.sends, 1)
    XCTAssertEqual(editor.deletions, 0)
    XCTAssertFalse(editor.events.contains { $0.kind == .blocked })
  }

  @MainActor func testAReleaseWriteThatTheEditorShowsIsConfirmedAsUsual() async throws {
    let editor = CaretEditorFixture()
    let writer = try editor.writer(acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2)
    let waiting = await writer.update("部分")
    XCTAssertTrue(waiting)
    let final = await writer.update("完整的一句话。", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(writer.status, "keyboard_revision_verified")
    XCTAssertTrue(writer.hasConfirmed)
    XCTAssertEqual(editor.value, "原文：完整的一句话。。后文")
  }

  @MainActor func testAReleaseWriteIsNotSentAfterTheUserMovesTheCaretOrFocus() async throws {
    let editor = CaretEditorFixture()
    editor.acknowledge = false
    let writer = try editor.writer(acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2)
    let waiting = await writer.update("部分")
    XCTAssertTrue(waiting)
    editor.interactions.invalidate()
    let final = await writer.update("完整的一句话。", finalizing: true)
    XCTAssertFalse(final)
    XCTAssertEqual(writer.status, "caret_or_focus_changed")
    XCTAssertEqual(editor.sends, 0)

    let moved = CaretEditorFixture()
    moved.acknowledge = false
    moved.focusMovesAfterSend = true
    let second = try moved.writer(acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2)
    let unconfirmed = await second.update("完整的一句话。", finalizing: true)
    XCTAssertFalse(unconfirmed, "A focus change is a failure, not an editor that hides its text")
    XCTAssertEqual(second.status, "focus_changed")
  }

  func testTargetsAreRememberedByWhetherTheyShowWhatWasTyped() throws {
    let suite = "EchoTests.targets." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { defaults.removePersistentDomain(forName: suite) }
    let figma = DictationTargetSignature(application: "com.google.Chrome", role: "AXTextArea",
      domIdentifier: "", domClasses: ["focus-target"])
    let search = DictationTargetSignature(application: "com.google.Chrome", role: "AXTextField",
      domIdentifier: "q", domClasses: [])
    XCTAssertNotEqual(figma.key, search.key)
    XCTAssertEqual(figma.key, DictationTargetSignature(application: "com.google.Chrome", role: "AXTextArea",
      domIdentifier: "", domClasses: ["focus-target"]).key)
    XCTAssertFalse(figma.key.contains("focus-target"), "Only a digest of the element is kept")

    let memory = DictationTargetMemory(defaults: defaults)
    XCTAssertNil(memory.state(for: figma))
    memory.record(.hidesText, for: figma)
    memory.record(.showsText, for: search)
    let reopened = DictationTargetMemory(defaults: defaults)
    XCTAssertEqual(reopened.state(for: figma), .hidesText)
    XCTAssertEqual(reopened.state(for: search), .showsText)
    // Figma's hidden input does read back now and then. That must not return it to live writing.
    reopened.record(.showsText, for: figma)
    XCTAssertEqual(DictationTargetMemory(defaults: defaults).state(for: figma), .hidesText)
    reopened.record(.hidesText, for: search)
    XCTAssertEqual(DictationTargetMemory(defaults: defaults).state(for: search), .hidesText)

    defaults.set(["0123": ["state": "shows", "changed": 1.0]], forKey: DictationTargetMemory.supersededPreferenceKey)
    _ = DictationTargetMemory(defaults: defaults)
    XCTAssertNil(defaults.object(forKey: DictationTargetMemory.supersededPreferenceKey))

    for index in 0..<(DictationTargetMemory.capacity + 20) {
      reopened.record(.showsText, for: DictationTargetSignature(application: "app.\(index)", role: "AXTextArea",
        domIdentifier: "", domClasses: []))
    }
    XCTAssertLessThanOrEqual((defaults.dictionary(forKey: DictationTargetMemory.preferenceKey) ?? [:]).count,
      DictationTargetMemory.capacity)
  }

  func testOnlyUnknownBrowserFieldsAndKnownHiddenEditorsWaitForRelease() {
    typealias Policy = DictationKeyboardCompatibility
    XCTAssertEqual(Policy.commit(application: "com.anthropic.claudefordesktop", browser: false, remembered: nil), .live)
    XCTAssertEqual(Policy.commit(application: "com.anthropic.claudefordesktop", browser: false, remembered: .showsText), .live)
    XCTAssertEqual(Policy.commit(application: "com.figma.Desktop", browser: false, remembered: .hidesText), .onceAtRelease(known: true))
    XCTAssertEqual(Policy.commit(application: "com.google.Chrome", browser: true, remembered: nil), .onceAtRelease(known: false))
    XCTAssertEqual(Policy.commit(application: "com.google.Chrome", browser: true, remembered: .showsText), .live)
    XCTAssertEqual(Policy.commit(application: "com.google.Chrome", browser: true, remembered: .hidesText), .onceAtRelease(known: true))
    XCTAssertEqual(Policy.commit(application: "com.google.GeminiMacOS", browser: false, remembered: .hidesText), .verifiedAtRelease)
    XCTAssertEqual(Policy.commit(application: "com.google.GeminiMacOS", browser: false, remembered: nil), .verifiedAtRelease)
  }

  /// Figma with text already in the layer: the caret is reported at 20 while
  /// the focused field's own value is shorter. That value is not the document.
  @MainActor func testAFieldWhoseCaretLiesOutsideItsValueStillReceivesTheResultOnceAtRelease() async throws {
    typealias Policy = DictationKeyboardCompatibility
    XCTAssertNil(TrackedTextRevision(value: "", range: NSRange(location: 20, length: 0)))
    let inside = try XCTUnwrap(Policy.lock(application: "com.google.Chrome", value: "已有文字",
      selection: NSRange(location: 4, length: 0)))
    XCTAssertTrue(inside.caretInsideValue)
    XCTAssertEqual(inside.revision.range, NSRange(location: 4, length: 0))
    let outside = try XCTUnwrap(Policy.lock(application: "com.google.Chrome", value: "",
      selection: NSRange(location: 20, length: 0)))
    XCTAssertFalse(outside.caretInsideValue)
    XCTAssertEqual(outside.revision.range, NSRange(location: 0, length: 0))
    XCTAssertNil(Policy.lock(application: "com.google.GeminiMacOS", value: "",
      selection: NSRange(location: 20, length: 0)), "Gemini still requires a verified write")
    for remembered in [nil, DictationTargetMemory.State.showsText, .hidesText] {
      for browser in [true, false] {
        XCTAssertEqual(Policy.commit(application: "com.google.Chrome", browser: browser, remembered: remembered,
          caretInsideValue: false), .onceAtRelease(known: true))
      }
    }

    let editor = CaretEditorFixture(prefix: "", suffix: "")
    editor.acknowledge = false
    let generation = editor.interactions.generation
    let writer = CaretOwnedDictationWriter(revision: outside.revision, commitsFinalOnly: true,
      acceptsUnconfirmedFinal: true, finalConfirmationWindow: 0.2,
      allowed: { editor.interactions.generation == generation }, read: { .value(editor.value) },
      type: { editor.type($0) }, delete: { editor.delete($0) }, event: { editor.events.append($0) })
    let waiting = await writer.update("再测试")
    XCTAssertTrue(waiting)
    let final = await writer.update("再测试一下，第二遍。", finalizing: true)
    XCTAssertTrue(final)
    XCTAssertEqual(editor.typed, ["再测试一下，第二遍。"])
    XCTAssertEqual(editor.deletions, 0)
  }

  func testWhatAHoldTeachesAboutItsTarget() {
    typealias Memory = DictationTargetMemory
    XCTAssertEqual(Memory.lesson(confirmed: true, status: "keyboard_revision_verified", unconfirmedAge: nil), .showsText)
    XCTAssertEqual(Memory.lesson(confirmed: false, status: CaretOwnedDictationWriter.unconfirmedFinalStatus,
      unconfirmedAge: 0.3), .hidesText)
    // The live path: the first words were sent and the editor still did not show them much later.
    XCTAssertEqual(Memory.lesson(confirmed: false, status: "caret_or_focus_changed", unconfirmedAge: 1.8), .hidesText)
    XCTAssertEqual(Memory.lesson(confirmed: false, status: "editor_write_timeout", unconfirmedAge: 2.9), .hidesText)
    // Too early to tell, or the editor was never seen without the words.
    XCTAssertNil(Memory.lesson(confirmed: false, status: "waiting_for_editor", unconfirmedAge: 0.2))
    XCTAssertNil(Memory.lesson(confirmed: false, status: "caret_or_focus_changed", unconfirmedAge: nil))
    XCTAssertNil(Memory.lesson(confirmed: false, status: "focus_changed", unconfirmedAge: nil))
  }
}
