import SwiftUI

struct MediaImport: Identifiable {
  struct Subtitle: Identifiable {
    let id: Int
    let name: String
  }
  let id = UUID()
  let path: String
  var tracks: [String] = []
  var subtitles: [Subtitle] = []
  var stream = 0
  var subtitle = -1
  var error: String?
  var imported = false
}
struct MediaImportBatch: Identifiable {
  let id = UUID()
  let urls: [URL]
}
struct MediaImportSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let batch: MediaImportBatch
  let onImport: (MediaImport) async throws -> Void
  @State private var entries: [MediaImport] = []
  @State private var selection: UUID?
  @State private var checking = true
  @State private var busy = false
  @State private var failure: String?
  private var remaining: [MediaImport] {
    entries.filter { $0.error == nil && !$0.imported && !$0.tracks.isEmpty }
  }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "导入素材"), subtitle: String(localized: "导入一个系列的视频，原始文件保留在原处。"))
      HSplitView {
        List(entries, selection: $selection) { item in
          Label {
            VStack(alignment: .leading, spacing: 3) {
              Text(URL(fileURLWithPath: item.path).lastPathComponent).lineLimit(1)
              if let error = item.error {
                Text(error).font(.caption).foregroundStyle(.secondary).lineLimit(2)
              }
            }
          } icon: {
            Image(
              systemName: item.imported
                ? "checkmark.circle" : item.error == nil ? "film" : "exclamationmark.triangle")
          }
          .tag(item.id)
        }.frame(minWidth: 220, idealWidth: 250, maxWidth: 300)
        if let index = entries.firstIndex(where: { $0.id == selection }) {
          Form {
            Section {
              Text(entries[index].path).font(.caption).textSelection(.enabled)
              if let error = entries[index].error {
                Text(error).foregroundStyle(.secondary)
              } else {
                Picker("音轨", selection: $entries[index].stream) {
                  ForEach(Array(entries[index].tracks.enumerated()), id: \.offset) { index, track in
                    Text(track).tag(index)
                  }
                }
                LabeledContent("字幕来源",value:String(localized: "画面内嵌字幕"))
                Text("选片完成后，会在这台 Mac 上识别画面中的文字，并与语音转写核对。")
                  .font(.caption).foregroundStyle(.secondary)
              }
            }
          }.formStyle(.grouped).disabled(busy || entries[index].imported)
        } else {
          ContentUnavailableView("选择素材", systemImage: "film.stack")
        }
      }
      BottomBar {
        if checking || busy { ProgressView().controlSize(.small) }
        Text(
          checking ? "正在检查 \(entries.count) / \(batch.urls.count)…" : "\(remaining.count) 个可导入素材"
        ).foregroundStyle(.secondary)
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("导入") { importFiles() }.keyboardShortcut(.defaultAction).disabled(
          checking || busy || remaining.isEmpty)
      }
    }.frame(width: 760, height: 470).localFailure($failure)
      .task { await inspect() }
  }
  private func inspect() async {
    for url in batch.urls {
      guard !Task.isCancelled else { return }
      var item = MediaImport(path: url.path)
      do {
        let object = try await store.engine.raw("/v1/media/probe", body: ["path": url.path])
        let streams = object["streams"] as? [[String: Any]] ?? []
        item.tracks = streams.filter { $0["codec_type"] as? String == "audio" }.enumerated().map {
          index, stream in
          let tags = stream["tags"] as? [String: Any]
          return
            String(localized: "音轨 \(index + 1) · \(tags?["language"] as? String ?? String(localized: "未知语言")) · \(stream["codec_name"] as? String ?? "")")
        }
        if item.tracks.isEmpty { item.error = String(localized: "素材没有可用音轨") }
        item.subtitles = streams.filter { $0["codec_type"] as? String == "subtitle" }.enumerated()
          .compactMap { index, stream in
            let codec = stream["codec_name"] as? String ?? ""
            guard ["subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"].contains(codec)
            else { return nil }
            let tags = stream["tags"] as? [String: Any]
            return MediaImport.Subtitle(
              id: index,
              name: String(localized: "字幕 \(index + 1) · \(tags?["language"] as? String ?? String(localized: "未知语言")) · \(codec)"))
          }
      } catch { item.error = error.localizedDescription }
      entries.append(item)
      if selection == nil { selection = item.id }
    }
    checking = false
  }
  private func importFiles() {
    busy = true
    Task {
      await withLocalError($failure) {
        for item in remaining {
          selection = item.id
          try await onImport(item)
          if let index = entries.firstIndex(where: { $0.id == item.id }) {
            entries[index].imported = true
          }
        }
        dismiss()
      }
      busy = false
    }
  }
}

