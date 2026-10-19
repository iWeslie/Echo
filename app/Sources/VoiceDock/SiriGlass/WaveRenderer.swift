// WaveRenderer.swift — MTKView + 单个全屏三角形 + 解析式片元着色器
//
// 设计要点：
// 1. 不画几何、不做模糊 pass：每个像素直接算「我离三条曲线边缘多远」，
//    用 1px 抗锯齿 + 指数衰减做辉光 —— 一次 draw call，零离屏纹理。
//    曲线高度只和横坐标有关，所以先用一个极小的 compute pass 每列算一次（~1.3k 线程），
//    片元只查表；离波形超过辉光可见范围的像素直接提前返回透明。
// 2. 在 gamma 空间做加色（等价于 iOS 9 原版 canvas 的 'lighter'），再转线性输出，
//    三色重叠处才会像原版一样发白。
// 3. 使用标准动态范围与合法的预乘透明度；显示/隐藏不切换桌面的 EDR 合成状态。
// 4. 浅色外观：保色相软裁切，避免在浅色玻璃上加成纯白而「消失」。
import AppKit
import MetalKit
import QuartzCore

struct WaveUniforms {
    var resolution: SIMD2<Float>   // drawable 像素
    var amplitude: Float           // 全局振幅（已含音量）
    var scale: Float               // backingScaleFactor
    var isLight: Float             // 1 = 浅色外观
    var headroom: Float            // 当前屏幕 EDR 余量
    var level: Float               // 平滑后的音量 0...1
    var time: Float
    var counts: SIMD4<Float>       // 每条曲线的子波数量
}

final class WaveMTKView: MTKView {
    override var mouseDownCanMoveWindow: Bool { true }   // 拖动波形区域也能移动面板
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// 外观和屏幕信息只在变化时更新，不在每帧里查询
    private(set) var isDark = false
    /// 当前屏幕的刷新率上限：说话时按它跑，不比屏幕跑得快（多出来的帧只会卡在等 drawable 上）
    private(set) var maxFPS = 60
    private var screenObserver: NSObjectProtocol?

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        isDark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        viewDidChangeEffectiveAppearance()
        updateScreenInfo()
        if let screenObserver { NotificationCenter.default.removeObserver(screenObserver) }
        screenObserver = window.map {
            NotificationCenter.default.addObserver(forName: NSWindow.didChangeScreenNotification,
                                                   object: $0, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.updateScreenInfo() }
            }
        }
    }

    private func updateScreenInfo() {
        maxFPS = max((window?.screen ?? NSScreen.main)?.maximumFramesPerSecond ?? 60, 30)
    }
}

/// 渲染节奏由 CAMetalDisplayLink 驱动（而不是 MTKView 自带的计时器）：
/// 系统在合适的时机直接把可用的 drawable 交给回调，主线程不再阻塞在 nextDrawable 上
/// （MTKView 每帧要卡 ~8ms 等 drawable），动画时间也用「这一帧真正上屏的时刻」，步长均匀不抖。
@available(macOS 15.0, *)
@MainActor final class WaveRenderer: NSObject, @preconcurrency CAMetalDisplayLinkDelegate {
    private weak var view: WaveMTKView?
    private var link: CAMetalDisplayLink?
    private let passDescriptor = MTLRenderPassDescriptor()
    private var currentFPS = 0
    private let queue: MTLCommandQueue
    private let pipeline: MTLRenderPipelineState
    private let columnPipeline: MTLComputePipelineState
    private var columnBuffer: MTLBuffer?      // 每列三条曲线的半高（GPU 私有内存）
    private let model = WaveModel()
    private let levelProvider: () -> Float

    private var lastTime: CFTimeInterval?
    private var startTime = CACurrentMediaTime()
    private var smoothedLevel: Double = 0
    private var silentSince: CFTimeInterval?
    private var lowPowerMode = false

    // 每帧都会用、但很少变化的系统状态：缓存起来，变化时再更新
    private var reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    private var reduceMotionObserver: NSObjectProtocol?

