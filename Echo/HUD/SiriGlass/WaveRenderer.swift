// User-supplied SiriGlass visuals are preserved. Drawing and blur run on a
// dedicated user-interactive run loop; AppKit geometry is snapshotted on main.
import AppKit
import MetalKit
import QuartzCore

/// Bounded numeric timings only; never stores audio, editor text or images.
final class WaveFrameMetrics: @unchecked Sendable {
    struct Snapshot: Sendable {
        var frames = 0
        var backgroundFrames = 0
        var clearFrames = 0
        var maximumIntervalMS = 0.0
        var maximumCPUMS = 0.0
        var intervalBuckets = [Int](repeating: 0, count: 128)
        var latestClearBeganAt = 0.0
        var latestVisibleBeganAt = 0.0
        var presentedFrames = 0
        var maximumPresentationIntervalMS = 0.0
        var presentationBuckets = [Int](repeating: 0, count: 128)
        var presentationCallbacks = 0
        var unpresentedCallbacks = 0
        var reorderedPresentations = 0
        var presentationSampleOverflow = false
        func intervalPercentile(_ fraction: Double) -> Double { percentile(intervalBuckets, fraction) }
        func presentationPercentile(_ fraction: Double) -> Double { percentile(presentationBuckets, fraction) }
        private func percentile(_ buckets: [Int], _ fraction: Double) -> Double {
            let total = buckets.reduce(0, +)
            guard total > 0 else { return 0 }
            let target = max(1, Int(ceil(Double(total) * min(1, max(0, fraction)))))
            var count = 0
            for (index, value) in buckets.enumerated() {
                count += value
                if count >= target { return Double(index + 1) }
            }
            return 128
        }
    }
    private let lock = NSLock()
    private var value = Snapshot()
    private var lastFrame: Double?
    private var lastPresented: Double?
    private var measurementBeganAt = 0.0
    // Enabled only by explicit bounded acceptance measurements, never by a
    // normal long dictation. Presentation callbacks may arrive out of order.
    private var presentationSamples: [Double]?
    private var lastFrameWasClear = false
    func record(start: Double, end: Double, cleared: Bool = false) {
        lock.lock(); defer { lock.unlock() }
        value.frames += 1
        if !Thread.isMainThread { value.backgroundFrames += 1 }
        if cleared {
            value.clearFrames += 1
            if !lastFrameWasClear { value.latestClearBeganAt = start }
        } else if lastFrameWasClear || value.latestVisibleBeganAt == 0 {
            value.latestVisibleBeganAt = start
        }
        lastFrameWasClear = cleared
        if let lastFrame {
            let interval = max(0, (start - lastFrame) * 1000)
            value.maximumIntervalMS = max(value.maximumIntervalMS, interval)
            value.intervalBuckets[min(127, Int(interval))] += 1
        }
        value.maximumCPUMS = max(value.maximumCPUMS, (end - start) * 1000)
        lastFrame = start
    }
    var presentationMeasurementEnabled: Bool {
        lock.lock(); defer { lock.unlock() }; return presentationSamples != nil
    }
    func snapshot() -> Snapshot {
        lock.lock(); var result = value; let samples = presentationSamples; lock.unlock()
        if let samples {
            let ordered = Set(samples).sorted()
            result.presentedFrames = ordered.count
            result.presentationBuckets = [Int](repeating: 0, count: 128)
            result.maximumPresentationIntervalMS = 0
            for (first, second) in zip(ordered, ordered.dropFirst()) {
                let interval = (second - first) * 1000
                result.maximumPresentationIntervalMS = max(result.maximumPresentationIntervalMS, interval)
                result.presentationBuckets[min(127, Int(interval))] += 1
            }
        }
        return result
    }
    func recordPresentation(at time: Double, submittedAt: Double) {
        lock.lock(); defer { lock.unlock() }
        guard submittedAt >= measurementBeganAt else { return }
        value.presentationCallbacks += 1
        guard time.isFinite, time > 0 else { value.unpresentedCallbacks += 1; return }
        if presentationSamples != nil {
            if presentationSamples!.count < 16_384 { presentationSamples!.append(time) }
            else { value.presentationSampleOverflow = true }
        }
        value.presentedFrames += 1
        guard lastPresented.map({ time > $0 }) ?? true else { value.reorderedPresentations += 1; return }
        if let lastPresented {
            let interval = (time - lastPresented) * 1000
            value.maximumPresentationIntervalMS = max(value.maximumPresentationIntervalMS, interval)
            value.presentationBuckets[min(127, Int(interval))] += 1
        }
        lastPresented = time
    }
    func resetInterval() { lock.lock(); lastFrame = nil; lastPresented = nil; lock.unlock() }
    func resetMeasurement() {
        lock.lock(); value = Snapshot(); lastFrame = nil; lastPresented = nil
        measurementBeganAt = CACurrentMediaTime(); presentationSamples = []
        lastFrameWasClear = false; lock.unlock()
    }
}

