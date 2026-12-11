import AppKit
import SwiftUI
import Vision
import XCTest
@testable import Echo

/// The sidebar's information architecture: stable page identifiers, visible names,
/// and the two speech models behind 朗读.
final class NavigationTests: XCTestCase {
  func testPageIdentifiersStayWhileVisibleNamesChange() {
    // Identifiers name layout evidence and must not follow the wording.
    XCTAssertEqual(Page.allCases.map(\.id), ["听写", "音色工作室", "音色库", "听感复核", "试听", "对话", "看板", "设置"])
    XCTAssertEqual(Page.dictation.title, "听写")
    XCTAssertEqual(Page.playground.title, "朗读")
    XCTAssertEqual(Page.converse.title, "对话")
    XCTAssertEqual(Page.voices.title, "音色库")
    XCTAssertEqual(Page.studio.title, "工作室")
    XCTAssertEqual(Page.review.title, "听感复核")
    XCTAssertEqual(Page.dashboard.title, "性能")
  }

  func testReadAloudOffersBothSpeechModelsByName() {
    XCTAssertEqual(ReadAloudModel.allCases.map(\.rawValue), ["qwen", "breeze"])
    XCTAssertEqual(ReadAloudModel.allCases.map(\.title), ["千问", "Breeze"])
    XCTAssertEqual(ReadAloudModel.allCases.map(\.tier), ["标准", "表现力"])
    XCTAssertEqual(ReadAloudModel(rawValue: "breeze")?.detail, "可调情绪和语气，逐句播放")
  }

  /// The development pages sit in a group that starts collapsed and opens when one of them
  /// is reached another way (the 前往 menu). Read from the rendered sidebar, not from its model.
  @MainActor func testSidebarKeepsLabCollapsedUntilALabPageIsOpened() async throws {
    let suite = "Echo.navigation." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("echo-nav-" + UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: temporary.appendingPathComponent("diagnostics")),
      debug: DebugModeController(defaults: defaults, directory: temporary.appendingPathComponent("debug")))
    let size = CGSize(width: 240, height: 560)
    let view = NSHostingView(rootView: AppSidebar().environmentObject(store).environmentObject(store.engine)
      .defaultAppStorage(defaults).preferredColorScheme(.light).frame(width: size.width, height: size.height)
      .background(Color(nsColor: .windowBackgroundColor)))
    let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.appearance = NSAppearance(named: .aqua)
    window.contentView = view
    defer { window.close() }

    // Text recognition does not read the highlighted (selected) row, so it is left out of each check.
    XCTAssertEqual(store.page, .dictation)
    let collapsed = try await Self.visibleText(in: view)
    for visible in ["朗读", "对话", "音色库", "工作室", "实验室"] {
      XCTAssertTrue(collapsed.contains(visible), "Sidebar must show \(visible); read \(collapsed)")
    }
    for hidden in ["听感复核", "性能", "光效调试", "高级试听", "试听"] {
      XCTAssertFalse(collapsed.contains(hidden), "Sidebar must not show \(hidden) while 实验室 is collapsed; read \(collapsed)")
    }
    XCTAssertFalse(defaults.bool(forKey: "sidebarLabExpanded"))

    store.page = .dashboard
    let expanded = try await Self.visibleText(in: view)
    for visible in ["听写", "听感复核", "光效调试"] {
      XCTAssertTrue(expanded.contains(visible), "Opening a lab page must reveal \(visible); read \(expanded)")
    }
    XCTAssertTrue(defaults.bool(forKey: "sidebarLabExpanded"), "The expanded state is remembered")

