// Integrated from the user-provided SiriGlass archive. See vendor/SiriGlass.
import AppKit
import MetalKit
import SwiftUI

@available(macOS 15.0, *)
struct MetalWaveView: NSViewRepresentable {
    let levelProvider: () -> Float

    final class Coordinator {
        var renderer: WaveRenderer?
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSView {
        guard let view = WaveRenderer.makeView(),
              let renderer = WaveRenderer(view: view, levelProvider: levelProvider)
        else {
            return NSHostingView(rootView: SiriWaveIOS9(level: Double(levelProvider()) / 24,
                                                      active: true, failed: false))
        }
        let container = WaveContainerView(waveView: view)
        renderer.onEnvelope = { [weak container] envelope in
            container?.updateBlur(envelope: envelope)
        }
        context.coordinator.renderer = renderer
        container.renderer = renderer
        return container
    }

    func updateNSView(_ nsView: NSView, context: Context) {}
}

/// 背景动态模糊 + 波形。
///
/// 模糊用的是 iOS 渐变模糊同款的「可变半径」高斯模糊（CABackdropLayer + variableBlur 滤镜）：
/// 蒙版控制的是**每个像素的模糊半径**，而不是一层固定模糊的透明度，所以没有染色、没有黑影/白影，
/// 半径蒙版与独立透明度蒙版同时约束可见区域，轮廓外 12pt 之外不再合成背景。
/// 包络缩小时不保留更大一圈旧模糊，避免在光效之外留下雾状补丁。
/// 这两个类是系统私有 API（只适合自用构建，不能上架 App Store）；不可用时自动退化为纯光效。
@available(macOS 15.0, *)
final class WaveContainerView: NSView {
    private let backdrop: CALayer?
    private let waveView: NSView
    weak var renderer: WaveRenderer? {
        didSet { if let window, let renderer { renderer.isPaused = !presentationActive || !window.occlusionState.contains(.visible) } }
    }
    private var presentationActive = false
    private let visibilityMask = CALayer()

    /// 最大模糊半径（pt）。只是让波形边缘和后面的内容柔和过渡，不是一大片雾
    private let maxRadius: CGFloat = 3

    // 蒙版位图：横向与包络列数一致，纵向 96 行（约 1.75pt/行）；variableBlur 会把它拉伸到图层大小并插值
    private let cols = WaveRenderer.envelopeColumns
    private let rows = 96
    private var pixels: [UInt8]
    private var held: [Float]           // 不超过当前光效轮廓，避免残留更大的旧模糊
    private var spread: [Float]

    init(waveView: NSView) {
        self.waveView = waveView
        pixels = [UInt8](repeating: 0, count: WaveRenderer.envelopeColumns * 96 * 4)
        held = [Float](repeating: 0, count: WaveRenderer.envelopeColumns)
        spread = held
        builtFrom = [Float](repeating: -1, count: WaveRenderer.envelopeColumns)   // 首帧必定生成
        // SIRIGLASS_BLUR=0 关闭边缘模糊（纯光效），方便对比
        let blurOff = ProcessInfo.processInfo.environment["SIRIGLASS_BLUR"] == "0"
        backdrop = blurOff ? nil : Self.makeVariableBlurLayer(radius: maxRadius)
        super.init(frame: .zero)
        wantsLayer = true
        layer?.isOpaque = false
        layer?.backgroundColor = NSColor.clear.cgColor
        layer?.shadowOpacity = 0
        visibilityMask.contents = Self.clearMask
        visibilityMask.isOpaque = false
        visibilityMask.backgroundColor = NSColor.clear.cgColor
        visibilityMask.actions = ["contents": NSNull(), "bounds": NSNull(), "position": NSNull()]
        if let backdrop {
            backdrop.isHidden = true
            backdrop.mask = visibilityMask
            layer?.addSublayer(backdrop)
        }
        waveView.isHidden = true
        addSubview(waveView)
    }

    required init?(coder: NSCoder) { fatalError() }

    override var mouseDownCanMoveWindow: Bool { true }

    override func layout() {
        super.layout()
        waveView.frame = bounds
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        backdrop?.frame = bounds
        visibilityMask.frame = CGRect(origin: .zero, size: bounds.size)
        CATransaction.commit()
    }

