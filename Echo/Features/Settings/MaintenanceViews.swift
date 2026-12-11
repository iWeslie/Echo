import AppKit
import SwiftUI

struct ProjectLocationSettings: View {
  /// False when the settings window is only laid out, as in offscreen rendering.
  var loads = true
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @State private var path = ""
  @State private var backup = ""
  @State private var job: Job?
  @State private var failure: String?
  @State private var selected: URL?
  @State private var confirming = false
  @State private var available = true
  private var running: Bool { job?.state == "running" }
  // Rows of the 工作室项目位置 group in 通用 > 高级; the first row is always there and
  // carries what the whole group needs once.
  var body: some View {
    LabeledContent("位置") {
      Text(path.isEmpty ? "—" : path).font(.callout).textSelection(.enabled)
        .lineLimit(2).truncationMode(.middle)
    }
    .task { if loads { await refresh() } }
    .localFailure($failure)
    .confirmationDialog("将工作室项目迁移到新位置？", isPresented: $confirming, titleVisibility: .visible) {
      Button("迁移项目") { migrate() }
      Button("取消", role: .cancel) { selected = nil }
    } message: {
      Text(selected?.path ?? "")
    }
    if !available {
      Label("项目磁盘不可用，请连接外置磁盘后刷新。", systemImage: "externaldrive.badge.exclamationmark")
        .foregroundStyle(.orange)
    }
    if running, let job {
      ProgressView(value: job.progress) { Text(job.message) }
      Button("取消迁移") {
        Task {
          await withLocalError($failure) { _ = try await engine.raw("/v1/jobs/\(job.id)/pause") }
        }
      }
    } else {
      HStack {
        Button("更改位置…") { choose() }.disabled(!available)
        Button("刷新") { Task { await refresh() } }
        Spacer()
        Button("在访达中显示") { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }.disabled(
          path.isEmpty)
      }.disabled(store.recording || store.conversing || store.synthesizing || store.studioEditing)
      if let job { Text(job.message).font(.caption).foregroundStyle(.secondary) }
    }
    if !backup.isEmpty {
      Text("恢复副本：\(backup)").font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
    }
  }
  private func refresh() async {
    await withLocalError($failure) {
      let result = try await engine.raw("/v1/projects/location", method: "GET")
      path = result["path"] as? String ?? ""
      available = result["available"] as? Bool ?? true
    }
  }
  private func choose() {
    let panel = NSOpenPanel()
    panel.title = String(localized: "选择空的项目文件夹")
    panel.prompt = String(localized: "选择文件夹")
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.canCreateDirectories = true
    if panel.runModal() == .OK, let url = panel.url {
      selected = url
      confirming = true
    }
  }
  private func migrate() {
    guard let selected else { return }
    Task {
      await withLocalError($failure) {
        let initial: Job = try await engine.call(
          "/v1/projects/location", method: "POST", body: ["path": selected.path])
        try await engine.awaitJob(initial) { job = $0 }
        let result =
          try await engine.raw("/v1/jobs/\(initial.id)", method: "GET")["result"] as? [String: Any]
        backup = result?["backup_path"] as? String ?? ""
        await refresh()
        await store.refresh()
      }
    }
  }
}

struct SpeakerCalibration: Codable, Sendable {
  struct Bin: Identifiable {
    var id: String { "\(score)-\(target)" }
    let score: Double
    let count: Int
    let target: Bool
  }
  var bins: [Bin] {
    guard let minimum = samples.map(\.score).min(), let maximum = samples.map(\.score).max() else {
      return []
    }
    return (Int(floor(minimum * 20))...Int(floor(maximum * 20))).flatMap { index in
      [false, true].map { target in
        Bin(
          score: Double(index) / 20 + 0.025,
          count: samples.filter { Int(floor($0.score * 20)) == index && $0.target == target }.count,
          target: target)
      }
    }
  }
  struct Point: Codable, Identifiable, Sendable {
    var id: Double { threshold }
    let threshold: Double
    let recall: Double
    let false_positive_rate: Double
  }
  struct Sample: Codable, Identifiable, Sendable {
    let id: String
    let score: Double
    let target: Bool
  }
  let recommended_threshold: Double
  let recall: Double
  let false_positive_rate: Double
  let positive_count: Int
  let negative_count: Int
  let roc: [Point]
  let samples: [Sample]
}

