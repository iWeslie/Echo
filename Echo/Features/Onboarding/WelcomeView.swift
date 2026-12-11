import SwiftUI

/// The first-run guide: welcome, models, permissions, a first sentence. It can be left at
/// any step; leaving or finishing stores the same flag the single welcome sheet used.
struct WelcomeView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.dismiss) private var dismiss
  @AppStorage(OnboardingFlow.seenKey) private var welcomed = false
  @State private var flow: OnboardingFlow
  @State private var downloading = false

  /// The guide opens on its first step; layout tests open it on each step in turn.
  init(step: OnboardingStep = .welcome) { _flow = State(initialValue: OnboardingFlow(step: step)) }

  var body: some View {
    VStack(spacing: 0) {
      // The steps fit the sheet; the scrolling copy is for larger text sizes.
      ViewThatFits(in: .vertical) {
        page
        ScrollView { page }.scrollBounceBehavior(.basedOnSize)
      }
      .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
      // Each step starts at its top.
      .id(flow.step)
      tray
    }
    .overlay(alignment: .topLeading) {
      if flow.step.previous != nil {
        Button("上一步", systemImage: "chevron.backward") { flow.back() }
          .labelStyle(.iconOnly).buttonStyle(.glass).buttonBorderShape(.circle).controlSize(.extraLarge)
          .help("上一步").padding(16)
      }
    }
    .frame(width: OnboardingLayout.sheet.width, height: OnboardingLayout.sheet.height)
    // A failed download is explained here, on the window the person is looking at.
    .errorAlert($store.error, engineReady: engine.health != nil || engine.isStarting) { recovery in
      switch recovery {
      case .none: break
      case .reconnectEngine:
        Task {
          await engine.start()
          await store.refresh()
        }
      case .openMicrophoneSettings: store.permissions.open("Microphone")
      }
    }
  }

  /// The step: its heading and its content, in one column.
  private var page: some View {
    VStack(alignment: .leading, spacing: 24) {
      OnboardingHeading(step: flow.step, progress: flow.progressLabel)
      switch flow.step {
      case .welcome: OnboardingFeatureList()
      case .models: OnboardingModelsStep(downloading: $downloading)
      case .permissions: OnboardingPermissionsStep(permissions: store.permissions)
      case .tryIt: OnboardingTryStep(permissions: store.permissions)
      }
    }
    .frame(width: OnboardingLayout.column, alignment: .leading)
    .padding(.top, OnboardingLayout.top).padding(.bottom, 16)
  }

  /// The way out on the leading side, the way forward on the trailing side, as the
  /// system's setup panels place them.
  private var tray: some View {
    HStack(spacing: 12) {
      Button("跳过") {
        flow.skip()
        close()
      }.buttonStyle(.glass).keyboardShortcut(.cancelAction)
      Spacer()
      Button {
        flow.advance()
        if flow.isSeen { close() }
      } label: {
        Text(flow.step.primaryTitle).frame(minWidth: 44)
      }.buttonStyle(.glassProminent).keyboardShortcut(.defaultAction).disabled(!flow.step.isNextEnabled)
    }.controlSize(.extraLarge).padding(OnboardingLayout.tray)
  }

  private func close() {
    welcomed = true
    dismiss()
  }
}

/// What every step opens with: the app icon or the step's symbol, then a bold title and a
/// secondary sentence in the same size, all on the column's leading edge.
private struct OnboardingHeading: View {
  let step: OnboardingStep
  /// "第 2 步，共 4 步", read out with the title; the panel itself shows no step count.
  let progress: String
  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      Group {
        if let symbol = step.symbol {
          Image(systemName: symbol).font(.system(size: 56, weight: .light))
            .symbolRenderingMode(.hierarchical).foregroundStyle(.tint)
            .frame(height: OnboardingLayout.symbol, alignment: .bottomLeading)
        } else {
          Image(nsImage: NSApp.applicationIconImage).resizable()
            .frame(width: OnboardingLayout.icon, height: OnboardingLayout.icon)
        }
      }.accessibilityHidden(true)
      Text(step.heading).font(.title2.bold()).padding(.top, 28)
        .accessibilityAddTraits(.isHeader).accessibilityValue(progress)
      Text(step.subtitle).font(.title2).foregroundStyle(.secondary)
        .fixedSize(horizontal: false, vertical: true).padding(.top, 2)
    }
  }
}

