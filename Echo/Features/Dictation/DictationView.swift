import SwiftUI

struct DictationView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @EnvironmentObject private var permissions: PermissionsCenter
  @State private var selection: String?
  @State private var query = ""
  @State private var testing = false
  @State private var inspecting = false
  private var entries: [HistoryEntry] {
    store.history.filter {
      query.isEmpty || $0.text.localizedCaseInsensitiveContains(query)
        || $0.app.localizedCaseInsensitiveContains(query)
    }
  }
  private var selected: HistoryEntry? { entries.first { $0.id == selection } }
  private var subtitle: String {
    var parts = [String(localized: "\(entries.count) 条记录")]
    if store.pendingDictationCount > 0 { parts.append(String(localized: "\(store.pendingDictationCount) 段等待处理")) }
    parts.append(store.saveHistory ? String(localized: "历史保存在这台 Mac") : String(localized: "历史已关闭"))
    return parts.joined(separator: " · ")
  }
  private var permissionNotice: DictationPage.PermissionNotice? {
    DictationPage.permissionNotice(
      microphone: permissions.microphone, monitoring: permissions.monitoring,
      accessibility: permissions.accessibility)
  }

  var body: some View {
    VStack(spacing: 0) {
      // Only reads the grant status and opens the matching Privacy pane; it never asks for,
      // resets or works around a permission.
      if let notice = permissionNotice {
        PageBanner(message: notice.message, systemImage: "exclamationmark.triangle.fill", tint: .yellow) {
          Button("打开系统设置…") { permissions.open(notice.pane) }
        }
        Divider()
      }
      if !store.unwrittenDictation.isEmpty {
        PageBanner(message: DictationPage.unwrittenMessage, systemImage: "exclamationmark.circle") {
          // The clipboard is written only by this click, through the same action as 拷贝文字.
          Button("拷贝") { store.insertion.copyByUser(store.unwrittenDictation) }
          Button("关闭") { store.unwrittenDictation = "" }.help("不再保留这段文字")
        } detail: {
          // Sized to the text up to a few lines, then scrolls, so the records stay in view.
          ScrollView {
            Text(store.unwrittenDictation).font(.body).lineSpacing(4).textSelection(.enabled)
              .frame(maxWidth: .infinity, alignment: .leading)
          }.frame(maxHeight: 132).fixedSize(horizontal: false, vertical: true)
        }
        Divider()
      }
      content
    }
    .onChange(of: store.compactNavigationExpanded, initial: true) { _, expanded in
      if expanded { inspecting = false }
    }
    .inspector(isPresented: $inspecting) {
      Form {
        Section("听写") {
          LabeledContent(
            "输入方式",
            value: ["stream": String(localized: "边说边输入"), "final": String(localized: "完成后输入"), "sentence": String(localized: "按句输入")][store.insertionMode]
              ?? store.insertionMode)
          LabeledContent("第二遍识别", value: store.twoPass ? String(localized: "开启") : String(localized: "关闭（状态）", defaultValue: "关闭"))
          LabeledContent("实时纠错", value: store.contextCorrectionStatus(engine.health))
            .id(store.contextCorrectionStatus(engine.health))
          LabeledContent("上下文", value: store.readContext ? String(localized: "开启") : String(localized: "关闭（状态）", defaultValue: "关闭"))
          SettingsButton(String(localized: "打开设置…"), pane: "dictation")
        }
        Section("热词") { Text(store.hotwords).textSelection(.enabled) }
      }.formStyle(.grouped).inspectorColumnWidth(min: 230, ideal: 260, max: 320)
    }
    .navigationSubtitle(subtitle)
    .toolbar {
      ToolbarItem {
        Button("测试听写", systemImage: "mic") { testing = true }.help("测试听写…")
      }
      ToolbarSpacer(.fixed)
      ToolbarItemGroup {
        // The record on screen comes first; the kept text has its own 拷贝 in the banner.
        Button("拷贝文字", systemImage: "doc.on.doc") {
          if let selected { store.insertion.copyByUser(selected.text) }
          else if !store.unwrittenDictation.isEmpty { store.insertion.copyByUser(store.unwrittenDictation) }
        }.disabled(selected == nil && store.unwrittenDictation.isEmpty).help("拷贝文字")
        Button("检查器", systemImage: "sidebar.right") {
          if !inspecting { store.inspectorSpaceRequested = UUID() }
          inspecting.toggle()
        }.help("显示听写信息")
      }
    }
    .sheet(isPresented: $testing) { DictationTestSheet() }
    .onAppear { if selection == nil { selection=entries.first?.id } }
    .onChange(of: store.history.first?.id) { _, id in if selection == nil { selection = id } }
  }

  private var content: some View {
    HSplitView {
      List(selection: $selection) {
        ForEach(entries) { entry in
          VStack(alignment: .leading, spacing: 6) {
            Text(entry.text).lineLimit(2)
            HStack {
              Text(entry.app.isEmpty ? "Echo" : entry.app).lineLimit(1)
              Spacer()
              Text(localTimestamp(entry.created_at))
            }.font(.caption).foregroundStyle(.secondary)
          }.padding(.vertical, 5).tag(entry.id)
            .contextMenu { Button("拷贝") { store.insertion.copyByUser(entry.text) } }
        }
      }
      .listStyle(.inset(alternatesRowBackgrounds: false))
      .searchable(text: $query, prompt: "搜索听写记录")
      .overlay {
        if entries.isEmpty {
          if query.isEmpty {
            // The pane beside this one already says how to start.
            Text("没有听写记录").foregroundStyle(.secondary)
          } else {
            ContentUnavailableView(
              "没有搜索结果", systemImage: "text.alignleft", description: Text("试试其他关键词。"))
          }
        }
      }
      .frame(minWidth:210,idealWidth:265,maxWidth:340)
      VStack(spacing: 0) {
        if store.recording {
          HStack {
            DictationMeter(level: store.dictationPresentation.level, active: store.capturingDictation)
            Text(store.capturingDictation ? "正在聆听…" : "正在完成识别…").font(.callout)
            Spacer()
            Button("结束听写") { store.endDictation() }.disabled(!store.capturingDictation)
          }.padding(16)
          Divider()
          ScrollView {
            DictationTranscript(presentation: store.dictationPresentation, placeholder: String(localized: "开始说话，文字会出现在这里。")).font(.title3)
              .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(24)
          }
        } else if let selected {
          ScrollView {
            VStack(alignment: .leading, spacing: 24) {
              DetailHeading(
                title: selected.app.isEmpty ? String(localized: "听写") : selected.app,
                subtitle: localTimestamp(selected.created_at))
              Text(selected.text).font(.title3).lineSpacing(6).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).frame(
                  maxWidth: .infinity, alignment: .leading)
              if let raw = selected.raw_text, !raw.isEmpty, raw != selected.text {
                DisclosureGroup("识别原文") {
                  Text(raw).textSelection(.enabled).padding(.top, 8).frame(
                    maxWidth: .infinity, alignment: .leading)
                }
              }
            }.frame(minWidth:0,maxWidth:740,alignment:.leading).padding(32)
              .frame(maxWidth:.infinity,alignment:.top)
          }
        } else {
          DictationEmptyState()
        }
        if let notice = store.dictationQueueNotice {
          Label(notice, systemImage: "exclamationmark.circle").font(.callout)
            .foregroundStyle(.secondary).padding(12)
        }
      }.frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
    }
  }
}

