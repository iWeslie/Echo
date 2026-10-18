import Charts
import SwiftUI

struct StudioStatisticsView: View {
  let clips: [Clip]
  let threshold: Double
  private var accepted: [Clip] { clips.filter { $0.status == "accepted" } }
  private var seconds: Double { accepted.reduce(0) { $0 + $1.dur_s } }
  private var reference: Clip? {
    accepted.filter { (3...12.1).contains($0.dur_s) && ($0.overlap ?? 0) == 0 }.max {
      $0.snr_db ?? 0 < $1.snr_db ?? 0
    }
  }
  var body: some View {
    Form {
      Section("已接受声音") {
        LabeledContent("片段", value: "\(accepted.count) 条")
        LabeledContent("时长", value: String(format: "%.1f 分钟", seconds / 60))
        ProgressView(value: min(10, reference?.dur_s ?? 0), total: 10) {
          Text("零样本参考 · 一条清晰的 3–12 秒录音").font(.caption)
        }
        if let reference {
          Label(String(format: "已有 %.1f 秒参考候选", reference.dur_s), systemImage: "checkmark.circle")
            .font(.caption).foregroundStyle(.secondary)
        }
      }
      Section("片段时长分布") {
        if accepted.isEmpty {
          Text("接受片段后显示分布。").foregroundStyle(.secondary)
        } else {
          Chart(Array(Set(accepted.map { Int($0.dur_s / 3) })).sorted(), id: \.self) { bin in
            BarMark(
              x: .value("秒", "\(bin * 3)–\((bin + 1) * 3)"),
              y: .value("片段", accepted.filter { Int($0.dur_s / 3) == bin }.count))
          }.chartXAxisLabel("秒").chartYAxisLabel("条").frame(height: 150)
            .accessibilityLabel("已接受片段时长分布")
        }
      }
      Section("匹配分数分布") {
        let scored = clips.filter { $0.score != 0 }
        if scored.isEmpty {
          Text("匹配后显示分数分布。").foregroundStyle(.secondary)
        } else {
          Chart {
            ForEach(Array(Set(scored.map { Int($0.score * 10) })).sorted(), id: \.self) { bin in
              BarMark(
                xStart: .value("起点", Double(bin) / 10), xEnd: .value("终点", Double(bin + 1) / 10),
                y: .value("条", scored.filter { Int($0.score * 10) == bin }.count))
            }
            RuleMark(x: .value("阈值", threshold)).foregroundStyle(.secondary).lineStyle(
              StrokeStyle(dash: [4, 4]))
          }.chartXAxisLabel("相似度").chartYAxisLabel("条").frame(height: 150)
            .accessibilityLabel("匹配分数分布，阈值 \(threshold, specifier: "%.2f")")
        }
      }
    }.formStyle(.grouped)
  }
}
