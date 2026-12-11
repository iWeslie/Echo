// 「SiriGlass 光效调试」窗口：
// - 左侧舞台完全透明：直接看到 SiriGlass 叠在你桌面上任意内容上方时的光效与模糊。
//   虚线框就是光效面板，拖四角 / 四边改尺寸；可以放大缩小。
//   舞台上其余任何位置（包括虚线框里面）按住拖动，移动的是整个窗口。
// - 右侧编辑区：模糊衰减曲线（可加点、拖拽）、过渡带 / 半径 / 辉光参数。
// - 「刷新预览」把编辑中的参数应用到左侧；满意后「提交」，保存为全局参数，
//   听写 HUD（包括另一个正在运行的 Echo）立即换上新效果。
import AppKit
import SwiftUI
import os

@MainActor final class SiriGlassTunerWindowController: NSObject, NSWindowDelegate {
    static let shared = SiriGlassTunerWindowController()
    private var window: NSWindow?

    func show() {
        if let window {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate()
            return
        }
        let model = SiriGlassTunerModel()
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1240, height: 680),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        window.title = String(localized: "光效调试")
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        // 整个窗口透明：左侧舞台什么都不画，看到的就是窗口后面的真实内容
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        // 透明的舞台也要接收鼠标，按住它任意位置才能拖动窗口。带标题栏的透明窗口本来就接收；
        // 写明是为了以后窗口样式改动时，按下不会漏到后面的 App
        window.ignoresMouseEvents = false
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 900, height: 560)
        window.collectionBehavior = [.fullScreenAuxiliary]
        window.delegate = self
        // 默认置顶：预览浮在你要对照的其他 App 内容上方，点到后面的 App 也不会被盖住
        model.onAlwaysOnTopChange = { [weak window] onTop in window?.level = onTop ? .floating : .normal }
        window.level = model.alwaysOnTop ? .floating : .normal
        let host = NSHostingView(rootView: SiriGlassTunerView(model: model))
        host.wantsLayer = true
        host.layer?.backgroundColor = NSColor.clear.cgColor
        window.contentView = host
        // 打开在鼠标所在的屏幕中央（有随航 iPad / 外接屏时，不要跑到别的屏幕上去）
        let mouse = NSEvent.mouseLocation
        if let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main {
            let area = screen.visibleFrame
            let size = window.frame.size
            window.setFrame(NSRect(x: (area.midX - size.width / 2).rounded(), y: (area.midY - size.height / 2).rounded(),
                                   width: min(size.width, area.width), height: min(size.height, area.height)), display: false)
        }
        self.window = window
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    func windowWillClose(_ notification: Notification) {
        // 关窗即停止预览渲染与背景采样
        window?.contentView = nil
        window = nil
    }
}

/// 预览的音量来源（绘制线程每帧读取）
final class PreviewLevelSource: @unchecked Sendable {
    private let state = OSAllocatedUnfairLock(initialState: (auto: true, level: Float(0.6)))
    func set(auto: Bool, level: Double) { state.withLock { $0 = (auto, Float(level)) } }
    func level() -> Float {
        let s = state.withLock { $0 }
        guard s.auto else { return s.level }
        // 合成的「说话」：起伏的音量，和真实说话时一样有大有小
        let t = CACurrentMediaTime()
        return Float(max(0, 0.45 + 0.5 * sin(t * 2.1) * sin(t * 0.63 + 1)))
    }
}

@MainActor final class SiriGlassTunerModel: ObservableObject {
    static let hudSize = CGSize(width: DictationHUDMetrics.width, height: DictationHUDMetrics.height)

