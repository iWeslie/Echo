import SwiftUI

struct StudioStatisticsView: View {
  let clips: [Clip]
  let threshold: Double
  private var accepted: [Clip] { clips.filter { $0.status == "accepted" } }
  private var seconds: Double { accepted.reduce(0) { $0 + $1.dur_s } }
  private var reference: Clip? {
    accepted.filter { $0.dur_s > 0 && ($0.overlap ?? 0) == 0 }.max {
      $0.snr_db ?? 0 < $1.snr_db ?? 0
    }
  }
  var body: some View {
    Form {
      Section("已接受声音") {
        LabeledContent("片段", value: String(localized: "\(accepted.count) 条"))
        LabeledContent("时长", value: String(format: String(localized: "%.1f 分钟"), seconds / 60))
        ProgressView(value: min(10, reference?.dur_s ?? 0), total: 10) {
          Text("参考录音 · 使用清晰的完整对白").font(.caption)
        }
        if let reference {
          Label(String(format: String(localized: "已有 %.1f 秒参考录音候选"), reference.dur_s), systemImage: "checkmark.circle")
            .font(.caption).foregroundStyle(.secondary)
        }
      }
      Section("片段时长分布") {
        if accepted.isEmpty {
          Text("接受片段后显示分布。").foregroundStyle(.secondary)
        } else {
          NativeBarPlot(
            values: Array(0...(accepted.map { Int($0.dur_s / 3) }.max() ?? 0)).map { bin in
              PlotValue(
                id: "\(bin)", label: "\(bin * 3)–\((bin + 1) * 3)",
                value: Double(accepted.filter { Int($0.dur_s / 3) == bin }.count))
            }, unit: String(localized: "秒"), valueUnit: String(localized: "条")
          ).frame(height: 165)
        }
      }
      Section("匹配分数分布") {
        let scored = clips.filter { $0.score != 0 }
        if scored.isEmpty {
          Text("匹配后显示分数分布。").foregroundStyle(.secondary)
        } else {
          NativeBarPlot(
            values: Array(
              (scored.map { Int(floor($0.score * 10)) }.min() ?? 0)...(scored.map {
                Int(floor($0.score * 10))
              }.max() ?? 0)
            ).map { bin in
              PlotValue(
                id: "\(bin)", label: String(format: "%.1f", Double(bin) / 10),
                value: Double(scored.filter { Int(floor($0.score * 10)) == bin }.count))
            }, unit: String(localized: "相似度"), valueUnit: String(localized: "条")
          ).frame(height: 165)
          Text("当前阈值 \(threshold, specifier: "%.2f")").font(.caption).foregroundStyle(.secondary)
        }
      }
    }.formStyle(.grouped)
  }
}
