import AppKit
import SwiftUI

extension Color {
  static let dockAccent = Color.accentColor
}

struct RootView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.openSettings) private var openSettings
  @AppStorage("welcomed") private var welcomed = false
  @State private var columnVisibility: NavigationSplitViewVisibility = .all
  @State private var windowWidth: CGFloat = 1280

  var body: some View {
    Group {
      if store.page == .studio {
        StudioView(compact: windowWidth < 1150)
      } else {
        primaryNavigation
      }
    }
    .background(WindowWidthReader(width: $windowWidth).frame(width: 1, height: 1))
    .onChange(of: windowWidth < 1150, initial: true) { _, compact in
      columnVisibility = compact ? .detailOnly : .all
      if store.page != .studio { store.compactNavigationExpanded = false }
    }
    .onChange(of: columnVisibility) { _, visibility in
      if store.page != .studio {
        store.compactNavigationExpanded = windowWidth < 1150 && visibility == .all
      }
    }
    .onChange(of: store.page) { _, page in
      if page != .studio {
        store.compactNavigationExpanded = windowWidth < 1150 && columnVisibility == .all
      }
    }
    .onChange(of: store.inspectorSpaceRequested) { _, _ in
      if windowWidth < 1150 { columnVisibility = .detailOnly }
    }
    .onChange(of: store.page) { previous, page in
      if page == .settings {
        store.page = previous
        openSettings()
      }
    }
    .sheet(isPresented: $store.benchmarkRequested) { BenchmarkResultsView() }
    .sheet(isPresented: Binding(get: { !welcomed }, set: { welcomed = !$0 })) { WelcomeView() }
    .alert(
      "VoiceDock",
      isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })
    ) {
      Button("好", role: .cancel) { store.error = nil }
    } message: {
      Text(store.error ?? "")
    }
  }

  private var primaryNavigation: some View {
    NavigationSplitView(columnVisibility: $columnVisibility) {
      AppSidebar()
    } detail: {
      Group {
        switch store.page {
        case .dictation: DictationView()
        case .studio: EmptyView()
        case .voices: VoiceLibraryView()
        case .playground: PlaygroundView()
        case .converse: ConversationView()
        case .dashboard: DashboardView()
        case .settings: SettingsView()
        }
      }
      .frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
      .navigationTitle(store.page.rawValue)
      .background(.background)
      .toolbar { ToolbarItem { EngineActivityButton() } }
    }
    .navigationSplitViewStyle(.balanced)

  }
}

struct AppSidebar: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  var body: some View {
    List(
      selection: Binding<Page?>(
        get: { store.page }, set: { if let page = $0 { store.page = page } })
    ) {
      Section("语音") {
        navigationRow(.dictation)
        navigationRow(.playground)
        navigationRow(.converse)
      }
      Section("音色") {
        navigationRow(.studio)
        navigationRow(.voices)
      }
      Section("活动") { navigationRow(.dashboard) }
    }
    .listStyle(.sidebar)
    .navigationTitle("VoiceDock")
    .navigationSplitViewColumnWidth(min: 180, ideal: 205, max: 260)
    .safeAreaInset(edge: .bottom, spacing: 0) {
      HStack(spacing: 7) {
        Image(systemName: engine.health == nil ? "circle.dotted" : "checkmark.circle")
          .foregroundStyle(engine.health == nil ? Color.secondary : .green)
        Text(engine.health == nil ? engine.state : "本地引擎已连接")
          .lineLimit(1)
        Spacer(minLength: 0)
        SettingsLink { Image(systemName: "gearshape") }
          .buttonStyle(.borderless).help("设置… (⌘,)")
      }
      .font(.caption).foregroundStyle(.secondary).padding(12)
    }
  }
  private func navigationRow(_ page: Page) -> some View {
    NavigationLink(value: page) {
      Label(page.rawValue, systemImage: page.icon).badge(page == .voices ? store.voices.count : 0)
    }.tag(page)
  }
}

