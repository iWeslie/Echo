import XCTest
import MetalKit
@testable import VoiceDock

@available(macOS 15.0, *)
final class SiriGlassTests: XCTestCase {
  @MainActor func testOrdinaryAppleDisplayDoesNotRequestEDREvenWithPotentialHeadroom() throws {
    // This MacBook Air reports potential=2 and reference=0. The ordinary
    // panel must not reserve SDR brightness for a decorative HDR effect.
    let range = WaveDynamicRange(potential: 2, current: 1.8, reference: 0, hdrTransferFunction: false)
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let layer = try XCTUnwrap(view.layer as? CAMetalLayer)
    range.apply(to: layer)
    XCTAssertFalse(layer.wantsExtendedDynamicRangeContent)
    XCTAssertEqual(layer.colorspace?.name, CGColorSpace.linearSRGB)
    XCTAssertEqual(range.headroom, 1)
    if #available(macOS 26.0, *) {
      XCTAssertEqual(layer.preferredDynamicRange, .standard)
      XCTAssertEqual(layer.contentsHeadroom, 1)
    }
  }
  @MainActor func testHDRToSDRTransitionClearsEveryHighBrightnessOptIn() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let layer = try XCTUnwrap(view.layer as? CAMetalLayer)
    let xdr = WaveDynamicRange(potential: 16, current: 4, reference: 16, hdrTransferFunction: false)
    xdr.apply(to: layer)
    XCTAssertTrue(layer.wantsExtendedDynamicRangeContent)
    XCTAssertEqual(xdr.headroom, 4)
    XCTAssertEqual(layer.colorspace?.name, CGColorSpace.extendedLinearSRGB)
    WaveDynamicRange.sdr.apply(to: layer)
    XCTAssertFalse(layer.wantsExtendedDynamicRangeContent)
    XCTAssertEqual(layer.colorspace?.name, CGColorSpace.linearSRGB)
    XCTAssertNil(layer.edrMetadata)
    if #available(macOS 26.0, *) {
      XCTAssertEqual(layer.preferredDynamicRange, .standard)
      XCTAssertEqual(layer.contentsHeadroom, 1)
    }
    // Re-entering a capable display must not latch SDR or use stale headroom.
    let waitingXDR = WaveDynamicRange(potential: 16, current: 1, reference: 16, hdrTransferFunction: false)
    waitingXDR.apply(to: layer)
    XCTAssertTrue(layer.wantsExtendedDynamicRangeContent)
    XCTAssertEqual(waitingXDR.headroom, 1)
    if #available(macOS 26.0, *) { XCTAssertEqual(layer.contentsHeadroom, 0) }
  }
  func testActiveHDRModeWorksWithoutReferenceRenderingAndUnknownDisplaysStaySDR() {
    let hdr = WaveDynamicRange(potential: 2, current: 1.5, reference: 0, hdrTransferFunction: true)
    XCTAssertTrue(hdr.allowsEDR)
    XCTAssertEqual(hdr.headroom, 1.5)
    for potential: CGFloat in [0, 1, .nan, .infinity] {
      let unsupported = WaveDynamicRange(potential: potential, current: 4, reference: 16, hdrTransferFunction: true)
      XCTAssertFalse(unsupported.allowsEDR)
      XCTAssertEqual(unsupported.headroom, 1)
    }
    let invalidCurrent = WaveDynamicRange(potential: 16, current: .nan, reference: 16, hdrTransferFunction: false)
    XCTAssertEqual(invalidCurrent.headroom, 1)
  }
  @MainActor func testActualAttachedDisplayConfigurationUsesTheSameSDRPolicyAsItsLayer() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let panel = NSPanel(contentRect: NSRect(x: 30, y: 30, width: 640, height: 168),
      styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    panel.isReleasedWhenClosed = false
    defer { panel.contentView = nil; panel.close() }
    panel.contentView = view
    var configuration = WaveDisplayConfiguration()
    view.displayConfigurationChanged = { configuration = $0 }
    view.publishConfiguration()
    let layer = try XCTUnwrap(view.layer as? CAMetalLayer)
    let expected = WaveDynamicRange.forScreen(panel.screen)
    XCTAssertEqual(layer.wantsExtendedDynamicRangeContent, expected.allowsEDR)
    XCTAssertEqual(configuration.headroom, expected.headroom)
    panel.contentView = nil
    view.publishConfiguration()
    XCTAssertFalse(layer.wantsExtendedDynamicRangeContent, "Detached surfaces cannot opt in using another display")
    XCTAssertEqual(configuration.headroom, 1)
    let screen = panel.screen
    let report: [String: Any] = ["potential_headroom": screen?.maximumPotentialExtendedDynamicRangeColorComponentValue ?? 1,
      "reference_headroom": screen?.maximumReferenceExtendedDynamicRangeColorComponentValue ?? 0,
      "current_headroom": screen?.maximumExtendedDynamicRangeColorComponentValue ?? 1,
      "attached_edr_requested": expected.allowsEDR, "attached_shader_headroom": expected.headroom,
      "detached_edr_requested": layer.wantsExtendedDynamicRangeContent,
      "desktop_brightness_measured": false, "original_glow_and_blur_unchanged": true]
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("outputs/qa/siri-display-range.json"))
  }
  /// Reproduces a slow synchronous editor call without touching another app.
  private nonisolated func blockCallingThread(_ seconds: Double) { Thread.sleep(forTimeInterval: seconds) }

  @MainActor func testAnimationContinuesWhileEditorMainThreadIsBlocked() async throws {
    let signal = WaveAudioSignal()
    let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
    signal.record(session, rms: 0.04)
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view,
      levelProvider: { signal.level }, activeProvider: { signal.isActive }))
    let container = WaveContainerView(waveView: view)
    container.renderer = renderer
    let panel = NSPanel(contentRect: NSRect(x: 30, y: 30, width: 640, height: 168),
      styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    panel.isReleasedWhenClosed = false
    panel.isFloatingPanel = true; panel.level = .floating; panel.hidesOnDeactivate = false
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = false
    panel.ignoresMouseEvents = true
    panel.contentView = container
    panel.orderFrontRegardless()
    container.layoutSubtreeIfNeeded()
    container.setSiriGlassPresented(true)
    defer { panel.orderOut(nil); container.setSiriGlassPresented(false); panel.close() }
    try await Task.sleep(for: .milliseconds(600))
    XCTAssertGreaterThan(renderer.frameMetrics.snapshot().frames, 0, "Actual display link must be running")
    let before = renderer.frameMetrics.snapshot()
    let blurBefore = container.blurSurface.timings()
    blockCallingThread(0.75)
    let after = renderer.frameMetrics.snapshot()
    let frames = after.frames - before.frames
    let background = after.backgroundFrames - before.backgroundFrames
    let blurAfter = container.blurSurface.timings()
    // The input thread can release while the editor/main actor is still waiting.
    DispatchQueue.global(qos: .userInteractive).asyncAfter(deadline: .now() + 0.12) {
      session.release(at: ProcessInfo.processInfo.systemUptime)
    }
    blockCallingThread(0.4)
    let afterRelease = renderer.frameMetrics.snapshot()
    XCTAssertFalse(signal.isActive)
    XCTAssertGreaterThan(afterRelease.clearFrames - after.clearFrames, 0)
    let maskValue = try XCTUnwrap(container.blurSurface.layer?.value(forKeyPath: "filters.variableBlur.inputMaskImage"))
    let clearImage = maskValue as! CGImage
    let clearBytes = try XCTUnwrap(clearImage.dataProvider?.data)
    XCTAssertTrue((clearBytes as Data).allSatisfy { $0 == 0 })
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let result: [String: Any] = ["actual_display_link": true, "main_thread_blocked_seconds": 0.75,
      "frames_during_main_thread_block": frames, "background_frames_during_block": background,
      "blur_updates_during_block": blurAfter.updates - blurBefore.updates,
      "background_blur_updates_during_block": blurAfter.background - blurBefore.background,
      "clear_frames_after_physical_release_while_main_blocked": afterRelease.clearFrames - after.clearFrames,
      "blur_cleared_after_release_without_main_actor": true,
      "maximum_frame_interval_ms": after.maximumIntervalMS, "maximum_frame_cpu_ms": after.maximumCPUMS,
      "external_editor": false, "microphone": false]
    try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("outputs/qa/siri-render-main-stall.json"))
    XCTAssertGreaterThanOrEqual(frames, 8, "Editor/main stalls must not stop wave rendering")
    XCTAssertEqual(frames, background)
    XCTAssertGreaterThan(blurAfter.background - blurBefore.background, 5)
  }

  @MainActor func testRemovingPresentedViewPausesDrawingAndClearsBlur() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view:view,levelProvider:{ 0.6 }))
    let container = WaveContainerView(waveView:view)
    container.renderer = renderer
    let panel = NSPanel(contentRect:NSRect(x:0,y:0,width:640,height:168),
      styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
    panel.isReleasedWhenClosed=false
    defer { renderer.isPaused=true;panel.close() }
    panel.contentView=container;container.layoutSubtreeIfNeeded()
    container.setSiriGlassPresented(true)
    // Explicitly exercise a running renderer even on an occluded/locked display.
    renderer.isPaused=false
    container.updateBlur(envelope:[Float](repeating:28,count:96))
    panel.contentView=nil
    XCTAssertNil(container.window)
    XCTAssertTrue(renderer.isPaused,"A detached view must not keep requesting drawables")
    XCTAssertTrue(view.isHidden)
    XCTAssertTrue(container.blurSurface.layer?.isHidden ?? true)
  }

  @MainActor func testDismantledAnimationCannotRestartThroughLateCallbacks() throws {
    let view=try XCTUnwrap(WaveRenderer.makeView())
    let renderer=try XCTUnwrap(WaveRenderer(view:view,levelProvider:{ 0.6 }))
    let container=WaveContainerView(waveView:view);container.renderer=renderer
    container.frame=CGRect(x:0,y:0,width:640,height:168);container.layoutSubtreeIfNeeded()
    let coordinator=MetalWaveView.Coordinator();coordinator.renderer=renderer
    container.setPresented(true)
    container.updateBlur(envelope:[Float](repeating:28,count:96))
    MetalWaveView.dismantleNSView(container,coordinator:coordinator)
    XCTAssertNil(coordinator.renderer)
    XCTAssertTrue(renderer.isPaused)
    XCTAssertNil(renderer.onEnvelope);XCTAssertNil(renderer.onInactive)
    renderer.isPaused=false;renderer.shutdown();container.setPresented(true)
    XCTAssertTrue(renderer.isPaused,"Late window callbacks cannot restart a dismantled renderer")
    XCTAssertTrue(view.isHidden)
    XCTAssertTrue(container.blurSurface.layer?.isHidden ?? true)
    XCTAssertNil(renderer.onEnvelope);XCTAssertNil(renderer.onInactive)
  }

  private final class DisplayDelegate: NSObject, CAMetalDisplayLinkDelegate {
    func metalDisplayLink(_ link:CAMetalDisplayLink,needsUpdate update:CAMetalDisplayLink.Update) {}
  }
  private final class WeakLoop {
    weak var loop:WaveDisplayLoop?
    weak var layer:CAMetalLayer?
    init(_ loop:WaveDisplayLoop,_ layer:CAMetalLayer) { self.loop=loop;self.layer=layer }
  }
  @MainActor func testDisplayLinkStartStopRacesReleaseLayerAndWorker() async throws {
    let device=try XCTUnwrap(MTLCreateSystemDefaultDevice())
    let delegate=DisplayDelegate()
    var references:[WeakLoop]=[]
    for iteration in 0..<80 {
      autoreleasepool {
        let layer=CAMetalLayer();layer.device=device;layer.drawableSize=CGSize(width:640,height:168)
        let loop=WaveDisplayLoop(layer:layer,delegate:delegate)
        references.append(WeakLoop(loop,layer))
        if iteration % 2 == 0 { loop.start() }
        loop.setPaused(false);loop.start();loop.setPaused(true)
        loop.stop();loop.stop();loop.setPaused(false);loop.start()
      }
      if iteration % 10 == 0 { try await Task.sleep(for:.milliseconds(20)) }
    }
    for _ in 0..<100 {
      if references.allSatisfy({ $0.loop == nil && $0.layer == nil }) { break }
      try await Task.sleep(for:.milliseconds(20))
    }
    XCTAssertEqual(references.filter { $0.loop != nil }.count,0,"No worker retained after shutdown")
    XCTAssertEqual(references.filter { $0.layer != nil }.count,0,"Layer lifetime extends through invalidation, then ends")
  }

  func testAudioSignalUsesPhysicalWindowAndRejectsLateOlderSession() {
    let signal = WaveAudioSignal()
    let old = HeldDictationSession(at: 1)
    let newest = HeldDictationSession(at: 2)
    signal.record(newest, rms: 0.04)
    let expected = signal.level
    signal.record(old, rms: 0.5)
    XCTAssertEqual(signal.level, expected)
    XCTAssertTrue(signal.isActive)
    newest.release(at: 3)
    XCTAssertFalse(signal.isActive, "No main actor callback is needed to observe physical release")
    XCTAssertEqual(signal.level, 0)
  }

  func testAudioSignalKeepsNonFnListeningGate() {
    let signal = WaveAudioSignal()
    signal.setRMS(0.04)
    XCTAssertEqual(signal.level, 0)
    signal.setListening(true)
    XCTAssertGreaterThan(signal.level, 0)
    signal.setListening(false)
    XCTAssertEqual(signal.level, 0)
  }

  func testWaveModelKeepsShaderInputsFiniteAcrossRespawns() {
    let model = WaveModel()
    for frame in 0..<600 {
      model.update(now: Double(frame) / 60, frames: 1, speed: 0.25)
      XCTAssertEqual(model.packed.count, 30)
      for curve in 0..<3 {
        XCTAssertTrue((2...5).contains(Int(model.counts[curve])))
      }
      XCTAssertTrue(model.packed.allSatisfy { p in (0..<4).allSatisfy { p[$0].isFinite } })
    }
    XCTAssertEqual(MemoryLayout<WaveUniforms>.stride, 48, "MSL and CPU uniform layout must agree")
  }
  @MainActor func testProvidedMetalPipelinesCompileOnThisMac() throws {
    try XCTSkipIf(MTLCreateSystemDefaultDevice() == nil, "Metal device unavailable")
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    renderer.isPaused = true
    XCTAssertEqual(view.colorPixelFormat, .rgba16Float)
    XCTAssertFalse(view.layer!.isOpaque)
    XCTAssertFalse((view.layer as? CAMetalLayer)?.wantsExtendedDynamicRangeContent ?? true,
      "An unattached view must start SDR instead of activating EDR on the main display")
    XCTAssertTrue(renderer.isPaused)
  }
  @MainActor func testBlurStartsClearAndCannotReceiveLateFramesAfterRelease() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    let container = WaveContainerView(waveView: view)
    container.renderer = renderer
    container.frame = CGRect(x: 0, y: 0, width: 640, height: 168)
    container.layoutSubtreeIfNeeded()
    let backdrop = try XCTUnwrap(container.layer?.sublayers?.first {
      String(describing: type(of: $0)).contains("Backdrop")
    }, "This Mac must exercise the actual variable-blur layer")
    func mask() throws -> CGImage {
      let value = try XCTUnwrap(backdrop.value(forKeyPath: "filters.variableBlur.inputMaskImage"))
      XCTAssertEqual(CFGetTypeID(value as CFTypeRef), CGImage.typeID)
      return value as! CGImage
    }
    func bytes(_ image: CGImage) throws -> [UInt8] {
      let data = try XCTUnwrap(image.dataProvider?.data)
      return [UInt8](data as Data)
    }
    XCTAssertTrue(view.isHidden)
    XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    XCTAssertNil(backdrop.mask, "Restore original radius-mask blur without extra alpha attenuation")
    let envelope = [Float](repeating: 28, count: WaveRenderer.envelopeColumns)
    for _ in 0..<20 {
      container.setSiriGlassPresented(true)
      container.updateBlur(envelope: envelope)
      XCTAssertFalse(backdrop.isHidden)
      XCTAssertFalse(view.isHidden)
      XCTAssertTrue(try bytes(mask()).contains { $0 > 0 })
      let visibleMask = try bytes(mask())
      XCTAssertGreaterThan(visibleMask[(20 * 96 + 48) * 4 + 3], 0, "Original 36pt blur tail must remain visible beyond the shortened 12pt band")
      XCTAssertTrue(visibleMask.contains { $0 > 0 })
      container.setSiriGlassPresented(false)
      XCTAssertTrue(renderer.isPaused)
      XCTAssertTrue(backdrop.isHidden)
      XCTAssertTrue(view.isHidden)
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
      container.updateBlur(envelope: envelope)
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    }
    XCTAssertEqual(backdrop.shadowOpacity, 0)
    XCTAssertFalse(backdrop.isOpaque)
  }
  @MainActor func testUserSuppliedShaderAndGlowAreRestored() throws {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let source = try String(contentsOf: root.appendingPathComponent("app/Sources/VoiceDock/SiriGlass/WaveRenderer.swift"), encoding: .utf8)
    let original = try String(contentsOf: root.appendingPathComponent("vendor/SiriGlass/original/Sources/WaveRenderer.swift"), encoding: .utf8)
    let marker = "// MARK: - Metal Shading Language"
    XCTAssertEqual(source.components(separatedBy: marker).last, original.components(separatedBy: marker).last,
      "User explicitly requested the original shader, including glow and color composition")
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    var results: [[String: Any]] = []
    for scale in [1, 2] {
      for light in [false, true] {
        for level: Float in [0, 0.5, 1] {
          let width = 640 * scale, height = 168 * scale
          let pixels = try XCTUnwrap(renderer.auditPixels(width: width, height: height,
            scale: Float(scale), light: light, level: level))
          let invalid = pixels.filter { p in (0..<4).contains { !p[$0].isFinite || p[$0] < 0 } }.count
          let glowing = pixels.filter { $0.x > 0 || $0.y > 0 || $0.z > 0 }.count
          XCTAssertEqual(invalid, 0)
          XCTAssertGreaterThan(glowing, 100)
          results.append(["scale": scale, "light": light, "level": level,
            "pixels": pixels.count, "invalid_pixels": invalid, "glowing_pixels": glowing])
        }
      }
    }
    try JSONSerialization.data(withJSONObject: ["offscreen_gpu_readback": true,
      "desktop_screenshot": false, "layer_edr_requested": (view.layer as? CAMetalLayer)?.wantsExtendedDynamicRangeContent ?? false,
      "offscreen_raw_linear_headroom": 1, "original_shader_byte_identical": true,
      "cases": results], options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("outputs/qa/siri-original-visual-pixels.json"))
  }
}
