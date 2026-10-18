import SwiftUI

@main struct VoiceDockApp: App {
  @StateObject private var store = AppState()
  @AppStorage("appearance") private var appearance = "system"
  @Environment(\.openWindow) private var openWindow
  private var colorScheme: ColorScheme? {
    appearance == "dark" ? .dark : appearance == "light" ? .light : nil
  }
  var body: some Scene {
    Window("VoiceDock", id: "main") {
      RootView().environmentObject(store).environmentObject(store.engine).environmentObject(
        store.permissions
      )
      .preferredColorScheme(colorScheme).frame(minWidth: 980, minHeight: 640)
      .task { await store.boot() }
      .onReceive(
        NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
      ) { _ in
        store.permissions.refresh()
        store.hotkey.start()
        store.prepareMicrophone()
      }
    }
    .windowStyle(.titleBar).defaultSize(width: 1280, height: 820)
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
      CommandMenu("前往") {
        ForEach(
          Array(
            [Page.dictation, .playground, .converse, .studio, .voices, .dashboard].enumerated()),
          id: \.element.id
        ) {
          index, page in
          Button(page.rawValue) { store.page = page }.keyboardShortcut(
            KeyEquivalent(Character("\(index + 1)")))
        }
      }
    }
    Settings {
      SettingsView().environmentObject(store).environmentObject(store.engine).environmentObject(
        store.permissions
      ).preferredColorScheme(colorScheme)
    }
    MenuBarExtra(
      "VoiceDock", systemImage: store.recording ? "waveform.circle.fill" : "waveform.circle"
    ) {
      Text(store.engine.state)
      Button(store.recording ? "结束听写" : "开始听写") {
        if store.recording { store.endDictation() } else { Task { await store.beginDictation() } }
      }
      if !store.transcript.isEmpty { Button("复制最近听写") { store.insertion.copy(store.transcript) } }
      Divider()
      Button("打开 VoiceDock") {
        openWindow(id: "main")
        NSApp.activate(ignoringOtherApps: true)
      }
      SettingsLink { Text("设置…") }.keyboardShortcut(",")
      Divider()
      Button("退出 VoiceDock") {
        store.engine.stop()
        NSApp.terminate(nil)
      }.keyboardShortcut("q")
    }
  }
}