    /// 波形最大半高（pt），与着色器里的 MAX_HALF 一致
    static let maxHalfPt: Float = 56
    /// 每帧回调：波形包络（每列半高，单位 pt，共 envelopeColumns 列），用来驱动背景模糊的蒙版
    var onEnvelope: ((_ envelope: [Float]) -> Void)?
    static let envelopeColumns = 96
    private var envelope = [Float](repeating: 0, count: WaveRenderer.envelopeColumns)

    static func makeView() -> WaveMTKView? {
        guard let device = MTLCreateSystemDefaultDevice() else { return nil }
        let view = WaveMTKView(frame: .zero, device: device)
        view.wantsLayer = true
        view.colorPixelFormat = .rgba16Float
        view.clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        view.framebufferOnly = true
        view.enableSetNeedsDisplay = false
        view.isPaused = true                         // MTKView 只负责承载图层和跟随尺寸，不自己出帧
        view.enableSetNeedsDisplay = false
        view.layer?.isOpaque = false
        if let layer = view.layer as? CAMetalLayer {
            layer.isOpaque = false
            layer.wantsExtendedDynamicRangeContent = false
            layer.colorspace = CGColorSpace(name: CGColorSpace.extendedLinearSRGB)
            layer.pixelFormat = .rgba16Float
        }
        return view
    }

    init?(view: WaveMTKView, levelProvider: @escaping () -> Float) {
        guard let device = view.device, let queue = device.makeCommandQueue(),
              let layer = view.layer as? CAMetalLayer else { return nil }
        self.view = view
        self.queue = queue
        self.levelProvider = levelProvider

        do {
            // 运行时编译 MSL：免去 Xcode 单独安装 Metal 工具链 / .metallib 打包，首帧前一次性开销约几十毫秒
            let options = MTLCompileOptions()
            options.mathMode = .fast
            let library = try device.makeLibrary(source: waveShaderSource, options: options)
            let desc = MTLRenderPipelineDescriptor()
            desc.vertexFunction = library.makeFunction(name: "wave_vertex")
            desc.fragmentFunction = library.makeFunction(name: "wave_fragment")
            desc.colorAttachments[0].pixelFormat = view.colorPixelFormat
            pipeline = try device.makeRenderPipelineState(descriptor: desc)
            columnPipeline = try device.makeComputePipelineState(
                function: library.makeFunction(name: "wave_columns")!)
        } catch {
            NSLog("SiriGlass Metal 初始化失败: \(error)")
            return nil
        }
        super.init()

        let attachment = passDescriptor.colorAttachments[0]!
        attachment.loadAction = .clear
        attachment.storeAction = .store
        attachment.clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)

        let link = CAMetalDisplayLink(metalLayer: layer)
        link.delegate = self
        link.isPaused = true
        link.add(to: .main, forMode: .common)
        self.link = link

        reduceMotionObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification,
            object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }
        }
    }

    /// 窗口被遮挡时暂停出帧
    var isPaused: Bool {
        get { link?.isPaused ?? true }
        set { link?.isPaused = newValue; if newValue { lastTime = nil } }
    }

    isolated deinit {
        link?.invalidate()
        if let reduceMotionObserver { NSWorkspace.shared.notificationCenter.removeObserver(reduceMotionObserver) }
    }

    func metalDisplayLink(_ link: CAMetalDisplayLink, needsUpdate update: CAMetalDisplayLink.Update) {
        guard !isPaused, let view, view.window?.isVisible == true else { return }
        render(view: view, drawable: update.drawable, at: update.targetPresentationTimestamp)
    }

    private func columns(for view: MTKView, width: Int) -> MTLBuffer? {
        let length = max(width, 2) * MemoryLayout<SIMD4<Float>>.stride
        if let columnBuffer, columnBuffer.length >= length { return columnBuffer }
        columnBuffer = view.device?.makeBuffer(length: length, options: .storageModePrivate)
        return columnBuffer
    }

    private func render(view: WaveMTKView, drawable: CAMetalDrawable, at now: CFTimeInterval) {
        let cpuStart = CACurrentMediaTime()
        let dt = lastTime.map { min(max(now - $0, 0), 0.1) } ?? (1.0 / 60.0)
        lastTime = now
        let frames = dt * 60    // 换算成「60fps 等效帧」，刷新率无关

        // —— 音量：快起慢落（attack 45ms / release 250ms），说话时跟手、停下时优雅回落
        let target = Double(levelProvider())
        let tau = target > smoothedLevel ? 0.045 : 0.25
        smoothedLevel += (target - smoothedLevel) * (1 - exp(-dt / tau))

        let motionScale = reduceMotion ? 0.5 : 1.0
        let shaped = pow(smoothedLevel, 0.8)
        let amplitude = (0.06 + 1.15 * shaped) * (reduceMotion ? 0.7 : 1.0)
        let speed = (0.10 + 0.20 * shaped) * motionScale

        model.update(now: now, frames: frames, speed: speed)
        updatePowerMode(view: view, now: now)

        if let onEnvelope {
            let halfH = min(Float(view.bounds.height) / 2 - 3, Self.maxHalfPt)
            computeEnvelope(amplitude: Float(amplitude), halfH: halfH)
            onEnvelope(envelope)
        }

        let isDark = view.isDark
        let texture = drawable.texture
        let width = texture.width

        guard width >= 2, let commandBuffer = queue.makeCommandBuffer() else { return }
        var uniforms = WaveUniforms(
            resolution: SIMD2(Float(width), Float(texture.height)),
            amplitude: Float(amplitude),
            scale: Float(view.window?.backingScaleFactor ?? 2),
            isLight: isDark ? 0 : 1,
            headroom: 1,
            level: Float(smoothedLevel),
            time: Float(now - startTime),
            counts: model.counts
        )

        guard encode(texture: texture, uniforms: &uniforms, commandBuffer: commandBuffer) else { return }
        commandBuffer.present(drawable)
        if PerfStats.enabled {
            PerfStats.shared.frame(start: cpuStart, end: CACurrentMediaTime(), wait: 0, level: smoothedLevel,
                                   fps: currentFPS, commandBuffer: commandBuffer)
        }
        commandBuffer.commit()
    }

    private func encode(texture: MTLTexture, uniforms: inout WaveUniforms,
                        commandBuffer: MTLCommandBuffer) -> Bool {
        guard let view, let columns = columns(for: view, width: texture.width),
              let compute = commandBuffer.makeComputeCommandEncoder() else { return false }
        let width = texture.width
        passDescriptor.colorAttachments[0].texture = texture
        let pass = passDescriptor
        // 1) 每列算一次三条曲线的半高
        compute.setComputePipelineState(columnPipeline)
        compute.setBytes(&uniforms, length: MemoryLayout<WaveUniforms>.stride, index: 0)
        model.packed.withUnsafeBytes { raw in
            compute.setBytes(raw.baseAddress!, length: raw.count, index: 1)
        }
        compute.setBuffer(columns, offset: 0, index: 2)
        let tg = min(columnPipeline.maxTotalThreadsPerThreadgroup, 64)
        compute.dispatchThreads(MTLSize(width: width, height: 1, depth: 1),
                                threadsPerThreadgroup: MTLSize(width: tg, height: 1, depth: 1))
        compute.endEncoding()

        // 2) 全屏三角形，片元查表着色
        guard let encoder = commandBuffer.makeRenderCommandEncoder(descriptor: pass) else { return false }
        encoder.setRenderPipelineState(pipeline)
        encoder.setFragmentBytes(&uniforms, length: MemoryLayout<WaveUniforms>.stride, index: 0)
        encoder.setFragmentBuffer(columns, offset: 0, index: 1)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        encoder.endEncoding()
        return true
    }

    /// Offscreen shader readback for pixel acceptance; uses the same encoder as
    /// the live surface and never captures the desktop or another application.
    func auditPixels(width: Int, height: Int, scale: Float, light: Bool, level: Float) -> [SIMD4<Float>]? {
        guard width >= 2, height >= 2, let device = view?.device else { return nil }
        for frame in 0..<180 { model.update(now: Double(frame) / 60, frames: 1, speed: 0.25) }
        let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba16Float,
          width: width, height: height, mipmapped: false)
        descriptor.storageMode = .shared
        descriptor.usage = .renderTarget
        guard let texture = device.makeTexture(descriptor: descriptor),
              let buffer = queue.makeCommandBuffer() else { return nil }
        var uniforms = WaveUniforms(resolution: SIMD2(Float(width), Float(height)),
          amplitude: 0.06 + 1.15 * pow(level, 0.8), scale: scale,
          isLight: light ? 1 : 0, headroom: 1, level: level, time: 3, counts: model.counts)
        guard encode(texture: texture, uniforms: &uniforms, commandBuffer: buffer) else { return nil }
        buffer.commit()
        buffer.waitUntilCompleted()
        guard buffer.status == .completed else { return nil }
        var raw = [UInt16](repeating: 0, count: width * height * 4)
        raw.withUnsafeMutableBytes {
          texture.getBytes($0.baseAddress!, bytesPerRow: width * 8,
            from: MTLRegionMake2D(0, 0, width, height), mipmapLevel: 0)
        }
        return stride(from: 0, to: raw.count, by: 4).map { i in
          SIMD4(Float(Float16(bitPattern: raw[i])), Float(Float16(bitPattern: raw[i + 1])),
                Float(Float16(bitPattern: raw[i + 2])), Float(Float16(bitPattern: raw[i + 3])))
        }
    }

    /// 在 CPU 上按与着色器完全相同的公式，算出每列的波形半高（取三条曲线的最大值）。
    /// 3 曲线 × ≤5 子波 × 96 列 ≈ 1.4k 次 sin，每帧几微秒。
    private func computeEnvelope(amplitude: Float, halfH: Float) {
        @inline(__always) func att(_ x: Float) -> Float {
            var t = 4 / (4 + x * x); t *= t; return t * t
        }
        @inline(__always) func smooth(_ e0: Float, _ e1: Float, _ x: Float) -> Float {
            let t = min(max((x - e0) / (e1 - e0), 0), 1); return t * t * (3 - 2 * t)
        }
        let packed = model.packed, counts = model.counts
        let n = envelope.count
        for col in 0..<n {
            let u = (Float(col) + 0.5) / Float(n)
            let i = -25 + 50 * u
            let g = att(i / 25 * 2)
            let xf = smooth(0.02, 0.22, u) * smooth(0.98, 0.78, u)
            var hMax: Float = 0
            for c in 0..<WaveModel.curveCount {
                let k = Int(counts[c])
                var y: Float = 0
                for s in 0..<k {
                    let p0 = packed[(c * WaveModel.maxSubwaves + s) * 2]
                    let phase = packed[(c * WaveModel.maxSubwaves + s) * 2 + 1].x
                    let x = i * p0.z - p0.y
                    y += abs(p0.x * sin(p0.w * x - phase) * att(x))
                }
                y /= Float(max(k, 1))
                hMax = max(hMax, 0.8 * halfH * amplitude * y * g * xf)
            }
            envelope[col] = hMax
        }
    }

    /// 静音超过 2 秒 → 降到 30fps 省电；一出声立刻回到屏幕最高刷新率
    private func updatePowerMode(view: WaveMTKView, now: CFTimeInterval) {
        if smoothedLevel < 0.02 {
            if silentSince == nil { silentSince = now }
        } else {
            silentSince = nil
        }
        let shouldBeLow = (silentSince.map { now - $0 > 2 } ?? false)
        lowPowerMode = shouldBeLow
        let want = shouldBeLow ? 30 : view.maxFPS
        if want != currentFPS {
            currentFPS = want
            let fps = Float(want)
            link?.preferredFrameRateRange = CAFrameRateRange(minimum: min(fps, 30), maximum: fps, preferred: fps)
        }
    }
}