struct CalibrationSheet: View {
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.dismiss) private var dismiss
  let projectID: String
  let clips: [Clip]
  let penalty: Double
  let apply: (Double) -> Void
  @State private var report: SpeakerCalibration?
  @State private var busy = false
  @State private var failure: String?
  @State private var saved = false
  private var seeds: Int { clips.filter { $0.seed == 1 && $0.status != "rejected" }.count }
  private var positives: Int { clips.filter { $0.seed != 1 && $0.status == "accepted" }.count }
  private var negatives: Int { clips.filter { $0.seed != 1 && $0.status == "rejected" }.count }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "声纹阈值标定"), subtitle: String(localized: "使用独立人工标注，选取目标人物召回率达到 90% 时的阈值。"))
      Form {
        Section("标注集") {
          LabeledContent("目标声音", value: String(localized: "\(seeds) 条"))
          LabeledContent("正样本 · 已接受且不是目标声音", value: String(localized: "\(positives) / 50 条"))
          LabeledContent("负样本 · 已拒绝且不是目标声音", value: String(localized: "\(negatives) / 50 条"))
          LabeledContent("负样本影响", value: String(format: "%.2f", penalty))
          Text("目标声音不参与验证。每条负样本评分时会从负样本库排除自身。标注集应覆盖不同场景和其他说话人。")
            .font(.caption).foregroundStyle(.secondary)
          Button(busy ? "正在计算…" : "开始计算") { calculate() }
            .disabled(busy || seeds == 0 || positives < 50 || negatives < 50)
          if seeds == 0 || positives < 50 || negatives < 50 {
            Label("请先在核对中准备独立的目标声音，以及至少 50 条正样本和 50 条负样本。", systemImage: "info.circle")
              .font(.callout).foregroundStyle(.secondary)
          }
        }
        if let report {
          Section("结果") {
            LabeledContent("建议阈值", value: String(format: "%.4f", report.recommended_threshold))
            LabeledContent("召回率", value: String(format: "%.1f%%", report.recall * 100))
            LabeledContent(
              "误接受率", value: String(format: "%.1f%%", report.false_positive_rate * 100))
            Text("此结果仅代表当前标注集，不代表新素材的准确率。")
              .font(.caption).foregroundStyle(.secondary)
            NativeROCPlot(
              points: report.roc.map { PlotCoordinate(x: $0.false_positive_rate, y: $0.recall) }
            ).frame(height: 150)
            NativeBarPlot(
              values: report.bins.map { bin in
                PlotValue(
                  id: bin.id, label: String(format: "%.2f", bin.score), value: Double(bin.count),
                  group: bin.target ? String(localized: "目标人物") : String(localized: "其他人物"))
              }, unit: String(localized: "匹配分数"), valueUnit: String(localized: "条")
            ).frame(height: 185)
            Button(saved ? "已应用" : "应用阈值") { save(report.recommended_threshold) }.disabled(
              saved || busy)
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        if busy { ProgressView().controlSize(.small) }
        Spacer()
        Button("完成") { dismiss() }.keyboardShortcut(.defaultAction).disabled(busy)
      }
    }.frame(width: 620, height: 640).localFailure($failure)
  }
  private func calculate() {
    busy = true
    saved = false
    Task {
      await withLocalError($failure) {
        report = try await engine.call(
          "/v1/projects/\(projectID)/calibration", method: "POST", body: ["penalty": penalty])
      }
      busy = false
    }
  }
  private func save(_ threshold: Double) {
    busy = true
    Task {
      await withLocalError($failure) {
        _ = try await engine.raw(
          "/v1/projects/\(projectID)/preferences", body: ["threshold": threshold])
        apply(threshold)
        saved = true
      }
      busy = false
    }
  }
}

