import AVFoundation
import SwiftUI

/// The inspector's groups, in the order they are shown.
enum VoiceInspectorGroup: String, CaseIterable, Identifiable {
  case references, training, evaluation, source

  var id: String { rawValue }

  var title: String {
    switch self {
    case .references: String(localized: "参考录音")
    case .training: String(localized: "训练")
    case .evaluation: String(localized: "评估")
    case .source: String(localized: "来源")
    }
  }

  /// The one paragraph the training group shows: what training does and what it gives.
  static let trainingExplanation =
    String(localized: "训练会用工作室里核对过的片段微调这个音色，让 Breeze 朗读更像本人。训练时听写优先，Mac 内存不足时会自动暂停。")
}

struct VoiceLibraryView: View {
  @EnvironmentObject private var store: AppState
  @State private var selection: String?
  @State private var query = ""
  // Details are the point of this page, so the inspector starts open.
  @State private var inspecting = true
  @State private var addingReference: Voice?
  @State private var exporting: Voice?
  @State private var confirmExport = false
  @State private var referencePlayer: AVAudioPlayer?
  private var voices: [Voice] {
    store.voices.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
  }
  private var selected: Voice? { voices.first { $0.id == selection } }
  var body: some View {
    Table(voices, selection: $selection) {
      TableColumn("名称") { voice in
        Label {
          HStack {
            Text(voice.name)
            if voice.mode == "local_lora_preview" {
              Text("微调").font(.caption).foregroundStyle(.secondary)
                .help("已用上微调；像不像本人，以试听为准。")
            }
            if store.selectedVoice == voice.id {
              Image(systemName: "checkmark.circle.fill").foregroundStyle(.tint).help("默认音色")
                .accessibilityLabel("默认音色")
            }
          }
        } icon: {
          Image(systemName: "person.wave.2").foregroundStyle(.secondary)
        }
      }.width(min: 180, ideal: 260)
      TableColumn("参考录音") { voice in Text("\(voice.references.count) 条").foregroundStyle(.secondary)
      }.width(80)
      TableColumn("参考时长") { voice in
        Text("\(voice.references.reduce(0) { $0 + $1.duration_s }, specifier: "%.1f") 秒")
          .monospacedDigit().foregroundStyle(.secondary)
      }.width(90)
      TableColumn("来源") { voice in
        Text(voice.source.type == "project" ? "工作室" : "参考录音").foregroundStyle(.secondary)
      }.width(80)
    }
    .tableStyle(.inset(alternatesRowBackgrounds: false))
    .searchable(text: $query, prompt: "搜索音色")
    .overlay {
      if voices.isEmpty {
        ContentUnavailableView {
          Label(query.isEmpty ? "还没有音色" : "没有搜索结果", systemImage: "person.wave.2")
        } description: {
          Text(query.isEmpty ? "录一段话，或导入一段清晰的录音，就能创建音色。" : "试试其他关键词，或清除搜索。")
        } actions: {
          if query.isEmpty {
            Button("创建音色…") { store.newVoiceRequested = true }
          } else {
            Button("清除搜索") { query = "" }
          }
        }
      }
    }
    .navigationSubtitle("\(voices.count) 个音色 · 保存在这台 Mac")
    .onChange(of: store.compactNavigationExpanded, initial: true) { _, expanded in
      if expanded { inspecting = false }
    }
    .inspector(isPresented: $inspecting) {
      Group {
        if let voice = selected {
          voiceDetails(voice)
        } else {
          ContentUnavailableView(
            "选择音色", systemImage: "person.wave.2", description: Text("查看参考录音、训练、评估和来源。"))
        }
      }.inspectorColumnWidth(min: 260, ideal: 300, max: 380)
    }
    .toolbar {
      ToolbarItemGroup {
        Button("创建音色", systemImage: "plus") { store.newVoiceRequested = true }.help("创建音色…（⇧⌘N）")
        Button("导入音色包", systemImage: "square.and.arrow.down") { importVoice() }.help("导入音色包…")
      }
      ToolbarSpacer(.fixed)
      ToolbarItemGroup {
        Button("在朗读中打开", systemImage: "play") { audition() }.help("用所选音色打开朗读").disabled(
          selected == nil || store.synthesizing || store.conversing)
        Menu {
          Button("设为默认音色") { if let selected { store.selectedVoice = selected.id } }
          Button("添加参考录音…") { addingReference = selected }
          Button("自动评估") { if let selected { evaluate(selected) } }
          Divider()
          Button("导出音色包…") { if let selected { requestExport(selected) } }
        } label: {
          Label("更多操作", systemImage: "ellipsis.circle")
        }.help("更多操作").accessibilityLabel("更多操作").disabled(selected == nil)
      }
      ToolbarSpacer(.fixed)
      ToolbarItem {
        Button("检查器", systemImage: "sidebar.right") {
          if !inspecting { store.inspectorSpaceRequested = UUID() }
          inspecting.toggle()
        }.help(inspecting ? "隐藏音色信息" : "显示音色信息")
      }
    }
    .sheet(isPresented: $store.newVoiceRequested) { CreateVoiceSheet() }
    .sheet(item: $addingReference) { ReferenceSheet(voice: $0) }
    .alert("导出第三方音色", isPresented: $confirmExport) {
      Button("取消", role: .cancel) {}
      Button("确认并导出") { if let exporting { export(exporting, ack: true) } }.keyboardShortcut(.defaultAction)
    } message: {
      Text("这个音色来自第三方素材：仅限个人、非商业用途，不用于冒充他人、欺骗或传播，请确认使用范围后再导出。")
    }
    .onAppear { if selection == nil { selection = store.voices.first?.id } }
    .onChange(of: query) { _, _ in
      if !voices.contains(where: { $0.id == selection }) { selection = voices.first?.id }
    }
    .onChange(of: store.voices.map(\.id)) { _, ids in
      if selection == nil || !ids.contains(selection ?? "") { selection = ids.first }
    }
    .onDisappear { referencePlayer?.stop() }
  }

