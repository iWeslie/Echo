import Charts
import SwiftUI

struct MemoryHistoryReport: Decodable, Sendable {
  struct ProcessUsage: Decodable, Identifiable, Sendable {
    let pid: Int
    let role: String
    let footprint_mb: Double
    let peak_mb: Double
    var id: Int { pid }
    var name: String {
      switch role {
      case "app": "应用界面"
      case "correction": "上下文纠错"
      case "ocr": "画面字幕识别"
      case "media": "媒体处理"
      default: "语音引擎"
      }
    }
  }
  struct Point: Decodable, Identifiable, Sendable {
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
    VStack(alignment: .leading, spacing: 18) {
      HStack {
        VStack(alignment: .leading, spacing: 5) {
          Text("内存记录").font(.title2.bold())
          Text("从此版本起每 10 秒记录，保留最近 24 小时。不包含听写内容。")
            .font(.callout).foregroundStyle(.secondary)
        }
        Spacer()
        Picker("时间范围", selection: $hours) {
          Text("最近 2 小时").tag(2)
          Text("最近 24 小时").tag(24)
        }.labelsHidden().frame(width: 130)
      }
      if let report {
        HStack(spacing: 48) {
          metric("当前总占用", report.current?.total_mb ?? 0)
          metric("24 小时记录峰值", report.peak_mb)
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
        .frame(height: 195)
        .accessibilityLabel("应用内存历史")
        .accessibilityValue("当前 \(MemoryHistoryReport.size(report.current?.total_mb ?? 0))，记录峰值 \(MemoryHistoryReport.size(report.peak_mb))")
        GroupBox("当前各进程") {
          VStack(spacing: 10) {
            ForEach(report.current?.processes ?? []) { process in
              HStack {
                Text(process.name)
                Spacer()
                Text(MemoryHistoryReport.size(process.footprint_mb)).monospacedDigit()
                Text("本次峰值 \(MemoryHistoryReport.size(process.peak_mb))")
                  .font(.caption).foregroundStyle(.secondary).frame(width: 135, alignment: .trailing)
              }.accessibilityElement(children: .combine)
            }
          }.padding(8)
        }
        Text("总占用包含界面和本地模型，包含系统计入的压缩内存。各进程的本次峰值可能出现在不同时间。")
          .font(.caption).foregroundStyle(.secondary)
      } else {
        ContentUnavailableView(failure ? "暂时无法读取记录" : "正在读取记录", systemImage: "chart.xyaxis.line")
          .frame(maxWidth: .infinity, minHeight: 320)
      }
      HStack {
        if failure { Label(report == nil ? "稍后会自动重试" : "暂时无法更新，保留上次记录", systemImage: "exclamationmark.circle").foregroundStyle(.secondary) }
        Spacer()
        Button("完成") { dismiss() }.keyboardShortcut(.defaultAction)
      }
    }
    .padding(24).frame(width: 700)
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
  private func metric(_ name: String, _ value: Double) -> some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(name).font(.callout).foregroundStyle(.secondary)
      Text(MemoryHistoryReport.size(value)).font(.title2.monospacedDigit())
    }.accessibilityElement(children: .combine)
  }
}
