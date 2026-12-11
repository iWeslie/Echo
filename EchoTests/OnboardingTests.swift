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

  /// The welcome step says what Echo does the way macOS's own welcome panels do: one row
  /// per thing, named and drawn like the page it leads to.
  func testTheWelcomeStepListsThePagesAPersonStartsWith() {
    XCTAssertEqual(OnboardingFeature.allCases.map(\.page), [.dictation, .playground, .converse])
    for feature in OnboardingFeature.allCases {
      XCTAssertEqual(feature.title, feature.page.title)
      XCTAssertEqual(feature.symbol, feature.page.icon)
      XCTAssertTrue(feature.detail.hasSuffix("。"), feature.title)
      XCTAssertFalse(feature.detail.contains("！"), feature.title)
    }
    XCTAssertEqual(OnboardingFeature.dictation.detail, "按住快捷键说话，文字输入到光标所在的位置。")
  }

  /// The welcome step shows the app icon; every later step has a symbol in its place.
  func testEveryStepAfterTheWelcomeHasASymbol() {
    XCTAssertNil(OnboardingStep.welcome.symbol)
    XCTAssertEqual(
      OnboardingStep.allCases.dropFirst().map(\.symbol), ["arrow.down.circle", "hand.raised", "mic"])
  }

  /// The guide's sheet must fit over the smallest main window (980 × 640, set in EchoApp).
  func testTheGuideFitsOverTheSmallestWindow() {
    XCTAssertLessThanOrEqual(OnboardingLayout.sheet.width, 980)
    XCTAssertLessThanOrEqual(OnboardingLayout.sheet.height, 640)
    XCTAssertLessThan(OnboardingLayout.column, OnboardingLayout.sheet.width - 2 * 40)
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

  /// The models step keeps its spinner only while the engine can still answer; once the
  /// engine has given up it shows the reason and a way to retry.
  func testTheModelsStepStopsWaitingOnceTheEngineHasGivenUp() {
    XCTAssertTrue(OnboardingReadiness.engineIsConnecting(starting: true, running: false))
    XCTAssertTrue(OnboardingReadiness.engineIsConnecting(starting: false, running: true))
    XCTAssertFalse(OnboardingReadiness.engineIsConnecting(starting: false, running: false))
  }

  /// Only the microphone can be asked for, and only while macOS has never asked.
  func testOnlyTheMicrophoneRowAsksAndOnlyBeforeTheFirstAnswer() {
    XCTAssertEqual(OnboardingPermissionAction.decide(for: .microphone, microphoneNeverAsked: true), .ask)
    XCTAssertEqual(OnboardingPermissionAction.decide(for: .microphone, microphoneNeverAsked: false), .openSettings)
    for permission in [OnboardingPermission.monitoring, .accessibility] {
      for neverAsked in [true, false] {
        XCTAssertEqual(
          OnboardingPermissionAction.decide(for: permission, microphoneNeverAsked: neverAsked), .openSettings)
      }
    }
    XCTAssertEqual(OnboardingPermissionAction.ask.title, "允许…")
    XCTAssertEqual(OnboardingPermissionAction.openSettings.title, "打开系统设置…")
  }

  /// The guide reads permission state and opens System Settings. The one call that makes
  /// macOS show a dialog is the microphone request behind the person's click; the other
  /// requests must not appear in its sources at all.
  func testTheGuideAsksTheSystemOnlyForTheMicrophoneAndOnlyOnAClick() throws {
    let folder = TestPaths.repositoryRoot.appendingPathComponent("Echo/Features/Onboarding")
    let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
      .filter { $0.pathExtension == "swift" }
    XCTAssertFalse(files.isEmpty)
    let forbidden = [
      "requestAX", "requestMonitoring", "requestAccess", "AXIsProcessTrustedWithOptions",
      "CGRequestListenEventAccess", "tccutil",
    ]
    var microphoneRequests: [String] = []
    for file in files {
      let source = try String(contentsOf: file, encoding: .utf8)
      for call in forbidden {
        XCTAssertFalse(source.contains(call), "\(file.lastPathComponent) must not call \(call)")
      }
      microphoneRequests += source.components(separatedBy: "\n").filter { $0.contains("requestMic") }
    }
    XCTAssertEqual(microphoneRequests.count, 1, "The microphone is requested in exactly one place")
    XCTAssertTrue(
      microphoneRequests.first?.contains("case .ask:") == true,
      "The request must sit behind the row's button, in its ask branch")
  }
}
