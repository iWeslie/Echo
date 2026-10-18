import SwiftUI

struct WelcomeView: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  @Environment(\.openSettings) private var openSettings
  @AppStorage("welcomed") private var welcomed = false
  var body: some View {
    VStack(spacing: 0) {
      VStack(spacing: 12) {
        Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 80, height: 80)
        Text("欢迎使用 VoiceDock").font(.largeTitle.bold())
        Text("听写、对话与音色合成，在这台 Mac 上完成。")
          .font(.body).foregroundStyle(.secondary).multilineTextAlignment(.center)
      }.frame(maxWidth: .infinity).padding(.top, 30).padding(.bottom, 24)
      VStack(alignment: .leading, spacing: 22) {
        row("square.stack.3d.up", "准备模型", "选择适合这台 Mac 的模型档位，下载后即可离线使用。")
        row("hand.raised", "设置权限", "麦克风用于采集语音；全局听写还需要输入监控和辅助功能。")
        row("person.wave.2", "创建音色", "录下或导入一段 3–12 秒的清晰录音，配上对应文字。")
      }.padding(.horizontal, 32).padding(.bottom, 28)
      BottomBar {
        Button("稍后设置") {
          welcomed = true
          dismiss()
        }.keyboardShortcut(.cancelAction)
        Spacer()
        Button("设置模型…") {
          welcomed = true
          UserDefaults.standard.set("models", forKey: "settingsTab")
          dismiss()
          openSettings()
        }.keyboardShortcut(.defaultAction)
      }
    }.frame(width: 560)
  }
  private func row(_ symbol: String, _ title: String, _ detail: String) -> some View {
    Label {
      VStack(alignment: .leading, spacing: 5) {
        Text(title).font(.headline)
        Text(detail).font(.callout).foregroundStyle(.secondary).fixedSize(
          horizontal: false, vertical: true)
      }
    } icon: {
      Image(systemName: symbol).font(.title2).foregroundStyle(.tint).frame(width: 36)
    }
  }
}
