import SwiftUI

@main struct VoiceDockApp: App {
  @StateObject private var store = AppState()
  @Environment(\.scenePhase) private var scenePhase
  var body: some Scene {
    WindowGroup("VoiceDock") {
      RootView().environmentObject(store).environmentObject(store.engine).environmentObject(
        store.permissions
      ).frame(minWidth: 1040, minHeight: 720).task { await store.boot() }.onReceive(
        NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
      ) { _ in
        store.permissions.refresh()
        store.hotkey.start()
      }
    }
    .windowStyle(.titleBar).defaultSize(width: 1260, height: 840)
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
        Button("新建工作室项目") { store.page = .studio }.keyboardShortcut("n")
      }
    }
    MenuBarExtra(
      "VoiceDock", systemImage: store.recording ? "waveform.circle.fill" : "waveform.circle"
    ) {
      Text(store.engine.state)
      Button(store.recording ? "结束听写" : "开始听写") {
        if store.recording { store.endDictation() } else { Task { await store.beginDictation() } }
      }
      Text("长按 Fn · 本地识别")
      Divider()
      Button("打开 VoiceDock") {
        NSApp.activate(ignoringOtherApps: true)
        NSApp.windows.first(where: { $0.title == "VoiceDock" })?.makeKeyAndOrderFront(nil)
      }
      if !store.transcript.isEmpty { Button("复制最近听写") { store.insertion.copy(store.transcript) } }
      Divider()
      Button("退出") {
        store.engine.stop()
        NSApp.terminate(nil)
      }.keyboardShortcut("q")
    }
  }
}
