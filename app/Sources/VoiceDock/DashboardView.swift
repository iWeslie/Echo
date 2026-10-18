import Charts
import SwiftUI

struct DashboardView: View {
  @EnvironmentObject private var store: AppState
  @State private var measurement = "audible"
  private var values: [Double] {
    store.metrics.compactMap { measurement == "audible" ? $0.audible_response_ms : $0.response_ms }
      .sorted()
  }
  private var phases: [String] { ["语音识别", "模型首字", "句子完成", "语音合成", "音频播放"] }
  private struct Stage: Identifiable {
    let id: String
    let turn: String
    let name: String
    let start: Double
    let end: Double
  }
  private var stages: [Stage] {
    var result: [Stage] = []
    for (index, metric) in store.metrics.prefix(12).reversed().enumerated() {
      let endpoints = [
        metric.asr_final, metric.llm_first_token, metric.first_sentence, metric.tts_first_audio,
        measurement == "audible" ? metric.playback_started : nil,
      ]
      var previous = metric.user_end
      for (phase, point) in endpoints.enumerated() {
        guard let point, point >= previous else { continue }
        result.append(
          Stage(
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
      VStack(alignment: .leading, spacing: 20) {
        HStack {
          Picker("延迟测量", selection: $measurement) {
            Text("说完到出声").tag("audible")
            Text("说完到首包").tag("packet")
          }.pickerStyle(.segmented).frame(width: 260)
          Spacer()
          Text("\(values.count) 轮有测量结果").font(.callout).foregroundStyle(.secondary)
        }
        GroupBox {
          HStack(spacing: 24) {
            statistic("中位数", value: percentile(0.5), unit: "ms")
            Divider()
            statistic("P90", value: percentile(0.9), unit: "ms")
            Divider()
            statistic("对话记录", value: "\(store.metrics.count)", unit: "轮")
          }.padding(12)
        }
        GroupBox {
          if stages.isEmpty {
            ContentUnavailableView(
              "暂无对话测量", systemImage: "chart.bar.xaxis", description: Text("完成一次对话后，即可查看各阶段耗时。"))
          } else {
            Chart {
              ForEach(stages) { stage in
                BarMark(
                  xStart: .value("开始", stage.start), xEnd: .value("结束", stage.end),
                  y: .value("轮次", stage.turn)
                )
                .foregroundStyle(by: .value("阶段", stage.name))
              }
              RuleMark(x: .value("目标", 1800)).lineStyle(StrokeStyle(dash: [4, 4])).foregroundStyle(
                .secondary)
            }.chartForegroundStyleScale(
              domain: phases, range: [.blue, .purple, .indigo, .teal, .orange]
            )
            .chartXAxisLabel("毫秒").chartYAxisLabel("对话轮次")
            .frame(height: max(200, Double(min(12, store.metrics.count)) * 27)).padding(12)
            .accessibilityRepresentation { Text("阶段耗时图。每一轮的完整数值可在下方逐轮明细表格中读取。") }
          }
        } label: {
          Text("阶段耗时").font(.headline)
        }
        Text(
          measurement == "audible"
            ? "出声时间来自 Mac 音频播放回调。缺少播放回调的轮次不计入统计；虚线为 1.8 秒目标。" : "首包时间指本地引擎生成第一段音频的时间。虚线为 1.8 秒目标。"
        )
        .font(.caption).foregroundStyle(.secondary)
        GroupBox {
          if values.isEmpty {
            Text("暂无数据").foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(35)
          } else {
            Chart {
              ForEach(Array(Set(values.map { Int($0 / 500) })).sorted(), id: \.self) { bin in
                BarMark(
                  x: .value("延迟", "\(bin * 500)"),
                  y: .value("轮数", values.filter { Int($0 / 500) == bin }.count))
              }
            }.chartXAxisLabel("毫秒 · 每档 500 ms").chartYAxisLabel("轮数").frame(height: 160).padding(12)
              .accessibilityRepresentation {
                Text(
                  "延迟分布图。\(values.count) 轮测量，中位数 \(percentile(0.5)) 毫秒，P90 \(percentile(0.9)) 毫秒。")
              }
          }
        } label: {
          Text("延迟分布").font(.headline)
        }
        if !store.metrics.isEmpty {
          GroupBox {
            Table(Array(store.metrics.prefix(20))) {
              TableColumn("记录") { metric in
                Text(String(metric.id.suffix(6))).font(.system(.caption, design: .monospaced))
              }.width(55)
              TableColumn("识别") { metric in Text(interval(metric.user_end, metric.asr_final)) }
              TableColumn("模型首字") { metric in
                Text(interval(metric.asr_final ?? metric.user_end, metric.llm_first_token))
              }
              TableColumn("成句") { metric in
                Text(interval(metric.llm_first_token, metric.first_sentence))
              }
              TableColumn("语音合成") { metric in
                Text(interval(metric.first_sentence, metric.tts_first_audio))
              }
              TableColumn("播放") { metric in
                Text(interval(metric.tts_first_audio, metric.playback_started))
              }
              TableColumn("总延迟") { metric in
                Text(
                  (measurement == "audible" ? metric.audible_response_ms : metric.response_ms).map {
                    String(format: "%.0f", $0)
                  } ?? "—")
              }
            }.tableStyle(.inset).frame(height: min(360, Double(store.metrics.count * 27 + 36)))
          } label: {
            Text("逐轮明细 · 毫秒").font(.headline)
          }
        }
      }.padding(24).frame(maxWidth: 1100).frame(maxWidth: .infinity)
    }
    .toolbar {
      ToolbarItemGroup {
        Button("刷新", systemImage: "arrow.clockwise") { Task { await store.refresh() } }
        Button("导出原始记录", systemImage: "square.and.arrow.up") { export() }.disabled(
          store.metrics.isEmpty)
      }
    }
  }
  private func interval(_ start: Double?, _ end: Double?) -> String {
    guard let start, let end else { return "—" }
    return String(format: "%.0f", max(0, end - start))
  }
  private func statistic(_ label: String, value: String, unit: String) -> some View {
    VStack(alignment: .leading, spacing: 8) {
      Text(label).font(.callout).foregroundStyle(.secondary)
      HStack(alignment: .firstTextBaseline, spacing: 5) {
        Text(value).font(.largeTitle).monospacedDigit()
        Text(unit).foregroundStyle(.secondary)
      }
    }.frame(maxWidth: .infinity, alignment: .leading)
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
        panel.nameFieldStringValue = "voicedock-metrics.jsonl"
        if panel.runModal() == .OK, let url = panel.url { try data.write(to: url) }
      }
    }
  }
}
