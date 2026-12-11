import SwiftUI

struct PlotValue: Identifiable {
  let id: String
  let label: String
  let value: Double
  var group = ""
}

struct NativeBarPlot: View {
  let values: [PlotValue]
  var unit = ""
  var valueUnit: String? = nil
  private var maximum: Double { max(1e-9, values.map(\.value).max() ?? 1) }
  private var groups: [String] { Array(Set(values.map(\.group).filter { !$0.isEmpty })).sorted() }
  var body: some View {
    VStack(spacing: 8) {
      GeometryReader { geometry in
        HStack(alignment: .bottom, spacing: values.count > 16 ? 3 : 8) {
          ForEach(Array(values.enumerated()), id: \.element.id) { index, point in
            VStack(spacing: 5) {
              Text(point.value.formatted(.number.precision(.fractionLength(0...2))))
                .font(.caption2).monospacedDigit().lineLimit(1).minimumScaleFactor(0.6)
              RoundedRectangle(cornerRadius: 3).fill(
                point.group == groups.last && groups.count > 1 ? Color.orange : Color.accentColor
              )
              .frame(maxWidth: 44)
              .frame(height: max(0, (geometry.size.height - 53) * max(0, point.value) / maximum))
              Text(point.label).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
                .frame(height: 28).minimumScaleFactor(0.65)
                .opacity(values.count > 20 && index % 4 != 0 ? 0 : 1)
            }.frame(maxWidth: .infinity)
              .accessibilityElement(children: .ignore)
              .accessibilityLabel(
                "\(point.label)，\(point.group)\(point.value.formatted(.number.precision(.fractionLength(0...3)))) \(valueUnit ?? unit)"
              )
              .help("\(point.label) \(point.group)：\(point.value.formatted()) \(valueUnit ?? unit)")
          }
        }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
          .background(alignment: .bottom) {
            Rectangle().fill(.separator).frame(height: 1).padding(.bottom, 32)
          }
      }
      if !groups.isEmpty {
        HStack(spacing: 16) {
          ForEach(groups, id: \.self) { group in
            Label {
              Text(group).font(.caption)
            } icon: {
              Circle().fill(
                group == groups.last && groups.count > 1 ? Color.orange : Color.accentColor
              ).frame(width: 7, height: 7)
            }
          }
        }
      }
      if !unit.isEmpty { Text(unit).font(.caption2).foregroundStyle(.secondary) }
    }.padding(.top, 8)
  }
}

struct PlotStage: Identifiable {
  let id: String
  let turn: String
  let name: String
  let start: Double
  let end: Double
}

struct NativeStagePlot: View {
  let stages: [PlotStage]
  let phases: [String]
  /// Hover text for a phase in the legend, keyed by the phase name.
  var phaseHelp: [String: String] = [:]
  private let colors: [Color] = [.blue, .purple, .indigo, .teal, .orange]
  private var turns: [String] {
    Array(Set(stages.map(\.turn))).sorted { (Int($0) ?? 0) < (Int($1) ?? 0) }
  }
  private var maximum: Double { max(1800, stages.map(\.end).max() ?? 1800) * 1.04 }
  var body: some View {
    VStack(spacing: 10) {
      ForEach(turns, id: \.self) { turn in
        HStack(spacing: 8) {
          Text(turn).font(.caption).monospacedDigit().frame(width: 22, alignment: .trailing)
          GeometryReader { geometry in
            ZStack(alignment: .leading) {
              RoundedRectangle(cornerRadius: 4).fill(.quaternary)
              ForEach(stages.filter { $0.turn == turn }) { stage in
                Rectangle().fill(colors[(phases.firstIndex(of: stage.name) ?? 0) % colors.count])
                  .frame(width: max(0, stage.end - stage.start) / maximum * geometry.size.width)
                  .offset(x: stage.start / maximum * geometry.size.width)
              }
              Path { path in
                let x = 1800 / maximum * geometry.size.width
                path.move(to: CGPoint(x: x, y: 0))
                path.addLine(to: CGPoint(x: x, y: geometry.size.height))
              }.stroke(.primary.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
            }.clipShape(RoundedRectangle(cornerRadius: 4))
          }.frame(height: 18)
        }.accessibilityElement(children: .ignore)
          .accessibilityLabel(
            String(
              localized:
                "第 \(turn) 轮：\(stages.filter { $0.turn == turn }.map { String(localized: "\($0.name) \(Int($0.end - $0.start)) 毫秒") }.joined(separator: InterfaceLanguage.comma()))"
            ))
      }
      HStack {
        Text("0")
        Spacer()
        Text("\(Int(maximum)) ms")
      }.font(.caption2).foregroundStyle(.secondary).padding(.leading, 30)
      HStack(spacing: 12) {
        ForEach(Array(phases.enumerated()), id: \.offset) { index, phase in
          Label {
            Text(phase).font(.caption2)
          } icon: {
            Circle().fill(colors[index % colors.count]).frame(width: 6, height: 6)
          }.help(phaseHelp[phase] ?? "")
        }
      }
    }.padding(12).frame(maxWidth: .infinity)
  }
}

struct PlotCoordinate {
  let x: Double
  let y: Double
}
struct NativeROCPlot: View {
  let points: [PlotCoordinate]
  var body: some View {
    VStack(spacing: 6) {
      HStack(spacing: 8) {
        VStack {
          Text("100%")
          Spacer()
          Text("召回率")
          Spacer()
          Text("0%")
        }.font(.caption2).foregroundStyle(.secondary)
        GeometryReader { geometry in
          Path { path in
            path.move(to: CGPoint(x: 0, y: 0))
            path.addLine(to: CGPoint(x: 0, y: geometry.size.height))
            path.addLine(to: CGPoint(x: geometry.size.width, y: geometry.size.height))
          }.stroke(.secondary.opacity(0.5), lineWidth: 1)
          Path { path in
            for (index, point) in points.enumerated() {
              let position = CGPoint(
                x: min(1, max(0, point.x)) * geometry.size.width,
                y: (1 - min(1, max(0, point.y))) * geometry.size.height)
              if index == 0 { path.move(to: position) } else { path.addLine(to: position) }
            }
          }.stroke(Color.accentColor, style: StrokeStyle(lineWidth: 2.5, lineJoin: .round))
        }
      }
      HStack {
        Text("0%")
        Spacer()
        Text("误接受率")
        Spacer()
        Text("100%")
      }.font(.caption2).foregroundStyle(.secondary).padding(.leading, 35)
    }.padding(8).accessibilityElement(children: .ignore).accessibilityLabel(
      "ROC 曲线，具体召回率、误接受率与阈值列于上方结果。")
  }
}
