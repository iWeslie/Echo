import XCTest

@testable import Echo

/// The dictation page's banners and empty state: which one appears, what it says, and
/// which Privacy pane its button opens.
final class DictationPageTests: XCTestCase {
  func testNoPermissionBannerWhenEverythingIsGranted() {
    XCTAssertNil(
      DictationPage.permissionNotice(microphone: true, monitoring: true, accessibility: true))
  }

  func testASingleMissingPermissionIsNamedAndItsPaneOpened() {
    let cases: [(Bool, Bool, Bool, String, String)] = [
      (false, true, true, "麦克风", "Microphone"),
      (true, false, true, "输入监控", "ListenEvent"),
      (true, true, false, "辅助功能", "Accessibility"),
    ]
    for (microphone, monitoring, accessibility, name, pane) in cases {
      let notice = DictationPage.permissionNotice(
        microphone: microphone, monitoring: monitoring, accessibility: accessibility)
      XCTAssertEqual(notice?.message, "听写还需要\(name)权限，请在系统设置里允许。")
      XCTAssertEqual(notice?.pane, pane)
    }
  }

  func testSeveralMissingPermissionsShareOneSentenceAndOpenTheFirst() {
    let all = DictationPage.permissionNotice(
      microphone: false, monitoring: false, accessibility: false)
    XCTAssertEqual(all?.message, "听写还需要麦克风、输入监控和辅助功能权限，请在系统设置里允许。")
    XCTAssertEqual(all?.pane, "Microphone")

    let withoutMicrophone = DictationPage.permissionNotice(
      microphone: true, monitoring: false, accessibility: false)
    XCTAssertEqual(withoutMicrophone?.message, "听写还需要输入监控和辅助功能权限，请在系统设置里允许。")
    XCTAssertEqual(withoutMicrophone?.pane, "ListenEvent")

    let ends = DictationPage.permissionNotice(
      microphone: false, monitoring: true, accessibility: false)
    XCTAssertEqual(ends?.message, "听写还需要麦克风和辅助功能权限，请在系统设置里允许。")
    XCTAssertEqual(ends?.pane, "Microphone")
  }

  func testEveryCombinationIsOneSentenceAndOpensAKnownPane() {
    for bits in 0..<8 {
      let granted = (bits & 1 != 0, bits & 2 != 0, bits & 4 != 0)
      let notice = DictationPage.permissionNotice(
        microphone: granted.0, monitoring: granted.1, accessibility: granted.2)
      guard let notice else {
        XCTAssertEqual(bits, 7, "Only the fully granted case has no banner")
        continue
      }
      XCTAssertTrue(["Microphone", "ListenEvent", "Accessibility"].contains(notice.pane))
      XCTAssertEqual(notice.message.filter { $0 == "。" }.count, 1)
      XCTAssertTrue(notice.message.hasSuffix("。"))
      XCTAssertEqual(notice.message.contains("麦克风"), !granted.0)
      XCTAssertEqual(notice.message.contains("输入监控"), !granted.1)
      XCTAssertEqual(notice.message.contains("辅助功能"), !granted.2)
    }
  }

  func testEmptyStateSentenceFollowsTheShortcutName() throws {
    XCTAssertEqual(
      DictationPage.emptyStateSentence(shortcut: "Fn"), "按住 Fn，开始说话。文字会出现在光标所在的位置。")
    XCTAssertEqual(
      DictationPage.emptyStateSentence(shortcut: "Fn / 地球键"),
      "按住 Fn / 地球键，开始说话。文字会出现在光标所在的位置。")
    // No space between two Chinese characters.
    XCTAssertEqual(
      DictationPage.emptyStateSentence(shortcut: "右 Option"), "按住右 Option，开始说话。文字会出现在光标所在的位置。")
    XCTAssertEqual(
      DictationPage.emptyStateSentence(shortcut: "自定义快捷键"), "按住自定义快捷键，开始说话。文字会出现在光标所在的位置。")
  }

  func testEmptyStateSentenceUsesTheStoredShortcut() throws {
    let suite = "Echo.dictation-page." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    XCTAssertTrue(
      DictationPage.emptyStateSentence(shortcut: DictationShortcut.name(defaults)).hasPrefix("按住 Fn"))
    defaults.set("command", forKey: "shortcut")
    XCTAssertTrue(
      DictationPage.emptyStateSentence(shortcut: DictationShortcut.name(defaults))
        .hasPrefix("按住右 Command，"))
  }

  func testUnwrittenBannerSaysWhatHappenedAndWhatToDo() {
    XCTAssertEqual(DictationPage.unwrittenMessage, "这段文字没能输入。已为你保留，可以手动拷贝。")
  }
}
