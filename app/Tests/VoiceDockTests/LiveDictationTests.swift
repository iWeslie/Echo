import XCTest

@testable import VoiceDock

final class LiveDictationTests: XCTestCase {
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
