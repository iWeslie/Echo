import SwiftUI

@main struct EchoApp: App {
  static var isRunningUnitTests: Bool { NSClassFromString("XCTestCase") != nil }
  init() {
    // Before anything reads a setting: bring over what was stored under the former name.
    if !Self.isRunningUnitTests { LegacyIdentity.adoptFormerSettings() }
  }
  @StateObject private var store = AppState()
  @AppStorage("appearance") private var appearance = "system"
  @Environment(\.openWindow) private var openWindow
  private var colorScheme: ColorScheme? {
    appearance == "dark" ? .dark : appearance == "light" ? .light : nil
  }
  private var shortcutName: String {
    switch UserDefaults.standard.string(forKey: "shortcut") ?? "fn" {
    case "option": "右 Option"
    case "command": "右 Command"
    case "custom": "自定义快捷键"
    default: "Fn / 地球键"
    }
  }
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
        Button("重新连接引擎") {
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
      CommandMenu("工具") {
        Button("基准报告…") { store.benchmarkRequested = true }
        Button("SiriGlass 光效调试…") { SiriGlassTunerWindowController.shared.show() }
          .keyboardShortcut("g", modifiers: [.command, .option])
      }
      CommandMenu("前往") {
        ForEach(
          Array(
            [Page.dictation, .playground, .converse, .voices, .studio, .review, .dashboard].enumerated()),
          id: \.element.id
        ) {
          index, page in
          Button(page.title) { store.page = page }.keyboardShortcut(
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
      Text(store.engine.state)
      Text("听写快捷键：" + shortcutName)
      Button(store.capturingDictation ? "结束听写" : store.recording ? "正在完成识别…" : "开始听写") {
        if store.recording { store.endDictation() } else { Task { await store.beginDictation() } }
      }.disabled(store.recording && !store.capturingDictation)
      if !store.transcript.isEmpty { Button("复制最近听写") { store.insertion.copyByUser(store.transcript) } }
      Divider()
      Button(store.conversing ? "结束对话" : "打开对话") {
        if store.conversing {
          store.stopConversation()
        } else {
          store.page = .converse
          openWindow(id: "main")
          NSApp.activate(ignoringOtherApps: true)
        }
      }
      Button("打开 Echo") {
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
      }
      SettingsLink { Text("设置…") }.keyboardShortcut(",")
      Divider()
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
