import SwiftUI

struct BreezeOptions: Codable, Equatable, Sendable {
  var mode = "direction"
  var emotion = "reference"
  var instruction = ""
  var voice_description = String(localized: "清晰、自然的普通话，语气亲切。")
  var language = "auto"
  var cfg_scale = 2.0
  var temperature = 0.9
  var top_p = 1.0
  var top_k = 50
  var repetition_penalty = 1.0
  var seed = 42
  var chunk_ms = 160
  var max_audio_seconds = 60
  var use_adapter = true
  var dictionary: [String: Any] {
    guard let data = try? JSONEncoder().encode(self),
      let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
    else { return [:] }
    return value
  }
}

struct SpeechModelPicker: View {
  enum Family { case all, qwen }
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  var family = Family.all
  /// A menu has no room for the progress row; the page that hosts the menu reports it instead.
  var showsProgress = true
  private var models: [EngineModel] {
    (engine.health?.models ?? []).filter {
      $0.role == "tts" && (family == .all || $0.id != AppState.breezeTTSModel)
    }
  }
  var body: some View {
    // 朗读 already has a 语音模型 switch between the two families; this one picks the Qwen variant.
    Picker(family == .qwen ? "千问版本" : "语音模型", selection: Binding(get: { store.selectedTTSModel }, set: { value in
      Task { await store.selectTTSModel(value) }
    })) {
      ForEach(models) { model in
        let pinned = family == .qwen ? store.voices.first(where: { $0.id == store.selectedVoice })?.requiredQwenModel : nil
        let blocked = pinned != nil && pinned != model.id
        let name = model.id == AppState.recommendedQwenTTSModel ? String(localized: "\(model.name) · 推荐") : model.name
        Text(blocked ? String(localized: "\(name)（此音色的微调不可用）") : name)
        .tag(model.id)
        .selectionDisabled(blocked)
      }
      // While Breeze is still resident, keep the picker's selection valid.
      if family == .qwen && store.selectedTTSModel == AppState.breezeTTSModel {
        Text("Breeze").tag(AppState.breezeTTSModel)
      }
    }.disabled(store.switchingSpeechModel || store.trainingBreeze || store.recording || store.synthesizing || store.conversing)
      .accessibilityIdentifier("speechModelPicker")
    if showsProgress && store.switchingSpeechModel {
      HStack(spacing: 8) {
        ProgressView().controlSize(.small)
        Text("正在准备所选模型…").font(.caption).foregroundStyle(.secondary)
      }
    }
  }
}
