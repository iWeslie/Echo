import SwiftUI

struct PlaygroundView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @State private var applicationHidden = NSApp.isHidden
  @AppStorage("playgroundText") private var text = String(localized: "你好，欢迎来到 Echo。把想说的话写在这里，让每一个句子，自然地发声。")
  @State private var comparing = false
  @State private var inspecting = false
  @State private var voiceReady = false
  @State private var preparingVoice = false
  @State private var preparationDeferred = false
  @SceneStorage("playgroundSpeed") private var speed = 1.0
  @SceneStorage("playgroundVolume") private var volume = 0.8
  private var playbackStatus: String {
    if store.remotePlaying { return String(localized: "机器人任务 · \(store.remoteVoiceName)") }
    if store.preparingSpeech { return String(localized: "正在生成") }
    if store.synthesizing { return String(localized: "正在播放") }
    if preparingVoice { return String(localized: "正在准备音色…") }
    if voiceReady { return String(localized: "声音已就绪") }
    if preparationDeferred { return String(localized: "等待空闲内存…") }
    return String(localized: "准备就绪")
  }
  var body: some View {
    // Keep the settings column in the same native split hierarchy as the
    // workbench. The separate SwiftUI inspector container repeatedly invalidated
    // window constraints when it closed after streamed List updates.
    HSplitView {
    VSplitView {
      VStack(alignment: .leading, spacing: 0) {
        HStack {
          VStack(alignment:.leading,spacing:4) {
            Text("合成文本").font(.headline)
            Text("写下想让这个声音说的话。").font(.caption).foregroundStyle(.secondary)
          }
          Spacer(minLength: 16)
          // One labelled row when there is room; stacked and trailing-aligned when narrow.
          ViewThatFits(in: .horizontal) {
            HStack(spacing: 14) {
              SpeechModelPicker(family: .qwen).fixedSize()
              VoicePicker().fixedSize()
            }
            VStack(alignment: .trailing, spacing: 6) {
              SpeechModelPicker(family: .qwen).fixedSize()
              VoicePicker().fixedSize()
            }
          }
        }.padding(.horizontal,24).padding(.top,22).padding(.bottom,14)
        TextEditor(text:$text).font(.title3).lineSpacing(6)
          .scrollContentBackground(.hidden).padding(12)
          .fieldSurface()
          .padding(.horizontal,24).accessibilityLabel("合成文本")
        HStack {
          Text("\(text.count) 字").monospacedDigit()
          Spacer()
          if store.duration > 0 {
            Text("\(SpeechMetric.audioLength.name) \(SpeechMetric.audioLength.value(store.duration))").monospacedDigit()
              .help(SpeechMetric.audioLength.help)
          }
        }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,28).padding(.vertical,10)
      }.frame(minHeight: 180, idealHeight: 310, maxHeight: .infinity)
      VStack(spacing: 0) {
        HStack {
          Text("合成片段").font(.headline)
          Spacer()
          if store.synthesizing {
            // Keep the workbench still while the real-time audio stream runs.
            // The speaking segment/status supplies progress without a second
            // continuously animated surface competing with speech and Siri.
            Image(systemName: "waveform").foregroundStyle(.secondary)
              .accessibilityHidden(true)
            Text(store.preparingSpeech ? "正在准备首段声音" : "正在流式播放").font(.caption).foregroundStyle(.secondary)
          }
        }.padding(.horizontal, 20).padding(.vertical, 12)
        List {
          ForEach(Array(store.segments.enumerated()), id: \.offset) { index, segment in
            HStack(alignment: .top, spacing: 12) {
              Text("\(index + 1)").monospacedDigit().foregroundStyle(.secondary).frame(width: 24)
              Text(segment).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
              Image(
                systemName: index == store.playingIndex && store.synthesizing && !store.preparingSpeech
                  ? "speaker.wave.2.fill" : "checkmark"
              )
              .foregroundStyle(
                index == store.playingIndex && store.synthesizing && !store.preparingSpeech ? Color.accentColor : .secondary
              )
              .accessibilityLabel(index == store.playingIndex && store.synthesizing && !store.preparingSpeech ? "播放中" : "已生成")
            }.padding(.vertical, 5)
          }
        }.listStyle(.inset(alternatesRowBackgrounds: false))
          .overlay {
            if store.segments.isEmpty {
              ContentUnavailableView("还没有合成片段", systemImage: "waveform",
                description: Text("生成后，句子与播放进度会显示在这里。"))
                .controlSize(.small)
            }
          }
      }.frame(minHeight:130,idealHeight:180,maxHeight:.infinity)
    }
    .safeAreaBar(edge: .bottom, spacing: 0) {
      BottomBar {
        if !store.segments.isEmpty {
          Text("\(store.segments.count) 段").monospacedDigit().foregroundStyle(.secondary)
        }
        Spacer()
        Button(ReadAloudAction.title(reading: store.synthesizing), systemImage: ReadAloudAction.symbol(reading: store.synthesizing)) {
          if store.synthesizing { store.cancelSpeech() }
          else { Task { await store.synthesize(text,speed:speed,volume:volume) } }
        }.buttonStyle(.borderedProminent).controlSize(.large)
          .keyboardShortcut(.return, modifiers: .command)
          .help(ReadAloudAction.help(model: .qwen, reading: store.synthesizing))
          .disabled(text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || store.conversing || store.switchingSpeechModel || store.trainingBreeze)
      }
    }
    .frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
    if inspecting {
      PlaygroundInspector(text: $text, speed: $speed, volume: $volume, comparing: $comparing)
        .frame(minWidth: 280, idealWidth: 320, maxWidth: 390, maxHeight: .infinity)
    }
    }
    .onChange(of: store.compactNavigationExpanded, initial: true) { _, expanded in
      if expanded { inspecting = false }
    }
    .task(id: "\(engine.health != nil)|\(store.trainingBreeze)|\(store.synthesizing)|\(store.conversing)|\(store.recording)|\(store.selectedVoice)") {
      // 试听 speaks with Qwen; come back to it once the engine is idle, on the model the
      // selected voice's fine-tune needs.
      if engine.health != nil { await store.ensureSpeechFamily(breeze: false) }
    }
    .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in
      applicationHidden = true
    }
    .onReceive(NotificationCenter.default.publisher(for: NSApplication.didUnhideNotification)) { _ in
      applicationHidden = false
    }
    .task(id: "\(engine.state)|\(store.selectedTTSModel)|\(store.breezeOptions)|\(store.selectedVoice)|\(store.selectedReference)|\(applicationHidden)|\(text)") {
      voiceReady = false
      preparingVoice = false
      preparationDeferred = false
      // Debounce typing. This plans existing text only; no speech is generated
      // or played until the user presses Play.
      do { try await Task.sleep(for: .milliseconds(400)) } catch { return }
      while !Task.isCancelled && !applicationHidden && (!store.selectedVoice.isEmpty || store.designingVoice) && store.engine.port > 0 {
        if !store.recording && !store.synthesizing && !store.conversing && !store.switchingSpeechModel && !store.trainingBreeze {
          preparingVoice = !voiceReady
          let response = try? await store.engine.raw("/v1/tts/prepare", body: [
            "voice_id": store.selectedVoice, "reference_index": store.selectedReference,
            "preview_text": String(text.prefix(4000)), "complete_preview": text.count <= 4000,
            "breeze": store.breezeOptions.dictionary])
          guard !Task.isCancelled else { return }
          voiceReady = response?["prepared"] as? Bool ?? false
          preparationDeferred = response?["deferred"] as? Bool ?? false
          preparingVoice = false
        }
        do { try await Task.sleep(for: .seconds(25)) } catch { return }
      }
    }
    .navigationSubtitle(playbackStatus)
    .toolbar {
      ToolbarItem {
        Button("导出 WAV", systemImage: "square.and.arrow.up") { store.exportAudio() }
          .help("导出最近一次生成的音频…")
          .disabled(store.audioPath.isEmpty || store.synthesizing)
      }
      ToolbarSpacer(.fixed)
      ToolbarItem {
        Toggle(isOn: Binding(get: { inspecting }, set: { value in
          if value { store.inspectorSpaceRequested = UUID() }
          inspecting = value
        })) {
          Label("声音设置", systemImage: "slider.horizontal.3")
        }.help("显示或隐藏声音设置")
      }
    }
    .sheet(isPresented: $comparing) { ABComparisonView(text: text) }
    .onChange(of: store.selectedVoice) { _, _ in store.selectedReference = 0 }
  }
}

