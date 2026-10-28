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
    var parts = ["\(entries.count) 条记录"]
    if store.pendingDictationCount > 0 { parts.append("\(store.pendingDictationCount) 段等待处理") }
    parts.append(store.saveHistory ? "历史保存在本机" : "历史已关闭")
    return parts.joined(separator: " · ")
  }

  var body: some View {
    HSplitView {
      List(selection: $selection) {
        ForEach(entries) { entry in
          VStack(alignment: .leading, spacing: 6) {
            Text(entry.text).lineLimit(2)
            HStack {
              Text(entry.app.isEmpty ? "VoiceDock" : entry.app).lineLimit(1)
              Spacer()
              Text(localTimestamp(entry.created_at))
            }.font(.caption).foregroundStyle(.secondary)
          }.padding(.vertical, 5).tag(entry.id)
            .contextMenu { Button("复制") { store.insertion.copyByUser(entry.text) } }
        }
      }
      .listStyle(.inset(alternatesRowBackgrounds: false))
      .searchable(text: $query, prompt: "搜索听写记录")
      .overlay {
        if entries.isEmpty {
          ContentUnavailableView(
            query.isEmpty ? "没有听写记录" : "没有搜索结果", systemImage: "text.alignleft",
            description: Text(query.isEmpty ? "按住听写快捷键开始说话。" : "试试其他关键词。"))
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
            DictationTranscript(presentation: store.dictationPresentation, placeholder: "开始说话，文字会出现在这里。").font(.title3)
              .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(24)
          }
        } else if !store.unwrittenDictation.isEmpty {
          ScrollView {
            VStack(alignment: .leading, spacing: 20) {
              HStack(alignment: .top) {
                DetailHeading(title: "未写入的听写结果", subtitle: "完整结果暂留在这里，剪贴板未改动。")
                Spacer()
                Button("关闭") { store.unwrittenDictation = "" }
              }
              Text(store.unwrittenDictation).font(.title3).lineSpacing(6)
                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
            }.frame(minWidth: 0, maxWidth: 740, alignment: .leading).padding(32)
              .frame(maxWidth: .infinity, alignment: .top)
          }
        } else if let selected {
          ScrollView {
            VStack(alignment: .leading, spacing: 24) {
              DetailHeading(
                title: selected.app.isEmpty ? "听写" : selected.app,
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
          ContentUnavailableView {
            Label("全局听写", systemImage: "waveform")
          } description: {
            Text("在任意输入区按住听写快捷键，松开后完成。\n你也可以先在这里测试麦克风。")
          } actions: {
            Button("测试听写…") { testing = true }
            if !permissions.microphone || !permissions.monitoring || !permissions.accessibility {
              SettingsButton("设置权限…", pane: "privacy")
            }
          }.frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
        }
        if let notice = store.dictationQueueNotice {
          Label(notice, systemImage: "exclamationmark.circle").font(.callout)
            .foregroundStyle(.secondary).padding(12)
        }
      }.frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
    }
    .onChange(of: store.compactNavigationExpanded, initial: true) { _, expanded in
      if expanded { inspecting = false }
    }
    .inspector(isPresented: $inspecting) {
      Form {
        Section("听写") {
          LabeledContent(
            "上屏方式",
            value: ["stream": "边说边上屏", "final": "完成后上屏", "sentence": "按句上屏"][store.insertionMode]
              ?? store.insertionMode)
          LabeledContent("第二遍识别", value: store.twoPass ? "开启" : "关闭")
          LabeledContent("实时纠错", value: store.contextCorrectionStatus(engine.health))
            .id(store.contextCorrectionStatus(engine.health))
          LabeledContent("上下文", value: store.readContext ? "开启" : "关闭")
        }
        Section("热词") { Text(store.hotwords).textSelection(.enabled) }
        Section("系统权限") {
          permission("麦克风", granted: permissions.microphone)
          permission("输入监控", granted: permissions.monitoring)
          permission("辅助功能", granted: permissions.accessibility)
          SettingsButton("打开设置…", pane: "dictation")
        }
      }.formStyle(.grouped).inspectorColumnWidth(min: 230, ideal: 260, max: 320)
    }
    .navigationSubtitle(subtitle)
    .toolbar {
      ToolbarItem {
        Button("测试听写", systemImage: "mic") { testing = true }.help("测试听写…")
      }
      ToolbarSpacer(.fixed)
      ToolbarItemGroup {
        Button("复制文字", systemImage: "doc.on.doc") {
          if !store.unwrittenDictation.isEmpty { store.insertion.copyByUser(store.unwrittenDictation) }
          else if let selected { store.insertion.copyByUser(selected.text) }
        }.disabled(selected == nil && store.unwrittenDictation.isEmpty)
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
  private func permission(_ title: String, granted: Bool) -> some View {
    LabeledContent(title) {
      Image(systemName: granted ? "checkmark.circle.fill" : "circle").foregroundStyle(
        granted ? Color.green : .secondary
      ).accessibilityLabel(granted ? "已授权" : "未授权")
    }
  }
}

struct DictationTestSheet: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  @State private var text = ""
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: "测试听写", subtitle: "点击输入区后使用听写快捷键，或点击录音按钮。")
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
          Text(store.recording ? "正在完成识别…" : "音频在本机识别").foregroundStyle(.secondary)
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
