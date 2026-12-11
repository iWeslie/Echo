import SwiftUI

@main struct EchoApp: App {
  static var isRunningUnitTests: Bool { NSClassFromString("XCTestCase") != nil }
  init() {
    // Before anything reads a setting: bring over what was stored under the former name.
    guard !Self.isRunningUnitTests else { return }
    LegacyIdentity.adoptFormerSettings()
    // Before any text is looked up: the interface is in English unless the person chose Chinese.
    InterfaceLanguage.chooseEnglishUnlessChosen()
  }
  @StateObject private var store = AppState()
  @AppStorage("appearance") private var appearance = "system"
  @Environment(\.openWindow) private var openWindow
  private var colorScheme: ColorScheme? {
    appearance == "dark" ? .dark : appearance == "light" ? .light : nil
  }
  private var shortcutName: String { DictationShortcut.name() }
  var body: some Scene {
    Window("Echo", id: "main") {
      RootView().environmentObject(store).environmentObject(store.engine).environmentObject(
        store.permissions
      )
      .preferredColorScheme(colorScheme).frame(minWidth: 980, minHeight: 640)
      .task {
        guard !Self.isRunningUnitTests else { return }
        // open -a Echo --args -openSiriGlassTuner YES：启动后直接打开光效调试窗口
        if UserDefaults.standard.bool(forKey: "openSiriGlassTuner") { SiriGlassTunerWindowController.shared.show() }
        await store.boot()
      }
      .onReceive(
        NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
      ) { _ in
        guard !Self.isRunningUnitTests else { return }
        store.permissions.refresh()
        store.hotkey.start()
        store.prepareMicrophone()
      }
    }
    .windowStyle(.titleBar).defaultSize(width: 1180, height: 760)
    .commands {
      CommandGroup(after: .appInfo) {
        Button("重新连接语音引擎") {
          Task {
            await store.engine.start()
            await store.refresh()
          }
        }
      }
      CommandGroup(replacing: .newItem) {
        Button("新建工作室项目…") {
          store.page = .studio
          store.newProjectRequested = true
        }.keyboardShortcut("n")
        Button("创建音色…") {
          store.page = .voices
          store.newVoiceRequested = true
        }.keyboardShortcut("n", modifiers: [.command, .shift])
      }
      // The former 工具 menu: the tuner is a window, so it lives in 窗口; the
      // benchmark report sits with the other lab pages in the sidebar.
      CommandGroup(before: .windowList) {
        Button("光效调试…") { SiriGlassTunerWindowController.shared.show() }
          .keyboardShortcut("g", modifiers: [.command, .option])
        Divider()
      }
      CommandMenu("前往") {
        ForEach(
          Array(
            [Page.dictation, .playground, .converse, .voices, .studio, .review, .dashboard].enumerated()),
          id: \.element.id
        ) {
          index, page in
          Button(page.title) { store.go(to: page) }.keyboardShortcut(
            KeyEquivalent(Character("\(index + 1)")))
        }
      }
    }
    Settings {
      SettingsView().environmentObject(store).environmentObject(store.engine).environmentObject(
        store.permissions
      ).preferredColorScheme(colorScheme)
    }
    MenuBarExtra {
      Text(MenuBarStatus.line(engineReady: store.engine.health != nil, engineStarting: store.engine.isStarting,
        capturing: store.capturingDictation, finishing: store.recording && !store.capturingDictation,
        conversing: store.conversing, shortcut: shortcutName))
      Divider()
      Button(store.capturingDictation ? "结束听写" : store.recording ? "正在完成识别…" : "开始听写") {
        if store.recording { store.endDictation() } else { Task { await store.beginDictation() } }
      }.disabled(store.recording && !store.capturingDictation)
      // Only ever on the person's click: the last dictation, for when it did not reach its target.
      if !store.transcript.isEmpty { Button("拷贝最近听写") { store.insertion.copyByUser(store.transcript) } }
      Button(store.conversing ? "结束对话" : "打开对话") {
        if store.conversing {
          store.stopConversation()
        } else {
          store.go(to: .converse)
          openWindow(id: "main")
          NSApp.activate(ignoringOtherApps: true)
        }
      }
      Button("打开 Echo") {
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
      }
      Divider()
      SettingsLink { Text("设置…") }.keyboardShortcut(",")
      Button("退出 Echo") {
        store.engine.stop()
        NSApp.terminate(nil)
      }.keyboardShortcut("q")
    } label: {
      // Template glyphs cut from the app icon's three peaks; the filled badge marks live dictation.
      Image(store.capturingDictation ? "MenuBarWaveActive" : "MenuBarWave")
        .renderingMode(.template)
        .accessibilityLabel("Echo")
    }
  }
}

/// The single status line at the top of the menu bar menu.
enum MenuBarStatus {
  static func line(
    engineReady: Bool, engineStarting: Bool, capturing: Bool, finishing: Bool, conversing: Bool, shortcut: String
  ) -> String {
    if capturing { return String(localized: "正在听写") }
    if finishing { return String(localized: "正在完成识别") }
    if conversing { return String(localized: "正在对话") }
    if !engineReady { return engineStarting ? String(localized: "语音引擎正在启动") : String(localized: "语音引擎未连接") }
    return String(localized: "已就绪 · 按住 \(shortcut) 听写")
  }
}