struct WaveUniforms {
    var resolution: SIMD2<Float>   // drawable 像素
    var amplitude: Float           // 全局振幅（已含音量）
    var scale: Float               // backingScaleFactor
    var isLight: Float             // 1 = 浅色外观
    var headroom: Float            // 当前屏幕 EDR 余量
    var level: Float               // 平滑后的音量 0...1
    var time: Float
    var counts: SIMD4<Float>       // 每条曲线的子波数量
    var glowRadius: Float = 4      // 辉光衰减半径（pt），SiriGlassTuning 可调
    var glowStrength: Float = 1    // 辉光强度倍数
}


struct WaveDisplayConfiguration: Sendable {
    var height: Float = 168
    var scale: Float = 2
    var isDark = false
    var maxFPS = 60
    var headroom: Float = 1
    var reduceMotion = false
    /// 调试窗口的放大预览：波形、辉光、模糊的几何尺寸整体乘以它（HUD 恒为 1）
    var zoom: Float = 1
}

/// Some ordinary Apple panels report EDR headroom by reserving part of their
/// SDR brightness. Headroom alone is therefore not an opt-in for this HUD.
/// Require reference HDR capability or an active PQ/HLG display color space;
/// an unknown/unattached display always stays SDR.
struct WaveDynamicRange: Equatable, Sendable {
    let allowsEDR: Bool
    let headroom: Float
    static let sdr = Self(potential: 1, current: 1, reference: 0, hdrTransferFunction: false)
    init(potential: CGFloat, current: CGFloat, reference: CGFloat, hdrTransferFunction: Bool) {
        allowsEDR = potential.isFinite && potential > 1
            && ((reference.isFinite && reference > 1) || hdrTransferFunction)
        headroom = allowsEDR && current.isFinite
            ? Float(min(max(current, 1), potential, CGFloat(Float.greatestFiniteMagnitude))) : 1
    }
    @MainActor static func forScreen(_ screen: NSScreen?) -> Self {
        guard let screen else { return .sdr }
        let colorSpace = screen.colorSpace?.cgColorSpace
        let hdrColorSpace = colorSpace.map { CGColorSpaceUsesITUR_2100TF($0) } ?? false
        return Self(potential: screen.maximumPotentialExtendedDynamicRangeColorComponentValue,
            current: screen.maximumExtendedDynamicRangeColorComponentValue,
            reference: screen.maximumReferenceExtendedDynamicRangeColorComponentValue,
            hdrTransferFunction: hdrColorSpace)
    }
    @MainActor func apply(to layer: CAMetalLayer) {
        if layer.wantsExtendedDynamicRangeContent != allowsEDR {
            layer.wantsExtendedDynamicRangeContent = allowsEDR
        }
        let name = allowsEDR ? CGColorSpace.extendedLinearSRGB : CGColorSpace.linearSRGB
        if layer.colorspace?.name != name { layer.colorspace = CGColorSpace(name: name) }
        if !allowsEDR { layer.edrMetadata = nil }
        if #available(macOS 26.0, *) {
            let preferred: CALayer.DynamicRange = allowsEDR ? .high : .standard
            if layer.preferredDynamicRange != preferred { layer.preferredDynamicRange = preferred }
            let contentHeadroom: CGFloat = allowsEDR ? 0 : 1
            if layer.contentsHeadroom != contentHeadroom { layer.contentsHeadroom = contentHeadroom }
        }
    }
}

