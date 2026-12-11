import XCTest

@testable import Echo

final class VoicesReviewPageTests: XCTestCase {
  // MARK: 听感复核

  func testReviewActionsHaveOneNameAndOneSymbolEach() {
    XCTAssertEqual(VoiceReviewAction.allCases, [.flag, .like, .reject])
    XCTAssertEqual(VoiceReviewAction.allCases.map(\.title), ["标记", "喜欢", "剔除"])
    XCTAssertEqual(VoiceReviewAction.allCases.map(\.symbol), ["flag", "heart", "xmark.circle"])
    XCTAssertEqual(Set(VoiceReviewAction.allCases.map(\.symbol)).count, 3)
  }

  func testReviewActionActiveStateUsesTheFilledSymbolAndTheUndoName() {
    for action in VoiceReviewAction.allCases {
      XCTAssertEqual(action.symbol(active: false), action.symbol)
      XCTAssertEqual(action.symbol(active: true), action.symbol + ".fill")
      XCTAssertEqual(action.title(active: false), action.title)
      XCTAssertEqual(action.title(active: true), "取消" + action.title)
      XCTAssertEqual(action.appliedTitle, "已" + action.title)
    }
    XCTAssertEqual(VoiceReviewAction.flag.symbol(active: true), "flag.fill")
    XCTAssertEqual(VoiceReviewAction.like.symbol(active: true), "heart.fill")
    XCTAssertEqual(VoiceReviewAction.reject.symbol(active: true), "xmark.circle.fill")
    XCTAssertEqual(VoiceReviewAction.reject.title(active: true), "取消剔除")
  }

  func testReviewActionSymbolsExistInTheSystemSet() {
    for action in VoiceReviewAction.allCases {
      for active in [false, true] {
        let name = action.symbol(active: active)
        XCTAssertNotNil(NSImage(systemSymbolName: name, accessibilityDescription: nil), name)
      }
    }
  }

  func testReviewActionSummaryNamesTheActionTheCountAndTheUnit() {
    XCTAssertEqual(VoiceReviewAction.flag.summary(2, unit: "句"), "标记 2 句")
    XCTAssertEqual(VoiceReviewAction.like.summary(5, unit: "条"), "喜欢 5 条")
    XCTAssertEqual(VoiceReviewAction.reject.summary(3, unit: "条"), "剔除 3 条")
  }

  /// The names are display only: what marks.json stores does not follow them.
  func testReviewActionNamesDoNotChangeStoredVerdicts() throws {
    XCTAssertEqual(VoiceReviewMark.like, "like")
    XCTAssertEqual(VoiceReviewMark.reject, "reject")
    let mark = VoiceReviewMark(
      problem: true, note: "", updated_at: "2026-12-11T00:00:00Z", verdict: VoiceReviewMark.reject,
      reasons: ["identity.whole"], severity: 4)
    let object = try XCTUnwrap(
      JSONSerialization.jsonObject(with: JSONEncoder().encode(mark)) as? [String: Any])
    XCTAssertEqual(Set(object.keys), ["problem", "note", "updated_at", "verdict", "reasons", "severity"])
    XCTAssertEqual(object["verdict"] as? String, "reject")
    XCTAssertEqual(object["reasons"] as? [String], ["identity.whole"])
  }

  // MARK: 音色库

  func testVoiceInspectorHasFourGroupsInOrder() {
    XCTAssertEqual(VoiceInspectorGroup.allCases, [.references, .training, .evaluation, .source])
    XCTAssertEqual(VoiceInspectorGroup.allCases.map(\.title), ["参考录音", "训练", "评估", "来源"])
  }

  func testTrainingExplanationIsOneParagraphOfAtMostTwoSentences() {
    let text = VoiceInspectorGroup.trainingExplanation
    XCTAssertFalse(text.contains("\n"))
    XCTAssertTrue(text.hasSuffix("。"))
    XCTAssertLessThanOrEqual(text.filter { "。！？".contains($0) }.count, 2)
    for retired in ["适配器", "LoRA", "参考语气", "本机"] { XCTAssertFalse(text.contains(retired), retired) }
    XCTAssertTrue(text.contains("微调"))
  }
}
