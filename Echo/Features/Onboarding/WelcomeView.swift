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
      Group {
        switch flow.step {
        case .welcome: welcome
        case .models: OnboardingModelsStep(downloading: $downloading)
        case .permissions: OnboardingPermissionsStep(permissions: store.permissions)
        case .tryIt: OnboardingTryStep(permissions: store.permissions)
        }
      }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
      BottomBar {
        Text(flow.progressLabel).foregroundStyle(.secondary)
        Spacer()
        Button("跳过") {
          flow.skip()
          close()
        }.keyboardShortcut(.cancelAction)
        if flow.step.previous != nil { Button("上一步") { flow.back() } }
        Button(flow.step.primaryTitle) {
          flow.advance()
          if flow.isSeen { close() }
        }.keyboardShortcut(.defaultAction).disabled(!flow.step.isNextEnabled)
      }
    }.frame(width: 560, height: 540)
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

  private func close() {
    welcomed = true
    dismiss()
  }

  private var welcome: some View {
    VStack(spacing: 14) {
      Spacer()
      Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 96, height: 96)
        .accessibilityHidden(true)
      Text(OnboardingStep.welcome.heading).font(.largeTitle.bold())
      Text(OnboardingStep.welcome.subtitle)
        .font(.title3).foregroundStyle(.secondary).multilineTextAlignment(.center)
      Spacer()
    }.padding(.horizontal, 40).frame(maxWidth: .infinity)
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
    VStack(spacing: 0) {
      SheetHeader(title: OnboardingStep.models.heading, subtitle: OnboardingStep.models.subtitle)
      Form {
        Section {
          if models.isEmpty {
            HStack(spacing: 8) {
              ProgressView().controlSize(.small)
              Text("正在连接语音引擎…").foregroundStyle(.secondary)
            }
          }
          ForEach(models) { model in
            ModelRow(model: model, title: ModelDownloads.purpose(model.role), managesMemory: false)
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
            }
          }
        } footer: {
          Text("下载需要网络。想换更省内存的模型，可以稍后在“设置 > 模型”里选择。")
        }
      }.formStyle(.grouped)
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
    VStack(spacing: 0) {
      SheetHeader(title: OnboardingStep.permissions.heading, subtitle: OnboardingStep.permissions.subtitle)
      Form {
        Section {
          ForEach(OnboardingPermission.allCases) { item in
            let granted = item.isGranted(permissions)
            LabeledContent {
              Label(granted ? "已授权" : "未授权", systemImage: granted ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(granted ? Color.green : Color.secondary)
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
            } label: {
              Label {
                VStack(alignment: .leading, spacing: 4) {
                  Text(item.title)
                  Text(item.detail).font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                }
              } icon: {
                Image(systemName: item.icon).frame(width: 22)
              }
            }.padding(.vertical, 3)
          }
        } footer: {
          Text("在系统设置里打开 Echo 的开关，再回到这里，状态会自动更新。")
        }
      }.formStyle(.grouped)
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
    VStack(alignment: .leading, spacing: 0) {
      SheetHeader(title: OnboardingStep.tryIt.heading, subtitle: OnboardingStep.tryIt.subtitle)
      VStack(alignment: .leading, spacing: 16) {
        HStack(spacing: 12) {
          KeyCap(label: DictationShortcut.keycap())
          Text(OnboardingStep.tryInstruction(shortcut: DictationShortcut.name(), toggles: toggles))
        }.accessibilityElement(children: .combine)
        TextEditor(text: $text).font(.body).scrollContentBackground(.hidden).padding(8)
          .frame(height: 150).fieldSurface()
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
        }
      }.padding(.horizontal, 20)
    }
    .onAppear { focused = true }
  }
}