  private func voiceDetails(_ voice: Voice) -> some View {
    VStack(alignment: .leading, spacing: 0) {
      VStack(alignment: .leading, spacing: 10) {
        DetailHeading(title: voice.name, subtitle: String(localized: "保存在这台 Mac"))
        Button("在朗读中打开", systemImage: "play.circle") { audition() }.disabled(
          store.synthesizing || store.conversing)
      }.padding(.horizontal, 20).padding(.top, 16).padding(.bottom, 4)
      Form {
        ForEach(VoiceInspectorGroup.allCases) { group in
          Section(group.title) {
            switch group {
            case .references: referencesGroup(voice)
            case .training: trainingGroup(voice)
            case .evaluation: evaluationGroup(voice)
            case .source: sourceGroup(voice)
            }
          }
        }
      // The heading above shares the inspector's own background with the groups.
      }.formStyle(.grouped).scrollContentBackground(.hidden)
    }
  }

  @ViewBuilder private func referencesGroup(_ voice: Voice) -> some View {
    ForEach(Array(voice.references.enumerated()), id: \.offset) { index, reference in
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text(referenceName(reference)).font(.headline)
          if index == 0 {
            // references[0] is what synthesis and both fine-tunes use by default.
            Label("当前参考录音", systemImage: "checkmark.seal.fill")
              .font(.caption.weight(.semibold)).foregroundStyle(Color.accentColor)
              .padding(.horizontal, 7).padding(.vertical, 2)
              .background(Capsule().fill(Color.accentColor.opacity(0.12)))
              .help("朗读和微调默认使用这条参考录音")
          }
          Spacer()
          Text("\(reference.duration_s, specifier: "%.1f") 秒").foregroundStyle(.secondary)
          Button {
            playReference(voice, index: index)
          } label: {
            Image(systemName: "play.circle")
          }.buttonStyle(.borderless).help("试听这条参考录音").accessibilityLabel("试听这条参考录音")
        }
        Text(reference.text).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
        if let provenance = referenceProvenance(reference) {
          Label(provenance, systemImage: "waveform.badge.plus")
            .font(.caption).foregroundStyle(.secondary)
        }
      }.padding(.vertical, 3)
    }
    Button("添加…", systemImage: "plus") { addingReference = voice }.help("添加参考录音…")
  }

  @ViewBuilder private func trainingGroup(_ voice: Voice) -> some View {
    // The state is one line; what it implies sits in its tooltip so the group keeps
    // a single paragraph of explanation.
    if voice.breeze_fine_tune?.enabled == false {
      Label("参考录音已更换，旧微调已停用", systemImage: "exclamationmark.triangle")
        .help("现在 Breeze 直接使用新的参考录音；重新训练后会得到新的微调。")
    } else if let tuning = voice.breeze_fine_tune {
      Label("微调已就绪", systemImage: "checkmark.circle")
        .help("用 Breeze 朗读时，可以在声音设置里对比微调和参考录音的效果；像不像本人，以试听为准。")
      LabeledContent(
        "训练素材", value: String(format: String(localized: "%d 段 · %.1f 秒"), tuning.training_clips, tuning.reviewed_seconds))
      LabeledContent("独立验证", value: String(localized: "%lld 段（素材）", defaultValue: "\(tuning.validation_clips) 段"))
    } else {
      Label("还没有微调", systemImage: "circle.dashed").foregroundStyle(.secondary)
        .help("现在 Breeze 直接使用参考录音。")
    }
    Text(VoiceInspectorGroup.trainingExplanation).font(.caption).foregroundStyle(.secondary)
    if store.trainingBreeze {
      ProgressView(value: store.activeJob?.progress ?? 0)
      Text(store.activeJob?.message ?? String(localized: "正在准备训练素材…")).font(.caption).foregroundStyle(.secondary)
    }
    Button(voice.breeze_fine_tune == nil ? "开始训练" : "重新训练") {
      Task { await store.trainBreezeVoice(voice.id) }
    }
    .disabled(store.trainingBreeze || store.recording || store.synthesizing || store.conversing)
    .help("只更新 Breeze 的微调，千问的微调单独保留。")
  }

  @ViewBuilder private func evaluationGroup(_ voice: Voice) -> some View {
    if let evaluation = voice.eval {
      LabeledContent("说话人相似度", value: String(format: "%.3f", evaluation.speaker_sim))
      LabeledContent("文字错误率", value: String(format: "%.1f%%", evaluation.cer * 100))
      LabeledContent("生成速度", value: String(format: "%.2f", evaluation.rtf))
        .help("实时系数：生成用时与音频时长之比，越小越快。")
      LabeledContent("开始出声用时", value: String(format: String(localized: "%.0f 毫秒"), evaluation.first_audio_ms))
        .help("首包延迟")
    } else {
      Text("还没有评估结果。").foregroundStyle(.secondary)
    }
    Button("自动评估") { evaluate(voice) }
  }

  @ViewBuilder private func sourceGroup(_ voice: Voice) -> some View {
    LabeledContent("来源", value: voice.source.third_party_media ? String(localized: "第三方素材") : String(localized: "参考录音"))
    Button("在访达中显示") {
      if let root = store.engine.health?.data_root {
        NSWorkspace.shared.activateFileViewerSelecting([
          URL(fileURLWithPath: root).appendingPathComponent("voices/\(voice.id)/voice.json")
        ])
      }
    }
  }
  private func audition() {
    guard let selected else { return }
    store.selectedVoice = selected.id
    store.page = .playground
  }
  private func importVoice() {
    guard let file = store.pickFile() else { return }
    Task {
      await store.perform {
        let voice: Voice = try await store.engine.call(
          "/v1/voices", method: "POST", body: ["voicepack": file.path])
        await store.refresh()
        selection = voice.id
      }
    }
  }
  private func evaluate(_ voice: Voice) {
    Task {
      await store.perform {
        let initial: Job = try await store.engine.call(
          "/v1/eval/voice", method: "POST", body: ["voice_id": voice.id])
        try await store.engine.awaitJob(initial) { store.activeJob = $0 }
        await store.refresh()
      }
    }
  }
  private func requestExport(_ voice: Voice) {
    exporting = voice
    if voice.source.third_party_media { confirmExport = true } else { export(voice, ack: false) }
  }
  private func export(_ voice: Voice, ack: Bool) {
    Task {
      await store.perform {
        let result = try await store.engine.raw(
          "/v1/voices/\(voice.id)/export", body: ["usage_ack": ack])
        if let path = result["path"] as? String {
          NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        }
      }
    }
  }
  private func playReference(_ voice: Voice, index: Int) {
    guard let root = store.engine.health?.data_root else { return }
    do {
      referencePlayer = try AVAudioPlayer(
        contentsOf: URL(fileURLWithPath: root).appendingPathComponent(
          "voices/\(voice.id)/\(voice.references[index].audio)"))
      referencePlayer?.play()
    } catch { store.error = error.localizedDescription }
  }
}