final class WaveMTKView: NSView {
    let device: MTLDevice?
    var colorPixelFormat: MTLPixelFormat { (layer as? CAMetalLayer)?.pixelFormat ?? .rgba16Float }
    var drawableSize: CGSize {
        get { (layer as? CAMetalLayer)?.drawableSize ?? .zero }
        set { (layer as? CAMetalLayer)?.drawableSize = newValue }
    }
    init(frame: CGRect, device: MTLDevice) {
        self.device = device
        super.init(frame: frame)
        wantsLayer = true
        (layer as? CAMetalLayer)?.device = device
    }
    required init?(coder: NSCoder) { fatalError() }
    override func makeBackingLayer() -> CALayer { CAMetalLayer() }
    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {} // CAMetalDisplayLink owns presentation.
    override var mouseDownCanMoveWindow: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    var displayConfigurationChanged: ((WaveDisplayConfiguration) -> Void)?
    /// 只给调试窗口用：按倍数放大整个光效（视图本身也要相应放大）
    var zoom: CGFloat = 1 { didSet { if zoom != oldValue { publishConfiguration() } } }
    private var screenObservers: [NSObjectProtocol] = []
    isolated deinit { for observer in screenObservers { NotificationCenter.default.removeObserver(observer) } }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        publishConfiguration()
    }
    override func layout() { super.layout(); publishConfiguration() }
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        for observer in screenObservers { NotificationCenter.default.removeObserver(observer) }
        screenObservers.removeAll()
        if let window {
            let notifications: [(Notification.Name, AnyObject?)] = [
                (NSWindow.didChangeScreenNotification, window),
                (NSApplication.didChangeScreenParametersNotification, nil),
                (NSScreen.colorSpaceDidChangeNotification, nil)]
            screenObservers = notifications.map { name, object in
                NotificationCenter.default.addObserver(forName: name,
                object: object, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.publishConfiguration() }
                }
            }
        }
        publishConfiguration()
    }
    func publishConfiguration() {
        let screen = window?.screen
        let dynamicRange = WaveDynamicRange.forScreen(screen)
        if let metalLayer = layer as? CAMetalLayer { dynamicRange.apply(to: metalLayer) }
        let scale = window?.backingScaleFactor ?? 2
        if layer?.contentsScale != scale { layer?.contentsScale = scale }
        if bounds.width > 0, bounds.height > 0 {
            let size = CGSize(width: bounds.width * scale, height: bounds.height * scale)
            if drawableSize != size { drawableSize = size }
        }
        displayConfigurationChanged?(WaveDisplayConfiguration(
            height: Float(bounds.height), scale: Float(window?.backingScaleFactor ?? 2),
            isDark: effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua,
            maxFPS: max(screen?.maximumFramesPerSecond ?? 60, 30),
            headroom: dynamicRange.headroom,
            reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion,
            zoom: Float(max(zoom, 0.1))))
    }
}