struct EngineActivityButton: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @State private var showing = false
  var body: some View {
    Button {
      showing.toggle()
    } label: {
      if store.activeJob?.state == "running" {
        ProgressView().controlSize(.small).frame(width: 18, height: 18)
      } else {
        Image(systemName: "waveform.badge.magnifyingglass")
      }
    }
    .help("本地引擎活动").accessibilityLabel("本地引擎活动")
    .popover(isPresented: $showing) {
      VStack(alignment: .leading, spacing: 16) {
        Label(engine.state, systemImage: "desktopcomputer").font(.headline)
        if let health = engine.health {
          LabeledContent("内存", value: String(format: "%.0f MB", health.memory_mb))
          LabeledContent("已加载模型", value: "\(health.models.filter { $0.state == "loaded" }.count)")
        }
        if let job = store.activeJob {
          Divider()
          Text(job.message).font(.callout)
          ProgressView(value: job.progress)
        }
        Divider()
        HStack {
          SettingsButton("管理模型…", pane: "models")
          Spacer()
          Button("刷新") { Task { await store.refresh() } }
        }
      }.padding(20).frame(width: 300)
    }
  }
}

struct DetailHeading: View {
  let title: String
  var subtitle = ""
  var body: some View {
    VStack(alignment: .leading, spacing: 5) {
      Text(title).font(.title2.bold()).textSelection(.enabled)
      if !subtitle.isEmpty { Text(subtitle).font(.callout).foregroundStyle(.secondary) }
    }
  }
}

struct BottomBar<Content: View>: View {
  @ViewBuilder var content: Content
  var body: some View {
    VStack(spacing: 0) {
      Divider()
      HStack(spacing: 12) { content }.font(.caption).padding(.horizontal, 16).padding(.vertical, 9)
    }.background(.bar)
  }
}

struct VoicePicker: View {
  @EnvironmentObject private var store: AppState
  var body: some View {
    Picker("音色", selection: $store.selectedVoice) {
      Text("选择音色").tag("")
      ForEach(store.voices) { Text($0.name).tag($0.id) }
    }.disabled(store.synthesizing || store.conversing)
  }
}

struct SheetHeader: View {
  let title: String
  var subtitle = ""
  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      Text(title).font(.title2.bold())
      if !subtitle.isEmpty { Text(subtitle).font(.callout).foregroundStyle(.secondary) }
    }.frame(maxWidth: .infinity, alignment: .leading).padding(20)
  }
}

func localTimestamp(_ text: String) -> String {
  let parser = ISO8601DateFormatter()
  parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
  guard let date = parser.date(from: text) ?? ISO8601DateFormatter().date(from: text) else {
    return text
  }
  return date.formatted(.dateTime.month().day().hour().minute())
}

func emotionName(_ value: String) -> String {
  ["calm": "平静", "happy": "开心", "angry": "生气", "sad": "悲伤"][value] ?? value
}

struct SettingsButton: View {
  @Environment(\.openSettings) private var openSettings
  let title: String
  let pane: String
  init(_ title: String, pane: String = "general") {
    self.title = title
    self.pane = pane
  }
  var body: some View {
    Button(title) {
      UserDefaults.standard.set(pane, forKey: "settingsTab")
      openSettings()
    }
  }
}

@MainActor
func withLocalError(_ failure: Binding<String?>, operation: () async throws -> Void) async {
  do { try await operation() } catch { failure.wrappedValue = error.localizedDescription }
}
extension View {
  func localFailure(_ failure: Binding<String?>) -> some View {
    alert(
      "无法完成操作",
      isPresented: Binding(
        get: { failure.wrappedValue != nil }, set: { if !$0 { failure.wrappedValue = nil } })
    ) {
      Button("好", role: .cancel) { failure.wrappedValue = nil }
    } message: {
      Text(failure.wrappedValue ?? "")
    }
  }
}

func speakerTitle(_ cluster: String) -> String {
  if let last = cluster.components(separatedBy: "speaker_").last, let index = Int(last) {
    return "说话人 \(index + 1)"
  }
  return "未分组"
}
