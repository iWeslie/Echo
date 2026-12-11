import ServiceManagement
import SwiftUI

struct SettingsView: View {
  var loadsSettings = true
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @EnvironmentObject private var permissions: PermissionsCenter
  @Environment(\.openWindow) private var openWindow
  @AppStorage("settingsTab") private var tab = "general"
  @AppStorage("inputDevice") private var inputDevice = ""
  @AppStorage("outputDevice") private var outputDevice = ""
  @AppStorage("appearance") private var appearance = "system"
  @AppStorage("hudPosition") private var hudPosition = "bottom"
  @AppStorage("shortcut") private var shortcut = "fn"
  @AppStorage("hotkeyToggle") private var toggle = false
  @AppStorage("customKeyCode") private var customKeyCode = 0
  @AppStorage("customKeyFlags") private var customKeyFlags = 0
  @AppStorage("holdThreshold") private var hold = 250.0
  @AppStorage("welcomed") private var welcomed = false
  @AppStorage(DebugModePreferences.mode) private var debugMode = true
  @AppStorage(DebugModePreferences.performance) private var debugPerformance = true
  @State private var exportText = false
  @State private var exportingDebug = false
  @StateObject private var focusProbe = DictationFocusProbe.shared
  @AppStorage(DictationTextTrace.preferenceKey) private var textTrace = false
  @State private var prompt = String(localized: "你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。")
  @State private var rules = AppRules.all
  @State private var saved = false
  @State private var cleanup = false
  @State private var historyDays = 30
  @State private var memoryProfile = "standard"
  @State private var devices = AudioDevices.all()
  @State private var launchAtLogin = false
  @State private var language = InterfaceLanguage.stored()
  @State private var recognitionLanguage = "zh"
  @State private var robotEnabled = false
  @State private var robotPort = 8765
  @State private var robotToken = ""
  @State private var clearHistory = false
  @State private var ready = false
  @State private var preparingModels = false
  @State private var downloadEndpoint = "https://huggingface.co"
  @State private var downloadChoice = "official"
  @State private var sourceSaved = false
  @State private var selfTest = false
  @State private var addingRule = false
  @State private var memoryHistory = false

  private var route: SettingsLayout.Route { SettingsLayout.route(for: tab) }