    /// 正在编辑的参数
    @Published var draft: SiriGlassTuning { didSet { if liveRefresh { refresh() } } }
    /// 左侧预览正在使用的参数
    @Published private(set) var previewed: SiriGlassTuning
    /// 已提交的全局参数
    @Published private(set) var committed: SiriGlassTuning
    @Published var zoom: Double = 1
    @Published var panelSize = SiriGlassTunerModel.hudSize
    @Published var autoLevel = true { didSet { levelSource.set(auto: autoLevel, level: fixedLevel) } }
    @Published var fixedLevel = 0.6 { didSet { levelSource.set(auto: autoLevel, level: fixedLevel) } }
    @Published var liveRefresh = false { didSet { if liveRefresh { refresh() } } }
    @Published var alwaysOnTop = true { didSet { onAlwaysOnTopChange?(alwaysOnTop) } }
    var onAlwaysOnTopChange: ((Bool) -> Void)?
    @Published private(set) var notice: String?

    let levelSource = PreviewLevelSource()
    private var noticeTask: Task<Void, Never>?

    init() {
        let current = SiriGlassTuningStore.shared.committed
        draft = current; previewed = current; committed = current
    }

    var hasUnrefreshedEdits: Bool { draft.normalized() != previewed }
    var hasUncommittedPreview: Bool { previewed != committed }

    func refresh() { previewed = draft.normalized() }

    func commit() {
        refresh()
        SiriGlassTuningStore.shared.commit(previewed)
        committed = SiriGlassTuningStore.shared.committed
        flash(String(localized: "已提交。听写光效已更新。"))
    }

    func revertToCommitted() { draft = committed; refresh(); flash(String(localized: "已还原为当前生效的参数")) }
    func resetToFactory() { draft = .factory; flash(String(localized: "已载入原版参数。刷新预览后可以提交。")) }
    func apply(_ preset: BlurCurvePreset) { draft.points = preset.points }

    func setZoom(_ value: Double) { zoom = min(max((value * 100).rounded() / 100, 0.5), 4) }

    private func flash(_ text: String) {
        notice = text
        noticeTask?.cancel()
        noticeTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2.5))
            guard !Task.isCancelled else { return }
            self?.notice = nil
        }
    }
}

// MARK: - 界面

struct SiriGlassTunerView: View {
    @ObservedObject var model: SiriGlassTunerModel

    var body: some View {
        HStack(spacing: 0) {
            SiriGlassStage(model: model)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            SiriGlassInspector(model: model)
                .frame(width: 372)
                .frame(maxHeight: .infinity)
                .background(.regularMaterial)
                .overlay(alignment: .leading) { Divider() }
        }
        .ignoresSafeArea()
        .background(
            Group {
                Button("") { model.setZoom(model.zoom + 0.25) }.keyboardShortcut("=", modifiers: .command)
                Button("") { model.setZoom(model.zoom - 0.25) }.keyboardShortcut("-", modifiers: .command)
                Button("") { model.setZoom(1) }.keyboardShortcut("0", modifiers: .command)
            }.opacity(0).accessibilityHidden(true)
        )
    }
}

/// 左侧透明舞台：居中的光效面板 + 可拖拽的尺寸框
struct SiriGlassStage: View {
    @ObservedObject var model: SiriGlassTunerModel
    @State private var resizeStart: CGSize?

    private static let minSize = CGSize(width: 200, height: 80)
    private static let maxSize = CGSize(width: 1800, height: 640)

    var body: some View {
        GeometryReader { geo in
            let shown = CGSize(width: model.panelSize.width * model.zoom, height: model.panelSize.height * model.zoom)
            let center = CGPoint(x: geo.size.width / 2, y: geo.size.height / 2)
            ZStack {
                // 垫在最底下：没有被手柄接住的按下都落到这里，拖动整个窗口
                WindowDragArea()
                SiriGlassPreviewView(tuning: model.previewed, zoom: model.zoom, levelSource: model.levelSource)
                    .frame(width: shown.width, height: shown.height)
                    .position(center)
                    .allowsHitTesting(false)
                frameOutline(size: shown, center: center)
                // 舞台四周一圈极淡的细线，标出透明窗口的边界
                RoundedRectangle(cornerRadius: 14)
                    .strokeBorder(.white.opacity(0.14), style: StrokeStyle(lineWidth: 1, dash: [2, 5]))
                    .allowsHitTesting(false)
                    .padding(6)
                VStack {
                    Spacer()
                    Text("\(Int(model.panelSize.width)) × \(Int(model.panelSize.height)) pt · \(Int((model.zoom * 100).rounded()))%")
                        .font(.caption.monospacedDigit())
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(.ultraThinMaterial, in: Capsule())
                        .padding(.bottom, 18)
                }
                .allowsHitTesting(false)
            }
        }
    }