    // Collapsed by hand while a lab page is showing, then the same page chosen again from the menu.
    defaults.set(false, forKey: "sidebarLabExpanded")
    let hidden = try await Self.visibleText(in: view)
    XCTAssertFalse(hidden.contains("听感复核"), "Collapsing by hand hides the lab rows; read \(hidden)")
    store.go(to: .dashboard)
    let reopened = try await Self.visibleText(in: view)
    XCTAssertTrue(reopened.contains("听感复核"), "Choosing the lab page again reopens the group; read \(reopened)")
    XCTAssertTrue(defaults.bool(forKey: "sidebarLabExpanded"))
  }

  func testOnlyTheTwoDevelopmentPagesAreLabPages() {
    XCTAssertEqual(Page.allCases.filter(\.isLab), [.review, .dashboard])
  }

  func testSpeechModelCannotBeSwitchedWhileReadingAloud() {
    XCTAssertNil(ReadAloudModel.switchBlockedReason(synthesizing: false))
    XCTAssertEqual(ReadAloudModel.switchBlockedReason(synthesizing: true), "正在朗读。结束后才能切换语音模型。")
  }

  func testEngineStatusBesideTheDotIsAtMostThreeCharacters() {
    XCTAssertEqual(EngineStatusButton.label(running: true, ready: true, state: "本地引擎已连接"), "处理中")
    XCTAssertEqual(EngineStatusButton.label(running: false, ready: true, state: "本地引擎已连接"), "已就绪")
    XCTAssertEqual(EngineStatusButton.label(running: false, ready: false, state: "正在启动"), "启动中")
    XCTAssertEqual(EngineStatusButton.label(running: false, ready: false, state: "引擎意外退出"), "未连接")
    XCTAssertEqual(EngineStatusButton.label(running: false, ready: false, state: "已停止"), "未连接")
  }

  func testMenuBarMenuOpensWithOneStatusLine() {
    func line(ready: Bool = true, state: String = "本地引擎已连接", capturing: Bool = false, finishing: Bool = false,
      conversing: Bool = false) -> String {
      MenuBarStatus.line(engineReady: ready, engineState: state, capturing: capturing, finishing: finishing,
        conversing: conversing, shortcut: "Fn / 地球键")
    }
    XCTAssertEqual(line(), "已就绪 · 按住 Fn / 地球键 听写")
    XCTAssertEqual(line(capturing: true), "正在听写")
    XCTAssertEqual(line(finishing: true), "正在完成识别")
    XCTAssertEqual(line(conversing: true), "正在对话")
    XCTAssertEqual(line(ready: false, state: "正在启动"), "语音引擎正在启动")
    XCTAssertEqual(line(ready: false, state: "引擎意外退出"), "语音引擎未连接")
    XCTAssertFalse(line().contains("\n"))
  }

  func testDictationShortcutIsNamedAsThePersonSetIt() throws {
    let suite = "Echo.navigation." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    XCTAssertEqual(DictationShortcut.name(defaults), "Fn / 地球键")
    XCTAssertEqual(DictationShortcut.keycap(defaults), "Fn")
    defaults.set("option", forKey: "shortcut")
    XCTAssertEqual(DictationShortcut.name(defaults), "右 Option")
    XCTAssertEqual(DictationShortcut.keycap(defaults), "右 ⌥")
    defaults.set("command", forKey: "shortcut")
    XCTAssertEqual(DictationShortcut.keycap(defaults), "右 ⌘")
    defaults.set("custom", forKey: "shortcut")
    XCTAssertEqual(DictationShortcut.name(defaults), "自定义快捷键")
  }

  @MainActor private static func visibleText(in view: NSView) async throws -> String {
    var text = ""
    for _ in 0..<8 {
      try await Task.sleep(for: .milliseconds(500))
      view.layoutSubtreeIfNeeded(); view.displayIfNeeded()
      let bitmap = try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in: view.bounds))
      view.cacheDisplay(in: view.bounds, to: bitmap)
      let request = VNRecognizeTextRequest()
      request.recognitionLevel = .accurate
      request.recognitionLanguages = ["zh-Hans", "en-US"]
      try VNImageRequestHandler(cgImage: try XCTUnwrap(bitmap.cgImage)).perform([request])
      let read = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: " ")
      if read == text, !read.isEmpty { break }
      text = read
    }
    return text
  }
}
