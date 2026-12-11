import SwiftUI

/// 高级试听: Breeze with every control it has, laid out visually on the right.
/// 试听 stays on Qwen; entering this page loads Breeze (one speech model is resident).
struct AdvancedPlaygroundView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @AppStorage("advancedPlaygroundText") private var text = String(localized: "嗯，我想想……哈哈，原来是这样！那我们就按这个来吧。")
  @SceneStorage("advancedPlaygroundVolume") private var volume = 0.8

  private var onBreeze: Bool { store.selectedTTSModel == AppState.breezeTTSModel }
  /// The engine is still generating; finished sentences may already be playing.
  private var generating: Bool { store.synthesizing && store.preparingSpeech }
  private var status: String {
    if store.switchingSpeechModel { return String(localized: "正在加载 Breeze…") }
    if !onBreeze { return String(localized: "等待切换到 Breeze") }
    if generating {
      if store.sentencePlaying { return String(localized: "正在播放第 \(store.playingIndex + 1) 句 · \(store.bufferedTake.progressText)") }
      if store.waitingForSentence { return String(localized: "等待下一句生成 · \(store.bufferedTake.progressText)") }
      return String(localized: "正在生成第 1 句")
    }
    if store.synthesizing { return String(localized: "正在播放") }
    return String(localized: "Breeze 已就绪")
  }

  var body: some View {
    HSplitView {
      VSplitView {
        editor.frame(minHeight: 200, idealHeight: 320, maxHeight: .infinity)
        segments.frame(minHeight: 130, idealHeight: 180, maxHeight: .infinity)
      }
      .safeAreaBar(edge: .bottom, spacing: 0) {
        BottomBar {
          if generating {
            if let progress = store.bufferedTake.progress {
              ProgressView(value: progress).frame(width: 120)
            } else {
              ProgressView().controlSize(.small)
            }
            Text(store.bufferedTake.progressText).monospacedDigit().foregroundStyle(.secondary)
              .accessibilityLabel("生成进度 \(store.bufferedTake.progressText)")
          } else if !store.segments.isEmpty {
            Text("\(store.segments.count) 段").monospacedDigit().foregroundStyle(.secondary)
          }
          Spacer()
          Button("重播", systemImage: "arrow.counterclockwise") { store.replayBufferedSpeech(volume: volume) }
            .controlSize(.large)
            .help("从头播放最近一次生成的结果")
            .disabled(store.lastBufferedTake == nil || store.synthesizing || store.conversing)
          Button(ReadAloudAction.title(reading: store.synthesizing),
                 systemImage: ReadAloudAction.symbol(reading: store.synthesizing)) {
            if store.synthesizing { store.cancelSpeech() }
            else { Task { await store.synthesizeBySentence(text, volume: volume) } }
          }
          .buttonStyle(.borderedProminent).controlSize(.large)
          .keyboardShortcut(.return, modifiers: .command)
          .help(ReadAloudAction.help(model: .breeze, reading: store.synthesizing, generating: generating))
          .disabled(!onBreeze || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || store.conversing || store.switchingSpeechModel || store.trainingBreeze
            || (store.selectedVoice.isEmpty && !store.designingVoice))
        }
      }
      .frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
      BreezeStudioPanel(text: $text, volume: $volume)
        .frame(minWidth: 300, idealWidth: 350, maxWidth: 420, maxHeight: .infinity)
    }
    .task(id: "\(engine.health != nil)|\(store.trainingBreeze)|\(store.synthesizing)|\(store.conversing)|\(store.recording)") {
      if engine.health != nil { await store.ensureSpeechFamily(breeze: true) }
    }
    .navigationSubtitle(status)
    .toolbar {
      ToolbarItem {
        Button("导出 WAV", systemImage: "square.and.arrow.up") { store.exportAudio() }
          .help("导出最近一次生成的音频…")
          .disabled(store.audioPath.isEmpty || store.synthesizing)
      }
    }
    .onChange(of: store.selectedVoice) { _, _ in store.selectedReference = 0 }
  }

  private var editor: some View {
    VStack(alignment: .leading, spacing: 0) {
      HStack {
        VStack(alignment: .leading, spacing: 4) {
          Text("合成文本").font(.headline)
          Text("语气词和声音动作可以从右侧直接插入。").font(.caption).foregroundStyle(.secondary)
        }
        Spacer(minLength: 16)
        if store.switchingSpeechModel {
          ProgressView().controlSize(.small)
          Text("正在加载 Breeze…").font(.caption).foregroundStyle(.secondary)
        } else if !store.designingVoice {
          VoicePicker().fixedSize()
        }
      }.padding(.horizontal, 24).padding(.top, 22).padding(.bottom, 14)
      TextEditor(text: $text).font(.title3).lineSpacing(6)
        .scrollContentBackground(.hidden).padding(12)
        .fieldSurface()
        .padding(.horizontal, 24).accessibilityLabel("合成文本")
      HStack {
        Text("\(text.count) 字").monospacedDigit()
        Spacer()
        if store.duration > 0 {
          Text("\(SpeechMetric.audioLength.name) \(SpeechMetric.audioLength.value(store.duration))").monospacedDigit()
            .help(SpeechMetric.audioLength.help)
        }
      }.font(.caption).foregroundStyle(.secondary).padding(.horizontal, 28).padding(.vertical, 10)
    }
  }

  private var segments: some View {
    VStack(spacing: 0) {
      HStack {
        Text("合成片段").font(.headline)
        Spacer()
        if store.synthesizing {
          Text(!store.preparingSpeech ? "正在播放" : store.waitingForSentence ? "等待下一句生成完整"
            : store.sentencePlaying ? "每句生成完整后播放" : "正在生成第 1 句").font(.caption).foregroundStyle(.secondary)
        }
      }.padding(.horizontal, 20).padding(.vertical, 12)
      List {
        ForEach(Array(store.segments.enumerated()), id: \.offset) { index, segment in
          let playing = index == store.playingIndex && store.synthesizing && store.sentencePlaying
          let pending = generating && index >= store.bufferedTake.completed && !playing
          HStack(alignment: .top, spacing: 12) {
            Text("\(index + 1)").monospacedDigit().foregroundStyle(.secondary).frame(width: 24)
            Text(segment).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
            if pending {
              ProgressView().controlSize(.mini).accessibilityLabel("生成中")
            } else {
              Image(systemName: playing ? "speaker.wave.2.fill" : "checkmark")
                .foregroundStyle(playing ? Color.accentColor : .secondary)
                .accessibilityLabel(playing ? "播放中" : "已生成")
            }
          }.padding(.vertical, 5)
          .listRowBackground(playing ? Color.accentColor.opacity(0.12) : Color.clear)
        }
      }
      .listStyle(.inset(alternatesRowBackgrounds: false))
      .overlay {
        if store.segments.isEmpty {
          ContentUnavailableView("还没有合成片段", systemImage: "wand.and.stars",
            description: Text("生成后，句子与播放进度会显示在这里。"))
            .controlSize(.small)
        }
      }
    }
  }
}