    /// 虚线框 + 八个拖拽手柄。面板始终居中，所以拖动一边时两边对称变化
    private func frameOutline(size: CGSize, center: CGPoint) -> some View {
        let rect = CGRect(x: center.x - size.width / 2, y: center.y - size.height / 2, width: size.width, height: size.height)
        let handles: [(UnitPoint, CGFloat, CGFloat)] = [
            (.topLeading, -1, -1), (.top, 0, -1), (.topTrailing, 1, -1), (.trailing, 1, 0),
            (.bottomTrailing, 1, 1), (.bottom, 0, 1), (.bottomLeading, -1, 1), (.leading, -1, 0)]
        return ZStack {
            Rectangle()
                .stroke(.white.opacity(0.55), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))
                .shadow(color: .black.opacity(0.5), radius: 0.5)
                .frame(width: rect.width, height: rect.height)
                .position(x: rect.midX, y: rect.midY)
                .allowsHitTesting(false)
            ForEach(Array(handles.enumerated()), id: \.offset) { _, handle in
                let (anchor, sx, sy) = handle
                Circle()
                    .fill(.white)
                    .overlay(Circle().stroke(Color.accentColor, lineWidth: 1.5))
                    .frame(width: 11, height: 11)
                    .shadow(color: .black.opacity(0.35), radius: 1.5)
                    .contentShape(Circle().inset(by: -6))
                    .position(x: rect.minX + anchor.x * rect.width, y: rect.minY + anchor.y * rect.height)
                    .gesture(DragGesture(minimumDistance: 1)
                        .onChanged { v in
                            let start = resizeStart ?? model.panelSize
                            resizeStart = start
                            // 面板居中：鼠标移动 d，尺寸变化 2d；再换算回缩放前的 pt
                            let w = start.width + sx * 2 * v.translation.width / model.zoom
                            let h = start.height + sy * 2 * v.translation.height / model.zoom
                            model.panelSize = CGSize(
                                width: sx == 0 ? start.width : min(max(w, Self.minSize.width), Self.maxSize.width).rounded(),
                                height: sy == 0 ? start.height : min(max(h, Self.minSize.height), Self.maxSize.height).rounded())
                        }
                        .onEnded { _ in resizeStart = nil })
                    .help("拖动调整光效面板尺寸")
            }
        }
    }
}

/// 按住就拖动所在窗口的一块区域。画面上什么都不画；盖在它上面的控件和手势照常先响应。
struct WindowDragArea: NSViewRepresentable {
    final class DragView: NSView {
        override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }
        // 窗口浮在别的 App 上方时常常不是当前窗口：第一下按住就能拖，不用先点一下激活
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    }
    func makeNSView(context: Context) -> DragView { DragView() }
    func updateNSView(_ nsView: DragView, context: Context) {}
}

private extension View {
    /// 纯文字不接鼠标：按在上面等于按在它后面的 WindowDragArea 上，拖动窗口
    func passesPressToWindow() -> some View { allowsHitTesting(false) }
}

/// 真正的 SiriGlass 渲染器（与听写 HUD 同一套 Metal 着色器与可变模糊），只是喂的是草稿参数与合成音量
struct SiriGlassPreviewView: NSViewRepresentable {
    var tuning: SiriGlassTuning
    var zoom: Double
    let levelSource: PreviewLevelSource

    final class Coordinator {
        var renderer: WaveRenderer?
        var applied: (SiriGlassTuning, Double)?
    }
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSView {
        guard #available(macOS 15.0, *), let view = WaveRenderer.makeView(),
              let renderer = WaveRenderer(view: view, levelProvider: { [levelSource] in levelSource.level() },
                                          activeProvider: { true })
        else {
            return NSHostingView(rootView: Text("Metal 不可用，无法预览").foregroundStyle(.secondary))
        }
        let container = WaveContainerView(waveView: view)
        container.followsCommittedTuning = false
        container.renderer = renderer
        context.coordinator.renderer = renderer
        container.setPresented(true)
        apply(to: container, context.coordinator)
        return container
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        guard #available(macOS 15.0, *), let container = nsView as? WaveContainerView else { return }
        apply(to: container, context.coordinator)
    }