/// The last take's figures, shared by both 朗读 workbenches.
struct SpeechMetricsSection: View {
  @EnvironmentObject private var store: AppState
  var body: some View {
    Section("本次合成") {
      row(.firstSound, store.firstAudio)
      row(.speed, store.rtf)
      row(.audioLength, store.duration)
    }
  }
  private func row(_ metric: SpeechMetric, _ raw: Double) -> some View {
    LabeledContent(metric.name, value: metric.value(raw)).help(metric.help)
  }
}

private struct PlaygroundInspector: View {
  @EnvironmentObject private var store: AppState
  @Binding var text: String
  @Binding var speed: Double
  @Binding var volume: Double
  @Binding var comparing: Bool
  var body: some View {
    Form {
      Section("千问模型") { SpeechModelPicker(family: .qwen) }
      Section("声音") {
        VoicePicker()
        if let voice = store.voices.first(where: { $0.id == store.selectedVoice }) {
          Picker("参考录音", selection: $store.selectedReference) {
            ForEach(Array(voice.references.enumerated()), id: \.offset) { index, reference in
              Text(
                "\(referenceName(reference)) · \(reference.duration_s, specifier: "%.1f") 秒\(index == 0 ? String(localized: "（默认）") : "")"
              ).tag(index)
            }
          }.disabled(store.synthesizing)
        }
        LabeledContent("语速", value: String(format: "%.1f×", speed))
        Slider(value: $speed, in: 0.7...1.3, step: 0.1).accessibilityLabel("语速").disabled(
          store.synthesizing)
        LabeledContent("音量", value: String(format: "%.0f%%", volume * 100))
        Slider(value: $volume, in: 0...1).accessibilityLabel("音量")
          .onChange(of: volume) { _, value in store.playback.volume = Float(value) }
      }
      Section("朗读") {
        Label("边生成边播放", systemImage: "waveform.path")
        Label("按完整句子与标点组织停顿", systemImage: "text.alignleft")
        Text("情绪与腔调跟随所选参考录音。想细调情绪、语气词与声音动作，请把语音模型切换到 Breeze。")
          .font(.caption).foregroundStyle(.secondary)
      }
      SpeechMetricsSection()
      Section {
        Button("A/B 盲听对比…") { comparing = true }.disabled(
          store.voices.count < 2 || store.synthesizing || store.conversing)
        Button("管理音色…") { store.page = .voices }
      }
    }.formStyle(.grouped)
  }
}