// MARK: - Metal Shading Language

private let waveShaderSource = """
#include <metal_stdlib>
using namespace metal;

struct Uniforms {
    float2 resolution;
    float  amplitude;
    float  scale;
    float  isLight;
    float  headroom;
    float  level;
    float  time;
    float4 counts;
};

struct VSOut {
    float4 position [[position]];
    float2 uv;
};

// 单个覆盖全屏的三角形，不需要顶点缓冲
vertex VSOut wave_vertex(uint vid [[vertex_id]]) {
    float2 p = float2(float((vid << 1) & 2), float(vid & 2));
    VSOut o;
    o.position = float4(p * 2.0 - 1.0, 0.0, 1.0);
    o.uv = float2(p.x, 1.0 - p.y);
    return o;
}

constant float GX = 25.0;
constant float AMP_FACTOR = 0.8;
constant float ATT_K = 4.0;
constant int   MAX_SUB = 5;
constant float MAX_HALF = 56.0;   // pt，与 Swift 侧 WaveRenderer.maxHalfPt 一致

// iOS 9 原版三色（sRGB 编码值）
constant float3 COLORS[3] = {
    float3(0.0588, 0.3216, 0.6627),   // 蓝 15,82,169
    float3(0.6784, 0.2235, 0.2980),   // 红 173,57,76
    float3(0.1882, 0.8627, 0.6078)    // 绿 48,220,155
};

// pow(k/(k+x^2), 4) 展开成两次平方，省掉 pow
inline float att(float x) {
    float t = ATT_K / (ATT_K + x * x);
    t = t * t;
    return t * t;
}

inline float3 toLinear(float3 c) {
    c = saturate(c);
    return select(pow((c + 0.055) / 1.055, 2.4), c / 12.92, c <= 0.04045);
}

// 第一遍：每列（每个像素宽）算一次三条曲线的半高。曲线只依赖横坐标，
// 原来每个像素都把 3×≤5 个 sin 重算一遍（每帧 ~650 万次），现在每帧只有 ~2 万次。
kernel void wave_columns(constant Uniforms& u [[buffer(0)]],
                         constant float4* waves [[buffer(1)]],
                         device float4* cols [[buffer(2)]],
                         uint gid [[thread_position_in_grid]]) {
    if (gid >= uint(u.resolution.x)) return;
    float  ux   = (float(gid) + 0.5) / u.resolution.x;     // 与片元的 uv.x（像素中心）一致
    float  mid  = u.resolution.y * 0.5;
    float  halfH = min(mid - 3.0 * u.scale, MAX_HALF * u.scale);  // 波形最大半高，上下留给光晕
    float  i    = -GX + 2.0 * GX * ux;
    float  gAtt = att(i / GX * 2.0);
    // 两端柔和淡出，融进背景模糊的羽化边缘
    float xfade = smoothstep(0.02, 0.22, ux) * smoothstep(0.98, 0.78, ux);

    float4 out = float4(0.0);
    for (int c = 0; c < 3; c++) {
        int n = int(u.counts[c]);
        float y = 0.0;
        for (int k = 0; k < n; k++) {
            float4 p0 = waves[(c * MAX_SUB + k) * 2];
            float4 p1 = waves[(c * MAX_SUB + k) * 2 + 1];
            float x = i * p0.z - p0.y;
            y += abs(p0.x * sin(p0.w * x - p1.x) * att(x));
        }
        y /= max(float(n), 1.0);
        out[c] = AMP_FACTOR * halfH * u.amplitude * y * gAtt * xfade;   // 该列的半高（像素）
    }
    cols[gid] = out;
}

fragment float4 wave_fragment(VSOut in [[stage_in]],
                              constant Uniforms& u [[buffer(0)]],
                              device const float4* cols [[buffer(1)]]) {
    float2 px   = in.uv * u.resolution;
    float edge = min(min(px.x, u.resolution.x - px.x), min(px.y, u.resolution.y - px.y)) / u.scale;
    if (edge <= 2.0) return float4(0.0);
    float edgeFade = smoothstep(2.0, 10.0, edge);
    float  mid  = u.resolution.y * 0.5;
    float  d    = abs(px.y - mid);                 // 到中线的像素距离

    // 查表：本列半高 + 斜率。斜率取 2×2 像素块左右两列之差 —— 与硬件 dfdx 完全一致，
    // 但不依赖相邻像素，所以下面可以安全地提前返回。
    uint w    = uint(u.resolution.x);
    uint col  = min(uint(in.position.x), w - 1);
    uint base = min(col & ~1u, w - 2);
    float3 hs    = cols[col].xyz;
    float3 slope = cols[base + 1].xyz - cols[base].xyz;

    // 辉光在 24pt 外已低于 1/255：这片区域什么都不画（大多数像素都在这里）
    float3 reach = hs + (24.0 * u.scale) * sqrt(1.0 + slope * slope) + 2.0 * u.scale;
    if (d > max(max3(reach.x, reach.y, reach.z), u.scale)) return float4(0.0);

    float3 acc   = float3(0.0);   // gamma 空间加色累积（= canvas 'lighter'）
    float  body  = 0.0;           // 实心波形的覆盖率（只有它会遮挡背景，辉光是纯加色光）

    for (int c = 0; c < 3; c++) {
        float h  = hs[c];                                                // 该列的半高
        float sd = h - d;                                                // >0 在内部
        // 边缘只多 0.5pt 柔边：光体实心、轮廓干净，不发虚。
        // fwidth(sd) = |dh/dx| + |dd/dy| = |斜率| + 1
        float aa = abs(slope[c]) + 1.0 + 0.5 * u.scale;
        float exist = saturate(h / u.scale);                             // h≈0 时不残留中线
        float cov = smoothstep(-0.5, 0.5, sd / aa) * exist;
        body = max(body, cov);
        // 内部由中线向边缘略微变暗，形成「发光体」的体积感；中心 >1 在 EDR 屏上会更亮
        float core = mix(1.0, 1.2, exp(-d / max(h * 0.6, u.scale)));

        // 辉光按「到曲线边缘的真实距离」衰减：竖直距离 ÷ sqrt(1 + 斜率²)。
        // 只用竖直距离的话，波形陡峭处会被拉成竖向光柱。
        float outside = max(-sd, 0.0) * rsqrt(1.0 + slope[c] * slope[c]);
        // 只保留一层紧贴轮廓的辉光；更宽的光晕会和背景模糊叠成「眼镜没擦干」的雾感
        float glow = outside < 12.0 * u.scale
            ? exp(-outside / (4.0 * u.scale)) * exist * (0.24 + 0.20 * u.level) : 0.0;

        float3 col = COLORS[c];
        acc   += col * (cov * core + glow * (1.0 - cov));
    }


    // 中间支撑线（iOS 9 那条两端渐隐的细线）
    float lineFade = smoothstep(0.06, 0.32, in.uv.x) * smoothstep(0.94, 0.68, in.uv.x);
    float line = saturate(1.0 - abs(px.y - mid) / max(0.5 * u.scale, 0.5)) * lineFade;

    float m = max3(acc.r, acc.g, acc.b);

    if (u.isLight < 0.5) {
        float3 lin = saturate(toLinear(acc) + float3(line * 0.40));
        // Valid premultiplied SDR: zero alpha must mean zero RGB as well.
        float a = max(saturate(body) * 0.92, max3(lin.r, lin.g, lin.b));
        a *= edgeFade;
        if (a < 1.0 / 1024.0) return float4(0.0);
        return float4(min(lin * edgeFade, float3(a)), a);
    } else {
        // —— 浅色：保色相软裁切，不让重叠区冲成纯白在浅色玻璃上「隐身」
        float3 hue = acc / max(m, 1e-4);
        hue = mix(float3(dot(hue, float3(0.299, 0.587, 0.114))), hue, 1.15);  // 略提饱和
        // 浅色背景上纯加色看不见颜色，辉光需要一点 alpha；但只给本体之外的一半，避免盖住内容
        float a = saturate(body * 0.92 + saturate(m * 1.15) * (1.0 - body) * 0.5);
        float3 lin = toLinear(hue) * a;
        float la = line * 0.18;                // 浅色下线条为淡灰黑（rgb=0）
        a += la * (1.0 - a);
        lin *= edgeFade;
        a *= edgeFade;
        if (a < 1.0 / 1024.0) return float4(0.0);
        return float4(min(lin, float3(a)), a);
    }
}
"""