/// One sentence and the key to hold, as the person set it.
private struct DictationEmptyState: View {
  @AppStorage("shortcut") private var shortcut = "fn"
  var body: some View {
    VStack(spacing: 18) {
      KeyCap(label: DictationShortcut.keycap())
      Text(DictationPage.emptyStateSentence(shortcut: DictationShortcut.name()))
        .font(.title3).foregroundStyle(.secondary).multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        // Same floor as the banners, for the same reason.
        .frame(minWidth: 240)
    }
    // The helpers read the stored setting themselves; the identity redraws them when it changes.
    .id(shortcut)
    .padding(32).frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
    .accessibilityElement(children: .combine)
  }
}

/// A notice across the top of the page: what is wrong in one sentence, and what to do about it.
private struct PageBanner<Actions: View, Detail: View>: View {
  let message: String
  let systemImage: String
  var tint: Color = .secondary
  @ViewBuilder var actions: Actions
  @ViewBuilder var detail: Detail
  private static var minimumTextWidth: CGFloat { 240 }
  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      HStack(alignment: .firstTextBaseline, spacing: 10) {
        Label {
          // The floor matters: a window takes its minimum height from the page measured at
          // its narrowest, and without one this text is measured a character wide.
          Text(message).fixedSize(horizontal: false, vertical: true)
            .frame(minWidth: Self.minimumTextWidth, alignment: .leading)
        } icon: {
          Image(systemName: systemImage).foregroundStyle(tint)
        }
        Spacer(minLength: 12)
        actions
      }
      detail
    }
    .padding(.horizontal, 16).padding(.vertical, 10)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(.quinary)
    .accessibilityElement(children: .contain)
  }
}
extension PageBanner where Detail == EmptyView {
  init(
    message: String, systemImage: String, tint: Color = .secondary,
    @ViewBuilder actions: () -> Actions
  ) {
    self.init(message: message, systemImage: systemImage, tint: tint, actions: actions) { EmptyView() }
  }
}

struct DictationTestSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  @State private var text = ""
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "测试听写"), subtitle: String(localized: "点击输入区后使用听写快捷键，或点击录音按钮。"))
      Divider()
      TextEditor(text: $text).font(.body).padding(12).frame(height: 180)
        .overlay(alignment: .topLeading) {
          if text.isEmpty {
            Text("在这里试说一句…").foregroundStyle(.tertiary).padding(17).allowsHitTesting(false)
          }
        }
      DictationTranscriptPreview(presentation: store.dictationPresentation)
      BottomBar {
        if store.capturingDictation {
          DictationMeter(level: store.dictationPresentation.level)
        } else {
          Text(store.recording ? "正在完成识别…" : "音频在这台 Mac 上识别").foregroundStyle(.secondary)
        }
        Spacer()
        Button(
          store.recording ? "停止录音" : "开始录音", systemImage: store.recording ? "stop.fill" : "mic.fill"
        ) {
          if store.recording {
            store.endDictation()
          } else {
            Task { await store.beginTestDictation() }
          }
        }.disabled(store.recording && !store.capturingDictation)
        Button("完成") {
          if store.recording { store.endDictation() }
          dismiss()
        }.keyboardShortcut(.defaultAction)
      }
    }.frame(width: 560).onDisappear { if store.recording && !store.dictationTarget { store.cancelDictation(onlyActive: true) } }
  }
}

/// Frequent partials update the text surface, not every workstation view.
private struct DictationTranscript: View {
  @ObservedObject var presentation: DictationPresentation
  var placeholder = ""
  var body: some View {
    Text(presentation.transcript.isEmpty ? AttributedString(placeholder) : presentation.hypothesis.attributed)
  }
}
private struct DictationTranscriptPreview: View {
  @ObservedObject var presentation: DictationPresentation
  var body: some View {
    if !presentation.transcript.isEmpty {
      DictationTranscript(presentation: presentation).textSelection(.enabled)
        .frame(maxWidth: .infinity, alignment: .leading).padding(20)
    }
  }
}