    private static func makeVariableBlurLayer(radius: CGFloat) -> CALayer? {
        guard let clearMask,
              let backdropClass = NSClassFromString("CABackdropLayer") as? CALayer.Type,
              let filterClass = NSClassFromString("CAFilter") as? NSObject.Type,
              let filter = (filterClass as AnyObject)
                .perform(NSSelectorFromString("filterWithType:"), with: "variableBlur")?
                .takeUnretainedValue() as? NSObject
        else { return nil }
        filter.setValue(radius, forKey: "inputRadius")
        filter.setValue(true, forKey: "inputNormalizeEdges")
        // A missing mask can briefly blur the full rectangular window.
        filter.setValue(clearMask, forKey: "inputMaskImage")
        let layer = backdropClass.init()
        layer.isOpaque = false
        layer.backgroundColor = NSColor.clear.cgColor
        layer.shadowOpacity = 0
        layer.setValue(true, forKey: "windowServerAware")   // 采样窗口后面的桌面内容
        layer.filters = [filter]
        return layer
    }
    private static let clearMask: CGImage? = {
        guard let provider = CGDataProvider(data: Data([0, 0, 0, 0]) as CFData) else { return nil }
        return CGImage(width: 1, height: 1, bitsPerComponent: 8, bitsPerPixel: 32,
          bytesPerRow: 4, space: CGColorSpaceCreateDeviceRGB(),
          bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
          provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
    }()

    func setPresented(_ visible: Bool) {
        presentationActive = visible
        renderer?.isPaused = !visible || window?.occlusionState.contains(.visible) != true
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        backdrop?.isHidden = !visible
        waveView.isHidden = !visible
        if !visible {
            held = [Float](repeating: 0, count: cols)
            builtFrom = [Float](repeating: -1, count: cols)
            lastMaskTime = 0
            backdrop?.setValue(Self.clearMask, forKeyPath: "filters.variableBlur.inputMaskImage")
            visibilityMask.contents = Self.clearMask
        }
        CATransaction.commit()
    }

    // 蒙版的距离衰减曲线：轮廓附近的核心与局限在 12pt 内的柔和尾巴。
    // 预先按 1/32pt 采样成表，逐像素只做一次查表，不再每次算 exp / pow
    private static let band: Float = 12                 // 可见光效附近的最大过渡带（pt）
    private static let lutStep: Float = 32              // 每 pt 的采样数
    private static let falloff: [Float] = {
        let coreWidth: Float = 2.5                       // 重模糊只留在轮廓外这么一小圈（pt）
        let tailWeight: Float = 0.35                     // 长尾的强度
        return (0...Int(band * lutStep)).map { i in
            let dist = Float(i) / lutStep
            let t = min(dist / band, 1)
            return (1 - tailWeight) * exp(-dist / coreWidth) + tailWeight * pow(1 - t, 1.6)
        }
    }()
    private var builtFrom: [Float]                       // 上一次生成蒙版时用的包络
    private var lastMaskTime: CFTimeInterval = 0
    private var occlusionObserver: NSObjectProtocol?

    // 窗口被完全遮挡（全屏 App 盖住、切到别的桌面…）时暂停渲染，露出来再继续
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if let occlusionObserver { NotificationCenter.default.removeObserver(occlusionObserver) }
        occlusionObserver = nil
        guard let window else { return }
        let update: @MainActor @Sendable () -> Void = { [weak self, weak window] in
            guard let self, let window else { return }
            self.renderer?.isPaused = !self.presentationActive || !window.occlusionState.contains(.visible)
        }
        occlusionObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.didChangeOcclusionStateNotification, object: window, queue: .main
        ) { _ in MainActor.assumeIsolated { update() } }
        update()
    }