/// Visual Breeze controls. Every value maps onto `BreezeOptions`, which the engine already reads.
struct BreezeStudioPanel: View {
  @EnvironmentObject private var store: AppState
  @Binding var text: String
  @Binding var volume: Double
  @State private var fineTuning = false

  var body: some View {
    Form {
      voiceSection
      Section("生成方式") {
        Picker("生成方式", selection: $store.breezeOptions.mode) {
          Text("克隆").tag("clone")
          Text("情绪控制").tag("direction")
          Text("设计声音").tag("design")
        }
        .pickerStyle(.segmented).labelsHidden()
        Text(modeHint).font(.caption).foregroundStyle(.secondary)
        if store.breezeOptions.mode == "design" {
          TextField("声音描述", text: $store.breezeOptions.voice_description, axis: .vertical)
            .lineLimit(3...6).accessibilityLabel("Breeze 声音描述")
        }
      }
      if store.breezeOptions.mode != "clone" { emotionSection }
      insertSection
      variationSection
      SpeechMetricsSection()
    }
    .formStyle(.grouped)
    .disabled(store.synthesizing || store.conversing)
  }

  private var modeHint: String {
    switch store.breezeOptions.mode {
    case "clone": String(localized: "只复刻参考录音的音色和语气。")
    case "design": String(localized: "按文字描述创造新声音，不使用参考录音。")
    default: String(localized: "保留音色，同时按下面的情绪和要求表达。")
    }
  }

