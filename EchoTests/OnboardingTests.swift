import XCTest
@testable import Echo

/// The first-run guide as a model: four steps, a way out at every one, and the flag that
/// keeps it from coming back. Nothing here builds a view or asks the system for a permission.
final class OnboardingTests: XCTestCase {
  func testThereAreFourStepsInOrder() {
    XCTAssertEqual(OnboardingStep.allCases, [.welcome, .models, .permissions, .tryIt])
    XCTAssertEqual(OnboardingStep.allCases.map(\.title), ["欢迎", "下载模型", "权限", "试说一句"])
    XCTAssertEqual(OnboardingStep.welcome.heading, "欢迎使用 Echo")
    XCTAssertEqual(OnboardingStep.welcome.subtitle, "开口说，文字就到。一切都在这台 Mac 上完成。")
    XCTAssertNil(OnboardingStep.welcome.previous)
    XCTAssertEqual(OnboardingStep.welcome.next, .models)
    XCTAssertEqual(OnboardingStep.models.next, .permissions)
    XCTAssertEqual(OnboardingStep.permissions.next, .tryIt)
    XCTAssertNil(OnboardingStep.tryIt.next)
    XCTAssertEqual(OnboardingStep.allCases.map(\.isLast), [false, false, false, true])
  }

  func testNoStepHoldsThePersonBack() {
    for step in OnboardingStep.allCases {
      XCTAssertTrue(step.isNextEnabled, step.title)
      XCTAssertFalse(step.heading.isEmpty)
      XCTAssertFalse(step.subtitle.isEmpty)
    }
    XCTAssertEqual(OnboardingStep.allCases.map(\.primaryTitle), ["继续", "继续", "继续", "完成"])
  }

  func testThePrimaryButtonWalksThroughAndFinishesOnTheLastStep() {
    var flow = OnboardingFlow()
    XCTAssertEqual(flow.step, .welcome)
    XCTAssertEqual(flow.progressLabel, "第 1 步，共 4 步")
    for expected in [OnboardingStep.models, .permissions, .tryIt] {
      flow.advance()
      XCTAssertEqual(flow.step, expected)
      XCTAssertFalse(flow.isSeen)
    }
    XCTAssertEqual(flow.progressLabel, "第 4 步，共 4 步")
    flow.advance()
    XCTAssertTrue(flow.isSeen)
    XCTAssertEqual(flow.step, .tryIt)
  }

  func testSkippingFromAnyStepMarksTheGuideAsSeen() {
    for step in OnboardingStep.allCases {
      var flow = OnboardingFlow(step: step)
      XCTAssertFalse(flow.isSeen)
      flow.skip()
      XCTAssertTrue(flow.isSeen, step.title)
      // Done is done: neither button moves a finished guide.
      flow.advance()
      flow.back()
      XCTAssertEqual(flow.step, step)
    }
  }

  func testGoingBackStopsAtTheFirstStep() {
    var flow = OnboardingFlow(step: .permissions)
    flow.back()
    XCTAssertEqual(flow.step, .models)
    flow.back()
    flow.back()
    XCTAssertEqual(flow.step, .welcome)
    XCTAssertFalse(flow.isSeen)
  }

  func testTheSeenFlagKeepsItsStoredName() {
    XCTAssertEqual(OnboardingFlow.seenKey, "welcomed")
    XCTAssertEqual(SettingsLayout.guideSeenKey, OnboardingFlow.seenKey)
  }

  func testEachPermissionOpensItsOwnPrivacyPane() {
    XCTAssertEqual(OnboardingPermission.allCases.map(\.title), ["麦克风", "输入监控", "辅助功能"])
    XCTAssertEqual(OnboardingPermission.allCases.map(\.settingsPane), ["Microphone", "ListenEvent", "Accessibility"])
    for item in OnboardingPermission.allCases { XCTAssertFalse(item.detail.isEmpty) }
  }

  func testTheTryStepNamesThePersonsShortcut() throws {
    let suite = "Echo.onboarding." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    XCTAssertEqual(
      OnboardingStep.tryInstruction(shortcut: DictationShortcut.name(defaults), toggles: false),
      "按住 Fn / 地球键说话，松开结束。")
    defaults.set("option", forKey: "shortcut")
    XCTAssertEqual(
      OnboardingStep.tryInstruction(shortcut: DictationShortcut.name(defaults), toggles: false),
      "按住右 Option 说话，松开结束。")
    XCTAssertEqual(
      OnboardingStep.tryInstruction(shortcut: DictationShortcut.name(defaults), toggles: true),
      "按一下右 Option 开始说话，再按一下结束。")
  }

  func testTheTryStepSaysWhatIsStillMissing() {
    let all = Set(OnboardingPermission.allCases)
    XCTAssertNil(OnboardingReadiness.missing(granted: all, recognitionReady: true))
    XCTAssertEqual(
      OnboardingReadiness.missing(granted: [.monitoring, .accessibility], recognitionReady: true),
      "现在还不能听写，缺少：麦克风权限。")
    XCTAssertEqual(
      OnboardingReadiness.missing(granted: [], recognitionReady: false),
      "现在还不能听写，缺少：麦克风权限、输入监控权限、辅助功能权限、语音识别模型。")
    XCTAssertFalse(OnboardingReadiness.recognitionReady(nil))
  }

  /// The guide reads permission state and opens System Settings. The calls that make macOS
  /// show a permission dialog must not appear in its sources at all.
  func testTheGuideNeverAsksTheSystemForAPermission() throws {
    let folder = TestPaths.repositoryRoot.appendingPathComponent("Echo/Features/Onboarding")
    let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
      .filter { $0.pathExtension == "swift" }
    XCTAssertFalse(files.isEmpty)
    let forbidden = [
      "requestMic", "requestAX", "requestMonitoring", "requestAccess", "AXIsProcessTrustedWithOptions",
      "CGRequestListenEventAccess", "tccutil",
    ]
    for file in files {
      let source = try String(contentsOf: file, encoding: .utf8)
      for call in forbidden {
        XCTAssertFalse(source.contains(call), "\(file.lastPathComponent) must not call \(call)")
      }
    }
  }
}