@available(macOS 15.0, *)
@MainActor final class WaveRenderer {
    static let maxHalfPt: Float = 56
    static let envelopeColumns = 96
    private let core: WaveDrawingCore
    nonisolated let frameMetrics: WaveFrameMetrics
    private weak var view: WaveMTKView?
    private var settingsTimer: Timer?
    private var stopped=false
    var onEnvelope: (@Sendable ([Float]) -> Void)? {
        get { core.envelopeCallback }
        set { core.setEnvelopeCallback(newValue) }
    }
    var onInactive: (@Sendable () -> Void)? {
        get { core.inactiveCallback }
        set { core.setInactiveCallback(newValue) }
    }
    var onVisibility: (@Sendable (Float) -> Void)? {
        get { core.visibilityCallback }
        set { core.setVisibilityCallback(newValue) }
    }
    static func makeView() -> WaveMTKView? {
        guard let device = MTLCreateSystemDefaultDevice() else { return nil }
        let view = WaveMTKView(frame: .zero, device: device)
        view.wantsLayer = true
        view.layer?.isOpaque = false
        if let layer = view.layer as? CAMetalLayer {
            layer.device = device
            layer.framebufferOnly = true
            layer.isOpaque = false
            layer.pixelFormat = .rgba16Float
            WaveDynamicRange.sdr.apply(to: layer)
        }
        return view
    }
    init?(view: WaveMTKView, levelProvider: @escaping @Sendable () -> Float,
          activeProvider: @escaping @Sendable () -> Bool = { true }) {
        guard let device = view.device, let layer = view.layer as? CAMetalLayer,
              let core = WaveDrawingCore(device: device, layer: layer,
                levelProvider: levelProvider, activeProvider: activeProvider) else { return nil }
        self.core = core
        self.frameMetrics = core.frameMetrics
        self.view = view
        view.displayConfigurationChanged = { [weak core] in core?.configure($0) }
        view.publishConfiguration()
        settingsTimer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak view] _ in
            MainActor.assumeIsolated { view?.publishConfiguration() }
        }
    }
    var isPaused: Bool {
        get { core.isPaused }
        set {
            guard !stopped else { return }
            if !newValue {
                view?.publishConfiguration()
                CATransaction.flush()
            }
            core.setPaused(newValue)
        }
    }
    /// 辉光参数（来自 SiriGlassTuning）
    func applyGlow(radius: Double, strength: Double) {
        core.setGlow(radius: Float(radius), strength: Float(strength))
    }
    func arm(with signal:WaveAudioSignal) {
        core.enableAutomaticIdle()
        signal.setWakeHandler { [weak core] in core?.setPaused(false) }
    }
    func auditPixels(width: Int, height: Int, scale: Float, light: Bool, level: Float) -> [SIMD4<Float>]? {
        core.auditPixels(width: width, height: height, scale: scale, light: light, level: level)
    }
    func shutdown() {
        guard !stopped else { return }
        stopped=true
        settingsTimer?.invalidate();settingsTimer=nil
        view?.displayConfigurationChanged=nil
        core.shutdown()
    }
    isolated deinit { settingsTimer?.invalidate();core.shutdown() }
}