    @available(macOS 15.0, *)
    private func apply(to container: WaveContainerView, _ coordinator: Coordinator) {
        if let applied = coordinator.applied, applied.0 == tuning, applied.1 == zoom { return }
        coordinator.applied = (tuning, zoom)
        container.applyTuning(tuning, zoom: zoom)
    }

    static func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
        if #available(macOS 15.0, *) { (nsView as? WaveContainerView)?.shutdown() }
        coordinator.renderer?.shutdown()
        coordinator.renderer = nil
    }
}

/// 右侧编辑区
struct SiriGlassInspector: View {
    @ObservedObject var model: SiriGlassTunerModel

    var body: some View {
        VStack(spacing: 0) {
            GeometryReader { viewport in
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        header
                        curveSection
                        parameterSection
                        previewSection
                    }
                    .padding(.horizontal, 18)
                    .padding(.top, 40)
                    .padding(.bottom, 16)
                    // 窗口拉高后内容撑满可见区域，下方多出来的空白也在拖动区域里
                    .frame(minHeight: viewport.size.height, alignment: .top)
                    // 留白处按住同样拖动窗口。说明文字和标签用 passesPressToWindow() 让按下穿过去，
                    // 所以按在文字上也一样；滑块、按钮、曲线照常操作
                    .background(WindowDragArea())
                }
            }
            Divider()
            footer
                .background(WindowDragArea())
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("光效调试").font(.title3.weight(.semibold))
            Text("左侧是透明预览。按住窗口上任意空白处，把它拖到文字或图片上方，观察光效和模糊。")
                .font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .passesPressToWindow()
    }

    private var curveSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                sectionTitle(String(localized: "模糊衰减曲线"))
                Spacer()
                Menu("预设") {
                    ForEach(BlurCurvePreset.allCases) { preset in
                        Button(preset.title) { model.apply(preset) }
                    }
                }
                .menuStyle(.borderlessButton).fixedSize()
            }
            Text("横轴：离光效轮廓的距离；纵轴：模糊强度（100% = 最大模糊半径）。虚线是原版。")
                .font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .passesPressToWindow()
            BlurCurveEditor(tuning: $model.draft)
        }
    }

    private var parameterSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            sectionTitle(String(localized: "参数"))
            slider(String(localized: "过渡带长度"), value: $model.draft.band, range: SiriGlassTuning.bandRange, step: 1,
                   text: "\(Int(model.draft.band.rounded())) pt", help: String(localized: "曲线横轴的终点：模糊从轮廓向外延伸多远"))
            slider(String(localized: "最大模糊半径"), value: $model.draft.maxRadius, range: SiriGlassTuning.maxRadiusRange, step: 0.1,
                   text: String(format: "%.1f pt", model.draft.maxRadius), help: String(localized: "曲线 100% 对应的高斯模糊半径"))
            slider(String(localized: "辉光半径"), value: $model.draft.glowRadius, range: SiriGlassTuning.glowRadiusRange, step: 0.1,
                   text: String(format: "%.1f pt", model.draft.glowRadius), help: String(localized: "紧贴光效轮廓的辉光衰减距离"))
            slider(String(localized: "辉光强度"), value: $model.draft.glowStrength, range: SiriGlassTuning.glowStrengthRange, step: 0.05,
                   text: String(format: "%.2f×", model.draft.glowStrength), help: String(localized: "辉光亮度倍数"))
        }
    }

    private var previewSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            sectionTitle(String(localized: "预览"))
            HStack(spacing: 8) {
                Text("缩放").frame(width: 78, alignment: .leading).passesPressToWindow()
                Button("缩小", systemImage: "minus.magnifyingglass") { model.setZoom(model.zoom - 0.25) }
                    .labelStyle(.iconOnly).buttonStyle(.borderless).help("缩小（⌘−）")
                Slider(value: Binding(get: { model.zoom }, set: { model.setZoom($0) }), in: 0.5...4)
                Button("放大", systemImage: "plus.magnifyingglass") { model.setZoom(model.zoom + 0.25) }
                    .labelStyle(.iconOnly).buttonStyle(.borderless).help("放大（⌘+）")
                Button("\(Int((model.zoom * 100).rounded()))%") { model.setZoom(1) }
                    .buttonStyle(.borderless).monospacedDigit().frame(width: 44).help("恢复 100%（⌘0）")
            }
            HStack(spacing: 8) {
                Text("面板尺寸").frame(width: 78, alignment: .leading).passesPressToWindow()
                Text("\(Int(model.panelSize.width)) × \(Int(model.panelSize.height)) pt").monospacedDigit().passesPressToWindow()
                Spacer()
                Button("恢复听写条尺寸") { model.panelSize = SiriGlassTunerModel.hudSize }
                    .controlSize(.small)
                    .disabled(model.panelSize == SiriGlassTunerModel.hudSize)
            }
            HStack(spacing: 8) {
                Text("音量").frame(width: 78, alignment: .leading).passesPressToWindow()
                Picker("音量", selection: $model.autoLevel) {
                    Text("模拟说话").tag(true)
                    Text("固定").tag(false)
                }
                .pickerStyle(.segmented).labelsHidden()
            }
            if !model.autoLevel {
                slider(String(localized: "固定音量"), value: $model.fixedLevel, range: 0...1, step: 0.01,
                       text: "\(Int((model.fixedLevel * 100).rounded()))%", help: String(localized: "让波形停在某个响度上，方便看模糊细节"))
            }
            Toggle("编辑时实时刷新预览", isOn: $model.liveRefresh)
            Toggle("窗口置顶，浮在其他 App 上方对照", isOn: $model.alwaysOnTop)
        }
    }

    private var footer: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Circle().fill(statusColor).frame(width: 7, height: 7)
                Text(model.notice ?? statusText).font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1)
                Spacer()
            }
            .passesPressToWindow()
            HStack(spacing: 8) {
                Menu("还原") {
                    Button("还原为当前生效的参数") { model.revertToCommitted() }
                    Button("载入原版参数") { model.resetToFactory() }
                }
                .fixedSize()
                Spacer()
                Button("刷新预览") { model.refresh() }
                    .keyboardShortcut("r", modifiers: .command)
                    .disabled(!model.hasUnrefreshedEdits)
                    .help("把编辑中的参数应用到左侧预览（⌘R）")
                Button("提交") { model.commit() }
                    .keyboardShortcut(.return, modifiers: .command)
                    .buttonStyle(.borderedProminent)
                    .disabled(!model.hasUnrefreshedEdits && !model.hasUncommittedPreview)
                    .help("保存参数，听写光效立即使用（⌘↩）")
            }
        }
        .padding(.horizontal, 18).padding(.vertical, 14)
    }

    private var statusText: String {
        if model.hasUnrefreshedEdits { return String(localized: "有修改还没有刷新到预览") }
        if model.hasUncommittedPreview { return String(localized: "预览中的效果还没有提交") }
        return model.committed == .factory ? String(localized: "当前生效：原版参数") : String(localized: "当前生效：已提交的自定义参数")
    }
    private var statusColor: Color {
        model.hasUnrefreshedEdits ? .orange : model.hasUncommittedPreview ? .blue : .green
    }

    private func sectionTitle(_ text: String) -> some View {
        Text(text).font(.headline).passesPressToWindow()
    }

    private func slider(_ title: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double,
                        text: String, help: String) -> some View {
        HStack(spacing: 8) {
            Text(title).frame(width: 78, alignment: .leading).passesPressToWindow()
            Slider(value: value, in: range, step: step)
            Text(text).monospacedDigit().foregroundStyle(.secondary).frame(width: 56, alignment: .trailing).passesPressToWindow()
        }
        .help(help)
    }
}
