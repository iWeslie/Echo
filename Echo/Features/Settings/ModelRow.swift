import SwiftUI

/// Model downloads as the 模型 pane has always started them, shared with the first-run guide.
@MainActor enum ModelDownloads {
  /// Downloads each listed model that is not on disk yet, one after another, and stops
  /// at the first failure.
  static func download(_ ids: [String], store: AppState, engine: EngineClient) async {
    for id in ids {
      if let model = engine.health?.models.first(where: { $0.id == id }),
        model.state == "missing" || model.state == "error"
      {
        await store.runModel(model, action: "download")
        if store.error != nil { break }
      }
    }
  }

  /// What dictation, conversation and reading aloud need with the current choices: the
  /// recognition and speech models in use, the local language model and the endpoint detector.
  nonisolated static func essential(_ health: Health?) -> [EngineModel] {
    guard let health else { return [] }
    let roles = ["asr", "llm", "tts", "vad"]
    return health.models.filter { model in
      switch model.role {
      case "asr": model.id == (health.active_asr ?? "asr-standard")
      case "tts": model.id == (health.active_tts ?? "tts-standard")
      default: roles.contains(model.role)
      }
    }.sorted { (roles.firstIndex(of: $0.role) ?? 0) < (roles.firstIndex(of: $1.role) ?? 0) }
  }

  /// What a model does, for places that do not show its code name.
  nonisolated static func purpose(_ role: String) -> String {
    ["asr": String(localized: "语音识别"), "llm": String(localized: "对话"), "tts": String(localized: "语音合成"), "vad": String(localized: "语音活动检测")][role] ?? role
  }

  nonisolated static func stateName(_ value: String) -> String {
    [
      "missing": String(localized: "未下载"), "installed": String(localized: "已安装"), "loaded": String(localized: "已加载"), "downloading": String(localized: "下载中"), "loading": String(localized: "加载中"),
      "error": String(localized: "需要重试"),
    ][value] ?? value
  }
}

/// One model with its size, state, download progress and the action that fits its state.
struct ModelRow: View {
  @EnvironmentObject private var store: AppState
  let model: EngineModel
  /// Shown instead of the model's code name.
  var title: String?
  /// The 模型 pane also loads and unloads; the guide only downloads.
  var managesMemory = true

  var body: some View {
    HStack(spacing: 12) {
      VStack(alignment: .leading, spacing: 5) {
        Text(title ?? model.name)
        Text(
          "约 \(ByteCountFormatter.string(fromByteCount: Int64(model.size_gb * 1_000_000_000), countStyle: .file)) · \(ModelDownloads.stateName(model.state))"
        ).font(.caption)
          .foregroundStyle(.secondary)
        let note = ASRModelSection.note(model.id)
        if !note.isEmpty { Text(note).font(.caption).foregroundStyle(.secondary) }
      }
      Spacer()
      if ["downloading", "loading"].contains(model.state) {
        if let total = model.total_bytes, total > 0 {
          VStack(alignment: .trailing, spacing: 5) {
            ProgressView(value: Double(model.downloaded_bytes ?? 0), total: Double(total)).frame(
              width: 110)
            Text(
              "\(Double(model.downloaded_bytes ?? 0) / 1e6, specifier: "%.0f") / \(Double(total) / 1e6, specifier: "%.0f") MB"
            ).font(.caption2).foregroundStyle(.secondary)
          }
        } else {
          ProgressView().controlSize(.small)
        }
      } else if model.role == "separation" && model.state == "installed" {
        Label("已就绪", systemImage: "checkmark.circle").font(.callout).foregroundStyle(.secondary)
      } else if !managesMemory && ["installed", "loaded"].contains(model.state) {
        Label("已下载", systemImage: "checkmark.circle.fill").font(.callout).foregroundStyle(.green)
      } else {
        Button(
          model.state == "loaded"
            ? "卸载" : model.state == "installed" ? "加载" : model.state == "error" ? "重试" : "下载"
        ) {
          Task {
            await store.runModel(
              model,
              action: model.state == "loaded"
                ? "unload" : model.state == "installed" ? "load" : "download")
          }
        }.disabled(store.recording || store.synthesizing || store.conversing)
          .accessibilityLabel(
            ModelRow.actionLabel(state: model.state, name: title ?? model.name))
      }
    }.padding(.vertical, 4)
  }

  /// What the row's button does, with the model it does it to, for VoiceOver.
  static func actionLabel(state: String, name: String) -> String {
    switch state {
    case "loaded": String(localized: "卸载\(name)")
    case "installed": String(localized: "加载\(name)")
    case "error": String(localized: "重试下载\(name)")
    default: String(localized: "下载\(name)")
    }
  }
}

/// 了解更多: the longer explanation of a settings group, one click away.
struct LearnMoreButton: View {
  let text: String
  @State private var shown = false
  var body: some View {
    Button("了解更多") { shown = true }
      .buttonStyle(.link).font(.caption)
      .popover(isPresented: $shown, arrowEdge: .bottom) {
        Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
          .frame(width: 320, alignment: .leading).padding(16)
      }
  }
}
