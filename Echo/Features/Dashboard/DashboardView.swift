import SwiftUI
import UniformTypeIdentifiers

struct DashboardView: View {
  @EnvironmentObject private var store: AppState
  @State private var measurement = "audible"
  @State private var inputKind = "all"
  private var records: [Metric] {
    store.metrics.filter { inputKind == "all" || $0.input_kind == inputKind }
  }
  private var values: [Double] {
    records.compactMap { measurement == "audible" ? $0.audible_response_ms : $0.response_ms }
      .sorted()
  }
  private var phases: [String] { MetricName.stages.map(\.plain) }
  private var measured: MetricName { measurement == "audible" ? .audibleResponse : .firstAudio }
  private var stages: [PlotStage] {
    var result: [PlotStage] = []
    for (index, metric) in records.prefix(12).reversed().enumerated() {
      let endpoints = [
        metric.asr_final, metric.llm_first_token, metric.first_sentence, metric.tts_first_audio,
        measurement == "audible" ? metric.playback_started : nil,
      ]
      var previous = metric.user_end
      for (phase, point) in endpoints.enumerated() {
        guard let point, point >= previous else { continue }
        result.append(
          PlotStage(
            id: "\(metric.id)-\(phase)", turn: "\(index+1)", name: phases[phase],
            start: previous - metric.user_end, end: point - metric.user_end))
        previous = point
      }
    }
    return result
  }
  private func percentile(_ fraction: Double) -> String {
    values.isEmpty
      ? "—"
      : String(
        format: "%.0f", values[min(values.count - 1, Int(Double(values.count - 1) * fraction))])
  }
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 22) {
        HStack {
          Picker("测量方式", selection: $measurement) {
            Text(MetricName.audibleResponse.plain).tag("audible")
            Text(MetricName.firstAudio.plain).tag("packet")
          }.pickerStyle(.segmented).labelsHidden().fixedSize()
            // A segment cannot carry its own tooltip, so the control explains both.
            .help(
              [MetricName.audibleResponse, .firstAudio].map { "\($0.plain)：\($0.term)" }
                .joined(separator: "\n"))
          Picker("输入来源", selection: $inputKind) {
            Text("全部来源").tag("all")
            Text("语音输入").tag("voice")
            Text("文字输入").tag("text")
          }.frame(width: 160)
          Spacer()
          Text("\(values.count) 轮有测量结果").font(.callout).foregroundStyle(.secondary)
        }
        InsetPanel {
          VStack(spacing: 0) {
            MetricRow(metric: .typical, value: percentile(0.5), unit: "ms")
            Divider()
            MetricRow(metric: .slow, value: percentile(0.9), unit: "ms")
            Divider()
            MetricRow(metric: .turns, value: "\(records.count)", unit: InterfaceLanguage.unit(String(localized: "轮"), count: records.count))
          }
        } label: {
          Text(measured.plain).help(measured.term)
        }
        InsetPanel {
          if stages.isEmpty {
            ContentUnavailableView(
              "暂无对话测量", systemImage: "chart.bar.xaxis", description: Text("完成一次对话后，就能看到各步用时。"))
          } else {
            NativeStagePlot(
              stages: stages, phases: phases,
              phaseHelp: Dictionary(uniqueKeysWithValues: MetricName.stages.map { ($0.plain, $0.term) }))
          }
        } label: {
          Text(MetricName.stageTimes.plain).help(MetricName.stageTimes.term)
        }
        Text(
          measurement == "audible"
            ? "从你说完到 Mac 开始播放声音的时间，虚线是 1.8 秒的目标。"
            : "从你说完到这台 Mac 生成出第一段声音的时间，虚线是 1.8 秒的目标。"
        )
        .font(.caption).foregroundStyle(.secondary)
        .help(
          measurement == "audible"
            ? "出声时间来自 Mac 音频播放回调；缺少回调的轮次不计入统计。评估完整语音延迟时请选择“语音输入”。"
            : "开始出声用时指语音引擎生成第一段音频的时间。")
        InsetPanel {
          if values.isEmpty {
            Text("暂无数据").foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(35)
          } else {
            NativeBarPlot(
              values: Array(0...(values.map { Int($0 / 500) }.max() ?? 0)).map { bin in
                PlotValue(
                  id: "\(bin)", label: "\(bin * 500)",
                  value: Double(values.filter { Int($0 / 500) == bin }.count))
              }, unit: String(localized: "毫秒 · 每档 500 ms"), valueUnit: String(localized: "轮")
            ).frame(height: 180).padding(12)
          }
        } label: {
          Text(MetricName.distribution.plain).help(MetricName.distribution.term)
        }
        if !records.isEmpty {
          InsetPanel {
            Table(Array(records.prefix(20))) {
              TableColumn("记录") { metric in
                Text(String(metric.id.suffix(6))).font(.system(.caption, design: .monospaced))
              }.width(55)
              TableColumn("来源") { metric in
                Text(
                  metric.input_kind == "voice" ? "语音" : metric.input_kind == "text" ? "文字" : "未标注")
              }.width(50)
              // A column header takes no tooltip; each cell carries its column's term instead.
              TableColumn(MetricName.recognition.plain) { metric in
                cell(interval(metric.user_end, metric.asr_final), .recognition)
              }
              TableColumn(MetricName.firstToken.plain) { metric in
                cell(interval(metric.asr_final ?? metric.user_end, metric.llm_first_token), .firstToken)
              }
              TableColumn(MetricName.firstSentence.plain) { metric in
                cell(interval(metric.llm_first_token, metric.first_sentence), .firstSentence)
              }
              TableColumn(MetricName.synthesis.plain) { metric in
                cell(interval(metric.first_sentence, metric.tts_first_audio), .synthesis)
              }
              TableColumn(MetricName.playback.plain) { metric in
                cell(interval(metric.tts_first_audio, metric.playback_started), .playback)
              }
              TableColumn(MetricName.total.plain) { metric in
                cell(
                  (measurement == "audible" ? metric.audible_response_ms : metric.response_ms).map {
                    String(format: "%.0f", $0)
                  } ?? "—", .total)
              }
            }.tableStyle(.inset).frame(height: min(360, Double(records.count * 27 + 36)))
          } label: {
            Text("每轮用时 · 毫秒")
          }
        }
      }.padding(24).frame(maxWidth: 1100).frame(maxWidth: .infinity)
    }
    .navigationSubtitle("对话在这台 Mac 上的响应用时")
    .toolbar {
      ToolbarItemGroup {
        Button("刷新", systemImage: "arrow.clockwise") { Task { await store.refresh() } }.help("刷新记录")
        Button("导出原始记录", systemImage: "square.and.arrow.up") { export() }
          .help("导出原始记录…").disabled(records.isEmpty)
      }
      ToolbarSpacer(.fixed)
      ToolbarItem {
        Button("基准报告…", systemImage: "chart.bar.doc.horizontal") { store.benchmarkRequested = true }
          .help("导入并查看基准报告…")
      }
    }
  }
  private func interval(_ start: Double?, _ end: Double?) -> String {
    guard let start, let end else { return "—" }
    return String(format: "%.0f", max(0, end - start))
  }
  private func cell(_ value: String, _ metric: MetricName) -> some View {
    Text(value).monospacedDigit().frame(maxWidth: .infinity, alignment: .leading)
      .help("\(metric.plain)：\(metric.term)")
  }
  private func export() {
    Task {
      await store.perform {
        let (data, response) = try await URLSession.shared.data(
          for: store.engine.request("/v1/metrics/export"))
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
          throw URLError(.badServerResponse)
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "echo-metrics.jsonl"
        if panel.runModal() == .OK, let url = panel.url { try data.write(to: url) }
      }
    }
  }
}