  var body: some View {
    NavigationSplitView {
      List(selection: Binding<String?>(get: { route.pane }, set: { if let value = $0 { tab = value } })) {
        ForEach(SettingsCategory.all) { category in settingsRow(category) }
      }.listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min: 185, ideal: 200, max: 240)
        .toolbar(removing: .sidebarToggle)
        .safeAreaInset(edge: .bottom) {
          HStack(spacing: 7) {
            Image(systemName: "desktopcomputer").foregroundStyle(.tertiary).accessibilityHidden(true)
            Text(SettingsLayout.footnote).font(.caption).foregroundStyle(.secondary)
            Spacer(minLength: 0)
          }.padding(14)
        }
    } detail: {
      let category = SettingsCategory.pane(route.pane)
      Group {
        switch route.pane {
        case "dictation": pane(category) { dictationRows($0) }
        case "models": pane(category) { modelRows($0) }
        case "conversation": pane(category) { conversationRows($0) }
        case "privacy": pane(category) { privacyRows($0) }
        default:
          if route.advanced {
            pane(category, title: String(localized: "高级"), advanced: true) { advancedRows($0) }
          } else {
            pane(category) { generalRows($0) }
          }
        }
      }
      .scrollContentBackground(.hidden)
      .frame(maxWidth: 720, maxHeight: .infinity)
      .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
      .navigationTitle(route.advanced ? String(localized: "高级") : category.title)
    }
    .navigationSplitViewStyle(.balanced)
    .frame(minWidth: 800, idealWidth: 880, minHeight: 570, idealHeight: 680)
    .sheet(isPresented: $selfTest) { SelfTestSheet() }
    .sheet(isPresented: $memoryHistory) { MemoryHistorySheet() }
    .sheet(isPresented: $addingRule) {
      AppRulePicker(existing: Set(rules.map(\.id))) { rules.append($0) }
    }
    .task { if loadsSettings { await load() } }
    .task(id: tab) {
      guard loadsSettings,tab == "models" else { return }
      while !Task.isCancelled {
        engine.health = try? await engine.get("/v1/health")
        do { try await Task.sleep(for: .seconds(10)) } catch { return }
      }
    }
    .onChange(of: debugMode) { _, value in
      if !value { focusProbe.cancel() }
      if loadsSettings { store.debug.applySettings() }
    }
    .onChange(of: debugPerformance) { _, _ in if loadsSettings { store.debug.applySettings() } }
    .onChange(of: rules) { _, value in AppRules.all = value }
    .onChange(of: shortcut) { _, _ in applyHotkey() }
    .onChange(of: toggle) { _, _ in applyHotkey() }
    .onChange(of: hold) { _, _ in applyHotkey() }
    .onChange(of: customKeyCode) { _, _ in applyHotkey() }
    .onChange(of: customKeyFlags) { _, _ in applyHotkey() }
    .onChange(of: store.saveHistory) { _, _ in saveHistorySettings() }
    .onChange(of: historyDays) { _, _ in saveHistorySettings() }
    .onChange(of: prompt) { _, _ in saved = false }
    .onChange(of: cleanup) { _, _ in saved = false }
    .alert("清空听写历史？", isPresented: $clearHistory) {
      Button("取消", role: .cancel) {}
      Button("清空历史", role: .destructive) {
        Task {
          await store.perform {
            _ = try await engine.raw("/v1/history", method: "DELETE")
            await store.refresh()
          }
        }
      }
    } message: {
      Text("此操作会删除保存在这台 Mac 上的听写记录。")
    }
    .errorAlert($store.error, engineReady: engine.health != nil || engine.isStarting) { recovery in
      switch recovery {
      case .none: break
      case .reconnectEngine:
        Task {
          await engine.start()
          await store.refresh()
        }
      case .openMicrophoneSettings: permissions.open("Microphone")
      }
    }
  }

  private func settingsRow(_ category: SettingsCategory) -> some View {
    HStack(spacing: 10) {
      SettingsSymbol(name: category.icon, color: category.color)
      Text(category.title)
    }.padding(.vertical, 3).tag(category.id)
  }

  /// A pane laid out from the table: one grouped section per group, in the table's order,
  /// with the pane's large title above the first group so that it scrolls with the content.
  private func pane<Rows: View>(
    _ category: SettingsCategory, title: String? = nil, advanced: Bool = false,
    @ViewBuilder rows: @escaping (SettingsGroup) -> Rows
  ) -> some View {
    let groups = category.groups.filter { $0.advanced == advanced && shows($0) }
    return Form {
      ForEach(groups) { group in
        let first = group.id == groups.first?.id
        Section {
          rows(group)
        } header: {
          SettingsGroupHeader(
            pane: first ? title ?? category.title : nil, title: group.title,
            back: first && advanced ? { tab = category.id } : nil, backTitle: category.title)
        } footer: {
          SettingsGroupFooter(note: note(group), more: group.more)
        }
      }
    }.formStyle(.grouped)
  }

  private func shows(_ group: SettingsGroup) -> Bool {
    group.id != "performance" || (debugMode && debugPerformance)
  }

  /// The shortcut note describes holding; it does not apply while press-to-toggle is on.
  private func note(_ group: SettingsGroup) -> String {
    group.id == "shortcut" && shortcut != "fn" && toggle ? "" : group.note
  }

  private func titled(_ title: String, _ detail: String) -> some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(title)
      Text(detail).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }
  }

  // MARK: 通用

  @ViewBuilder private func generalRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "appearance": appearanceRows
    case "audio": audioRows
    case "about":
      LabeledContent("版本", value: versionDescription)
      LabeledContent("处理方式", value: String(localized: "这台 Mac · Apple Silicon"))
    case "more":
      LabeledContent("模型、权限和试说一句") {
        Button("重新打开首次引导…") {
          welcomed = false
          openWindow(id: "main")
          NSApp.activate(ignoringOtherApps: true)
        }
      }
      LabeledContent("调试、机器人桥接、诊断和项目位置") {
        Button("高级…") { tab = SettingsLayout.advancedID }
      }
    default: EmptyView()
    }
  }

  @ViewBuilder private var appearanceRows: some View {
    Picker("外观", selection: $appearance) {
      Text("跟随系统").tag("system")
      Text("浅色").tag("light")
      Text("深色").tag("dark")
    }
    Picker("语言", selection: $language) {
      ForEach(InterfaceLanguage.allCases) { Text($0.title).tag($0) }
    }
    .onChange(of: language) { _, value in value.store() }
    .accessibilityIdentifier("interfaceLanguagePicker")
    if InterfaceLanguage.changesOnReopen(language) {
      Text("重新打开 Echo 后，界面会换成所选的语言。").font(.caption).foregroundStyle(.secondary)
    }
    Toggle("登录时打开 Echo", isOn: $launchAtLogin).onChange(of: launchAtLogin) { _, value in
      guard ready else { return }
      do {
        if value {
          try SMAppService.mainApp.register()
        } else {
          try SMAppService.mainApp.unregister()
        }
      } catch {
        store.error = error.localizedDescription
        launchAtLogin = SMAppService.mainApp.status == .enabled
      }
    }
  }

  private var audioRows: some View {
    // Device choices take effect immediately, like System Settings; the rows are
    // disabled while audio is live, so a switch never interrupts capture or speech.
    Group {
      Picker("麦克风", selection: $inputDevice) {
        Text("系统默认").tag("")
        ForEach(devices.filter(\.input)) { Text($0.name).tag($0.id) }
      }.onChange(of: inputDevice) { _, _ in applyAudioDevices() }
      Picker("扬声器", selection: $outputDevice) {
        Text("系统默认").tag("")
        ForEach(devices.filter(\.output)) { Text($0.name).tag($0.id) }
      }.onChange(of: outputDevice) { _, _ in applyAudioDevices() }
      if devices.first(where: { $0.id == inputDevice })?.bluetooth == true {
        Label("蓝牙麦克风可能进入通话模式，音质会下降，可以改用 Mac 内建麦克风。", systemImage: "info.circle").font(.callout)
          .foregroundStyle(.secondary)
      }
      Button("刷新列表") { devices = AudioDevices.all() }
    }.disabled(store.recording || store.conversing || store.synthesizing)
  }

  private var versionDescription: String {
    let info = Bundle.main.infoDictionary
    let version = info?["CFBundleShortVersionString"] as? String ?? "1.0"
    let build = info?["CFBundleVersion"] as? String ?? ""
    return build.isEmpty ? version : "\(version)（\(build)）"
  }
  private func applyAudioDevices() {
    guard ready, !store.recording, !store.conversing, !store.synthesizing else { return }
    store.capture.stop()
    store.playback.stop()
    store.prepareMicrophone()
  }

  // MARK: 听写

  @ViewBuilder private func dictationRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "shortcut": shortcutRows
    case "cleanup": cleanupRows
    case "recognition": recognitionRows
    case "history": historyRows
    case "rules": ruleRows
    default: EmptyView()
    }
  }

  @ViewBuilder private var shortcutRows: some View {
    Picker("听写快捷键", selection: $shortcut) {
      Text("Fn / 地球键").tag("fn")
      Text("右 Option").tag("option")
      Text("右 Command").tag("command")
      Text("自定义组合键").tag("custom")
    }
    if shortcut == "custom" {
      LabeledContent("组合键") { ShortcutRecorder().frame(width: 200, height: 28) }
    }
    if shortcut != "fn" {
      Toggle("按一下开始，再按一下结束", isOn: $toggle)
      LabeledContent("长按阈值") {
        Slider(value: $hold, in: 100...600, step: 50).frame(width: 200).accessibilityLabel("长按阈值")
        Text("\(Int(hold)) ms").monospacedDigit().frame(width: 60, alignment: .trailing)
      }.disabled(toggle)
    }
    Picker("浮动听写条", selection: $hudPosition) {
      Text("屏幕底部").tag("bottom")
      Text("跟随光标").tag("caret")
    }
    LabeledContent("听写光效") {
      Button("调试光效…") { SiriGlassTunerWindowController.shared.show() }
    }
  }

  @ViewBuilder private var cleanupRows: some View {
    Toggle("自动清理语气词", isOn: $store.removeFillers)
      .accessibilityHint("默认开启，修改后从下一次听写生效")
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Text("效果示例").font(.caption.weight(.medium)).foregroundStyle(.secondary)
        Spacer()
        Label(store.removeFillers ? "轻量清理" : "原样输出",
              systemImage: store.removeFillers ? "checkmark.circle.fill" : "waveform")
          .font(.caption).foregroundStyle(store.removeFillers ? Color.accentColor : Color.secondary)
      }
      HStack(alignment: .center, spacing: 14) {
        VStack(alignment: .leading, spacing: 6) {
          Text("说出的话").font(.caption).foregroundStyle(.secondary)
          Text("呃我想，嗯，然后，然后明天再确认。")
            .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity, alignment: .leading)
        Image(systemName: "arrow.right").foregroundStyle(.tertiary)
          .accessibilityHidden(true)
        VStack(alignment: .leading, spacing: 6) {
          Text("输出的文字").font(.caption).foregroundStyle(.secondary)
          Text(store.removeFillers ? "我想，然后明天再确认。" : "呃我想，嗯，然后，然后明天再确认。")
            .fixedSize(horizontal: false, vertical: true)
        }.frame(maxWidth: .infinity, alignment: .leading)
      }
    }
    .padding(.vertical, 4)
    .accessibilityElement(children: .combine)
    Toggle("上下文纠错", isOn: $store.contextCorrection)
      .onChange(of: store.contextCorrection) { _, _ in Task { await store.prepareRecognition() } }
    LabeledContent("本地纠错模型", value: store.contextCorrectionStatus(engine.health))
      .id(store.contextCorrectionStatus(engine.health))
  }

  @ViewBuilder private var recognitionRows: some View {
    Picker("识别语言", selection: $recognitionLanguage) {
      Text("中文、英文（可混说）").tag("zh")
      Text("英文").tag("en")
    }
    .onChange(of: recognitionLanguage) { _, value in
      guard ready else { return }
      Task {
        await store.perform { _ = try await engine.raw("/v1/config", body: ["asr_language": value]) }
        // A refused change (dictation in progress) leaves the engine's choice in place.
        if let config = try? await engine.raw("/v1/config", method: "GET"), let saved = config["asr_language"] as? String,
          saved != recognitionLanguage
        {
          recognitionLanguage = saved
        }
      }
    }
    .accessibilityIdentifier("recognitionLanguagePicker")
    Picker("输入时机", selection: $store.insertionMode) {
      Text("边说边输入").tag("stream")
      Text("说完后一次输入").tag("final")
      Text("按句输入").tag("sentence")
    }
    Toggle("读取光标前的上下文", isOn: $store.readContext)
      .disabled(shortcut == "fn")
    Toggle("结束时再识别一遍", isOn: $store.twoPass)
    Picker("收尾方式", selection: $store.fullRefinement) {
      Text("快速完成").tag(false)
      Text("完整复核").tag(true)
    }.disabled(!store.twoPass)
    TextField("热词", text: $store.hotwords, prompt: Text("人名或专有名词，用逗号分隔"))
  }

  @ViewBuilder private var historyRows: some View {
    Toggle("保留听写历史", isOn: $store.saveHistory)
    Picker("自动删除", selection: $historyDays) {
      Text("7 天后").tag(7)
      Text("30 天后").tag(30)
      Text("90 天后").tag(90)
      Text("永不").tag(0)
    }.disabled(!store.saveHistory)
    Button("清空历史…", role: .destructive) { clearHistory = true }.disabled(
      store.history.isEmpty)
  }

  @ViewBuilder private var ruleRows: some View {
    ForEach($rules) { $rule in
      DisclosureGroup {
        Toggle("在此应用中启用听写", isOn: $rule.enabled)
        Picker("输入方式", selection: $rule.method) {
          Text("自动").tag("auto")
          Text("辅助功能").tag("ax")
          Text("模拟键入").tag("unicode")
        }
        Toggle("读取上下文", isOn: $rule.readContext)
        Button("移除规则", role: .destructive) { rules.removeAll { $0.id == rule.id } }
      } label: {
        Label(rule.name, systemImage: "app")
      }
    }
    Button("添加应用…") {
      addingRule = true
    }
  }

  // MARK: 模型

  @ViewBuilder private func modelRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "source": sourceRows
    case "profile": profileRows
    case "asr": ASRModelSection()
    case "tts": SpeechModelPicker()
    case "memory": memoryRows
    case "download": downloadRows
    default:
      // One catalogue group per model role; the role is the group id's suffix.
      ForEach((engine.health?.models ?? []).filter { "catalog." + $0.role == group.id }) { model in
        ModelRow(model: model)
      }
    }
  }

  @ViewBuilder private var sourceRows: some View {
    Picker("来源", selection: $downloadChoice) {
      Text("Hugging Face 官方").tag("official")
      Text("ModelScope").tag("modelscope")
      Text("兼容镜像").tag("custom")
    }.onChange(of: downloadChoice) { _, _ in sourceSaved = false }
    if downloadChoice == "custom" {
      TextField("镜像地址", text: $downloadEndpoint, prompt: Text("https://…"))
        .textContentType(.URL).onChange(of: downloadEndpoint) { _, _ in sourceSaved = false }
    }
    HStack {
      if sourceSaved { Label("已保存在这台 Mac 上", systemImage: "checkmark").foregroundStyle(.secondary) }
      Spacer()
      Button("应用来源") {
        Task {
          await store.perform {
            _ = try await engine.raw(
              "/v1/config",
              body: [
                "download_endpoint": downloadChoice == "custom"
                  ? downloadEndpoint : "https://huggingface.co",
                "download_source": downloadChoice == "modelscope"
                  ? "modelscope" : "huggingface",
              ])
            sourceSaved = true
          }
        }
      }.disabled(
        preparingModels || engine.health?.models.contains { $0.state == "downloading" } == true)
    }
  }

  private var profileRows: some View {
    Group {
      Picker("模型档位", selection: $memoryProfile) {
        Text("低内存 · ASR 0.6B / TTS 4bit").tag("low")
        Text("标准 · ASR 1.7B / TTS 0.6B").tag("standard")
        Text("高质量 · ASR 1.7B / TTS 1.7B").tag("quality")
      }
      HStack {
        Spacer()
        Button("应用档位") {
          Task {
            await store.perform {
              let result = try await engine.raw("/v1/profile", body: ["profile": memoryProfile])
              if let missing = result["missing"] as? [String], !missing.isEmpty {
                store.error = String(localized: "请先下载对应模型：\(missing.joined(separator: ", "))")
              }
              await store.refresh()
            }
          }
        }
      }
    }.disabled(store.recording || store.synthesizing || store.conversing)
  }

  @ViewBuilder private var memoryRows: some View {
    LabeledContent("模型与语音引擎") {
      Text("\(engine.health?.memory_mb ?? 0, specifier: "%.0f") MB").monospacedDigit()
      Button("内存记录…") { memoryHistory = true }
    }
    if let notice = store.memoryPressureNotice {
      Label(notice, systemImage: "memorychip").font(.caption).foregroundStyle(.secondary)
    }
  }

  private var downloadRows: some View {
    Group {
      LabeledContent {
        if preparingModels { ProgressView().controlSize(.small) }
        Button("下载") { prepareModels(studio: false) }.accessibilityLabel("下载推荐模型")
      } label: {
        titled(String(localized: "推荐模型"), String(localized: "听写、对话、合成和语音端点检测。"))
      }
      LabeledContent {
        Button("下载") { prepareModels(studio: true) }.accessibilityLabel("下载工作室模型")
      } label: {
        titled(String(localized: "工作室模型"), String(localized: "词级对齐、声纹、重叠检测和人声分离。"))
      }
    }.disabled(preparingModels)
  }

  // MARK: 对话

  @ViewBuilder private func conversationRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "local":
      VoicePicker()
      Toggle("听写结束后用本地模型整理标点和重复", isOn: $cleanup)
    case "prompt":
      TextEditor(text: $prompt).font(.body).scrollContentBackground(.hidden).padding(6).frame(
        height: 180
      ).accessibilityLabel("对话系统提示词")
    case "save":
      HStack {
        if saved { Label("已保存在这台 Mac 上", systemImage: "checkmark").foregroundStyle(.secondary) }
        Spacer()
        Button("保存对话设置") {
          Task {
            await store.perform {
              _ = try await engine.raw(
                "/v1/config", body: ["system_prompt": prompt, "cleanup_enabled": cleanup])
              saved = true
            }
          }
        }
      }
    default: EmptyView()
    }
  }

  // MARK: 隐私

  @ViewBuilder private func privacyRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "permissions":
      HotkeyStatusView(hotkey: store.hotkey)
      permissionRow(String(localized: "麦克风"), detail: String(localized: "采集语音，在这台 Mac 上识别。"), icon: "mic", granted: permissions.microphone) {
        Task { await permissions.requestMic() }
      }
      permissionRow(
        String(localized: "输入监控"), detail: String(localized: "响应 Fn 等全局听写快捷键。"), icon: "keyboard", granted: permissions.monitoring
      ) { permissions.requestMonitoring() }
      permissionRow(
        String(localized: "辅助功能"), detail: String(localized: "读取输入焦点，并把文字输入到光标位置。"), icon: "cursorarrow.click",
        granted: permissions.accessibility
      ) { permissions.requestAX() }
    case "keyboard":
      LabeledContent("Fn / 地球键") {
        Button("打开键盘设置…") {
          NSWorkspace.shared.open(
            URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension")!)
        }
      }
    case "data":
      Text("语音、转写、对话和参考音色都在这台 Mac 上处理。常规诊断只包含运行指标；开启调试模式并记录听写文字后，会在这台 Mac 上另外保存当次识别和输入的文字，不保存录音、输入框里原有的文字或密钥。")
      LabeledContent("数据位置") {
        Text(engine.health?.data_root ?? AppPaths.dataDirectory.path)
          .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
      }
      Button("打开数据文件夹…") { openData() }
    default: EmptyView()
    }
  }

  // MARK: 高级（通用 > 高级…）

  @ViewBuilder private func advancedRows(_ group: SettingsGroup) -> some View {
    switch group.id {
    case "debug":
      Toggle("调试模式", isOn: $debugMode)
      Label(debugMode ? "正在这台 Mac 上记录调试信息" : "调试记录已暂停",
        systemImage: debugMode ? "record.circle.fill" : "pause.circle")
        .foregroundStyle(debugMode ? Color.orange : Color.secondary)
    case "performance": DebugPerformanceRows(debug: store.debug)
    case "debugContent": debugContentRows
    case "debugExport": debugExportRows
    case "focusProbe": focusProbeRows
    case "robot": robotRows
    case "diagnostics": diagnosticsRows
    case "projects": ProjectLocationSettings(loads: loadsSettings)
    default: EmptyView()
    }
  }

  private var debugContentRows: some View {
    Group {
      Toggle(isOn: $textTrace) {
        titled(String(localized: "识别与输入的文字"), String(localized: "记录每次 Fn 听写的识别稿、发出的文字、确认输入的文字和失败原因；只记录当次内容，不额外探测输入框结构。"))
      }
      Toggle(isOn: $debugPerformance) {
        titled(String(localized: "性能采样"), String(localized: "每 2 秒记录界面内存和主线程调度延迟，并附带最近一次已知的语音引擎内存。"))
      }
      LabeledContent("运行事件", value: String(localized: "语音引擎启动、退出与自动重连"))
      LabeledContent("收音与识别", value: String(localized: "收音边界、排队、首字与收尾耗时"))
    }.disabled(!debugMode)
  }

  @ViewBuilder private var debugExportRows: some View {
    HStack {
      Button("内存记录…") { memoryHistory = true }
      Button("打开日志文件夹…") {
        let folder = DictationTextTrace.folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
          attributes: [.posixPermissions: 0o700])
        NSWorkspace.shared.open(folder)
      }
    }
    Toggle(isOn: $exportText) {
      titled(String(localized: "导出包包含听写文字"), exportText ? String(localized: "导出包会包含这台 Mac 上保留的识别和输入文字。") : String(localized: "默认只导出运行指标、内存趋势和系统崩溃摘要。"))
    }
    Button(exportingDebug ? "正在整理…" : "导出调试包…") {
      exportingDebug = true
      Task {
        await store.perform {
          let file = try await store.exportDebugReport(includeText: exportText)
          NSWorkspace.shared.activateFileViewerSelecting([file])
        }
        exportingDebug = false
      }
    }.disabled(exportingDebug)
  }

  private var focusProbeRows: some View {
    Group {
      Text("只对下一次 Claude 听写模拟前三次焦点查询无值，随后使用真实焦点查询、流式输入和读回确认。不会读取输入框结构，也不使用剪贴板。")
        .font(.caption).foregroundStyle(.secondary)
      if focusProbe.armed {
        Label("已准备：3 分钟内在 Claude 按住 Fn 说一句", systemImage: "clock")
        Button("取消验证") { focusProbe.cancel() }
      } else {
        Button("准备验证") { focusProbe.arm() }
      }
      Text("只生效一轮，超时或重启自动取消。此入口仅用于受控复现；日志会明确标注模拟失败与真实恢复。")
        .font(.caption).foregroundStyle(.secondary)
    }.disabled(!debugMode)
  }

  @ViewBuilder private var robotRows: some View {
    Toggle("允许局域网机器人连接", isOn: $robotEnabled)
    if robotEnabled {
      TextField("端口", value: $robotPort, format: .number)
      SecureField("独立访问令牌", text: $robotToken)
      Text("令牌至少 24 个字符，保存在系统钥匙串中。").font(.caption).foregroundStyle(.secondary)
    }
    HStack {
      Text("默认只允许这台 Mac 连接。").font(.caption).foregroundStyle(.secondary)
      Spacer()
      Button("应用设置") {
        Task {
          await store.perform {
            try Keychain.save(robotToken, account: "robot")
            _ = try await engine.raw(
              "/v1/robot/config",
              body: ["enabled": robotEnabled, "port": robotPort, "token": robotToken])
          }
        }
      }.disabled(robotEnabled && (robotToken.count < 24 || !(1024...65535).contains(robotPort)))
    }
  }

  @ViewBuilder private var diagnosticsRows: some View {
    LabeledContent("语音引擎状态", value: engine.state)
    HStack {
      Button("刷新状态") { Task { await store.refresh() } }
      Button("运行自检…") { selfTest = true }
      Button("导出诊断…") {
        Task {
          await store.perform {
            let result = try await engine.raw("/v1/diagnostics/export")
            if let path = result["path"] as? String {
              NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
            }
          }
        }
      }
      Spacer()
      Button("打开数据文件夹…") { openData() }
    }
  }

  private func prepareModels(studio: Bool) {
    preparingModels = true
    Task {
      await store.perform {
        let ids: [String]
        if studio {
          ids = ["aligner", "speaker", "overlap", "separator"]
        } else {
          let result = try await engine.raw("/v1/profile", body: ["profile": memoryProfile])
          ids = result["models"] as? [String] ?? []
        }
        await ModelDownloads.download(ids, store: store, engine: engine)
        await store.refresh()
      }
      preparingModels = false
    }
  }
  private func permissionRow(
    _ title: String, detail: String, icon: String, granted: Bool, action: @escaping () -> Void
  ) -> some View {
    LabeledContent {
      if granted {
        Label("已授权", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
      } else {
        Button("授权…", action: action).accessibilityLabel("授权\(title)")
      }
    } label: {
      Label {
        VStack(alignment: .leading, spacing: 5) {
          Text(title)
          Text(detail).font(.caption).foregroundStyle(.secondary)
        }
      } icon: {
        Image(systemName: icon).frame(width: 22)
      }
    }.padding(.vertical, 3).accessibilityElement(children: .contain).accessibilityLabel(title)
  }
  private func openData() {
    if let path = engine.health?.data_root { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
  }
  private func applyHotkey() {
    guard ready else { return }
    store.hotkey.custom = shortcut == "custom"
    store.hotkey.customCode = Int64(UserDefaults.standard.integer(forKey: "customKeyCode"))
    store.hotkey.customFlags = UInt64(UserDefaults.standard.integer(forKey: "customKeyFlags"))
    store.hotkey.keyCode = shortcut == "fn" ? 63 : shortcut == "option" ? 61 : 54
    store.hotkey.toggle = shortcut != "fn" && toggle
    store.hotkey.holdMs = shortcut == "fn" ? 0 : Int(hold)
    store.hotkey.start()
  }
  private func saveHistorySettings() {
    guard ready else { return }
    Task {
      await store.perform {
        _ = try await engine.raw(
          "/v1/config", body: ["history_enabled": store.saveHistory, "history_days": historyDays])
      }
    }
  }
  private func load() async {
    robotToken = Keychain.read(account: "robot")
    if robotToken.isEmpty { robotToken = UUID().uuidString + UUID().uuidString }
    launchAtLogin = SMAppService.mainApp.status == .enabled
    if let config = try? await engine.raw("/v1/robot/config", method: "GET") {
      robotEnabled = config["enabled"] as? Bool ?? false
      robotPort = config["port"] as? Int ?? 8765
      if robotPort == 0 { robotPort = 8765 }
    }
    if let config = try? await engine.raw("/v1/config", method: "GET") {
      cleanup = config["cleanup_enabled"] as? Bool ?? false
      historyDays = config["history_days"] as? Int ?? 30
      memoryProfile = config["memory_profile"] as? String ?? "standard"
      recognitionLanguage = config["asr_language"] as? String ?? "zh"
      prompt = config["system_prompt"] as? String ?? prompt
      downloadEndpoint = config["download_endpoint"] as? String ?? "https://huggingface.co"
      downloadChoice =
        config["download_source"] as? String == "modelscope"
        ? "modelscope" : downloadEndpoint == "https://huggingface.co" ? "official" : "custom"
    }
    ready = true
  }
}

private struct DebugPerformanceRows: View {
  @ObservedObject var debug: DebugModeController
  var body: some View {
    LabeledContent("界面内存", value: debug.residentMB > 0 ? MemoryHistoryReport.size(debug.residentMB) : String(localized: "等待采样"))
    LabeledContent("最近主线程延迟", value: String(format: "%.0f ms", debug.mainDelayMS))
  }
}

/// 听写识别模型: which Qwen3-ASR size Fn dictation and 对话 use. Independent of the
/// memory profile above (which also changes the speech model). Rows of the 听写识别 group.
struct ASRModelSection: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  private var models: [EngineModel] { (engine.health?.models ?? []).filter { $0.role == "asr" } }
  private var usable: [EngineModel] { models.filter { !["missing", "error"].contains($0.state) } }
  private var active: String { engine.health?.active_asr ?? "asr-standard" }
  static func summary(_ id: String) -> String {
    switch id {
    case "asr-standard": return String(localized: "更准（约 2.8 GB 内存）")
    case "asr-light": return String(localized: "更快（约 1.4 GB 内存）")
    default: return ""
    }
  }
  /// What sets a recognition model apart, under its name in the list of downloads.
  static func note(_ id: String) -> String {
    switch id {
    case "asr-parakeet-en": String(localized: "只识别英文，速度快。")
    case "asr-whisper-turbo": String(localized: "通用的多语言模型，识别语言选英文时按英文识别。")
    case "asr-whisper-large": String(localized: "多语言的完整版，比 Turbo 更大、更慢。")
    default: ""
    }
  }
  var body: some View {
    Picker("听写识别模型", selection: Binding(get: { active }, set: { value in
      Task { await store.selectASRModel(value) }
    })) {
      ForEach(usable) { model in
        let note = Self.summary(model.id)
        Text(note.isEmpty ? model.name : note).tag(model.id)
      }
      if !usable.contains(where: { $0.id == active }) {
        Text(models.first(where: { $0.id == active })?.name ?? active).tag(active)
      }
    }
    .disabled(store.switchingASRModel || store.recording || store.conversing || usable.count < 2)
    .accessibilityIdentifier("asrModelPicker")
    LabeledContent("当前模型", value: models.first(where: { $0.id == active })?.name ?? active)
    if store.switchingASRModel {
      HStack(spacing: 8) {
        ProgressView().controlSize(.small)
        Text("正在切换并预热识别模型…").foregroundStyle(.secondary)
      }.font(.caption)
    }
    let missing = models.filter { ["missing", "error"].contains($0.state) }.map(\.name)
    if !missing.isEmpty {
      Text("还没下载：\(InterfaceLanguage.series(missing))。可在下方“语音识别”里下载后再选。")
        .font(.caption).foregroundStyle(.secondary)
    }
  }
}

