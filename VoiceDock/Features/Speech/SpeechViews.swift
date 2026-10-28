import SwiftUI

struct PlaygroundView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @State private var applicationHidden = NSApp.isHidden
  @AppStorage("playgroundText") private var text = "你好，欢迎来到 VoiceDock。把想说的话写在这里，让每一个句子，自然地发声。"
  @State private var comparing = false
  @State private var inspecting = false
  @State private var voiceReady = false
  @State private var preparingVoice = false
  @State private var preparationDeferred = false
  @SceneStorage("playgroundSpeed") private var speed = 1.0
  @SceneStorage("playgroundVolume") private var volume = 0.8
  private var playbackStatus: String {
    if store.remotePlaying { return "机器人任务 · \(store.remoteVoiceName)" }
    if store.preparingSpeech { return "正在生成" }
    if store.synthesizing { return "正在播放" }
    if preparingVoice { return "正在准备音色…" }
    if voiceReady { return "声音已就绪" }
    if preparationDeferred { return "等待空闲内存…" }
    return "准备就绪"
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
          Spacer()
          VStack(alignment: .trailing, spacing: 6) {
            SpeechModelPicker().labelsHidden()
            if !store.designingVoice { VoicePicker().labelsHidden() }
          }.frame(maxWidth: 270)
        }.padding(.horizontal,24).padding(.top,22).padding(.bottom,16)
        TextEditor(text:$text).font(.system(size:15)).lineSpacing(6)
          .scrollContentBackground(.hidden).padding(14)
          .background(AppSurface.content,in:RoundedRectangle(cornerRadius:10))
          .overlay { RoundedRectangle(cornerRadius:10).strokeBorder(.separator.opacity(0.3),lineWidth:0.5) }
          .padding(.horizontal,24).accessibilityLabel("合成文本")
        HStack {
          Text("\(text.count) 字").monospacedDigit()
          Spacer()
          Button("声音设置",systemImage:"slider.horizontal.3") { inspecting=true }
            .buttonStyle(.borderless)
        }.font(.caption).foregroundStyle(.secondary).padding(.horizontal,26).padding(.vertical,12)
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
              HStack(spacing:14) {
                Image(systemName:"waveform").font(.title2).foregroundStyle(.tertiary)
                VStack(alignment:.leading,spacing:4) {
                  Text("尚无合成片段").font(.callout)
                  Text("生成后，句子与播放进度会显示在这里。").font(.caption).foregroundStyle(.secondary)
                }
              }.frame(maxWidth:.infinity,maxHeight:.infinity)
            }
          }
      }.frame(minHeight:130,idealHeight:180,maxHeight:.infinity)
    }
    .safeAreaInset(edge: .bottom, spacing: 0) {
      BottomBar {
        Image(systemName:store.preparingSpeech ? "waveform" : store.synthesizing ? "speaker.wave.2" : "speaker").foregroundStyle(.secondary)
        Text(playbackStatus)
          .foregroundStyle(.secondary).lineLimit(1)
        Spacer()
        if store.duration > 0 { Text("\(store.duration,specifier:"%.1f") 秒").monospacedDigit().foregroundStyle(.secondary) }
        Button(store.synthesizing ? "停止" : "生成并播放",systemImage:store.synthesizing ? "stop.fill" : "play.fill") {
          if store.synthesizing { store.cancelSpeech() }
          else { Task { await store.synthesize(text,speed:speed,volume:volume) } }
        }.buttonStyle(.borderedProminent)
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
    .toolbar {
      ToolbarItemGroup {
        Button(
          store.synthesizing ? "停止" : "播放",
          systemImage: store.synthesizing ? "stop.fill" : "play.fill"
        ) {
          if store.synthesizing {
            store.cancelSpeech()
          } else {
            Task { await store.synthesize(text, speed: speed, volume: volume) }
          }
        }.disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || store.conversing || store.switchingSpeechModel || store.trainingBreeze)
          .help("合成并播放")
        Button("导出 WAV", systemImage: "square.and.arrow.up") { store.exportAudio() }.disabled(
          store.audioPath.isEmpty || store.synthesizing)
        Button("检查器", systemImage: "sidebar.right") {
          if !inspecting { store.inspectorSpaceRequested = UUID() }
          inspecting.toggle()
        }.help("显示声音设置")
      }
    }
    .sheet(isPresented: $comparing) { ABComparisonView(text: text) }
    .onChange(of: store.selectedVoice) { _, _ in store.selectedReference = 0 }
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
      Section("语音模型") { SpeechModelPicker() }
      Section("声音") {
        if !store.designingVoice { VoicePicker() }
        if !store.designingVoice, let voice = store.voices.first(where: { $0.id == store.selectedVoice }) {
          Picker("参考语气", selection: $store.selectedReference) {
            ForEach(Array(voice.references.enumerated()), id: \.offset) { index, reference in
              Text(
                "\(emotionName(reference.emotion)) · \(reference.duration_s, specifier: "%.1f") 秒"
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
      if store.selectedTTSModel == "tts-breeze" {
        BreezeControls { tag in text += tag }
      } else { Section("朗读") {
        Label("同一文本保持稳定演绎", systemImage: "waveform.path")
        Label("按完整句子与标点组织停顿", systemImage: "text.alignleft")
        Text("情绪与腔调跟随所选参考录音。想换一种表达，可以选用相应语气的参考片段。")
          .font(.caption).foregroundStyle(.secondary)
      }
      }
      Section("本次合成") {
        LabeledContent(
          "首包延迟", value: store.firstAudio > 0 ? String(format: "%.0f ms", store.firstAudio) : "—")
        LabeledContent("实时系数", value: store.rtf > 0 ? String(format: "%.2f", store.rtf) : "—")
        LabeledContent(
          "生成时长", value: store.duration > 0 ? String(format: "%.1f 秒", store.duration) : "—")
      }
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
                  line.user ? "你" : "VoiceDock",
                  systemImage: line.user ? "person.crop.circle" : "waveform.circle"
                )
                .font(.callout.weight(.semibold)).foregroundStyle(
                  line.user ? Color.secondary : .accentColor)
                Text(line.text.isEmpty ? "正在思考…" : line.text).font(.body).lineSpacing(5)
                  .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
              }.id(line.id)
            }
            Color.clear.frame(height: 1).id("latest")
          }.padding(28).frame(maxWidth: 800).frame(maxWidth: .infinity)
        }
        .overlay {
          if store.conversation.isEmpty {
            ContentUnavailableView {
              Label("本地语音对话", systemImage: "bubble.left.and.bubble.right")
            } description: {
              Text("选择音色并开始对话。\n可以输入文字，也可以开启麦克风直接说话。")
            } actions: {
              if !store.conversing {
                Button("开始对话", systemImage: "play.fill") { startOrStop() }.disabled(
                  (store.selectedVoice.isEmpty && !store.designingVoice) || store.synthesizing || store.trainingBreeze || store.switchingSpeechModel)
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
      Divider()
      VStack(spacing: 10) {
        HStack(spacing: 10) {
          TextField(store.conversing ? "输入消息" : "开始对话后输入消息", text: $text, axis: .vertical)
            .textFieldStyle(.plain).lineLimit(1...5).padding(.vertical,6).onSubmit { send() }.disabled(
              !store.conversing)
          Button("发送", systemImage: "arrow.up") { send() }.labelStyle(.iconOnly).keyboardShortcut(
            .return, modifiers: .command
          )
          .buttonStyle(.borderedProminent).buttonBorderShape(.circle)
          .disabled(
            !store.conversing || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }.padding(10).background(AppSurface.content,in:RoundedRectangle(cornerRadius:12))
          .overlay { RoundedRectangle(cornerRadius:12).strokeBorder(.separator.opacity(0.35),lineWidth:0.5) }
        HStack(spacing: 10) {
          Button(
            store.conversationMic ? "关闭麦克风" : "开启麦克风",
            systemImage: store.conversationMic ? "mic.fill" : "mic.slash"
          ) {
            store.setConversationMicrophone(!store.conversationMic)
          }.disabled(!store.conversing)
          if store.conversationMic { DictationMeter(level: store.dictationPresentation.level) }
          Text(store.conversing ? store.conversationStage : "对话在这台 Mac 上处理").font(.caption)
            .foregroundStyle(.secondary).lineLimit(1)
          Spacer()
          Button("打断", systemImage: "stop.circle") { store.interruptConversation() }.disabled(
            !store.conversing)
        }.controlSize(.small)
      }.padding(16).frame(maxWidth: 850).frame(maxWidth: .infinity).background(.bar)
    }
    .toolbar {
      ToolbarItem {
        SpeechModelPicker().frame(maxWidth: 250)
      }
      ToolbarItem { if !store.designingVoice { VoicePicker().frame(maxWidth: 220) } }
      ToolbarItem {
        Button(
          store.conversing ? "结束对话" : "开始对话",
          systemImage: store.conversing ? "stop.fill" : "play.fill"
        ) { startOrStop() }.disabled(store.synthesizing || (store.selectedVoice.isEmpty && !store.designingVoice) || store.trainingBreeze || store.switchingSpeechModel)
      }
      ToolbarItem {
        Menu {
          Button("清空对话", systemImage: "trash") { store.conversation = [] }.disabled(
            store.conversing || store.conversation.isEmpty)
          SettingsButton("对话设置…", pane: "conversation")
        } label: {
          Label("对话操作", systemImage: "ellipsis.circle")
        }
      }
    }
  }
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