/// All model state, GPU encoders and mutable frame buffers have one drawing
/// owner. A short lock also serializes the explicit offscreen acceptance path.
@available(macOS 15.0, *)
private final class WaveDrawingCore: NSObject, CAMetalDisplayLinkDelegate, @unchecked Sendable {
    static let maxHalfPt: Float = 56
    static let envelopeColumns = 96
    let frameMetrics = WaveFrameMetrics()
    private let device: MTLDevice
    private let layer: CAMetalLayer
    private let queue: MTLCommandQueue
    private let pipeline: MTLRenderPipelineState
    private let columnPipeline: MTLComputePipelineState
    private let passDescriptor = MTLRenderPassDescriptor()
    private let model = WaveModel()
    private var columnBuffer: MTLBuffer?
    private var envelope = [Float](repeating: 0, count: 96)
    private let drawLock = NSLock()
    private let stateLock = NSLock()
    private var configuration = WaveDisplayConfiguration()
    private var paused = true
    private var stopped = false
    private var generation = 0
    private var automaticIdle=false
    private var glowRadius: Float = 4
    private var glowStrength: Float = 1
    private var callback: (@Sendable ([Float]) -> Void)?
    private var inactive: (@Sendable () -> Void)?
    private var visibility: (@Sendable (Float) -> Void)?
    private var presence=WavePresenceMotion()
    private var resetPresence=0
    private var appliedPresenceGeneration = -1
    private var loop: WaveDisplayLoop!
    private let levelProvider: @Sendable () -> Float
    private let activeProvider: @Sendable () -> Bool
    private let inFlight = DispatchSemaphore(value: 3)
    private var lastTime: CFTimeInterval?
    private let startTime = CACurrentMediaTime()
    private var smoothedLevel = 0.0
    private var silentSince: CFTimeInterval?
    private var currentFPS = 0
    private var drawingGeneration = -1
    private var wasActive = true
    init?(device: MTLDevice, layer: CAMetalLayer,
          levelProvider: @escaping @Sendable () -> Float,
          activeProvider: @escaping @Sendable () -> Bool) {
        guard let queue = device.makeCommandQueue() else { return nil }
        self.device = device; self.layer=layer; self.queue = queue
        self.levelProvider = levelProvider; self.activeProvider = activeProvider
        do {
            let options = MTLCompileOptions(); options.mathMode = .fast
            let library = try device.makeLibrary(source: waveShaderSource, options: options)
            let descriptor = MTLRenderPipelineDescriptor()
            descriptor.vertexFunction = library.makeFunction(name: "wave_vertex")
            descriptor.fragmentFunction = library.makeFunction(name: "wave_fragment")
            descriptor.colorAttachments[0].pixelFormat = .rgba16Float
            pipeline = try device.makeRenderPipelineState(descriptor: descriptor)
            columnPipeline = try device.makeComputePipelineState(function: library.makeFunction(name: "wave_columns")!)
        } catch { NSLog("SiriGlass Metal 初始化失败: \(error)"); return nil }
        super.init()
        let attachment = passDescriptor.colorAttachments[0]!
        attachment.loadAction = .clear; attachment.storeAction = .store
        attachment.clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        loop = WaveDisplayLoop(layer: layer, delegate: self)
    }
    func enableAutomaticIdle() { stateLock.lock();automaticIdle=true;stateLock.unlock() }
    func setGlow(radius: Float, strength: Float) {
        stateLock.lock(); glowRadius = radius; glowStrength = strength; stateLock.unlock()
    }
    func configure(_ value: WaveDisplayConfiguration) {
        stateLock.lock(); configuration = value; stateLock.unlock()
    }
    var isPaused: Bool { stateLock.lock(); defer { stateLock.unlock() }; return paused }
    func setPaused(_ value: Bool) {
        stateLock.lock()
        guard !stopped,paused != value else { stateLock.unlock();return }
        paused = value; generation += 1
        if value { resetPresence+=1 }
        stateLock.unlock()
        loop.setPaused(value)
        if !value { loop.start() }
    }
    var envelopeCallback: (@Sendable ([Float]) -> Void)? {
        stateLock.lock(); defer { stateLock.unlock() }; return callback
    }
    var inactiveCallback: (@Sendable () -> Void)? {
        stateLock.lock(); defer { stateLock.unlock() }; return inactive
    }
    var visibilityCallback: (@Sendable (Float) -> Void)? {
        stateLock.lock();defer { stateLock.unlock() };return visibility
    }
    func setVisibilityCallback(_ value:(@Sendable (Float)->Void)?) {
        stateLock.lock();if !stopped { visibility=value };stateLock.unlock()
    }
    func setEnvelopeCallback(_ value: (@Sendable ([Float]) -> Void)?) {
        stateLock.lock(); if !stopped { callback = value }; stateLock.unlock()
    }
    func setInactiveCallback(_ value: (@Sendable () -> Void)?) {
        stateLock.lock(); if !stopped { inactive = value }; stateLock.unlock()
    }
    func shutdown() {
        stateLock.lock()
        guard !stopped else { stateLock.unlock();return }
        stopped=true;paused=true;generation += 1;callback=nil;inactive=nil;visibility=nil
        stateLock.unlock()
        loop?.stop()
    }
    deinit { loop?.stop() }
    func metalDisplayLink(_ link: CAMetalDisplayLink, needsUpdate update: CAMetalDisplayLink.Update) {
        stateLock.lock()
        let config = configuration, heldGeneration = generation, stopped = paused
        let onEnvelope = callback, onInactive = inactive,onVisibility=visibility
        let reset=resetPresence
        let glow = (glowRadius, glowStrength)
        stateLock.unlock()
        guard !stopped, inFlight.wait(timeout: .now()) == .success else { return }
        drawLock.lock(); defer { drawLock.unlock() }
        if appliedPresenceGeneration != reset {
            presence=WavePresenceMotion();smoothedLevel=0;appliedPresenceGeneration=reset
        }
        if drawingGeneration != heldGeneration {
            drawingGeneration = heldGeneration; lastTime = nil; wasActive = true
            frameMetrics.resetInterval()
        }
        autoreleasepool {
            render(link: link, drawable: update.drawable, at: update.targetPresentationTimestamp,
                   config: config, glow: glow, generation: heldGeneration, onEnvelope: onEnvelope, onInactive: onInactive,onVisibility:onVisibility)
        }
    }
    private func columns(width: Int) -> MTLBuffer? {
        let length = max(width, 2) * MemoryLayout<SIMD4<Float>>.stride
        if let columnBuffer, columnBuffer.length >= length { return columnBuffer }
        columnBuffer = device.makeBuffer(length: length, options: .storageModePrivate)
        return columnBuffer
    }
    private func render(link: CAMetalDisplayLink, drawable: CAMetalDrawable, at now: CFTimeInterval,
                        config: WaveDisplayConfiguration, glow: (radius: Float, strength: Float),
                        generation heldGeneration: Int,
                        onEnvelope: (@Sendable ([Float]) -> Void)?, onInactive: (@Sendable () -> Void)?,onVisibility:(@Sendable (Float)->Void)?) {
        var submitted = false
        defer { if !submitted { inFlight.signal() } }
        let cpuStart = CACurrentMediaTime()
        let dt = lastTime.map { min(max(now - $0, 0), 0.1) } ?? (1.0 / 60)
        lastTime = now
        let target = Double(levelProvider())
        let tau = target > smoothedLevel ? 0.045 : 0.25
        smoothedLevel += (target - smoothedLevel) * (1 - exp(-dt / tau))
        let shaped = pow(smoothedLevel, 0.8)
        let amplitude = (0.06 + 1.15 * shaped) * (config.reduceMotion ? 0.7 : 1.0)
        let speed = (0.10 + 0.20 * shaped) * (config.reduceMotion ? 0.5 : 1.0)
        model.update(now: now, frames: dt * 60, speed: speed)
        if smoothedLevel < 0.02 { if silentSince == nil { silentSince = now } }
        else { silentSince = nil }
        let want = (silentSince.map { now - $0 > 2 } ?? false) ? 30 : config.maxFPS
        if want != currentFPS {
            currentFPS = want
            let fps = Float(want)
            link.preferredFrameRateRange = CAFrameRateRange(minimum: fps, maximum: fps, preferred: fps)
        }
        let texture = drawable.texture
        guard texture.width >= 2, let buffer = queue.makeCommandBuffer() else { return }
        let active = activeProvider()
        let motion=presence.sample(active:active,at:now,reduceMotion:config.reduceMotion)
        if layer.opacity != motion.opacity {
            CATransaction.begin();CATransaction.setDisableActions(true)
            layer.opacity=motion.opacity
            CATransaction.commit()
        }
        onVisibility?(motion.opacity)
        if motion.isVisible {
            wasActive = true
            let halfH = min(config.height / 2 - 3 * config.zoom, Self.maxHalfPt * config.zoom)
            computeEnvelope(amplitude: Float(amplitude)*motion.amplitude, halfH: halfH)
            onEnvelope?(envelope)
            var uniforms = WaveUniforms(resolution: SIMD2(Float(texture.width), Float(texture.height)),
              amplitude: Float(amplitude)*motion.amplitude, scale: config.scale * config.zoom,
              isLight: config.isDark ? 0 : 1,
              headroom: max(config.headroom, 1), level: Float(smoothedLevel),
              time: Float(now - startTime), counts: model.counts,
              glowRadius: glow.radius, glowStrength: glow.strength)
            guard encode(texture: texture, uniforms: &uniforms, commandBuffer: buffer) else { return }
        } else {
            // The physical window has already gated audio. Only the visual
            // envelope remains, and the whole surface clears after its exit.
            if wasActive { onInactive?(); wasActive = false }
            passDescriptor.colorAttachments[0].texture = texture
            guard let encoder = buffer.makeRenderCommandEncoder(descriptor: passDescriptor) else { return }
            encoder.endEncoding()
        }
        stateLock.lock(); let valid = !paused && generation == heldGeneration; stateLock.unlock()
        guard valid else { return }
        buffer.addCompletedHandler { [inFlight] _ in inFlight.signal() }
        if frameMetrics.presentationMeasurementEnabled {
            drawable.addPresentedHandler { [frameMetrics] presented in
                frameMetrics.recordPresentation(at: presented.presentedTime, submittedAt: cpuStart)
            }
        }
        if PerfStats.enabled {
            PerfStats.shared.frame(start: cpuStart, end: CACurrentMediaTime(), wait: 0,
                level: smoothedLevel, fps: currentFPS, commandBuffer: buffer)
        }
        buffer.present(drawable)
        buffer.commit(); submitted = true
        frameMetrics.record(start: cpuStart, end: CACurrentMediaTime(), cleared: !motion.isVisible)
        stateLock.lock();let canIdle=automaticIdle;stateLock.unlock()
        if canIdle,!motion.isVisible,!active {
            setPaused(true)
            // A press may race the final transparent frame. Never lose its wake.
            if activeProvider() { setPaused(false) }
        }
    }
    private func encode(texture: MTLTexture, uniforms: inout WaveUniforms,
                        commandBuffer: MTLCommandBuffer) -> Bool {
        guard let columns = columns(width: texture.width),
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
        guard width >= 2, height >= 2 else { return nil }
        drawLock.lock(); defer { drawLock.unlock() }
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
    float  glowRadius;     // pt
    float  glowStrength;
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
    float  mid  = u.resolution.y * 0.5;
    float  d    = abs(px.y - mid);                 // 到中线的像素距离

    // 查表：本列半高 + 斜率。斜率取 2×2 像素块左右两列之差 —— 与硬件 dfdx 完全一致，
    // 但不依赖相邻像素，所以下面可以安全地提前返回。
    uint w    = uint(u.resolution.x);
    uint col  = min(uint(in.position.x), w - 1);
    uint base = min(col & ~1u, w - 2);
    float3 hs    = cols[col].xyz;
    float3 slope = cols[base + 1].xyz - cols[base].xyz;

    // 辉光在 6 个衰减半径（默认 24pt）外已低于 1/255：这片区域什么都不画（大多数像素都在这里）
    float glowReach = u.glowRadius * (6.0 + log(max(u.glowStrength, 1.0)));
    float3 reach = hs + (glowReach * u.scale) * sqrt(1.0 + slope * slope) + 2.0 * u.scale;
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
        float glow  = exp(-outside / (u.glowRadius * u.scale)) * exist * (0.24 + 0.20 * u.level) * u.glowStrength;

        float3 col = COLORS[c];
        acc   += col * (cov * core + glow * (1.0 - cov));
    }