struct SelfTestSheet: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @EnvironmentObject private var permissions: PermissionsCenter
  @Environment(\.dismiss) private var dismiss
  @State private var job: Job?
  @State private var loadModels = true
  @State private var failure: String?
  @State private var mic = AudioCapture()
  @State private var testingMic = false
  @State private var level = 0.0
  @State private var peak = 0.0
  @State private var micMessage = ""
  @State private var method = "ax"
  @State private var insertionMessage = ""
  @State private var delayedTest: Task<Void, Never>?
  @State private var micTimer: Task<Void, Never>?
  private var running: Bool { job?.state == "running" }
  private var voiceBusy: Bool { store.recording || store.conversing || store.synthesizing }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "诊断与自检"), subtitle: String(localized: "检查这台 Mac 上的语音引擎、音频工具、模型和输入功能。"))
      Form {
        Section("系统权限") {
          HotkeyStatusView(hotkey: store.hotkey)
          permission(String(localized: "麦克风"), granted: permissions.microphone)
          permission(String(localized: "输入监控"), granted: permissions.monitoring)
          permission(String(localized: "辅助功能"), granted: permissions.accessibility)
          Button("刷新状态") { permissions.refresh() }
        }
        Section("语音引擎与模型") {
          Toggle("实际加载当前档位的识别、合成、对话与端点模型", isOn: $loadModels).disabled(running)
          if let job {
            if running { ProgressView(value: job.progress) { Text(job.message) } }
            ForEach(job.results ?? []) { item in
              LabeledContent {
                Label(
                  item.status == "passed" ? "通过" : item.status == "failed" ? "失败" : "未验证",
                  systemImage: item.status == "passed"
                    ? "checkmark.circle" : item.status == "failed" ? "xmark.circle" : "minus.circle"
                )
                .foregroundStyle(item.status == "failed" ? .red : .secondary)
              } label: {
                VStack(alignment: .leading, spacing: 4) {
                  Text(item.name)
                  Text(item.detail).font(.caption).foregroundStyle(.secondary)
                }
              }
            }
            if !running { Text(job.message).foregroundStyle(.secondary) }
          }
          HStack {
            Button("运行自检") { run() }.disabled(running || voiceBusy || testingMic)
            if running, let job {
              Button("停止") {
                Task {
                  await withLocalError($failure) {
                    _ = try await engine.raw("/v1/jobs/\(job.id)/pause")
                  }
                }
              }
            }
          }
          Text("未下载的模型会显示为未验证。自检结束后释放本次新加载的模型，不会自动下载。")
            .font(.caption).foregroundStyle(.secondary)
        }
        Section("麦克风测试") {
          HStack {
            WaveBars(level: testingMic ? level : 0)
            Spacer()
            Button(testingMic ? "停止测试" : "测试 5 秒") { testingMic ? stopMic() : startMic() }
              .disabled(!permissions.microphone || voiceBusy || running)
          }
          if !micMessage.isEmpty { Text(micMessage).font(.callout).foregroundStyle(.secondary) }
        }
        Section("输入测试") {
          Picker("输入方式", selection: $method) {
            Text("辅助功能").tag("ax")
            Text("模拟键入").tag("unicode")
          }
          Text("点按后，在 3 秒内切换到要测试的应用并放好光标，Echo 会输入“Echo 输入测试。”。")
            .font(.caption).foregroundStyle(.secondary)
          Button(delayedTest == nil ? "开始测试" : "取消测试") { testInsertion() }
            .disabled(!permissions.accessibility || voiceBusy || running)
          if !insertionMessage.isEmpty {
            Text(insertionMessage).font(.callout).foregroundStyle(.secondary)
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        Button("导出诊断…") {
          Task {
            await withLocalError($failure) {
              if let path = try await engine.raw("/v1/diagnostics/export")["path"] as? String {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
              }
            }
          }
        }
        Spacer()
        Button("完成") { dismiss() }.keyboardShortcut(.defaultAction).disabled(running)
      }
    }.frame(width: 680, height: 680).localFailure($failure)
      .onAppear { permissions.refresh() }
      .onDisappear {
        delayedTest?.cancel()
        micTimer?.cancel()
        if testingMic { stopMic() }
      }
  }
  private func permission(_ title: String, granted: Bool) -> some View {
    LabeledContent(title, value: granted ? String(localized: "已授权") : String(localized: "未授权 · 测试暂缓"))
      .accessibilityElement(children: .ignore).accessibilityLabel(
        "\(title)，\(granted ? String(localized: "已授权") : String(localized: "未授权，测试暂缓"))")
  }
  private func run() {
    Task {
      await withLocalError($failure) {
        let initial: Job = try await engine.call(
          "/v1/diagnostics/check", method: "POST", body: ["load_models": loadModels])
        try await engine.awaitJob(initial) { job = $0 }
        await store.refresh()
      }
    }
  }
  private func startMic() {
    do {
      store.capture.stop()
      peak = 0
      level = 0
      try mic.start { _, value in
        Task { @MainActor in
          level = value
          peak = max(peak, value)
        }
      }
      testingMic = true
      micMessage = String(localized: "请自然说话，观察输入电平。")
      micTimer = Task {
        do {
          try await Task.sleep(for: .seconds(5))
          stopMic()
        } catch {}
      }
    } catch {
      failure = error.localizedDescription
      store.prepareMicrophone()
    }
  }
  private func stopMic() {
    micTimer?.cancel()
    mic.stop()
    testingMic = false
    micMessage = peak > 0.005 ? String(localized: "已采集到声音，峰值电平 \(Int(min(1, peak) * 100))%。") : String(localized: "输入电平很低，请检查设备和静音状态。")
    store.prepareMicrophone()
  }
  private func testInsertion() {
    if let delayedTest {
      delayedTest.cancel()
      self.delayedTest = nil
      insertionMessage = String(localized: "测试已取消")
      return
    }
    insertionMessage = String(localized: "请切换到目标应用，3 秒后输入。")
    let chosen = method
    delayedTest = Task {
      do {
        try await Task.sleep(for: .seconds(3))
        guard
          NSWorkspace.shared.frontmostApplication?.bundleIdentifier != Bundle.main.bundleIdentifier
        else {
          insertionMessage = String(localized: "未切换到其他应用，测试已取消。")
          delayedTest = nil
          return
        }
        let insertion = TextInsertion()
        insertion.lockTarget(readContext: false)
        guard insertion.target != nil, !insertion.secure else {
          insertionMessage = insertion.secure ? String(localized: "系统安全输入已开启，测试已取消。")
            : String(localized: "未找到可编辑输入框：\(insertion.appName)（\(insertion.focusStatus)）。")
          delayedTest = nil
          return
        }
        insertion.rule.method = chosen
        insertionMessage = insertion.insert(String(localized: "Echo 输入测试。")) ?? String(localized: "已发送文字，请在目标输入框核对结果。")
      } catch { insertionMessage = String(localized: "测试已取消") }
      delayedTest = nil
    }
  }
}