/// Step 1. One row per page a person starts with: its symbol in the accent colour, its
/// name, and one sentence.
private struct OnboardingFeatureList: View {
  var body: some View {
    VStack(alignment: .leading, spacing: 19) {
      ForEach(OnboardingFeature.allCases) { feature in
        HStack(spacing: 12) {
          Image(systemName: feature.symbol).font(.system(size: 26)).foregroundStyle(.tint)
            .frame(width: 40).accessibilityHidden(true)
          VStack(alignment: .leading, spacing: 1) {
            Text(feature.title).fontWeight(.semibold)
            Text(feature.detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
          }
        }.accessibilityElement(children: .combine)
      }
    }.padding(.top, 4)
  }
}

/// Rows on one surface with hairlines between them, the way a grouped form draws a
/// section, but as wide as the column so the rows line up with the title above them.
private struct OnboardingGroup<Content: View>: View {
  @ViewBuilder var content: Content
  var body: some View {
    VStack(spacing: 0) {
      Group(subviews: content) { rows in
        ForEach(rows) { row in
          if row.id != rows.first?.id { Divider().padding(.leading, 14) }
          row.padding(.horizontal, 14).padding(.vertical, 8)
        }
      }
    }
    .background(.fill.quaternary, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
  }
}

/// Step 2. Lists what the current choices need and downloads it the way 设置 > 模型 does;
/// nothing starts until the person asks.
private struct OnboardingModelsStep: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @Binding var downloading: Bool
  private var models: [EngineModel] { ModelDownloads.essential(engine.health) }
  private var pending: [EngineModel] { models.filter { ["missing", "error"].contains($0.state) } }
  private var status: String {
    if models.isEmpty { return "" }
    if models.allSatisfy({ ["installed", "loaded", "loading"].contains($0.state) }) { return String(localized: "模型已经准备好。") }
    let bytes = Int64(pending.reduce(0) { $0 + $1.size_gb } * 1_000_000_000)
    return pending.isEmpty
      ? String(localized: "正在下载…") : String(localized: "还需要下载约 \(ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file))。")
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      OnboardingGroup {
        if models.isEmpty {
          if OnboardingReadiness.engineIsConnecting(starting: engine.isStarting, running: engine.process?.isRunning == true) {
            HStack(spacing: 8) {
              ProgressView().controlSize(.small)
              Text("正在连接语音引擎…").foregroundStyle(.secondary)
              Spacer()
            }.padding(.vertical, 4)
          } else {
            // The engine gave up: say why and offer the same recovery the app menu has.
            HStack(alignment: .firstTextBaseline, spacing: 8) {
              Label(engine.state, systemImage: "exclamationmark.triangle").foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
              Spacer()
              Button("重新连接") {
                Task {
                  await engine.start()
                  await store.refresh()
                }
              }
            }.padding(.vertical, 4)
          }
        }
        ForEach(models) { model in
          ModelRow(model: model, title: ModelDownloads.purpose(model.role), managesMemory: false)
        }
      }
      if !models.isEmpty {
        HStack {
          Text(status).foregroundStyle(.secondary)
          Spacer()
          if downloading { ProgressView().controlSize(.small) }
          Button("全部下载") {
            downloading = true
            let ids = pending.map(\.id)
            Task {
              await ModelDownloads.download(ids, store: store, engine: engine)
              await store.refresh()
              downloading = false
            }
          }.disabled(
            downloading || pending.isEmpty || store.recording || store.synthesizing || store.conversing)
        }.padding(.horizontal, 14)
      }
      Text("下载需要网络。想换更省内存的模型，可以稍后在“设置 > 模型”里选择。")
        .font(.footnote).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, 14)
    }
    .task {
      // The same health request the 模型 pane repeats, so progress stays current here too.
      while !Task.isCancelled {
        if let health: Health = try? await engine.get("/v1/health") { engine.health = health }
        do { try await Task.sleep(for: .seconds(5)) } catch { return }
      }
    }
  }
}

/// Step 3. Reads the three permissions as they change and opens the matching pane of
/// System Settings. The microphone row asks the system once, on the person's click, while
/// macOS has never asked; nothing is requested without a click.
private struct OnboardingPermissionsStep: View {
  @ObservedObject var permissions: PermissionsCenter
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      OnboardingGroup {
        ForEach(OnboardingPermission.allCases) { item in
          HStack(spacing: 12) {
            Image(systemName: item.icon).font(.system(size: 20)).foregroundStyle(.tint)
              .frame(width: 28).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
              Text(item.title)
              Text(item.detail).font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            if item.isGranted(permissions) {
              Label("已授权", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
            } else {
              let action = OnboardingPermissionAction.decide(
                for: item, microphoneNeverAsked: permissions.microphoneNeverAsked)
              Button(action.title) {
                switch action {
                case .ask: Task { await permissions.requestMic() }
                case .openSettings: permissions.open(item.settingsPane)
                }
              }
              .accessibilityLabel(
                action == .ask ? "允许 Echo 使用\(item.title)" : "打开系统设置里的\(item.title)")
            }
          }.padding(.vertical, 4)
        }
      }
      Text("在系统设置里打开 Echo 的开关，再回到这里，状态会自动更新。")
        .font(.footnote).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        .padding(.horizontal, 14)
    }
    .task {
      while !Task.isCancelled {
        permissions.refresh()
        try? await Task.sleep(for: .seconds(1))
      }
    }
    .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
      permissions.refresh()
    }
  }
}

/// Step 4. Dictation types into whatever has focus, so a focused editor in this window
/// is all the example needs.
private struct OnboardingTryStep: View {
  @EnvironmentObject private var engine: EngineClient
  @ObservedObject var permissions: PermissionsCenter
  @State private var text = ""
  @FocusState private var focused: Bool
  private var toggles: Bool {
    let defaults = UserDefaults.standard
    return (defaults.string(forKey: "shortcut") ?? "fn") != "fn" && defaults.bool(forKey: "hotkeyToggle")
  }
  private var missing: String? {
    OnboardingReadiness.missing(
      granted: Set(OnboardingPermission.allCases.filter { $0.isGranted(permissions) }),
      recognitionReady: OnboardingReadiness.recognitionReady(engine.health))
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 16) {
      HStack(spacing: 12) {
        KeyCap(label: DictationShortcut.keycap())
        Text(OnboardingStep.tryInstruction(shortcut: DictationShortcut.name(), toggles: toggles))
      }.accessibilityElement(children: .combine)
      TextEditor(text: $text).font(.body).scrollContentBackground(.hidden).padding(8)
        .frame(height: 140).fieldSurface()
        .focused($focused).defaultFocus($focused, true)
        .accessibilityLabel("示例输入框")
        .overlay(alignment: .topLeading) {
          if text.isEmpty {
            Text("文字会出现在这里").foregroundStyle(.tertiary).padding(.horizontal, 13).padding(.vertical, 8)
              .allowsHitTesting(false)
          }
        }
      if let missing {
        Label(missing, systemImage: "exclamationmark.triangle").font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal: false, vertical: true)
      }
    }
    .onAppear { focused = true }
  }
}