    // 中间支撑线（iOS 9 那条两端渐隐的细线）
    float lineFade = smoothstep(0.06, 0.32, in.uv.x) * smoothstep(0.94, 0.68, in.uv.x);
    float line = saturate(1.0 - abs(px.y - mid) / max(0.5 * u.scale, 0.5)) * lineFade;

    float m = max3(acc.r, acc.g, acc.b);

    if (u.isLight < 0.5) {
        // —— 深色：加色 + EDR。超出 1.0 的部分作为白色高光推到 SDR 白之上
        float3 lin  = toLinear(acc);
        float  over = max(m - 1.0, 0.0);
        float  boost = clamp(u.headroom - 1.0, 0.0, 1.5) * 0.85;
        lin += float3(over * boost);
        // alpha 只来自实心波形本体。辉光和支撑线的 alpha = 0，是纯加色的光：
        // 结果 = 光 + 背景，背景永远不会被压暗。之前 alpha 取亮度最大分量时，
        // 深色的蓝/红辉光会变成一层半透明的暗膜盖住后面的文字（黑影的来源）。
        float a = saturate(body) * 0.92;
        lin += float3(line * 0.40);
        return float4(lin, a);                  // 预乘 alpha
    } else {
        // —— 浅色：保色相软裁切，不让重叠区冲成纯白在浅色玻璃上「隐身」
        float3 hue = acc / max(m, 1e-4);
        hue = mix(float3(dot(hue, float3(0.299, 0.587, 0.114))), hue, 1.15);  // 略提饱和
        // 浅色背景上纯加色看不见颜色，辉光需要一点 alpha；但只给本体之外的一半，避免盖住内容
        float a = saturate(body * 0.92 + saturate(m * 1.15) * (1.0 - body) * 0.5);
        float3 lin = toLinear(hue) * a;
        float la = line * 0.18;                // 浅色下线条为淡灰黑（rgb=0）
        a += la * (1.0 - a);
        return float4(lin, a);
    }
}
"""