/// One measurement as a grouped-form row: the plain name, the number and its unit, and
/// the engineering term on hover.
struct MetricRow: View {
  let metric: MetricName
  let value: String
  var unit = ""
  var body: some View {
    LabeledContent {
      HStack(alignment: .firstTextBaseline, spacing: 4) {
        Text(value).monospacedDigit()
        if !unit.isEmpty { Text(unit).foregroundStyle(.secondary) }
      }
    } label: {
      Text(metric.plain)
    }
    .labeledContentStyle(InsetRowStyle())
    .help(metric.term)
    .accessibilityElement(children: .combine).accessibilityHint(metric.term)
  }
}

/// A grouped form's row inside an `InsetPanel`: name leading, value trailing.
struct InsetRowStyle: LabeledContentStyle {
  func makeBody(configuration: Configuration) -> some View {
    HStack(alignment: .firstTextBaseline) {
      configuration.label
      Spacer(minLength: 12)
      configuration.content
    }.padding(.vertical, 8).contentShape(Rectangle())
  }
}

struct BenchmarkResultsView: View {
  @Environment(\.dismiss) private var dismiss
  @State private var records: [[String: Any]] = []
  @State private var filename = ""
  @State private var includeCold = false
  @State private var failure: String?
  private struct Value: Identifiable {
    let id: String
    let model: String
    let value: Double
  }
  private func values(_ key: String) -> [Value] {
    let rows = records.filter { includeCold || ($0["cold"] as? Bool) != true }
    return Set(rows.compactMap { $0["model"] as? String }).sorted().compactMap { model in
      let samples = rows.filter { $0["model"] as? String == model }
      let keyName = key == "first_ms" ? ["first_ms", "first_audio_ms"] : [key]
      let numbers = samples.compactMap { row in keyName.compactMap { row[$0] as? Double }.first }
        .filter { $0.isFinite && $0 >= 0 }
      guard !numbers.isEmpty else { return nil }
      let denominator = key == "cer" ? "char_count" : key == "wer" ? "word_count" : ""
      let numerator = key == "cer" ? "char_errors" : "word_errors"
      let count = samples.compactMap { $0[denominator] as? Double }.reduce(0, +)
      let errors = samples.compactMap { $0[numerator] as? Double }.reduce(0, +)
      let weighted =
        !denominator.isEmpty
        && samples.allSatisfy { $0[denominator] is NSNumber && $0[numerator] is NSNumber }
      let mean =
        weighted && count > 0 ? errors / count : numbers.reduce(0, +) / Double(numbers.count)
      return Value(id: model + key, model: model, value: mean)
    }
  }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "基准报告"), subtitle: filename.isEmpty ? String(localized: "导入这台 Mac 上识别或合成测试生成的 JSON 报告。") : filename)
      if records.isEmpty {
        ContentUnavailableView(
          "还没有导入报告", systemImage: "chart.bar.doc.horizontal",
          description: Text("支持识别准确率、开始出声用时和生成速度的报告。")
        )
        .frame(maxWidth: .infinity, maxHeight: .infinity)
      } else {
        ScrollView {
          VStack(alignment: .leading, spacing: 16) {
            Toggle("包含冷启动测试", isOn: $includeCold)
            ForEach(
              [
                ("cer", MetricName.characterErrors, "%"), ("wer", .wordErrors, "%"),
                ("first_ms", .firstAudio, "ms"), ("rtf", .generationSpeed, ""),
              ], id: \.0
            ) { key, metric, unit in
              let points = values(key)
              if !points.isEmpty {
                InsetPanel {
                  NativeBarPlot(
                    values: points.map { point in
                      PlotValue(
                        id: point.id, label: point.model,
                        value: point.value * (unit == "%" ? 100 : 1))
                    }, unit: unit
                  ).frame(height: 180).padding(12)
                  VStack(spacing: 0) {
                    ForEach(points) { point in
                      if point.id != points.first?.id { Divider() }
                      LabeledContent(
                        point.model,
                        value: String(format: "%.2f %@", point.value * (unit == "%" ? 100 : 1), unit)
                      ).labeledContentStyle(InsetRowStyle()).monospacedDigit()
                    }
                  }
                } label: {
                  Text(metric.plain).help(metric.term)
                }
              }
            }
            Text("同一模型取平均值；包含错误计数的识别报告按字符或词数加权。空语言项不参与对应统计。").font(.caption).foregroundStyle(
              .secondary)
          }.padding(20)
        }
      }
      BottomBar {
        Button("导入报告…") { load() }
        Spacer()
        Button("完成") { dismiss() }.keyboardShortcut(.defaultAction)
      }
    }.frame(width: 780, height: 640).localFailure($failure)
  }
  private func load() {
    let panel = NSOpenPanel()
    panel.canChooseFiles = true
    panel.canChooseDirectories = false
    panel.allowedContentTypes = [.json]
    guard panel.runModal() == .OK, let url = panel.url else { return }
    do {
      guard (try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0) <= 20_000_000 else {
        throw NSError(
          domain: "Benchmark", code: 2,
          userInfo: [NSLocalizedDescriptionKey: String(localized: "报告文件过大，请选择小于 20 MB 的 JSON 报告。")])
      }
      guard
        let rows = try JSONSerialization.jsonObject(with: Data(contentsOf: url))
          as? [[String: Any]],
        rows.contains(where: { row in
          row["model"] is String
            && ["cer", "wer", "first_ms", "first_audio_ms", "rtf"].contains(where: {
              row[$0] is NSNumber
            })
        })
      else {
        throw NSError(
          domain: "Benchmark", code: 1,
          userInfo: [NSLocalizedDescriptionKey: String(localized: "请选择有效的 ASR 或 TTS 基准 JSON 报告。")])
      }
      let baseline = rows.compactMap { row -> [String: Any]? in
        guard var values = row["baseline_rates"] as? [String: Any] else { return nil }
        values["model"] = String(localized: "对照基线")
        return values
      }
      records = rows + baseline
      filename = url.lastPathComponent
    } catch { failure = error.localizedDescription }
  }
}