  @ViewBuilder private var voiceSection: some View {
    Section("音色") {
      if store.breezeOptions.mode != "design" {
        // The voice itself is picked above the editor (as on 试听); this section only
        // holds the per-voice Breeze choices.
        if let voice = store.voices.first(where: { $0.id == store.selectedVoice }) {
          if voice.references.count > 1 {
            Picker("参考录音", selection: $store.selectedReference) {
              ForEach(Array(voice.references.enumerated()), id: \.offset) { index, reference in
                Text("\(referenceName(reference)) · \(reference.duration_s, specifier: "%.1f") 秒\(index == 0 ? String(localized: "（默认）") : "")").tag(index)
              }
            }
          }
          Toggle(isOn: $store.breezeOptions.use_adapter) {
            VStack(alignment: .leading, spacing: 2) {
              Text("使用微调")
              Text(adapterStatus(voice)).font(.caption).foregroundStyle(.secondary)
            }
          }
          .disabled(store.selectedReference != 0 || voice.activeBreezeFineTune == nil)
        }
      }
      LabeledContent("音量", value: String(format: "%.0f%%", volume * 100))
      Slider(value: $volume, in: 0...1).accessibilityLabel("音量")
        .onChange(of: volume) { _, value in store.playback.volume = Float(value) }
    }
  }

  private func adapterStatus(_ voice: Voice) -> String {
    if voice.breeze_fine_tune?.enabled == false { return String(localized: "参考录音已更换，微调需要重新训练") }
    guard let tune = voice.activeBreezeFineTune else { return String(localized: "这个音色还没有 Breeze 微调") }
    if store.selectedReference != 0 { return String(localized: "微调绑定第一段参考录音") }
    return String(localized: "\(tune.training_clips) 段训练 · \(Int(tune.reviewed_seconds / 60)) 分钟已核对原声")
  }