struct ClipEditorSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let projectID: String
  let clip: Clip
  let onSave: (Clip) async -> Void
  @State private var text: String
  @State private var start: Double
  @State private var end: Double
  @State private var busy = false
  @State private var failure: String?
  @State private var emotion = ""
  @State private var reference = false
  init(projectID: String, clip: Clip, onSave: @escaping (Clip) async -> Void) {
    self.projectID = projectID
    self.clip = clip
    self.onSave = onSave
    let tags =
      (clip.tags?.data(using: .utf8)).flatMap { try? JSONDecoder().decode([String].self, from: $0) }
      ?? []
    _emotion = State(
      initialValue: tags.first { $0.hasPrefix("emotion:") }.map { String($0.dropFirst(8)) } ?? "")
    _reference = State(initialValue: tags.contains("reference"))
    _text = State(initialValue: clip.text)
    _start = State(initialValue: Double(clip.start_sample ?? clip.start_ms * 16) / 16000)
    _end = State(initialValue: Double(clip.end_sample ?? clip.end_ms * 16) / 16000)
  }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "编辑片段"), subtitle: String(localized: "修改这段声音的文字、标记和起止位置。"))
      Form {
        Section("转写") {
          TextEditor(text: $text).scrollContentBackground(.hidden).padding(6).frame(height: 110)
            .accessibilityLabel("片段转写")
        }
        if let subtitle = clip.subtitle_text, !subtitle.isEmpty {
          Section("参考字幕") {
            Text(subtitle).textSelection(.enabled)
            if let difference = clip.subtitle_difference {
              Label(
                String(localized: "字幕与识别差异 \(Int(difference * 100))%，请核对原声。"),
                systemImage: difference > 0.2 ? "exclamationmark.triangle" : "checkmark.circle"
              )
              .font(.callout).foregroundStyle(difference > 0.2 ? Color.orange : .secondary)
            }
          }
        }
        Section(String(localized: "标记（分组）", defaultValue: "标记")) {
          Picker("情绪", selection: $emotion) {
            Text("未标注").tag("")
            Text("平静").tag("calm")
            Text("开心").tag("happy")
            Text("生气").tag("angry")
            Text("悲伤").tag("sad")
          }
          Toggle("作为参考录音候选", isOn: $reference)
        }
        Section("裁剪") {
          TextField("入点（秒）", value: $start, format: .number.precision(.fractionLength(5)))
          TextField("出点（秒）", value: $end, format: .number.precision(.fractionLength(5)))
          LabeledContent("时长", value: String(format: String(localized: "%.5f 秒"), max(0, end - start)))
          LabeledContent(
            "采样点", value: "\(Int((start * 16000).rounded())) – \(Int((end * 16000).rounded()))")
        }
      }.formStyle(.grouped)
      BottomBar {
        if busy { ProgressView().controlSize(.small) }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("保存") { save() }.keyboardShortcut(.defaultAction).disabled(
          busy || !start.isFinite || !end.isFinite || start < 0 || end - start < 0.1
            || end - start > 30
            || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
      }
    }.frame(width: 540, height: 540).localFailure($failure)
  }
  private func save() {
    busy = true
    Task {
      await withLocalError($failure) {
        var tags =
          (clip.tags?.data(using: .utf8)).flatMap {
            try? JSONDecoder().decode([String].self, from: $0)
          } ?? []
        tags.removeAll { $0.hasPrefix("emotion:") || $0 == "reference" }
        if !emotion.isEmpty { tags.append("emotion:" + emotion) }
        if reference { tags.append("reference") }
        let saved: Clip = try await store.engine.call(
          "/v1/clips/\(clip.id)", method: "PATCH",
          body: [
            "project_id": projectID, "text": text, "tags": tags,
            "start_sample": Int((start * 16000).rounded()),
            "end_sample": Int((end * 16000).rounded()),
          ])
        await onSave(saved)
        dismiss()
      }
      busy = false
    }
  }
}
