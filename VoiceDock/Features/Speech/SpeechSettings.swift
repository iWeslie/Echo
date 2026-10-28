import SwiftUI

struct BreezeOptions: Codable, Equatable, Sendable {
  var mode = "direction"
  var emotion = "reference"
  var instruction = ""
  var voice_description = "清晰、自然的普通话，语气亲切。"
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
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  var body: some View {
    Picker("语音模型", selection: Binding(get: { store.selectedTTSModel }, set: { value in
      Task { await store.selectTTSModel(value) }
    })) {
      ForEach((engine.health?.models ?? []).filter { $0.role == "tts" }) { model in
        Text(model.name).tag(model.id)
      }
    }.disabled(store.switchingSpeechModel || store.trainingBreeze || store.recording || store.synthesizing || store.conversing)
      .accessibilityIdentifier("speechModelPicker")
    if store.switchingSpeechModel {
      HStack(spacing: 8) {
        ProgressView().controlSize(.small)
        Text("正在准备所选模型…").font(.caption).foregroundStyle(.secondary)
      }
    }
  }
}

struct BreezeControls: View {
  @EnvironmentObject private var store: AppState
  var insertEvent: ((String) -> Void)? = nil
  @State private var advanced = false
  var body: some View {
    Section("Breeze · 声音与表达") {
      Picker("生成方式", selection: $store.breezeOptions.mode) {
        Text("原音色克隆").tag("clone")
        Text("原音色 · 情绪控制").tag("direction")
        Text("文字设计新声音").tag("design")
      }.accessibilityIdentifier("breezeModePicker")
      if store.breezeOptions.mode == "design" {
        TextField("声音描述", text: $store.breezeOptions.voice_description, axis: .vertical)
          .lineLimit(3...6).accessibilityLabel("Breeze 声音描述")
        Text("描述新声音的年龄感、音高、口音与风格；此方式不使用参考录音。")
          .font(.caption).foregroundStyle(.secondary)
      }
      if store.breezeOptions.mode != "clone" {
        Picker("情绪", selection: $store.breezeOptions.emotion) {
          Text("跟随参考与文本").tag("reference")
          Text("自然交谈").tag("natural")
          Text("开心").tag("happy")
          Text("低落").tag("sad")
          Text("认真").tag("serious")
          Text("生气").tag("angry")
          Text("温柔").tag("gentle")
          Text("兴奋").tag("excited")
          Text("耳语").tag("whisper")
          Text("自定义").tag("custom")
        }.accessibilityIdentifier("breezeEmotionPicker")
        TextField("补充表达要求", text: $store.breezeOptions.instruction, axis: .vertical)
          .lineLimit(2...5).accessibilityLabel("Breeze 表达要求")
        Picker("语言", selection: $store.breezeOptions.language) {
          Text("跟随原文 · 中英混说").tag("auto")
          Text("普通话").tag("zh")
          Text("English").tag("en")
        }
        LabeledContent("表达强度", value: String(format: "%.1f", store.breezeOptions.cfg_scale))
        Slider(value: $store.breezeOptions.cfg_scale, in: 1...5, step: 0.5).accessibilityLabel("Breeze 表达强度")
        Text("提高强度会更强调要求，也会增加计算量；过高可能影响音色。")
          .font(.caption).foregroundStyle(.secondary)
      }
      if store.breezeOptions.mode != "design" {
        Toggle("使用该音色的 Breeze 本地微调", isOn: $store.breezeOptions.use_adapter)
        Text("微调绑定原参考；其他参考使用声音克隆。千问微调单独保留。")
          .font(.caption).foregroundStyle(.secondary)
      }
    }.disabled(store.synthesizing || store.conversing)
    if let insertEvent {
      Section("声音动作") {
        HStack {
          eventButton("笑", tag: "[笑]", insert: insertEvent)
          eventButton("叹气", tag: "[叹气]", insert: insertEvent)
        }
        HStack {
          eventButton("清嗓子", tag: "[清嗓子]", insert: insertEvent)
          eventButton("咳嗽", tag: "[咳嗽]", insert: insertEvent)
        }
        Text("标记放在需要的位置。英文支持 (laugh)、(sigh)、(clears throat)、(cough)。")
          .font(.caption).foregroundStyle(.secondary)
      }.disabled(store.synthesizing)
    }
    Section {
      DisclosureGroup("高级生成设置", isExpanded: $advanced) {
        LabeledContent("随机性", value: String(format: "%.2f", store.breezeOptions.temperature))
        Slider(value: $store.breezeOptions.temperature, in: 0...1.5, step: 0.05).accessibilityLabel("Breeze 随机性")
        LabeledContent("Top P", value: String(format: "%.2f", store.breezeOptions.top_p))
        Slider(value: $store.breezeOptions.top_p, in: 0...1, step: 0.05).accessibilityLabel("Breeze Top P")
        Stepper("Top K：\(store.breezeOptions.top_k)", value: $store.breezeOptions.top_k, in: 0...200, step: 10)
        LabeledContent("重复抑制", value: String(format: "%.2f", store.breezeOptions.repetition_penalty))
        Slider(value: $store.breezeOptions.repetition_penalty, in: 1...2, step: 0.05).accessibilityLabel("Breeze 重复抑制")
        TextField("随机种子", value: $store.breezeOptions.seed, format: .number).accessibilityLabel("Breeze 随机种子")
        Picker("流式音频块", selection: $store.breezeOptions.chunk_ms) {
          Text("80 ms · 小块").tag(80)
          Text("160 ms · 均衡").tag(160)
          Text("320 ms · 减少调度").tag(320)
          Text("640 ms · 大块").tag(640)
        }
        Stepper("单段上限：\(store.breezeOptions.max_audio_seconds) 秒", value: $store.breezeOptions.max_audio_seconds, in: 5...120, step: 5)
        Text("固定种子便于重复试听；音频块大小不代表实际开口延迟。")
          .font(.caption).foregroundStyle(.secondary)
        Button("恢复 Breeze 默认设置") { store.breezeOptions = BreezeOptions() }
      }
    }.disabled(store.synthesizing || store.conversing)
  }
  private func eventButton(_ label: String, tag: String, insert: @escaping (String) -> Void) -> some View {
    Button(label) { insert(tag) }.controlSize(.small).help("插入 \(tag)")
  }
}