  private var emotionSection: some View {
    Section("情绪") {
      LazyVGrid(columns: [GridItem(.adaptive(minimum: 88), spacing: 8)], spacing: 8) {
        ForEach(BreezeExpression.emotions) { emotion in
          let selected = store.breezeOptions.emotion == emotion.id
          Button { store.breezeOptions.emotion = emotion.id } label: {
            VStack(spacing: 4) {
              Image(systemName: emotion.symbol).font(.title2)
              Text(emotion.name).font(.caption)
            }
            .frame(maxWidth: .infinity, minHeight: 50)
            .foregroundStyle(selected ? Color.white : emotion.tint)
            .background(selected ? emotion.tint : emotion.tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
          }
          .buttonStyle(.plain)
          .accessibilityLabel(emotion.name).accessibilityAddTraits(selected ? .isSelected : [])
        }
      }.padding(.vertical, 2)
      TextField("补充表达要求", text: $store.breezeOptions.instruction,
                prompt: Text("补充表达要求（可选），例如：语速稍慢，带一点笑意"), axis: .vertical)
        .labelsHidden().lineLimit(2...4).accessibilityLabel("Breeze 表达要求")
      VStack(alignment: .leading, spacing: 6) {
        HStack {
          Text("表达强度")
          Spacer()
          Text(String(format: "%.1f", store.breezeOptions.cfg_scale)).monospacedDigit().foregroundStyle(.secondary)
        }
        StrengthMeter(value: store.breezeOptions.cfg_scale, range: 1...5)
        Slider(value: $store.breezeOptions.cfg_scale, in: 1...5, step: 0.5).labelsHidden()
          .accessibilityLabel("Breeze 表达强度")
        Text("越强越贴近要求；过高可能偏离原音色。").font(.caption).foregroundStyle(.secondary)
      }
      Picker("语言", selection: $store.breezeOptions.language) {
        Text("跟随原文").tag("auto")
        Text("普通话").tag("zh")
        Text("English").tag("en")
      }
    }
  }

  private var insertSection: some View {
    Section("语气词与声音动作") {
      ForEach(BreezeExpression.fillerGroups) { group in
        VStack(alignment: .leading, spacing: 6) {
          Text(group.name).font(.caption).foregroundStyle(.secondary)
          FlowChips(items: group.chips) { text += $0 }
        }.padding(.vertical, 2)
      }
      VStack(alignment: .leading, spacing: 6) {
        Text("声音动作").font(.caption).foregroundStyle(.secondary)
        FlowChips(items: BreezeExpression.events) { text += $0 }
      }
      Text("点一下就插到文本末尾。").font(.caption).foregroundStyle(.secondary)
    }
  }

  private var variationSection: some View {
    Section("变化程度") {
      Picker("变化程度", selection: Binding(
        get: { BreezeExpression.Variation.matching(store.breezeOptions) },
        set: { $0?.apply(to: &store.breezeOptions) })
      ) {
        ForEach(BreezeExpression.Variation.allCases) { Text($0.name).tag(Optional($0)) }
        if BreezeExpression.Variation.matching(store.breezeOptions) == nil {
          Text("自定义").tag(BreezeExpression.Variation?.none)
        }
      }
      .pickerStyle(.segmented).labelsHidden()
      HStack {
        Text("随机种子")
        Spacer()
        TextField("种子", value: $store.breezeOptions.seed, format: .number.grouping(.never))
          .multilineTextAlignment(.trailing).frame(width: 90).labelsHidden()
        Button { store.breezeOptions.seed = Int.random(in: 1...99_999) } label: { Image(systemName: "dice") }
          .buttonStyle(.borderless).help("换一个种子")
      }
      Text("种子不变，同一段文字每次读得一样。").font(.caption).foregroundStyle(.secondary)
      DisclosureGroup("细调参数", isExpanded: $fineTuning) {
        LabeledContent("随机性", value: String(format: "%.2f", store.breezeOptions.temperature))
        Slider(value: $store.breezeOptions.temperature, in: 0...1.5, step: 0.05).accessibilityLabel("Breeze 随机性")
        LabeledContent("Top P", value: String(format: "%.2f", store.breezeOptions.top_p))
        Slider(value: $store.breezeOptions.top_p, in: 0...1, step: 0.05).accessibilityLabel("Breeze Top P")
        Stepper("Top K：\(store.breezeOptions.top_k)", value: $store.breezeOptions.top_k, in: 0...200, step: 10)
        LabeledContent("重复抑制", value: String(format: "%.2f", store.breezeOptions.repetition_penalty))
        Slider(value: $store.breezeOptions.repetition_penalty, in: 1...2, step: 0.05).accessibilityLabel("Breeze 重复抑制")
        Stepper("单段上限：\(store.breezeOptions.max_audio_seconds) 秒", value: $store.breezeOptions.max_audio_seconds, in: 5...120, step: 5)
        Button("恢复 Breeze 默认设置") { store.breezeOptions = BreezeOptions() }
      }
    }
  }
}

/// Five segments that fill with the expression strength.
private struct StrengthMeter: View {
  let value: Double
  let range: ClosedRange<Double>
  var body: some View {
    let filled = (value - range.lowerBound) / (range.upperBound - range.lowerBound) * 5
    HStack(spacing: 4) {
      ForEach(0..<5, id: \.self) { index in
        RoundedRectangle(cornerRadius: 3)
          .fill(Double(index) < filled.rounded(.up) ? Color.accentColor : Color.secondary.opacity(0.2))
          .frame(height: 6)
      }
    }.accessibilityHidden(true)
  }
}

/// Capsule buttons that wrap onto as many rows as they need.
struct FlowChips: View {
  let items: [String]
  let action: (String) -> Void
  var body: some View {
    FlowLayout(spacing: 6) {
      ForEach(items, id: \.self) { item in
        Button(item) { action(item) }
          .buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
          .help("插入“\(item)”")
      }
    }
  }
}

struct FlowLayout: Layout {
  var spacing: CGFloat = 6
  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
    rows(proposal.width ?? .infinity, subviews).size
  }
  func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
    for (index, point) in rows(bounds.width, subviews).origins.enumerated() {
      subviews[index].place(at: CGPoint(x: bounds.minX + point.x, y: bounds.minY + point.y), proposal: .unspecified)
    }
  }
  private func rows(_ width: CGFloat, _ subviews: Subviews) -> (size: CGSize, origins: [CGPoint]) {
    var origins: [CGPoint] = [], x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0, widest: CGFloat = 0
    for subview in subviews {
      let size = subview.sizeThatFits(.unspecified)
      if x > 0 && x + size.width > width { x = 0; y += rowHeight + spacing; rowHeight = 0 }
      origins.append(CGPoint(x: x, y: y))
      x += size.width + spacing; rowHeight = max(rowHeight, size.height); widest = max(widest, x - spacing)
    }
    return (CGSize(width: widest, height: y + rowHeight), origins)
  }
}

