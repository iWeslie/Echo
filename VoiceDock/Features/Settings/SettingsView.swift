import ServiceManagement
import SwiftUI

struct SettingsView: View {
  var loadsSettings = true
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @EnvironmentObject private var permissions: PermissionsCenter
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
  @AppStorage(DebugModePreferences.mode) private var debugMode = true
  @AppStorage(DebugModePreferences.performance) private var debugPerformance = true
  @State private var exportText = false
  @State private var exportingDebug = false
  @StateObject private var focusProbe = DictationFocusProbe.shared
  @AppStorage(DictationTextTrace.preferenceKey) private var textTrace = false
  @State private var prompt = "你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。"
  @State private var rules = AppRules.all
  @State private var saved = false
  @State private var cleanup = false
  @State private var historyDays = 30
  @State private var memoryProfile = "standard"
  @State private var devices = AudioDevices.all()
  @State private var launchAtLogin = false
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

  var body: some View {
    NavigationSplitView {
      List(selection:Binding<String?>(get:{ tab },set:{ if let value=$0 { tab=value } })) {
        Section {
          ForEach(SettingsCategory.all.prefix(4)) { category in settingsRow(category) }
        }
        Section {
          ForEach(SettingsCategory.all.dropFirst(4)) { category in settingsRow(category) }
        }
      }.listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min:185,ideal:200,max:240)
        .toolbar(removing: .sidebarToggle)
        .safeAreaInset(edge:.bottom) {
          HStack(spacing:7) {
            Image(systemName:"desktopcomputer").foregroundStyle(.tertiary)
            Text("所有处理均在本机完成").font(.caption).foregroundStyle(.secondary)
            Spacer(minLength:0)
          }.padding(14)
        }
    } detail: {
      let category=SettingsCategory.all.first { $0.id == tab } ?? SettingsCategory.all[0]
      VStack(spacing:0) {
        SettingsPaneHeading(title:category.title,subtitle:category.detail,icon:category.icon,color:category.color)
        Group {
          switch tab {
          case "dictation": dictation
          case "models": models
          case "conversation": conversation
          case "privacy": privacy
          case "debug": debugSettings
          case "advanced": advanced
          default: general
          }
        }.scrollContentBackground(.hidden)
      }.frame(maxWidth:720,maxHeight:.infinity)
        .frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.top)
        .background(AppSurface.canvas)
        .navigationTitle(category.title)
    }
    .navigationSplitViewStyle(.balanced)
    .frame(minWidth:800,idealWidth:880,minHeight:570,idealHeight:680)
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
    .alert(
      "VoiceDock",
      isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })
    ) {
      Button("好", role: .cancel) { store.error = nil }
    } message: {
      Text(store.error ?? "")
    }
  }

  private func settingsRow(_ category:SettingsCategory) -> some View {
    HStack(spacing:10) {
      SettingsSymbol(name:category.icon,color:category.color)
      Text(category.title)
    }.padding(.vertical,3).tag(category.id)
  }

  private var general: some View {
    Form {
      Section {
        Picker("外观", selection: $appearance) {
          Text("跟随系统").tag("system")
          Text("浅色").tag("light")
          Text("深色").tag("dark")
        }
        Toggle("登录时打开 VoiceDock", isOn: $launchAtLogin).onChange(of: launchAtLogin) { _, value in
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
      Section("音频设备") {
        Picker("麦克风", selection: $inputDevice) {
          Text("系统默认").tag("")
          ForEach(devices.filter(\.input)) { Text($0.name).tag($0.id) }
        }
        Picker("扬声器", selection: $outputDevice) {
          Text("系统默认").tag("")
          ForEach(devices.filter(\.output)) { Text($0.name).tag($0.id) }
        }
        if devices.first(where: { $0.id == inputDevice })?.bluetooth == true {
          Label("蓝牙麦克风可能进入通话模式，降低音质。可改用 Mac 内建麦克风。", systemImage: "info.circle").font(.callout)
            .foregroundStyle(.secondary)
        }
        Button("刷新设备列表") { devices = AudioDevices.all() }
      }.disabled(store.recording || store.conversing || store.synthesizing)
      // Device choices take effect immediately, like System Settings; the section is
      // disabled while audio is live, so a switch never interrupts capture or speech.
      .onChange(of: inputDevice) { _, _ in applyAudioDevices() }
      .onChange(of: outputDevice) { _, _ in applyAudioDevices() }
      Section {
        LabeledContent("版本", value: versionDescription)
        LabeledContent("处理方式", value: "这台 Mac · Apple Silicon")
      }
    }.formStyle(.grouped)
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

  private var dictation: some View {
    Form {
      Section {
        Toggle(isOn: $store.removeFillers) {
          HStack(spacing: 12) {
            Image(systemName: "text.badge.checkmark")
              .font(.title3).foregroundStyle(.tint)
              .frame(width: 36, height: 36)
              .background(Color.accentColor.opacity(0.10), in: RoundedRectangle(cornerRadius: 9))
              .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
              Text("自动清理语气词").font(.body.weight(.medium))
              Text("边说边清理常见停顿词和口头重复。")
                .font(.caption).foregroundStyle(.secondary)
            }
          }.padding(.vertical, 3)
        }
        .toggleStyle(.switch)
        .accessibilityLabel("自动清理语气词")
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
              Text("呃我想，嗯，然后，然后测试 Siri Glass。")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }.frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: "arrow.right").foregroundStyle(.tertiary)
              .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
              Text("输出的文字").font(.caption).foregroundStyle(.secondary)
              Text(store.removeFillers ? "我想，然后测试 Siri Glass。" : "呃我想，嗯，然后，然后测试 Siri Glass。")
                .fixedSize(horizontal: false, vertical: true)
            }.frame(maxWidth: .infinity, alignment: .leading)
          }
        }
        .padding(12)
        .background(.quinary, in: RoundedRectangle(cornerRadius: 10))
      } header: {
        Text("文字整理")
      } footer: {
        Text("保留数字、否定表达和引号、代码中的原文，不主动改写整句。在本机完成，无需额外模型；下次听写生效。")
      }
      Section("快捷键") {
        Picker("听写快捷键", selection: $shortcut) {
          Text("Fn / 地球键").tag("fn")
          Text("右 Option").tag("option")
          Text("右 Command").tag("command")
          Text("自定义组合键").tag("custom")
        }
        if shortcut == "custom" {
          LabeledContent("组合键") { ShortcutRecorder().frame(width: 200, height: 28) }
        }
        if shortcut == "fn" {
          Text("Fn 按下开始收音，松开立即停止；已收到的音频会继续处理。")
            .font(.caption).foregroundStyle(.secondary)
        } else {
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
          Button("调试 SiriGlass 光效…") { SiriGlassTunerWindowController.shared.show() }
        }
      }
      Section("识别与上屏") {
        LabeledContent("识别语言", value: "中文、英文（可混说）")
        Picker("上屏方式", selection: $store.insertionMode) {
          Text("边说边上屏").tag("stream")
          Text("完成后一次上屏").tag("final")
          Text("按句上屏").tag("sentence")
        }
        Toggle("读取光标前的上下文", isOn: $store.readContext)
          .disabled(shortcut == "fn")
        if shortcut == "fn" {
          Text("Fn 听写只使用本次语音与热词，不带入之前的文字。")
            .font(.caption).foregroundStyle(.secondary)
        }
        Toggle("实时上下文纠错", isOn: $store.contextCorrection)
          .onChange(of: store.contextCorrection) { _, _ in Task { await store.prepareRecognition() } }
        LabeledContent("本地纠错模型", value: store.contextCorrectionStatus(engine.health))
          .id(store.contextCorrectionStatus(engine.health))
        Text("结合后文修正近音错字与英文拼写。系统繁忙或内存不足时自动暂缓，优先保证实时出字。需要已下载的本地语言模型。")
          .font(.caption).foregroundStyle(.secondary)
        Toggle("结束时进行第二遍识别", isOn: $store.twoPass)
        Picker("收尾方式", selection: $store.fullRefinement) {
          Text("快速完成").tag(false)
          Text("完整复核").tag(true)
        }.disabled(!store.twoPass)
        Text(store.fullRefinement ? "完整复核有助于修正错词；长段语音需要更长等待。系统繁忙时优先交付完整实时结果。" : "正常负载下收尾复核最多约 3 秒；系统繁忙时直接交付完整实时结果，个别错词可能未修正。")
          .font(.caption).foregroundStyle(.secondary)
        Text("听写不保留按下前的音频，空闲时不启动麦克风。")
          .font(.caption).foregroundStyle(.secondary)
        TextField("热词", text: $store.hotwords, prompt: Text("可选，用逗号分隔"))
        Text("只填写常用的人名或专有名词，也可以留空。")
          .font(.caption).foregroundStyle(.secondary)
      }
      Section("历史") {
        Toggle("保留本地听写历史", isOn: $store.saveHistory)
        Picker("自动删除", selection: $historyDays) {
          Text("7 天后").tag(7)
          Text("30 天后").tag(30)
          Text("90 天后").tag(90)
          Text("永不").tag(0)
        }.disabled(!store.saveHistory)
        Button("清空听写历史…", role: .destructive) { clearHistory = true }.disabled(
          store.history.isEmpty)
      }
      Section("应用规则") {
        Text("听写直接输入文字，不自动复制，也不通过剪贴板粘贴。输入失败的完整结果会留在听写页。")
          .font(.caption).foregroundStyle(.secondary)

        ForEach($rules) { $rule in
          DisclosureGroup {
            Toggle("在此应用中启用听写", isOn: $rule.enabled)
            Picker("写入方式", selection: $rule.method) {
              Text("自动").tag("auto")
              Text("辅助功能").tag("ax")
              Text("模拟键入").tag("unicode")
            }
            Toggle("读取上下文", isOn: $rule.readContext)
            Button("移除此规则", role: .destructive) { rules.removeAll { $0.id == rule.id } }
          } label: {
            Label(rule.name, systemImage: "app")
          }
        }
        Button("添加正在运行的应用…") {
          addingRule = true
        }
      }
    }.formStyle(.grouped)
  }

  private var models: some View {
    Form {
      Section("模型下载来源") {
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
          Text(
            sourceSaved
              ? "下载来源已保存在本机" : "ModelScope 用于七个主模型；辅助模型保留发布者来源。镜像须兼容 Hugging Face。所有模型均在本机推理。"
          )
          .font(.caption).foregroundStyle(.secondary)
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
      Section {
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
                  store.error = "请先下载对应模型：" + missing.joined(separator: ", ")
                }
                await store.refresh()
              }
            }
          }
        }
      }.disabled(store.recording || store.synthesizing || store.conversing)
      ASRModelSection()
      Section("默认语音合成") {
        SpeechModelPicker()
        Text("对话使用这里选择的模型。试听固定使用千问；Breeze 的全部设置在“高级试听”。")
          .font(.caption).foregroundStyle(.secondary)
      }
      Section("内存") {
        HStack {
          Text("模型与引擎：\(engine.health?.memory_mb ?? 0, specifier: "%.0f") MB").foregroundStyle(.secondary)
          Spacer()
          Button("内存记录…") { memoryHistory = true }
        }
        if let notice = store.memoryPressureNotice {
          Label(notice, systemImage: "memorychip").font(.caption).foregroundStyle(.secondary)
        }
      }
      Section {
        HStack {
          Button("下载推荐模型") { prepareModels(studio: false) }
          Button("下载工作室模型") { prepareModels(studio: true) }
          Spacer()
          if preparingModels { ProgressView().controlSize(.small) }
        }.disabled(preparingModels)
        Text("推荐模型包含听写、对话、合成和语音端点检测。工作室模型用于词级对齐、声纹、重叠检测与人声分离。")
          .font(.caption).foregroundStyle(.secondary)
      }
      ForEach(
        [
          ("asr", "语音识别"), ("llm", "本地对话"), ("tts", "语音合成"), ("aligner", "时间对齐"), ("vad", "语音活动检测"),
          ("speaker", "说话人匹配"), ("overlap", "重叠说话检测"), ("separation", "人声分离"),
        ], id: \.0
      ) {
        role, title in
        Section(title) {
          ForEach((engine.health?.models ?? []).filter { $0.role == role }) { model in
            modelRow(model)
          }
        }
      }
      Section { Text("首次下载需要网络。下载完成后，识别、对话和合成均可离线运行。").font(.caption).foregroundStyle(.secondary) }
    }.formStyle(.grouped)
  }

  private var conversation: some View {
    Form {
      Section("本地对话") {
        VoicePicker()
        Toggle("听写结束后用本地模型整理标点和重复", isOn: $cleanup)
        Text("Qwen 开源模型在这台 Mac 上运行，无需账号或 API Key。").font(.caption).foregroundStyle(.secondary)
      }
      Section {
        TextEditor(text: $prompt).font(.body).scrollContentBackground(.hidden).padding(6).frame(
          height: 180
        ).accessibilityLabel("对话系统提示词")
      } header: {
        Text("系统提示词")
      } footer: {
        Text("回复会直接转成语音，建议使用简短的口语句子。")
      }
      Section {
        HStack {
          if saved { Label("已保存在本机", systemImage: "checkmark").foregroundStyle(.secondary) }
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
      }
    }.formStyle(.grouped).onChange(of: prompt) { _, _ in saved = false }.onChange(of: cleanup) {
      _, _ in saved = false
    }
  }

  private var privacy: some View {
    Form {
      Section("系统权限") {
        HotkeyStatusView(hotkey: store.hotkey)
        permissionRow("麦克风", detail: "采集语音并在本机识别。", icon: "mic", granted: permissions.microphone) {
          Task { await permissions.requestMic() }
        }
        permissionRow(
          "输入监控", detail: "响应 Fn 等全局听写快捷键。", icon: "keyboard", granted: permissions.monitoring
        ) { permissions.requestMonitoring() }
        permissionRow(
          "辅助功能", detail: "读取输入焦点，并将文字写入光标位置。", icon: "cursorarrow.click",
          granted: permissions.accessibility
        ) { permissions.requestAX() }
      }
      Section("键盘") {
        LabeledContent("Fn / 地球键") {
          Button("打开键盘设置…") {
            NSWorkspace.shared.open(
              URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension")!)
          }
        }
        Text("使用 Fn 听写时，将系统的“按下地球键时”设为“不执行任何操作”。").font(.caption).foregroundStyle(.secondary)
      }
      Section("本地数据") {
        Text("语音、转写、对话和参考音色在本机处理。常规诊断仅含运行指标；开启调试模式并记录听写文字后，另在本机保存本次识别和写入的文字，不保存录音、输入框原有文字或密钥。")
        LabeledContent("数据位置") {
          Text(engine.health?.data_root ?? AppPaths.dataDirectory.path)
            .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
        }
        Button("打开数据文件夹…") { openData() }
      }
    }.formStyle(.grouped)
  }

  private var debugSettings: some View {
    Form {
      Section {
        Toggle("调试模式", isOn: $debugMode)
        Label(debugMode ? "正在记录本机调试信息" : "调试记录已暂停",
          systemImage: debugMode ? "record.circle.fill" : "pause.circle")
          .foregroundStyle(debugMode ? Color.orange : Color.secondary)
        Text("排查完成后关闭此开关，即可停止新增听写调试、性能与运行日志。设置会保留到下次启动。")
          .font(.caption).foregroundStyle(.secondary)
      }
      if debugMode && debugPerformance {
        Section("当前性能") { DebugPerformanceRows(debug: store.debug) }
      }
      Section("记录内容") {
        Toggle("识别与写入文字", isOn: $textTrace)
        Text("对应记录每次 Fn 听写的识别稿、发出的文字、确认写入的文字和失败原因。只记录本次内容，不额外探测输入框结构。")
          .font(.caption).foregroundStyle(.secondary)
        Toggle("性能采样", isOn: $debugPerformance)
        Text("每 2 秒记录界面内存和主线程调度延迟，附带最近已知的引擎内存。完整内存趋势可在下方查看。")
          .font(.caption).foregroundStyle(.secondary)
        LabeledContent("运行事件", value: "引擎启动、退出与自动重连")
        LabeledContent("收音与识别", value: "收音边界、排队、首字与收尾耗时")
      }.disabled(!debugMode)
      Section("查看与导出") {
        HStack {
          Button("查看内存历史…") { memoryHistory = true }
          Button("打开日志文件夹…") {
            let folder = DictationTextTrace.folder
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
              attributes: [.posixPermissions: 0o700])
            NSWorkspace.shared.open(folder)
          }
        }
        Toggle("导出包包含听写文字", isOn: $exportText)
        Text(exportText ? "导出包会包含本机保留的识别和写入文字。" : "默认导出运行指标、内存趋势与系统崩溃摘要。")
          .font(.caption).foregroundStyle(.secondary)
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
        Text("全部保存在本机。日志自动轮换；文字最多 8 MB，性能和运行事件各最多 4 MB。不保存录音或剪贴板。系统崩溃摘要只含 VoiceDock 报告的时间和版本等信息；异常退出标记也可能来自强制退出或关机。")
          .font(.caption).foregroundStyle(.secondary)
      }
      Section("焦点恢复验证") {
        Text("只对下一次 Claude 听写模拟前三次焦点查询无值，随后使用真实焦点查询、流式写入和读回确认。不会读取输入框结构，也不使用剪贴板。")
          .font(.caption).foregroundStyle(.secondary)
        if focusProbe.armed {
          Label("已准备：3 分钟内在 Claude 按住 Fn 说一句", systemImage: "clock")
          Button("取消这次验证") { focusProbe.cancel() }
        } else {
          Button("准备一次 Claude 恢复验证") { focusProbe.arm() }
        }
        Text("只生效一轮，超时或重启自动取消。此入口仅用于受控复现；日志会明确标注模拟失败与真实恢复。")
          .font(.caption).foregroundStyle(.secondary)
      }.disabled(!debugMode)
    }.formStyle(.grouped)
  }

  private var advanced: some View {
    Form {
      Section("机器人桥接") {
        Toggle("允许局域网机器人连接", isOn: $robotEnabled)
        if robotEnabled {
          TextField("端口", value: $robotPort, format: .number)
          SecureField("独立访问令牌", text: $robotToken)
          Text("令牌至少 24 个字符，保存在系统钥匙串中。").font(.caption).foregroundStyle(.secondary)
        }
        HStack {
          Text("默认仅允许本机连接。").font(.caption).foregroundStyle(.secondary)
          Spacer()
          Button("应用桥接设置") {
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
      Section("诊断") {
        LabeledContent("引擎状态", value: engine.state)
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
      ProjectLocationSettings()
    }.formStyle(.grouped)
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
        for id in ids {
          if let model = engine.health?.models.first(where: { $0.id == id }),
            model.state == "missing" || model.state == "error"
          {
            await store.runModel(model, action: "download")
            if store.error != nil { break }
          }
        }
        await store.refresh()
      }
      preparingModels = false
    }
  }
  private func modelRow(_ model: EngineModel) -> some View {
    HStack(spacing: 12) {
      VStack(alignment: .leading, spacing: 5) {
        Text(model.name)
        Text(
          "约 \(ByteCountFormatter.string(fromByteCount: Int64(model.size_gb * 1_000_000_000), countStyle: .file)) · \(modelState(model.state))"
        ).font(.caption)
          .foregroundStyle(.secondary)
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
      }
    }.padding(.vertical, 4)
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
  private func modelState(_ value: String) -> String {
    [
      "missing": "未下载", "installed": "已安装", "loaded": "已加载", "downloading": "下载中", "loading": "加载中",
      "error": "需要重试",
    ][value] ?? value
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
    LabeledContent("界面内存", value: debug.residentMB > 0 ? MemoryHistoryReport.size(debug.residentMB) : "等待采样")
    LabeledContent("最近主线程延迟", value: String(format: "%.0f ms", debug.mainDelayMS))
  }
}

/// 听写识别模型: which Qwen3-ASR size Fn dictation and 对话 use. Independent of the
/// memory profile above (which also changes the speech model).
struct ASRModelSection: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  private var models: [EngineModel] { (engine.health?.models ?? []).filter { $0.role == "asr" } }
  private var usable: [EngineModel] { models.filter { !["missing", "error"].contains($0.state) } }
  private var active: String { engine.health?.active_asr ?? "asr-standard" }
  static func summary(_ id: String) -> String {
    switch id {
    case "asr-standard": return "更准 · 约 2.8 GB"
    case "asr-light": return "省内存、更快 · 约 1.4 GB"
    default: return ""
    }
  }
  var body: some View {
    Section {
      Picker("听写识别模型", selection: Binding(get: { active }, set: { value in
        Task { await store.selectASRModel(value) }
      })) {
        ForEach(usable) { model in
          let note = Self.summary(model.id)
          Text(note.isEmpty ? model.name : "\(model.name) · \(note)").tag(model.id)
        }
        if !usable.contains(where: { $0.id == active }) {
          Text(models.first(where: { $0.id == active })?.name ?? active).tag(active)
        }
      }
      .disabled(store.switchingASRModel || store.recording || store.conversing || usable.count < 2)
      .accessibilityIdentifier("asrModelPicker")
      if store.switchingASRModel {
        HStack(spacing: 8) {
          ProgressView().controlSize(.small)
          Text("正在切换并预热识别模型…").foregroundStyle(.secondary)
        }.font(.caption)
      }
      let missing = models.filter { ["missing", "error"].contains($0.state) }.map(\.name)
      if !missing.isEmpty {
        Text("还没下载：\(missing.joined(separator: "、"))。可在下方“语音识别”里下载后再选。")
          .font(.caption).foregroundStyle(.secondary)
      }
    } header: {
      Text("听写识别")
    } footer: {
      Text(ASRModelSection.footer).font(.caption).foregroundStyle(.secondary)
    }
  }
  static let footer = "Fn 听写和对话都用这里选的模型，切换后旧模型会从内存释放。2026-11 在本机实测（211 段中文和中英混说）：0.6B 内存约为 1.7B 的一半、识别快约 40%，错字率 5.4% 对 4.9%，同音字和人名更容易出错。"
}
