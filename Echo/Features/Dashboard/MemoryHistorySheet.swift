import Charts
import SwiftUI

struct MemoryHistoryReport: Codable, Sendable {
  struct ProcessUsage: Codable, Identifiable, Sendable {
    let pid: Int
    let role: String
    let footprint_mb: Double
    let peak_mb: Double
    var id: Int { pid }
    var name: String {
      switch role {
      case "app": String(localized: "应用界面")
      case "correction": String(localized: "上下文纠错")
      case "ocr": String(localized: "画面字幕识别")
      case "media": String(localized: "媒体处理")
      default: String(localized: "语音引擎")
      }
    }
  }
  struct Point: Codable, Identifiable, Sendable {
    let time: Double
    let total_mb: Double
    let processes: [ProcessUsage]
    var id: Double { time }
    var date: Date { Date(timeIntervalSince1970: time) }
  }
  let current: Point?
  let peak_mb: Double
  let points: [Point]

  var plotted: [Point] {
    guard points.count > 720 else { return points }
    let strideSize = Int(ceil(Double(points.count) / 720))
    return stride(from: 0, to: points.count, by: strideSize).compactMap { index in
      points[index..<min(index + strideSize, points.count)].max { $0.total_mb < $1.total_mb }
    }
  }
  static func size(_ value: Double) -> String {
    value >= 1024 ? String(format: "%.2f GB", value / 1024) : String(format: "%.0f MB", value)
  }
}

struct MemoryHistorySheet: View {
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.dismiss) private var dismiss
  @State private var report: MemoryHistoryReport?
  @State private var hours = 2
  @State private var failure = false

  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "内存记录"), subtitle: String(localized: "每 10 秒记录一次内存占用，保留最近 24 小时，不包含听写内容。"))
      if let report {
        Form {
          Section {
            row(.memoryNow, report.current?.total_mb ?? 0)
            row(.memoryPeak, report.peak_mb)
          }
          Section {
            Picker("时间范围", selection: $hours) {
              Text("最近 2 小时").tag(2)
              Text("最近 24 小时").tag(24)
            }
            Chart(report.plotted) { point in
              AreaMark(x: .value("时间", point.date), y: .value("总内存", point.total_mb / 1024))
                .foregroundStyle(.tint.opacity(0.12))
              LineMark(x: .value("时间", point.date), y: .value("总内存", point.total_mb / 1024))
                .foregroundStyle(.tint)
              PointMark(x: .value("时间", point.date), y: .value("总内存", point.total_mb / 1024))
                .symbolSize(report.points.count < 3 ? 24 : 0)
            }
            .chartYAxisLabel("GB")
            .chartYScale(domain: .automatic(includesZero: true))
            .chartXAxis {
              AxisMarks(values: .automatic(desiredCount: 5)) { _ in
                AxisGridLine()
                AxisValueLabel(format: .dateTime.hour().minute())
              }
            }
            .frame(height: 195).padding(.vertical, 6)
            .accessibilityLabel("应用内存历史")
            .accessibilityValue("当前 \(MemoryHistoryReport.size(report.current?.total_mb ?? 0))，记录峰值 \(MemoryHistoryReport.size(report.peak_mb))")
          } footer: {
            Text("总占用包含界面和本地模型，也包含系统计入的压缩内存。")
          }
          Section("各部分现在的占用") {
            ForEach(report.current?.processes ?? []) { process in
              LabeledContent(process.name) {
                VStack(alignment: .trailing, spacing: 2) {
                  Text(MemoryHistoryReport.size(process.footprint_mb)).monospacedDigit()
                  Text("\(MetricName.processPeak.plain) \(MemoryHistoryReport.size(process.peak_mb))")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                }
              }
              .help(MetricName.processPeak.term)
              .accessibilityElement(children: .combine)
            }
          }
        }.formStyle(.grouped)
      } else {
        ContentUnavailableView(failure ? "暂时无法读取记录" : "正在读取记录", systemImage: "chart.xyaxis.line")
          .frame(maxWidth: .infinity, maxHeight: .infinity)
      }
      BottomBar {
        if failure { Label(report == nil ? "稍后会自动重试" : "暂时无法更新，保留上次记录", systemImage: "exclamationmark.circle").foregroundStyle(.secondary) }
        Spacer()
        Button("完成") { dismiss() }.keyboardShortcut(.defaultAction)
      }
    }
    .frame(width: 700, height: 660)
    .task(id: hours) {
      while !Task.isCancelled {
        do {
          report = try await engine.get("/v1/system/memory?limit=\(hours * 360)")
          failure = false
        } catch { if !Task.isCancelled { failure = true } }
        do { try await Task.sleep(for: .seconds(10)) } catch { return }
      }
    }
  }
  private func row(_ metric: MetricName, _ value: Double) -> some View {
    LabeledContent(metric.plain) { Text(MemoryHistoryReport.size(value)).monospacedDigit() }
      .help(metric.term).accessibilityElement(children: .combine).accessibilityHint(metric.term)
  }
}
