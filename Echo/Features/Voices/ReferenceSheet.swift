import SwiftUI

struct ReferenceSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let voice: Voice
  @State private var path = ""
  @State private var text = ""
  @State private var emotion = "calm"
  @State private var recording = false
  @State private var busy = false
  @State private var failure: String?
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "添加参考录音"), subtitle: String(localized: "给“\(voice.name)”再加一段参考录音，可以换一种语气。"))
      Form {
        Section {
          LabeledContent("录音文件") {
            Text(path.isEmpty ? String(localized: "未选择") : URL(fileURLWithPath: path).lastPathComponent).lineLimit(1)
              .truncationMode(.middle).foregroundStyle(.secondary)
            Button("选择…") { path = store.pickFile()?.path ?? path }
            Button("录音…") { recording = true }
          }
          Picker("语气", selection: $emotion) {
            Text("平静").tag("calm")
            Text("开心").tag("happy")
            Text("生气").tag("angry")
            Text("悲伤").tag("sad")
          }
        } footer: {
          Text("使用同一位说话人的清晰录音，短句也可以。")
        }
        Section {
          TextEditor(text: $text).scrollContentBackground(.hidden).padding(6).frame(height: 130)
            .accessibilityLabel("录音原文")
        } header: {
          Text("录音原文")
        } footer: {
          Text("文字应与录音逐字一致。")
        }
      }.formStyle(.grouped)
      BottomBar {
        if busy {
          ProgressView().controlSize(.small)
          Text("正在添加…")
        }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("添加") { save() }.keyboardShortcut(.defaultAction).disabled(
          path.isEmpty || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy)
      }
    }.frame(width: 580, height: 450).localFailure($failure).interactiveDismissDisabled(busy)
      .sheet(isPresented: $recording) {
        RecorderSheet { url, transcript in
          path = url.path
          text = transcript
        }
      }
  }
  private func save() {
    busy = true
    Task {
      await withLocalError($failure) {
        let _: Voice = try await store.engine.call(
          "/v1/voices/\(voice.id)/references", method: "POST",
          body: ["audio_path": path, "text": text, "emotion": emotion])
        await store.refresh()
        dismiss()
      }
      busy = false
    }
  }
}
