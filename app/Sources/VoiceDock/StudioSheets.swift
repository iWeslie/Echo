import SwiftUI

struct MediaImport: Identifiable {
  let id = UUID()
  let path: String
  let tracks: [String]
}

struct MediaImportSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let item: MediaImport
  let onImport: (Int) async throws -> Void
  @State private var stream = 0
  @State private var busy = false
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: "导入素材", subtitle: URL(fileURLWithPath: item.path).lastPathComponent)
      Form {
        Section {
          Picker("音轨", selection: $stream) {
            ForEach(Array(item.tracks.enumerated()), id: \.offset) { index, track in
              Text(track).tag(index)
            }
          }
        }
        Section { Text("原始文件保留在原处。处理后的音频、波形和视频预览保存在项目文件夹中。").foregroundStyle(.secondary) }
      }.formStyle(.grouped)
      BottomBar {
        if busy { ProgressView().controlSize(.small) }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("导入") {
          busy = true
          Task {
            await store.perform {
              try await onImport(stream)
              dismiss()
            }
            busy = false
          }
        }.keyboardShortcut(.defaultAction).disabled(busy)
      }
    }.frame(width: 540, height: 340)
  }
}

struct ClipEditorSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let projectID: String
  let clip: Clip
  let onSave: () async -> Void
  @State private var text: String
  @State private var start: Double
  @State private var end: Double
  @State private var busy = false
  init(projectID: String, clip: Clip, onSave: @escaping () async -> Void) {
    self.projectID = projectID
    self.clip = clip
    self.onSave = onSave
    _text = State(initialValue: clip.text)
    _start = State(initialValue: Double(clip.start_sample ?? clip.start_ms * 16) / 16000)
    _end = State(initialValue: Double(clip.end_sample ?? clip.end_ms * 16) / 16000)
  }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: "编辑片段", subtitle: "裁剪位置按 16 kHz 音频采样保存。")
      Form {
        Section("转写") { TextEditor(text: $text).frame(height: 110).accessibilityLabel("片段转写") }
        Section("裁剪") {
          TextField("入点（秒）", value: $start, format: .number.precision(.fractionLength(5)))
          TextField("出点（秒）", value: $end, format: .number.precision(.fractionLength(5)))
          LabeledContent("时长", value: String(format: "%.5f 秒", max(0, end - start)))
          LabeledContent(
            "采样点", value: "\(Int((start * 16000).rounded())) – \(Int((end * 16000).rounded()))")
        }
      }.formStyle(.grouped)
      BottomBar {
        if busy { ProgressView().controlSize(.small) }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("保存") { save() }.keyboardShortcut(.defaultAction).disabled(
          busy || !start.isFinite || !end.isFinite || start < 0 || end <= start
            || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
      }
    }.frame(width: 540, height: 540)
  }
  private func save() {
    busy = true
    Task {
      await store.perform {
        let _: Clip = try await store.engine.call(
          "/v1/clips/\(clip.id)", method: "PATCH",
          body: [
            "project_id": projectID, "text": text, "start_sample": Int((start * 16000).rounded()),
            "end_sample": Int((end * 16000).rounded()),
          ])
        await onSave()
        dismiss()
      }
      busy = false
    }
  }
}