struct ConversationView: View {
  @EnvironmentObject private var store: AppState
  @SceneStorage("conversationDraft") private var text = ""
  var body: some View {
    VStack(spacing: 0) {
      ScrollViewReader { proxy in
        ScrollView {
          LazyVStack(alignment: .leading, spacing: 28) {
            ForEach(store.conversation) { line in
              VStack(alignment: .leading, spacing: 8) {
                Label(
                  line.user ? "你" : "Echo",
                  systemImage: line.user ? "person.crop.circle" : "waveform.circle"
                )
                .font(.callout.weight(.semibold)).foregroundStyle(
                  line.user ? Color.secondary : .accentColor)
                Text(line.text.isEmpty ? String(localized: "正在思考…") : line.text).font(.body).lineSpacing(5)
                  .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
              }.id(line.id)
            }
            Color.clear.frame(height: 1).id("latest")
          }.padding(28).frame(maxWidth: 800).frame(maxWidth: .infinity)
        }
        .overlay {
          if store.conversation.isEmpty {
            ContentUnavailableView {
              Label("语音对话", systemImage: "bubble.left.and.bubble.right")
            } description: {
              Text(ConversationCopy.emptyDescription(
                voiceCount: store.voices.count, voiceSelected: !store.selectedVoice.isEmpty,
                designingVoice: store.designingVoice))
            } actions: {
              if !store.conversing {
                Button("开始对话", systemImage: "play.fill") { startOrStop() }.disabled(!canStart)
              }
              if store.voices.isEmpty {
                Button("创建音色…") {
                  store.page = .voices
                  store.newVoiceRequested = true
                }
              }
            }
          }
        }
        .onChange(of: store.conversation.last?.text) { _, _ in
          proxy.scrollTo("latest", anchor: .bottom)
        }
      }
    }
    .safeAreaInset(edge: .bottom, spacing: 0) { composer }
    .navigationSubtitle(ConversationCopy.subtitle(
      switchingModel: store.switchingSpeechModel, conversing: store.conversing, stage: store.conversationStage))
    .toolbar {
      ToolbarItem {
        Button(
          store.conversing ? "结束对话" : "开始对话",
          systemImage: store.conversing ? "stop.fill" : "play.fill"
        ) { startOrStop() }.disabled(!canStart)
      }
      ToolbarItem {
        // The two choices a conversation starts with live here, not in the input bar.
        // Both pickers lock themselves while a conversation runs, as they did there.
        Menu("更多", systemImage: "ellipsis.circle") {
          SpeechModelPicker(showsProgress: false).pickerStyle(.inline)
          if !store.designingVoice { VoicePicker().pickerStyle(.inline) }
          Divider()
          Button("清空对话", systemImage: "trash") { store.conversation = [] }.disabled(
            store.conversing || store.conversation.isEmpty)
          SettingsButton(String(localized: "对话设置…"), pane: "conversation")
        }
        .help("选择语音模型和音色，清空对话，打开对话设置")
      }
    }
  }
  private var canStart: Bool {
    ConversationCopy.canStart(
      voiceSelected: !store.selectedVoice.isEmpty, designingVoice: store.designingVoice,
      synthesizing: store.synthesizing, training: store.trainingBreeze, switchingModel: store.switchingSpeechModel)
  }
  /// One glass bar: microphone, text, interrupt, send. Glass on the buttons marks them as
  /// controls; the text field stays plain so the bar itself reads as the field.
  private var composer: some View {
    HStack(alignment: .bottom, spacing: 10) {
      Button(
        store.conversationMic ? "关闭麦克风" : "开启麦克风",
        systemImage: store.conversationMic ? "mic.fill" : "mic.slash"
      ) {
        store.setConversationMicrophone(!store.conversationMic)
      }.labelStyle(.iconOnly).buttonStyle(.glass).buttonBorderShape(.circle)
        .help(store.conversationMic ? "关闭麦克风" : "开启麦克风")
        .disabled(!store.conversing)
        .frame(minHeight: Self.rowHeight)
      if store.conversationMic {
        DictationMeter(level: store.dictationPresentation.level).frame(height: Self.rowHeight)
      }
      TextField(store.conversing ? "输入消息" : "开始对话后输入消息", text: $text, axis: .vertical)
        .textFieldStyle(.plain).lineLimit(1...5).onSubmit { send() }
        .disabled(!store.conversing)
        .frame(minHeight: Self.rowHeight)
      Button("打断", systemImage: "stop.circle") { store.interruptConversation() }
        .buttonStyle(.glass).buttonBorderShape(.capsule)
        .help("打断当前回复").disabled(!store.conversing)
        .frame(minHeight: Self.rowHeight)
      Button("发送", systemImage: "arrow.up") { send() }.labelStyle(.iconOnly)
        .keyboardShortcut(.return, modifiers: .command)
        .buttonStyle(.glassProminent).buttonBorderShape(.circle)
        .help("发送（⌘↩）")
        .disabled(!store.conversing || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        .frame(minHeight: Self.rowHeight)
    }
    .padding(.horizontal, 12).padding(.vertical, 10)
    .glassEffect(.regular, in: RoundedRectangle(cornerRadius: 20))
    .frame(maxWidth: 820).padding(.horizontal, 20).padding(.bottom, 16)
    .frame(maxWidth: .infinity)
  }
  /// Every item is centred in a row of this height, so the buttons stay on the last line
  /// when the text grows to several lines.
  private static let rowHeight: CGFloat = 32
  private func startOrStop() {
    if store.conversing {
      store.stopConversation()
    } else {
      Task { await store.startConversation() }
    }
  }
  private func send() {
    let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard store.conversing, !value.isEmpty else { return }
    text = ""
    Task { await store.sendConversation(value) }
  }
}
