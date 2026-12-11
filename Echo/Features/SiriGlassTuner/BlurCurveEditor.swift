// 模糊衰减曲线编辑器：像 Photoshop / Pixelmator Pro 的「曲线」那样，
// 点空白处加点、拖动点改形状、把中间的点拖出框外（或按 Delete）删除。
// 横轴：离光效轮廓的距离（0 → 过渡带长度）；纵轴：模糊强度（0 → 最大模糊半径）。
import SwiftUI

struct BlurCurveEditor: View {
    @Binding var tuning: SiriGlassTuning
    /// 用来对照的原版曲线
    var reference: SiriGlassTuning = .factory

    @State private var selected: Int?
    @State private var dragging: Int?
    @State private var pendingDelete = false
    @State private var hover: CGPoint?
    @FocusState private var focused: Bool

    private let inset = EdgeInsets(top: 10, leading: 34, bottom: 24, trailing: 12)
    private let hitRadius: CGFloat = 11
    private let deleteDistance: CGFloat = 34

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            GeometryReader { geo in
                let plot = plotRect(in: geo.size)
                Canvas { context, _ in draw(in: &context, plot: plot) }
                    .contentShape(Rectangle())
                    .gesture(dragGesture(plot: plot))
                    .onContinuousHover { phase in
                        if case .active(let p) = phase { hover = p } else { hover = nil }
                    }
            }
            .frame(height: 230)
            .background(RoundedRectangle(cornerRadius: 10).fill(.background.opacity(0.55)))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(.separator.opacity(0.6)))
            .focusable()
            .focusEffectDisabled()
            .focused($focused)
            .onDeleteCommand { deleteSelected() }
            .accessibilityLabel("模糊衰减曲线")

            readout
        }
    }

    // MARK: 读数

    @ViewBuilder private var readout: some View {
        HStack(spacing: 10) {
            if let i = selected, i < tuning.points.count {
                let p = tuning.points[i]
                Label {
                    Text(String(localized: "距离 \(p.x * tuning.band, format: .number.precision(.fractionLength(1)))pt · 强度 \(Int((p.y * 100).rounded()))% · 半径 \(p.y * tuning.maxRadius, format: .number.precision(.fractionLength(2)))pt"))
                } icon: { Image(systemName: "smallcircle.filled.circle") }
                Spacer()
                if i != 0, i != tuning.points.count - 1 {
                    Button("删除点", systemImage: "trash") { deleteSelected() }
                        .labelStyle(.iconOnly).buttonStyle(.borderless).help("删除选中的点（Delete）")
                }
            } else {
                Text("点按曲线区域添加点，拖动调整，拖出框外删除。")
                Spacer()
            }
        }
        .font(.caption).foregroundStyle(.secondary).monospacedDigit()
        .frame(height: 16)
    }

    // MARK: 坐标

    private func plotRect(in size: CGSize) -> CGRect {
        CGRect(x: inset.leading, y: inset.top,
               width: max(size.width - inset.leading - inset.trailing, 10),
               height: max(size.height - inset.top - inset.bottom, 10))
    }
    private func toView(_ p: SiriGlassTuning.Point, _ r: CGRect) -> CGPoint {
        CGPoint(x: r.minX + p.x * r.width, y: r.maxY - p.y * r.height)
    }
    private func toCurve(_ v: CGPoint, _ r: CGRect) -> SiriGlassTuning.Point {
        .init(x: min(max((v.x - r.minX) / r.width, 0), 1), y: min(max((r.maxY - v.y) / r.height, 0), 1))
    }

    // MARK: 绘制

    private func draw(in context: inout GraphicsContext, plot r: CGRect) {
        // 网格
        var grid = Path()
        for i in 0...4 {
            let x = r.minX + r.width * CGFloat(i) / 4, y = r.minY + r.height * CGFloat(i) / 4
            grid.move(to: CGPoint(x: x, y: r.minY)); grid.addLine(to: CGPoint(x: x, y: r.maxY))
            grid.move(to: CGPoint(x: r.minX, y: y)); grid.addLine(to: CGPoint(x: r.maxX, y: y))
        }
        context.stroke(grid, with: .color(.secondary.opacity(0.18)), lineWidth: 0.5)
        context.stroke(Path(r), with: .color(.secondary.opacity(0.35)), lineWidth: 0.75)

        // 坐标标签
        for i in 0...4 {
            let x = r.minX + r.width * CGFloat(i) / 4
            let d = tuning.band * Double(i) / 4
            context.draw(Text("\(d, format: .number.precision(.fractionLength(0)))").font(.system(size: 9)).foregroundStyle(.secondary),
                         at: CGPoint(x: x, y: r.maxY + 9), anchor: .top)
        }
        context.draw(Text("pt").font(.system(size: 9)).foregroundStyle(.tertiary),
                     at: CGPoint(x: r.maxX, y: r.maxY + 2), anchor: .topTrailing)
        for (i, label) in ["0", "50%", "100%"].enumerated() {
            let y = r.maxY - r.height * CGFloat(i) / 2
            context.draw(Text(label).font(.system(size: 9)).foregroundStyle(.secondary),
                         at: CGPoint(x: r.minX - 5, y: y), anchor: .trailing)
        }

        // 原版曲线（虚线对照）
        context.stroke(curvePath(reference.curve(), r), with: .color(.secondary.opacity(0.55)),
                       style: StrokeStyle(lineWidth: 1, dash: [3, 3]))

        // 当前曲线 + 下方填充
        let curve = tuning.curve()
        let line = curvePath(curve, r)
        var fill = line
        fill.addLine(to: CGPoint(x: r.maxX, y: r.maxY)); fill.addLine(to: CGPoint(x: r.minX, y: r.maxY)); fill.closeSubpath()
        context.fill(fill, with: .linearGradient(Gradient(colors: [.accentColor.opacity(0.28), .accentColor.opacity(0.04)]),
                                                 startPoint: CGPoint(x: r.midX, y: r.minY), endPoint: CGPoint(x: r.midX, y: r.maxY)))
        context.stroke(line, with: .color(.accentColor), style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))

        // 悬停读数：竖线 + 曲线上的值
        if let h = hover, dragging == nil, r.insetBy(dx: -1, dy: -1).contains(h) {
            let t = (h.x - r.minX) / r.width
            let v = curve.value(at: t)
            let p = CGPoint(x: h.x, y: r.maxY - v * r.height)
            var guide = Path(); guide.move(to: CGPoint(x: h.x, y: r.minY)); guide.addLine(to: CGPoint(x: h.x, y: r.maxY))
            context.stroke(guide, with: .color(.secondary.opacity(0.35)), lineWidth: 0.5)
            context.fill(Path(ellipseIn: CGRect(x: p.x - 2.5, y: p.y - 2.5, width: 5, height: 5)), with: .color(.accentColor))
            let text = Text("\(t * tuning.band, format: .number.precision(.fractionLength(1)))pt  \(Int((v * 100).rounded()))%")
                .font(.system(size: 10).monospacedDigit()).foregroundStyle(.primary)
            let right = h.x < r.midX
            context.draw(text, at: CGPoint(x: h.x + (right ? 6 : -6), y: r.minY + 2), anchor: right ? .topLeading : .topTrailing)
        }

        // 控制点
        for (i, point) in tuning.points.enumerated() {
            let c = toView(point, r)
            let isSel = i == selected
            let fading = i == dragging && pendingDelete
            let rect = CGRect(x: c.x - 5, y: c.y - 5, width: 10, height: 10)
            context.fill(Path(ellipseIn: rect), with: .color(isSel ? .accentColor : .white))
            context.stroke(Path(ellipseIn: rect), with: .color(isSel ? .white : .accentColor), lineWidth: 1.5)
            if fading {
                context.stroke(Path(ellipseIn: rect.insetBy(dx: -4, dy: -4)), with: .color(.red.opacity(0.8)), lineWidth: 1.5)
            }
        }
    }

    private func curvePath(_ curve: MonotoneCurve, _ r: CGRect) -> Path {
        var path = Path()
        let steps = max(Int(r.width), 2)
        for s in 0...steps {
            let t = Double(s) / Double(steps)
            let p = CGPoint(x: r.minX + t * r.width, y: r.maxY - min(max(curve.value(at: t), 0), 1) * r.height)
            s == 0 ? path.move(to: p) : path.addLine(to: p)
        }
        return path
    }

    // MARK: 交互

    private func dragGesture(plot r: CGRect) -> some Gesture {
        DragGesture(minimumDistance: 0, coordinateSpace: .local)
            .onChanged { value in
                focused = true
                if dragging == nil {
                    // 按下：命中已有的点就拖它，否则在这里加一个点
                    if let hit = nearestPoint(to: value.startLocation, r) {
                        dragging = hit
                    } else if r.insetBy(dx: -6, dy: -6).contains(value.startLocation) {
                        let p = toCurve(value.startLocation, r)
                        guard p.x > 0.002, p.x < 0.998 else { return }
                        var pts = tuning.points
                        let index = pts.firstIndex { $0.x > p.x } ?? pts.count - 1
                        pts.insert(p, at: index)
                        tuning.points = pts
                        dragging = index
                    } else { return }
                    selected = dragging
                }
                guard let i = dragging, i < tuning.points.count else { return }
                let last = tuning.points.count - 1
                let isEnd = i == 0 || i == last
                // 中间的点拖出框外较远：松手即删除（先给出红圈提示）
                let outside = value.location.y < r.minY - deleteDistance || value.location.y > r.maxY + deleteDistance
                    || value.location.x < r.minX - deleteDistance || value.location.x > r.maxX + deleteDistance
                pendingDelete = !isEnd && outside
                var p = toCurve(value.location, r)
                if isEnd {
                    p.x = i == 0 ? 0 : 1                        // 首尾点只能上下移动
                } else {
                    let lo = tuning.points[i - 1].x + 0.004, hi = tuning.points[i + 1].x - 0.004
                    p.x = min(max(p.x, lo), max(lo, hi))         // 不越过相邻点
                }
                tuning.points[i] = p
            }
            .onEnded { _ in
                if let i = dragging, pendingDelete, i > 0, i < tuning.points.count - 1 {
                    tuning.points.remove(at: i)
                    selected = nil
                }
                dragging = nil
                pendingDelete = false
            }
    }

    private func nearestPoint(to location: CGPoint, _ r: CGRect) -> Int? {
        var best: (Int, CGFloat)?
        for (i, p) in tuning.points.enumerated() {
            let c = toView(p, r)
            let d = hypot(c.x - location.x, c.y - location.y)
            if d <= hitRadius, d < (best?.1 ?? .infinity) { best = (i, d) }
        }
        return best?.0
    }

    private func deleteSelected() {
        guard let i = selected, i > 0, i < tuning.points.count - 1 else { return }
        tuning.points.remove(at: i)
        selected = nil
    }
}

/// 曲线预设
enum BlurCurvePreset: String, CaseIterable, Identifiable {
    case original, longTail, easeInOut, linear, tight
    var id: String { rawValue }
    var title: String {
        switch self {
        case .original: String(localized: "原版（两层衰减）")
        case .longTail: String(localized: "柔和长尾")
        case .easeInOut: "Ease In-Out"
        case .linear: String(localized: "线性")
        case .tight: String(localized: "只贴轮廓")
        }
    }

    var points: [SiriGlassTuning.Point] {
        let raw: [(Double, Double)]
        switch self {
        case .original: return SiriGlassTuning.factory.points
        case .longTail: raw = [(0, 1), (0.08, 0.66), (0.25, 0.36), (0.55, 0.13), (1, 0)]
        case .easeInOut: raw = [(0, 1), (0.25, 0.86), (0.5, 0.5), (0.75, 0.14), (1, 0)]
        case .linear: raw = [(0, 1), (1, 0)]
        case .tight: raw = [(0, 1), (0.04, 0.4), (0.12, 0.08), (1, 0)]
        }
        return raw.map { SiriGlassTuning.Point(x: $0.0, y: $0.1) }
    }
}