struct CreateVoiceSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  var projectID: String? = nil
  var clip: Clip? = nil
  var thirdPartyDefault = false
  @State private var recordingSheet = false
  @State private var name = ""
  @State private var path = ""
  @State private var text = ""
  @State private var thirdParty = false
  @State private var ack = false
  @State private var busy = false
  @State private var failure: String?
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(
        title: String(localized: "创建音色"),
        subtitle: clip == nil ? String(localized: "录一段话，或选择一段清晰的录音，短句也可以。") : String(localized: "用选中的片段作为参考录音，短句也可以。"))
      Form {
        Section {
          TextField("名称", text: $name)
          if let clip {
            LabeledContent("参考录音", value: String(format: String(localized: "%.1f 秒"), clip.dur_s))
          } else {
            LabeledContent("参考录音") {
              Text(path.isEmpty ? String(localized: "未选择") : URL(fileURLWithPath: path).lastPathComponent).lineLimit(1)
                .truncationMode(.middle).foregroundStyle(.secondary)
              Button("选择…") { path = store.pickFile()?.path ?? path }
              Button("录音…") { recordingSheet = true }
            }
          }
        }
        Section {
          TextEditor(text: $text).font(.body).scrollContentBackground(.hidden).padding(6).frame(
            minHeight: 100
          ).accessibilityLabel("录音原文")
        } header: {
          Text("录音原文")
        } footer: {
          Text("文字应与录音逐字一致。")
        }
        Section {
          Toggle("来自影视剧等第三方素材", isOn: $thirdParty)
          if thirdParty { Toggle("仅限个人、非商业用途；不用于冒充、欺骗或传播", isOn: $ack) }
        }
      }.formStyle(.grouped)
      BottomBar {
        if busy {
          ProgressView().controlSize(.small)
          Text("正在创建…")
        }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction).disabled(busy)
        Button("创建") { create() }.keyboardShortcut(.defaultAction).disabled(
          busy || name.trimmingCharacters(in: .whitespaces).isEmpty || text.isEmpty
            || (clip == nil && path.isEmpty) || (thirdParty && !ack))
      }
    }.frame(width: 580, height: 510).localFailure($failure).interactiveDismissDisabled(busy)
      .onAppear {
        if let clip {
          text = clip.text
          thirdParty = thirdPartyDefault
        }
      }
      .sheet(isPresented: $recordingSheet) {
        RecorderSheet { url, transcript in
          path = url.path
          text = transcript
        }
      }
  }
  private func create() {
    busy = true
    Task {
      await withLocalError($failure) {
        var body: [String: Any] = [
          "name": name, "text": text, "third_party_media": thirdParty, "usage_ack": ack,
        ]
        if let clip, let projectID {
          body["clip_id"] = clip.id
          body["project_id"] = projectID
        } else {
          body["audio_path"] = path
        }
        let voice: Voice = try await store.engine.call("/v1/voices", method: "POST", body: body)
        await store.refresh()
        store.selectedVoice = voice.id
        store.newVoiceRequested = false
        dismiss()
        store.page = .playground
      }
      busy = false
    }
  }
}
