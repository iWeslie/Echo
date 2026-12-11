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
  /// Whether the first-run guide is up. Kept apart from `welcomed`: the system can take a
  /// sheet down by itself, and that must not count as the person having seen the guide.
  @State private var guidePresented = false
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
    .sheet(isPresented: $guidePresented) { WelcomeView() }
    .onAppear { guidePresented = !welcomed }
    // 设置 > 重新打开首次引导 clears the flag; finishing or skipping the guide sets it.
    .onChange(of: welcomed) { _, seen in guidePresented = !seen }
    .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
      // A guide that went away without being finished or skipped comes back with the app.
      if !welcomed { guidePresented = true }
    }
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

  private var primaryNavigation: some View {
    NavigationSplitView(columnVisibility: $columnVisibility) {
      AppSidebar()
    } detail: {
      Group {
        switch store.page {
        case .dictation: DictationView()
        case .studio: EmptyView()
        case .voices: VoiceLibraryView()
        case .review: VoiceReviewView(review: store.voiceReview)
        case .playground: ReadAloudView()
        case .converse: ConversationView()
        case .dashboard: DashboardView()
        case .settings: SettingsView()
        }
      }
      .frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
      .navigationTitle(store.page.title)
    }
    .navigationSplitViewStyle(.balanced)

  }
}

struct AppSidebar: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @AppStorage("sidebarLabExpanded") private var labExpanded = false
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
        navigationRow(.voices)
        navigationRow(.studio)
      }
      // Development pages stay out of the way until they are wanted.
      Section("实验室", isExpanded: $labExpanded) {
        navigationRow(.review)
        navigationRow(.dashboard)
        Button { SiriGlassTunerWindowController.shared.show() } label: {
          Label("光效调试…", systemImage: "sparkles")
        }.buttonStyle(.plain)
        Button { store.benchmarkRequested = true } label: {
          Label("基准报告…", systemImage: "chart.bar.doc.horizontal")
        }.buttonStyle(.plain)
      }
    }
    .listStyle(.sidebar)
    .onChange(of: store.page, initial: true) { _, page in
      // A page reached from the 前往 menu must not be selected inside a collapsed group.
      if page.isLab { labExpanded = true }
    }
    .onChange(of: store.navigationRequests) { _, _ in
      // Choosing the lab page that is already shown reopens a group collapsed by hand.
      if store.page.isLab { labExpanded = true }
    }
    .navigationTitle("Echo")
    .navigationSplitViewColumnWidth(min: 175, ideal: 195, max: 240)
    .safeAreaInset(edge: .bottom, spacing: 0) {
      HStack(spacing: 6) {
        EngineStatusButton()
        Spacer(minLength: 0)
        SettingsLink { Image(systemName: "gearshape") }
          .buttonStyle(.borderless).help("设置…（⌘,）").accessibilityLabel("设置")
      }.padding(.horizontal, 12).padding(.vertical, 10)
    }
  }
  private func navigationRow(_ page: Page) -> some View {
    NavigationLink(value: page) {
      Label(page.title, systemImage: page.icon).badge(page == .voices ? store.voices.count : 0)
    }.tag(page)
      // The list selects rows by AXSelectedRows only; give assistive clients a press as well.
      .accessibilityAction { store.page = page }
  }
}

/// Engine state lives in one place: the sidebar footer. Clicking it shows memory,
/// loaded models and the running background job instead of a toolbar button on every page.
struct EngineStatusButton: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.appearsActive) private var appearsActive
  @State private var showing = false
  private var running: Bool { store.activeJob?.state == "running" }
  /// Two or three characters beside the dot; the full state is in the tooltip and the popover.
  static func label(running: Bool, ready: Bool, starting: Bool) -> String {
    if running { return String(localized: "处理中") }
    if ready { return String(localized: "已就绪") }
    return starting ? String(localized: "启动中") : String(localized: "未连接")
  }
  var body: some View {
    Button { showing.toggle() } label: {
      HStack(spacing: 7) {
        if running {
          ProgressView().controlSize(.mini)
        } else {
          Circle().fill(engine.health == nil ? Color.secondary.opacity(0.5) : Color.green)
            .frame(width: 7, height: 7)
        }
        Text(Self.label(running: running, ready: engine.health != nil, starting: engine.isStarting))
          .font(.caption).foregroundStyle(.secondary).lineLimit(1)
      }.contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .opacity(appearsActive ? 1 : 0.5)
    .help(running ? (store.activeJob?.message ?? String(localized: "正在处理后台任务")) : engine.state)
    .accessibilityLabel("语音引擎状态")
    .accessibilityValue(Self.label(running: running, ready: engine.health != nil, starting: engine.isStarting))
    .popover(isPresented: $showing, arrowEdge: .top) {
      VStack(alignment: .leading, spacing: 14) {
        Label(engine.state, systemImage: "cpu").font(.headline)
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
          SettingsButton(String(localized: "管理模型…"), pane: "models")
          Spacer()
          Button("刷新") { Task { await store.refresh() } }
        }
      }.padding(18).frame(width: 300)
    }
  }
}

struct DetailHeading: View {
  let title: String
  var subtitle = ""
  var body: some View {
    VStack(alignment: .leading, spacing: 5) {
      Text(title).font(.title2.weight(.semibold)).textSelection(.enabled)
      if !subtitle.isEmpty { Text(subtitle).font(.callout).foregroundStyle(.secondary) }
    }
  }
}

struct BottomBar<Content: View>: View {
  @ViewBuilder var content: Content
  var body: some View {
    HStack(spacing: 12) { content }.font(.callout).padding(.horizontal, 20).padding(.vertical, 11)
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
      Text(title).font(.title2.weight(.semibold))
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
  ["calm": String(localized: "平静"), "happy": String(localized: "开心"), "angry": String(localized: "生气"), "sad": String(localized: "悲伤")][value] ?? value
}

/// One line describing where an assembled reference came from, e.g. "由 2 段确认原声合成：s0003、s0004 · 2026-11-03".
func referenceProvenance(_ reference: Voice.Reference) -> String? {
  guard let sources = reference.sources, !sources.clips.isEmpty else { return nil }
  let files = InterfaceLanguage.series(sources.clips.map { $0.file.replacingOccurrences(of: ".wav", with: "") })
  let date = sources.created_at.map { " · " + String($0.prefix(10)) } ?? ""
  return String(localized: "由 \(sources.clips.count) 段确认原声合成：\(files)\(date)")
}

/// A reference's name in pickers and lists: its label if it has one, else its tone.
func referenceName(_ reference: Voice.Reference) -> String {
  if let label = reference.label?.trimmingCharacters(in: .whitespacesAndNewlines), !label.isEmpty { return label }
  return emotionName(reference.emotion)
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
  do { try await operation() }
  catch { if !AppState.isCancellation(error) { failure.wrappedValue = error.localizedDescription } }
}
extension View {
  /// Failures inside a sheet or a pane use the same wording as the app-wide alert.
  func localFailure(_ failure: Binding<String?>) -> some View { errorAlert(failure) }
}

func speakerTitle(_ cluster: String) -> String {
  if let last = cluster.components(separatedBy: "speaker_").last, let index = Int(last) {
    return String(localized: "说话人 \(index + 1)")
  }
  return String(localized: "未分组")
}
