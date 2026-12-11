// The user-supplied SiriGlass visual is retained in full; only ownership and
// scheduling are adapted for native Fn dictation and Swift 6.
import AppKit
import MetalKit
import SwiftUI

@available(macOS 15.0, *)
struct MetalWaveView: NSViewRepresentable {
    let levelProvider: @Sendable () -> Float
    var activeProvider: @Sendable () -> Bool = { true }
    final class Coordinator { var renderer: WaveRenderer? }
    func makeCoordinator() -> Coordinator { Coordinator() }
    func makeNSView(context: Context) -> NSView {
        guard let view = WaveRenderer.makeView(),
              let renderer = WaveRenderer(view: view, levelProvider: levelProvider,
                activeProvider: activeProvider) else {
            return NSHostingView(rootView: SiriWaveIOS9(level: Double(levelProvider()) / 24,
                active: true, failed: false))
        }
        let container = WaveContainerView(waveView: view)
        context.coordinator.renderer = renderer
        container.renderer = renderer
        return container
    }
    func updateNSView(_ nsView: NSView, context: Context) {}
    static func dismantleNSView(_ nsView:NSView,coordinator:Coordinator) {
        (nsView as? WaveContainerView)?.shutdown()
        coordinator.renderer?.shutdown()
        coordinator.renderer=nil
    }
}

@available(macOS 15.0, *)
final class WaveContainerView: NSView {
    let blurSurface = WaveBlurSurface()
    private let waveView: NSView
    private var presentationActive = false
    private var destroyed = false
    private var occlusionObserver: NSObjectProtocol?
    private var tuningObserver: NSObjectProtocol?
    private(set) var tuning = SiriGlassTuning.factory
    isolated deinit {
        if let occlusionObserver { NotificationCenter.default.removeObserver(occlusionObserver) }
        if let tuningObserver { NotificationCenter.default.removeObserver(tuningObserver) }
    }
    /// HUD 跟随「SiriGlass 光效调试」里提交的全局参数；调试窗口关掉它，自己喂草稿。
    var followsCommittedTuning = true {
        didSet { if followsCommittedTuning != oldValue { observeCommittedTuning() } }
    }
    /// 换上一套参数：模糊蒙版下一帧重建，辉光下一帧生效
    func applyTuning(_ value: SiriGlassTuning, zoom: Double = 1) {
        tuning = value
        (waveView as? WaveMTKView)?.zoom = CGFloat(zoom)
        blurSurface.apply(value, zoom: zoom)
        renderer?.applyGlow(radius: value.glowRadius, strength: value.glowStrength)
    }
    private func observeCommittedTuning() {
        if let tuningObserver { NotificationCenter.default.removeObserver(tuningObserver) }
        tuningObserver = nil
        guard followsCommittedTuning else { return }
        applyTuning(SiriGlassTuningStore.shared.committed)
        tuningObserver = NotificationCenter.default.addObserver(
            forName: SiriGlassTuningStore.didChange, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.followsCommittedTuning else { return }
                self.applyTuning(SiriGlassTuningStore.shared.committed)
            }
        }
    }
    var renderer: WaveRenderer? {
        didSet {
            let blur = blurSurface
            renderer?.onEnvelope = { envelope in blur.updateBlur(envelope: envelope) }
            renderer?.onInactive = { blur.clear() }
            renderer?.onVisibility = { opacity in blur.setOpacity(opacity) }
            renderer?.isPaused = !presentationActive || window == nil
            renderer?.applyGlow(radius: tuning.glowRadius, strength: tuning.glowStrength)
        }
    }
    init(waveView: NSView) {
        self.waveView = waveView
        super.init(frame: .zero)
        wantsLayer = true
        layer?.isOpaque = false; layer?.backgroundColor = NSColor.clear.cgColor
        layer?.shadowOpacity = 0
        if let backdrop = blurSurface.layer { layer?.addSublayer(backdrop) }
        waveView.isHidden = true
        addSubview(waveView)
        observeCommittedTuning()
    }
    required init?(coder: NSCoder) { fatalError() }
    override var mouseDownCanMoveWindow: Bool { true }
    override func layout() {
        super.layout()
        if waveView.frame != bounds { waveView.frame = bounds }
        (waveView as? WaveMTKView)?.publishConfiguration()
        blurSurface.layout(bounds)
    }
    func shutdown() {
        guard !destroyed else { return }
        setPresented(false)
        destroyed=true
        renderer?.shutdown();renderer=nil
        if let occlusionObserver { NotificationCenter.default.removeObserver(occlusionObserver) }
        occlusionObserver=nil
        if let tuningObserver { NotificationCenter.default.removeObserver(tuningObserver) }
        tuningObserver=nil
    }
    func setPresented(_ visible: Bool) {
        guard !destroyed else { return }
        presentationActive = visible
        renderer?.isPaused = !visible || window == nil
        CATransaction.begin(); CATransaction.setDisableActions(true)
        waveView.isHidden = !visible
        if !visible { waveView.layer?.opacity=0 }
        blurSurface.setPresented(visible)
        CATransaction.commit()
    }
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if let occlusionObserver { NotificationCenter.default.removeObserver(occlusionObserver) }
        occlusionObserver = nil
        guard !destroyed, let window else {
            // Detaching does not always post a window occlusion notification.
            // Stop asking the detached surface for drawables before AppKit releases it.
            renderer?.isPaused=true
            waveView.isHidden=true
            blurSurface.setPresented(false)
            return
        }
        setPresented(presentationActive)
        let update: @MainActor @Sendable () -> Void = { [weak self, weak window] in
            guard let self, window != nil else { return }
            self.renderer?.isPaused = !self.presentationActive || self.window == nil
        }
        occlusionObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.didChangeOcclusionStateNotification, object: window, queue: .main
        ) { _ in MainActor.assumeIsolated { update() } }
        update()
    }
    func updateBlur(envelope: [Float]) { blurSurface.updateBlur(envelope: envelope) }
}

extension NSView {
    @MainActor func setSiriGlassPresented(_ visible: Bool) {
        if #available(macOS 15.0, *), let wave = self as? WaveContainerView { wave.setPresented(visible) }
        for child in subviews { child.setSiriGlassPresented(visible) }
    }
}