    func updateBlur(envelope: [Float]) {
        guard presentationActive, let backdrop else { return }
        let n = cols
        // 1. 时间平滑：变大立刻跟上，变小慢慢收
        var changed: Float = 0
        for c in 0..<n {
            let e = envelope[c]
            held[c] = min(e, e > held[c] ? held[c] + (e - held[c]) * 0.6 : e)
            changed = max(changed, abs(held[c] - builtFrom[c]))
        }
        // 蒙版是 96×96 的低清图，放大后变化不到 0.05pt 根本看不出：不重建、也不提交给 WindowServer。
        // 高刷屏上最多 60Hz 重建一次。
        let now = CACurrentMediaTime()
        guard changed > 0.05, now - lastMaskTime >= 1.0 / 61 else { return }
        lastMaskTime = now
        builtFrom = held

        let maskStart = PerfStats.enabled ? now : 0
        defer { if PerfStats.enabled { PerfStats.shared.mask(CACurrentMediaTime() - maskStart) } }

        // 2. 二维距离场：每个蒙版像素取「到附近各列波形轮廓的真实距离」，按 falloff 衰减：
        //    轮廓处最强，越往外降得越慢，横向和波形两端同样渐隐。
        //    这样看起来是光浮在内容上方、带景深，而不是一块边缘生硬的模糊补丁。
        let width = Float(bounds.width), height = Float(bounds.height)
        guard width > 0, height > 0 else { return }
        let band = Self.band, lutStep = Self.lutStep
        let mid = height / 2
        let colW = width / Float(n)
        let reachCols = Int((band / colW).rounded(.up))
        func ease(_ e0: Float, _ e1: Float, _ x: Float) -> Float {
            let t = min(max((x - e0) / (e1 - e0), 0), 1)
            return t * t * t * (t * (t * 6 - 15) + 10)
        }
        // 每列的「存在感」：波形平坦处（只有中线）不产生模糊；整体再随窗口两端淡出
        var maxHeld: Float = 0
        for c in 0..<n {
            let u = (Float(c) + 0.5) / Float(n)
            spread[c] = ease(0, 8, held[c]) * ease(0, 0.15, u) * ease(1, 0.85, u)
            if spread[c] > 0 { maxHeld = max(maxHeld, held[c]) }
        }
        let rowBytes = n * 4
        Self.falloff.withUnsafeBufferPointer { lut in
        pixels.withUnsafeMutableBufferPointer { px in
            // 蒙版上下对称：只算上半部分，镜像到下半部分
            for row in 0..<(rows / 2) {
                let mirror = rows - 1 - row
                let dy = abs((Float(row) + 0.5) / Float(rows) * height - mid)
                if dy - maxHeld >= band {                          // 离所有轮廓都超过过渡带：整行为 0
                    for i in 0..<rowBytes { px[row * rowBytes + i] = 0; px[mirror * rowBytes + i] = 0 }
                    continue
                }
                for c in 0..<n {
                    var a: Float = 0
                    for k in max(0, c - reachCols)...min(n - 1, c + reachCols) {
                        let s = spread[k]
                        if s <= a { continue }                     // 这一列再近也不可能更强
                        let dx = Float(k - c) * colW
                        let dyOut = max(dy - held[k], 0)
                        let dist = (dx * dx + dyOut * dyOut).squareRoot()
                        if dist >= band { continue }
                        a = max(a, s * lut[Int(dist * lutStep + 0.5)])
                    }
                    let outsideCanvas = c == 0 || c == n - 1 || row == 0
                    let v: UInt8 = outsideCanvas ? 0 : UInt8(min(max(a, 0), 1) * 255)
                    let i = row * rowBytes + c * 4, j = mirror * rowBytes + c * 4
                    px[i] = v; px[i + 1] = v; px[i + 2] = v; px[i + 3] = v
                    px[j] = v; px[j + 1] = v; px[j + 2] = v; px[j + 3] = v
                }
            }
        }
        }
        guard let provider = CGDataProvider(data: Data(pixels) as CFData),
              let image = CGImage(width: n, height: rows, bitsPerComponent: 8, bitsPerPixel: 32,
                                  bytesPerRow: rowBytes, space: Self.colorSpace,
                                  bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                                  provider: provider, decode: nil, shouldInterpolate: true,
                                  intent: .defaultIntent)
        else { return }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        backdrop.setValue(image, forKeyPath: "filters.variableBlur.inputMaskImage")
        // A blur-radius mask alone can still composite the sampled backdrop.
        // An actual layer-alpha mask makes the surrounding area transparent.
        visibilityMask.contents = image
        CATransaction.commit()
    }
    private static let colorSpace = CGColorSpaceCreateDeviceRGB()
}

extension NSView {
    @MainActor func setSiriGlassPresented(_ visible: Bool) {
        if #available(macOS 15.0, *), let wave = self as? WaveContainerView { wave.setPresented(visible) }
        for child in subviews { child.setSiriGlassPresented(visible) }
    }
}
