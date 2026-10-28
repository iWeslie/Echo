// Original SiriGlass blur mathematics and intensity, owned by the drawing
// thread. Layer/layout/release access is serialized without reading NSView here.
import AppKit
import QuartzCore

@available(macOS 15.0, *)
final class WaveBlurSurface: @unchecked Sendable {
    let layer: CALayer?
    private let lock = NSLock()
    private var presented = false
    private var width: Float = 640
    private var height: Float = 168
    private let cols = 96, rows = 96
    private var pixels = [UInt8](repeating: 0, count: 96 * 96 * 4)
    private var held = [Float](repeating: 0, count: 96)
    private var spread = [Float](repeating: 0, count: 96)
    private var updates = 0, backgroundUpdates = 0
    init() {
        layer = ProcessInfo.processInfo.environment["SIRIGLASS_BLUR"] == "0"
            ? nil : Self.makeVariableBlurLayer(radius: 3)
        layer?.isHidden = true
        layer?.opacity = 0
    }
    func layout(_ bounds: CGRect) {
        lock.lock(); defer { lock.unlock() }
        guard layer?.frame != bounds || width != Float(bounds.width) || height != Float(bounds.height) else { return }
        width = Float(bounds.width); height = Float(bounds.height)
        CATransaction.begin(); CATransaction.setDisableActions(true)
        layer?.frame = bounds
        CATransaction.commit()
    }
    func setPresented(_ visible: Bool) {
        lock.lock(); defer { lock.unlock() }
        presented = visible
        CATransaction.begin(); CATransaction.setDisableActions(true)
        // An armed transparent panel stays ready for Fn. Keep its zero-opacity
        // backdrop out of WindowServer sampling, then reveal that same surface
        // with the original envelope when speaking resumes.
        layer?.isHidden = !visible || (layer?.opacity ?? 0) <= 0
        if !visible { layer?.opacity=0;clearLocked() }
        CATransaction.commit()
    }
    func setOpacity(_ value:Float) {
        lock.lock(); defer { lock.unlock() }
        let opacity: Float = presented ? min(1,max(0,value)) : 0
        let hidden = opacity <= 0
        guard layer?.opacity != opacity || layer?.isHidden != hidden else { return }
        CATransaction.begin();CATransaction.setDisableActions(true)
        layer?.opacity=opacity
        layer?.isHidden=hidden
        CATransaction.commit()
    }
    func clear() {
        lock.lock(); defer { lock.unlock() }
        CATransaction.begin(); CATransaction.setDisableActions(true)
        clearLocked()
        CATransaction.commit()
    }
    private func clearLocked() {
        held = [Float](repeating: 0, count: cols)
        builtFrom = [Float](repeating: -1, count: cols)
        lastMaskTime = 0
        layer?.setValue(Self.clearMask, forKeyPath: "filters.variableBlur.inputMaskImage")
    }
    func timings() -> (updates: Int, background: Int) {
        lock.lock(); defer { lock.unlock() }; return (updates, backgroundUpdates)
    }
    private static let clearMask: CGImage? = {
        guard let provider = CGDataProvider(data: Data([0, 0, 0, 0]) as CFData) else { return nil }
        return CGImage(width: 1, height: 1, bitsPerComponent: 8, bitsPerPixel: 32,
            bytesPerRow: 4, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
            provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
    }()
    private static func makeVariableBlurLayer(radius: CGFloat) -> CALayer? {
        guard let backdropClass = NSClassFromString("CABackdropLayer") as? CALayer.Type,
              let filterClass = NSClassFromString("CAFilter") as? NSObject.Type,
              let filter = (filterClass as AnyObject)
                .perform(NSSelectorFromString("filterWithType:"), with: "variableBlur")?
                .takeUnretainedValue() as? NSObject
        else { return nil }
        filter.setValue(clearMask, forKey: "inputMaskImage")
        filter.setValue(radius, forKey: "inputRadius")
        filter.setValue(true, forKey: "inputNormalizeEdges")
        let layer = backdropClass.init()
        layer.setValue(true, forKey: "windowServerAware")   // 采样窗口后面的桌面内容
        layer.filters = [filter]
        return layer
    }

    // 蒙版的距离衰减曲线：两层（紧贴轮廓的重模糊核 + 很轻但很长的 ease-out 尾巴），
    // 预先按 1/32pt 采样成表，逐像素只做一次查表，不再每次算 exp / pow
    private static let band: Float = 36                 // 长尾过渡带长度（pt）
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
    private var builtFrom = [Float](repeating: -1, count: 96) // original mask history
    private var lastMaskTime: CFTimeInterval = 0
    func updateBlur(envelope: [Float]) {
        lock.lock(); defer { lock.unlock() }
        guard presented, envelope.count == cols, let backdrop = layer else { return }
        let n = cols
        // 1. 时间平滑：变大立刻跟上，变小慢慢收
        var changed: Float = 0
        for c in 0..<n {
            let e = envelope[c]
            held[c] = e > held[c] ? held[c] + (e - held[c]) * 0.6 : held[c] + (e - held[c]) * 0.08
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
        let width = self.width, height = self.height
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
                    let v = UInt8(min(max(a, 0), 1) * 255)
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
        CATransaction.commit()
        updates += 1
        if !Thread.isMainThread { backgroundUpdates += 1 }
    }
    private static let colorSpace = CGColorSpaceCreateDeviceRGB()
}