/// A group's heading. The first group of a pane also carries the pane's large title, and
/// the 高级 sub-pane a way back, so both scroll with the content.
struct SettingsGroupHeader: View {
  var pane: String?
  let title: String
  var back: (() -> Void)?
  var backTitle = ""
  var body: some View {
    if pane != nil || !title.isEmpty {
      VStack(alignment: .leading, spacing: 14) {
        if let back {
          Button(action: back) { Label(backTitle, systemImage: "chevron.left") }
            .buttonStyle(.link).accessibilityLabel("返回\(backTitle)")
        }
        if let pane {
          Text(pane).font(.largeTitle.weight(.bold)).foregroundStyle(.primary)
            .accessibilityAddTraits(.isHeader)
        }
        if !title.isEmpty { Text(title) }
      }
    }
  }
}

/// One sentence under a group, with the longer explanation behind 了解更多.
struct SettingsGroupFooter: View {
  let note: String
  let more: String
  var body: some View {
    if !note.isEmpty || !more.isEmpty {
      VStack(alignment: .leading, spacing: 4) {
        if !note.isEmpty { Text(note).fixedSize(horizontal: false, vertical: true) }
        if !more.isEmpty { LearnMoreButton(text: more) }
      }.frame(maxWidth: .infinity, alignment: .leading)
    }
  }
}