enum BreezeExpression {
  struct Emotion: Identifiable { let id, name, symbol: String; let tint: Color }
  static let emotions: [Emotion] = [
    .init(id: "reference", name: String(localized: "跟随参考"), symbol: "waveform", tint: .gray),
    .init(id: "natural", name: String(localized: "自然交谈"), symbol: "bubble.left", tint: .teal),
    .init(id: "happy", name: String(localized: "开心"), symbol: "sun.max", tint: .orange),
    .init(id: "excited", name: String(localized: "兴奋"), symbol: "sparkles", tint: .pink),
    .init(id: "gentle", name: String(localized: "温柔"), symbol: "heart", tint: .mint),
    .init(id: "serious", name: String(localized: "认真"), symbol: "text.alignleft", tint: .indigo),
    .init(id: "sad", name: String(localized: "低落"), symbol: "cloud.drizzle", tint: .blue),
    .init(id: "angry", name: String(localized: "生气"), symbol: "flame", tint: .red),
    .init(id: "whisper", name: String(localized: "耳语"), symbol: "ear", tint: .purple),
    .init(id: "custom", name: String(localized: "自定义"), symbol: "slider.horizontal.3", tint: .brown),
  ]

  /// One emotion's filler words, from Resources/BreezeFillers.json — the same list
  /// Tools/breeze_filler_generate.py renders for the grid listening review.
  struct FillerGroup: Codable, Identifiable {
    struct Line: Codable { let filler, text: String }
    let id, name, emotion, instruction: String
    let chips: [String]
    let lines: [Line]

    /// The group name follows the interface language; the chips and lines are what the voice says.
    init(from decoder: Decoder) throws {
      let fields = try decoder.dataFile()
      id = try fields.decode(String.self, forKey: DataFileKey("id"))
      name = try decoder.localizedText("name")
      emotion = try fields.decode(String.self, forKey: DataFileKey("emotion"))
      instruction = try fields.decode(String.self, forKey: DataFileKey("instruction"))
      chips = try fields.decode([String].self, forKey: DataFileKey("chips"))
      lines = try fields.decode([Line].self, forKey: DataFileKey("lines"))
    }
  }
  private struct FillerFile: Codable { let groups: [FillerGroup] }
  static let allFillerGroups: [FillerGroup] = {
    guard let url = Bundle.main.url(forResource: "BreezeFillers", withExtension: "json"),
      let data = try? Data(contentsOf: url),
      let file = try? JSONDecoder().decode(FillerFile.self, from: data)
    else { return [] }
    return file.groups
  }()
  /// Filler words grouped by emotion; native sound actions ([笑] …) are `events`.
  static var fillerGroups: [FillerGroup] { allFillerGroups.filter { $0.id != "events" } }
  static var events: [String] { allFillerGroups.first { $0.id == "events" }?.chips ?? ["[笑]", "[叹气]"] }

  enum Variation: String, CaseIterable, Identifiable {
    case steady, balanced, lively
    var id: String { rawValue }
    var name: String { ["steady": String(localized: "稳定"), "balanced": String(localized: "均衡"), "lively": String(localized: "多变")][rawValue]! }
    private var values: (temperature: Double, topP: Double, topK: Int) {
      switch self {
      case .steady: (0.6, 0.9, 30)
      case .balanced: (0.9, 1.0, 50)
      case .lively: (1.1, 1.0, 80)
      }
    }
    func apply(to options: inout BreezeOptions) {
      (options.temperature, options.top_p, options.top_k) = values
    }
    static func matching(_ options: BreezeOptions) -> Variation? {
      allCases.first { $0.values == (options.temperature, options.top_p, options.top_k) }
    }
  }
}
