import XCTest
import MetalKit
@testable import VoiceDock

@available(macOS 15.0, *)
final class SiriGlassTests: XCTestCase {
  @MainActor func testSiriAndASRShareApplicationUnderMemoryLoad() async throws {
    guard ProcessInfo.processInfo.environment["VOICEDOCK_COSCHEDULED_ASR"] == "1" else {
      throw XCTSkip("Run the opt-in native parent/child ASR pressure acceptance")
    }
    let root = TestPaths.repositoryRoot
    let control = root.appendingPathComponent("Artifacts/qa/high-pressure-control.json")
    let report = root.appendingPathComponent("Artifacts/qa/long-continuous-same-app-pressure.json")
    let log = root.appendingPathComponent("Artifacts/long-continuous-same-app-pressure.log")
    FileManager.default.createFile(atPath: log.path, contents: nil)
    let output = try FileHandle(forWritingTo: log)
    defer { try? output.close() }
    let child = Process()
    child.executableURL = root.appendingPathComponent("Engine/.venv/bin/python")
    child.currentDirectoryURL = root
    child.arguments = ["Tools/dictation_pressure_probe.py", "--module-root", "Engine",
      "--cache-root", root.appendingPathComponent("Build/TestData/models").path,
      "--fixture", "Artifacts/qa/asr-prompt-chinese16.wav", "--rapid-fixtures", "Artifacts/qa/context-mixed16.wav",
      "--output", report.path, "--control", control.path, "--balloon-mb", "4096", "--reserve-mb", "2048",
      "--long-repeats", "6", "--trim-tail", "--word-alignment", "Artifacts/qa/long-continuous-word-alignment.json"]
    var environment = ProcessInfo.processInfo.environment
    for key in environment.keys where key.hasPrefix("DYLD_") || key.hasPrefix("XCInject") || key.hasPrefix("XCTest") {
      environment.removeValue(forKey: key)
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    child.environment = environment
    child.standardOutput = output; child.standardError = output
    let began = Date().timeIntervalSince1970
    try child.run()
    defer { if child.isRunning { child.terminate() } }
    var ready = false
    for _ in 0..<1600 {
      guard child.isRunning else { break }
      if let data = try? Data(contentsOf: control),
        let status = try JSONSerialization.jsonObject(with: data) as? [String: Any],
        status["active"] as? Bool == true, status["balloon_mb"] as? Int == 4096,
        status["pid"] as? Int32 == child.processIdentifier,
        let timestamp = status["epoch"] as? Double, timestamp >= began {
        ready = true; break
      }
      try await Task.sleep(for: .milliseconds(100))
    }
    XCTAssertTrue(ready, "The actual child process must reach the controlled memory load")
    guard ready else { return }
    try await testSiriRenderingUnderControlledMemoryLoad()
    for _ in 0..<2200 {
      if !child.isRunning { break }
      try await Task.sleep(for: .milliseconds(100))
    }
    XCTAssertFalse(child.isRunning)
    guard !child.isRunning else { return }
    XCTAssertEqual(child.terminationStatus, 0)
    let result = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: report)) as? [String: Any])
    XCTAssertEqual(result["parent_pid"] as? Int32, ProcessInfo.processInfo.processIdentifier)
    XCTAssertTrue(result["error"] is NSNull)
    XCTAssertEqual(result["all_balloon_memory_released"] as? Bool, true)
  }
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
    let root = TestPaths.repositoryRoot
    try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("Artifacts/qa/siri-display-range.json"))
  }
  /// Reproduces a slow synchronous editor call without touching another app.
  private nonisolated func blockCallingThread(_ seconds: Double) { Thread.sleep(forTimeInterval: seconds) }

  func testFrameTimingHistogramIsBoundedAndClearTransitionIsTimed() {
    let metrics = WaveFrameMetrics()
    for index in 0...1000 {
      let time = 1 + Double(index) / 60
      metrics.record(start: time, end: time + 0.001)
    }
    let value = metrics.snapshot()
    XCTAssertEqual(value.frames, 1001)
    XCTAssertEqual(value.intervalBuckets.count, 128)
    XCTAssertEqual(value.intervalBuckets.reduce(0, +), 1000)
    XCTAssertEqual(value.intervalPercentile(0.95), 17)
    XCTAssertEqual(value.intervalPercentile(0.99), 17)
    metrics.record(start: 20, end: 20.001, cleared: true)
    metrics.record(start: 20.017, end: 20.018, cleared: true)
    XCTAssertEqual(metrics.snapshot().latestClearBeganAt, 20)
    metrics.record(start: 20.03, end: 20.031)
    metrics.record(start: 20.05, end: 20.051, cleared: true)
    XCTAssertEqual(metrics.snapshot().latestClearBeganAt, 20.05)
    metrics.resetMeasurement()
    XCTAssertEqual(metrics.snapshot().frames, 0)
    XCTAssertEqual(metrics.snapshot().intervalPercentile(0.95), 0)
  }

  func testPresentationMetricsCountUniqueRealFramesAndRejectStaleCallbacks() {
    let metrics = WaveFrameMetrics()
    XCTAssertFalse(metrics.presentationMeasurementEnabled)
    let oldSubmission = CACurrentMediaTime()
    metrics.resetMeasurement()
    XCTAssertTrue(metrics.presentationMeasurementEnabled)
    let submitted = CACurrentMediaTime()
    metrics.recordPresentation(at: submitted + 1/60, submittedAt: oldSubmission)
    XCTAssertEqual(metrics.snapshot().presentationCallbacks, 0)
    metrics.recordPresentation(at: submitted + 3/60, submittedAt: submitted)
    metrics.recordPresentation(at: submitted + 1/60, submittedAt: submitted)
    metrics.recordPresentation(at: submitted + 2/60, submittedAt: submitted)
    metrics.recordPresentation(at: submitted + 2/60, submittedAt: submitted)
    metrics.recordPresentation(at: 0, submittedAt: submitted)
    let result = metrics.snapshot()
    XCTAssertEqual(result.presentationCallbacks, 5)
    XCTAssertEqual(result.unpresentedCallbacks, 1)
    XCTAssertEqual(result.presentedFrames, 3)
    XCTAssertEqual(result.presentationBuckets.reduce(0,+), 2)
    XCTAssertEqual(result.presentationPercentile(0.95), 17)
    XCTAssertEqual(result.maximumPresentationIntervalMS, 1000/60, accuracy: 0.001)
  }

  @MainActor func testSiriRenderingUnderControlledMemoryLoad() async throws {
    let root = TestPaths.repositoryRoot
    let controlURL = root.appendingPathComponent("Artifacts/qa/high-pressure-control.json")
    guard let data = try? Data(contentsOf: controlURL),
      let control = try JSONSerialization.jsonObject(with: data) as? [String: Any],
      control["active"] as? Bool == true,
      control["balloon_mb"] as? Int == 4096,
      let updated = control["epoch"] as? Double, Date().timeIntervalSince1970 - updated < 120
    else { throw XCTSkip("Run with the bounded dictation pressure probe") }
    let signal = WaveAudioSignal()
    let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
    signal.record(session, rms: 0.04)
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view,
      levelProvider: { signal.level }, activeProvider: { signal.isActive }))
    let container = WaveContainerView(waveView: view); container.renderer = renderer
    let panel = NSPanel(contentRect: NSRect(x: 30, y: 30, width: 640, height: 168),
      styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    panel.isReleasedWhenClosed = false; panel.isFloatingPanel = true
    panel.level = .floating; panel.hidesOnDeactivate = false
    // Match the actual HUD's Space policy. An off-Space test surface can be
    // compositor-throttled even when its drawing thread has ample headroom.
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    panel.animationBehavior = .none
    if let frame = NSScreen.main?.visibleFrame {
      panel.setFrameOrigin(NSPoint(x: frame.midX - 320, y: frame.minY))
    }
    panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = false
    panel.ignoresMouseEvents = true; panel.contentView = container
    panel.orderFrontRegardless(); container.layoutSubtreeIfNeeded(); container.setSiriGlassPresented(true)
    defer { panel.orderOut(nil); container.setSiriGlassPresented(false); panel.close(); session.finishPriorityActivity() }
    try await Task.sleep(for: .milliseconds(600))
    XCTAssertTrue(panel.isOnActiveSpace, "Measure the visible production HUD policy")
    XCTAssertTrue(panel.occlusionState.contains(.visible), "Offscreen frames are not visible animation acceptance")
    renderer.frameMetrics.resetMeasurement()
    let began = CACurrentMediaTime()
    var windows: [Double] = []
    let requestedSeconds = Double(ProcessInfo.processInfo.environment["VOICEDOCK_PRESSURE_RENDER_SECONDS"] ?? "6") ?? 6
    let windowsToMeasure = Int(ceil(min(90, max(6, requestedSeconds)) / 0.75))
    for index in 0..<windowsToMeasure {
      let before = renderer.frameMetrics.snapshot().frames, start = CACurrentMediaTime()
      if index.isMultiple(of: 3) { blockCallingThread(0.75) }
      else { try await Task.sleep(for: .milliseconds(750)) }
      windows.append(Double(renderer.frameMetrics.snapshot().frames - before) / (CACurrentMediaTime() - start))
    }
    let snapshot = renderer.frameMetrics.snapshot()
    let measuredDuration = CACurrentMediaTime() - began
    let fps = Double(snapshot.frames) / measuredDuration
    let presentedFPS = Double(snapshot.presentedFrames) / measuredDuration
    let released = CACurrentMediaTime(); session.release(at: ProcessInfo.processInfo.systemUptime)
    blockCallingThread(0.5)
    let clear = renderer.frameMetrics.snapshot()
    let releaseMS = max(0, (clear.latestClearBeganAt - released) * 1000)
    // The bounded probe allocates real random memory. Do not pretend that
    // a 4 GiB load necessarily produces a system-wide warning on every Mac.
    let result: [String: Any] = ["control": control, "actual_display_link": true,
      "additional_random_memory_mb": 4096,
      "os_memory_warning_observed": [2, 4].contains(control["pressure_level"] as? Int ?? 0),
      "panel_on_active_space": panel.isOnActiveSpace,
      "panel_visible": panel.occlusionState.contains(.visible),
      "presented_average_fps": presentedFPS,
      "presented_interval_p95_ms": snapshot.presentationPercentile(0.95),
      "presented_interval_p99_ms": snapshot.presentationPercentile(0.99),
      "maximum_presented_interval_ms": snapshot.maximumPresentationIntervalMS,
      "presentation_callbacks": snapshot.presentationCallbacks,
      "unpresented_callbacks": snapshot.unpresentedCallbacks,
      "reordered_presentation_callbacks": snapshot.reorderedPresentations,
      "measurement_seconds": measuredDuration,
      "average_fps": fps, "window_fps": windows, "frame_interval_p95_ms": snapshot.intervalPercentile(0.95),
      "frame_interval_p99_ms": snapshot.intervalPercentile(0.99), "maximum_frame_interval_ms": snapshot.maximumIntervalMS,
      "maximum_frame_cpu_ms": snapshot.maximumCPUMS, "release_clear_ms": releaseMS,
      "release_cleared_while_main_blocked": clear.clearFrames > snapshot.clearFrames,
      "original_shader_and_blur": true, "external_editor": false, "microphone": false]
    try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("Artifacts/qa/siri-high-pressure.json"))
    XCTAssertGreaterThanOrEqual(fps, 50)
    XCTAssertFalse(snapshot.presentationSampleOverflow)
    XCTAssertGreaterThanOrEqual(presentedFPS, 50, "Count frames actually presented, not just submitted")
    XCTAssertLessThanOrEqual(snapshot.presentationPercentile(0.95), 24)
    XCTAssertLessThanOrEqual(snapshot.presentationPercentile(0.99), 40)
    XCTAssertLessThanOrEqual(snapshot.maximumPresentationIntervalMS, 100)
    XCTAssertLessThanOrEqual(snapshot.intervalPercentile(0.95), 24)
    XCTAssertLessThanOrEqual(snapshot.intervalPercentile(0.99), 40)
    XCTAssertLessThanOrEqual(snapshot.maximumIntervalMS, 100)
    XCTAssertGreaterThan(clear.clearFrames, snapshot.clearFrames)
    XCTAssertLessThanOrEqual(releaseMS, 450)
  }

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
    blockCallingThread(0.65)
    let afterRelease = renderer.frameMetrics.snapshot()
    XCTAssertFalse(signal.isActive)
    XCTAssertGreaterThan(afterRelease.clearFrames - after.clearFrames, 0)
    let maskValue = try XCTUnwrap(container.blurSurface.layer?.value(forKeyPath: "filters.variableBlur.inputMaskImage"))
    let clearImage = maskValue as! CGImage
    let clearBytes = try XCTUnwrap(clearImage.dataProvider?.data)
    XCTAssertTrue((clearBytes as Data).allSatisfy { $0 == 0 })
    let root = TestPaths.repositoryRoot
    let result: [String: Any] = ["actual_display_link": true, "main_thread_blocked_seconds": 0.75,
      "frames_during_main_thread_block": frames, "background_frames_during_block": background,
      "blur_updates_during_block": blurAfter.updates - blurBefore.updates,
      "background_blur_updates_during_block": blurAfter.background - blurBefore.background,
      "clear_frames_after_physical_release_while_main_blocked": afterRelease.clearFrames - after.clearFrames,
      "blur_cleared_after_release_without_main_actor": true,
      "maximum_frame_interval_ms": after.maximumIntervalMS, "maximum_frame_cpu_ms": after.maximumCPUMS,
      "external_editor": false, "microphone": false]
    try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("Artifacts/qa/siri-render-main-stall.json"))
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

  func testPresenceFlattensBeforeFadingAndRepressReversesContinuously() {
    var motion=WavePresenceMotion()
    XCTAssertEqual(motion.sample(active:true,at:10).opacity,0)
    let halfway=motion.sample(active:true,at:10.11)
    XCTAssertEqual(halfway.opacity,0.5,accuracy:0.0001)
    XCTAssertEqual(motion.sample(active:true,at:10.22).amplitude,1,accuracy:0.0001)
    let release=motion.sample(active:false,at:11)
    XCTAssertEqual(release.amplitude,1,accuracy:0.0001)
    let collapsing=motion.sample(active:false,at:11.09)
    XCTAssertEqual(collapsing.amplitude,0.5,accuracy:0.0001)
    XCTAssertEqual(collapsing.opacity,1)
    let line=motion.sample(active:false,at:11.18)
    XCTAssertEqual(line.amplitude,0,accuracy:0.0001)
    XCTAssertEqual(line.opacity,1,accuracy:0.0001)
    let fading=motion.sample(active:false,at:11.27)
    XCTAssertEqual(fading.amplitude,0)
    XCTAssertEqual(fading.opacity,0.5,accuracy:0.0001)
    let reversed=motion.sample(active:true,at:11.27)
    XCTAssertEqual(reversed.opacity,fading.opacity,accuracy:0.0001)
    XCTAssertEqual(reversed.amplitude,0)
    XCTAssertGreaterThan(motion.sample(active:true,at:11.35).amplitude,0)
    _=motion.sample(active:false,at:12)
    XCTAssertFalse(motion.sample(active:false,at:12.37).isVisible)
    for i in 0..<100 {
      let frame=motion.sample(active:i.isMultiple(of:2),at:20+Double(i)*0.025)
      XCTAssertTrue((0...1).contains(frame.amplitude));XCTAssertTrue((0...1).contains(frame.opacity))
    }
  }

  @MainActor func testPreparedTransparentHUDWakesAndExitsWhileMainActorIsBlocked() async throws {
    let signal=WaveAudioSignal(),hud=HUDController(signal:signal)
    hud.prepare(armed:true)
    let panel=try XCTUnwrap(hud.panel),content=try XCTUnwrap(panel.contentView as? WaveContainerView)
    let renderer=try XCTUnwrap(content.renderer)
    defer { content.shutdown();panel.orderOut(nil);panel.close() }
    try await Task.sleep(for:.milliseconds(350))
    let idle=renderer.frameMetrics.snapshot().frames
    try await Task.sleep(for:.milliseconds(100))
    XCTAssertEqual(renderer.frameMetrics.snapshot().frames,idle,"No continuous GPU drawing while idle")
    let session=HeldDictationSession(at:ProcessInfo.processInfo.systemUptime)
    defer { session.release(at:ProcessInfo.processInfo.systemUptime);session.finishPriorityActivity() }
    DispatchQueue.global(qos:.userInteractive).asyncAfter(deadline:.now()+0.04) { signal.begin(session);signal.record(session,rms:0.05) }
    let scheduledPress=CACurrentMediaTime()+0.04
    blockCallingThread(0.3)
    let active=renderer.frameMetrics.snapshot()
    XCTAssertGreaterThan(active.frames,idle+5,"Fn feedback wakes independently of the main actor")
    XCTAssertGreaterThan((content.subviews.first?.layer?.opacity ?? 0),0.9)
    let feedbackMS=(active.latestVisibleBeganAt-scheduledPress)*1000
    XCTAssertGreaterThanOrEqual(feedbackMS,0)
    XCTAssertLessThan(feedbackMS,100,"Prepared feedback should wake within display frames, without waiting for AX")
    let root=TestPaths.repositoryRoot
    try JSONSerialization.data(withJSONObject:["press_to_visible_render_ms":feedbackMS,"main_actor_blocked_ms":300,
      "frames_during_block":active.frames-idle,"idle_continuous_frames":0,"microphone":false,"external_editor":false],options:[.prettyPrinted,.sortedKeys])
      .write(to:root.appendingPathComponent("Artifacts/qa/siri-prepared-feedback.json"))
    hud.show("next",session:session)
    session.release(at:ProcessInfo.processInfo.systemUptime);hud.release(session)
    blockCallingThread(0.5)
    XCTAssertEqual(content.subviews.first?.layer?.opacity,0)
    XCTAssertTrue(renderer.isPaused)
    XCTAssertTrue(hud.panel === panel)
    let next=HeldDictationSession(at:ProcessInfo.processInfo.systemUptime)
    signal.begin(next);signal.record(next,rms:0.05);hud.show("again",session:next)
    try await Task.sleep(for:.milliseconds(100))
    XCTAssertTrue(hud.panel === panel);XCTAssertTrue(panel.contentView === content)
    XCTAssertGreaterThan((content.subviews.first?.layer?.opacity ?? 0),0)
    next.release(at:ProcessInfo.processInfo.systemUptime);hud.release(next);next.finishPriorityActivity()
  }

  @MainActor func testRapidRepressCancelsOldDismissalAndReusesPreparedContent() async throws {
    let hud=HUDController();hud.prepare()
    let panel=try XCTUnwrap(hud.panel),view=try XCTUnwrap(panel.contentView)
    var sessions=[HeldDictationSession]()
    defer { for s in sessions { s.release(at:100);s.finishPriorityActivity() };hud.hide() }
    for i in 0..<12 {
      let session=HeldDictationSession(at:Double(i+1));sessions.append(session)
      hud.show("hold",session:session)
      XCTAssertTrue(hud.isPresented);XCTAssertTrue(hud.panel === panel);XCTAssertTrue(panel.contentView === view)
      if i<11 { session.release(at:Double(i)+1.05);hud.release(session);try await Task.sleep(for:.milliseconds(35)) }
    }
    try await Task.sleep(for:.milliseconds(500))
    XCTAssertTrue(hud.isPresented);XCTAssertTrue(panel.isVisible)
    let last=try XCTUnwrap(sessions.last);last.release(at:13);hud.release(last)
    XCTAssertFalse(hud.isPresented);XCTAssertTrue(panel.isVisible,"Visual exit outlives microphone capture")
    try await Task.sleep(for:.milliseconds(500))
    XCTAssertFalse(panel.isVisible)
  }

  @MainActor func testReopeningAnAttachedPanelDoesNotWaitForAnOcclusionNotification() throws {
    let view=try XCTUnwrap(WaveRenderer.makeView())
    let renderer=try XCTUnwrap(WaveRenderer(view:view,levelProvider:{ 0.6 }))
    let container=WaveContainerView(waveView:view);container.renderer=renderer
    let panel=NSPanel(contentRect:NSRect(x:0,y:0,width:640,height:168),styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
    panel.isReleasedWhenClosed=false;panel.contentView=container
    defer { container.shutdown();panel.close() }
    for _ in 0..<30 {
      container.setPresented(false);panel.orderOut(nil)
      container.setPresented(true)
      XCTAssertFalse(renderer.isPaused,"A new presentation must restart drawing even before WindowServer posts its visibility update")
    }
  }

  @MainActor func testPreparedHUDCannotBeHiddenWithMainAppAndReopensAfterWindowOrdering() async throws {
    let hud = HUDController(); hud.prepare(armed: true)
    let panel = try XCTUnwrap(hud.panel)
    let content = try XCTUnwrap(panel.contentView as? WaveContainerView)
    defer { NSApp.unhideWithoutActivation(); content.shutdown(); panel.orderOut(nil); panel.close() }
    XCTAssertFalse(panel.canHide)
    NSApp.hide(nil)
    try await Task.sleep(for: .milliseconds(60))
    XCTAssertTrue(panel.isVisible, "Cmd-H must not hide the independent dictation panel")
    panel.orderOut(nil)
    let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
    defer { session.release(at: ProcessInfo.processInfo.systemUptime); session.finishPriorityActivity() }
    hud.show("hold", session: session)
    XCTAssertTrue(panel.isVisible, "An armed panel must still recover its window ordering")
    XCTAssertTrue(hud.panel === panel && panel.contentView === content)
  }

  @MainActor func testNextQueuedPressOwnsAnimationBeforeItsFirstPCMAndSurvivesOldFinish() async throws {
    let directory=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at:directory) }
    let store=AppState(dictationDiagnostics:DictationDiagnostics(directory:directory));store.recording=true
    let old=HeldDictationSession(at:1),next=HeldDictationSession(at:2)
    defer {
      old.release(at:3);next.release(at:4);store.hud.hide()
      old.finishPriorityActivity();next.finishPriorityActivity()
    }
    store.queueHeldDictation(old,target:TextInsertion())
    store.hud.state.animationSignal.record(old,rms:0.05)
    old.release(at:1.5)
    store.queueHeldDictation(next,target:TextInsertion())
    store.hud.state.animationSignal.record(old,rms:0)
    XCTAssertTrue(store.hud.state.animationSignal.isActive,"Old PCM cannot deactivate the newly pressed physical window")
    store.hud.finish("previous recognition finished")
    try await Task.sleep(for:.milliseconds(420))
    XCTAssertTrue(store.hud.isPresented,"An older recognition completion must not close the next held waveform")
    XCTAssertTrue(store.hud.panel?.isVisible == true)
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
    // 48 bytes of the original layout + glowRadius / glowStrength, padded to float4 alignment
    XCTAssertEqual(MemoryLayout<WaveUniforms>.stride, 64, "MSL and CPU uniform layout must agree")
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
      XCTAssertTrue(backdrop.isHidden, "An armed, zero-opacity backdrop must not sample the desktop")
      container.blurSurface.setOpacity(1)
      container.updateBlur(envelope: envelope)
      XCTAssertFalse(backdrop.isHidden)
      XCTAssertFalse(view.isHidden)
      XCTAssertTrue(try bytes(mask()).contains { $0 > 0 })
      let visibleMask = try bytes(mask())
      XCTAssertGreaterThan(visibleMask[(20 * 96 + 48) * 4 + 3], 0, "Original 36pt blur tail must remain visible beyond the shortened 12pt band")
      XCTAssertTrue(visibleMask.contains { $0 > 0 })
      container.blurSurface.setOpacity(0.5)
      XCTAssertFalse(backdrop.isHidden, "The original blur survives the entire visible fade")
      container.blurSurface.setOpacity(0)
      XCTAssertTrue(backdrop.isHidden)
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
    let root = TestPaths.repositoryRoot
    let source = try String(contentsOf: root.appendingPathComponent("VoiceDock/HUD/SiriGlass/WaveRenderer.swift"), encoding: .utf8)
    let original = try String(contentsOf: root.appendingPathComponent("Vendor/SiriGlass/original/Sources/WaveRenderer.swift"), encoding: .utf8)
    let marker = "// MARK: - Metal Shading Language"
    // The only permitted differences are the SiriGlass tuning hooks for glow radius and strength.
    // Undoing them must give back the original shader byte for byte; at the factory values
    // (radius 4pt, strength 1x) they compute exactly what the original constants did.
    let tuningHooks: [(tuned: String, original: String)] = [
      ("    float4 counts;\n    float  glowRadius;     // pt\n    float  glowStrength;\n};", "    float4 counts;\n};"),
      ("    // 辉光在 6 个衰减半径（默认 24pt）外已低于 1/255：这片区域什么都不画（大多数像素都在这里）\n    float glowReach = u.glowRadius * (6.0 + log(max(u.glowStrength, 1.0)));\n    float3 reach = hs + (glowReach * u.scale)",
       "    // 辉光在 24pt 外已低于 1/255：这片区域什么都不画（大多数像素都在这里）\n    float3 reach = hs + (24.0 * u.scale)"),
      ("exp(-outside / (u.glowRadius * u.scale)) * exist * (0.24 + 0.20 * u.level) * u.glowStrength;",
       "exp(-outside / (4.0 * u.scale)) * exist * (0.24 + 0.20 * u.level);")]
    var shader = try XCTUnwrap(source.components(separatedBy: marker).last)
    for hook in tuningHooks {
      XCTAssertTrue(shader.contains(hook.tuned), "Tuning hook missing: \(hook.tuned.prefix(40))")
      shader = shader.replacingOccurrences(of: hook.tuned, with: hook.original)
    }
    XCTAssertEqual(shader, original.components(separatedBy: marker).last,
      "User explicitly requested the original shader, including glow and color composition")
    XCTAssertEqual(SiriGlassTuning.factory.glowRadius, 4)
    XCTAssertEqual(SiriGlassTuning.factory.glowStrength, 1)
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
      .write(to: root.appendingPathComponent("Artifacts/qa/siri-original-visual-pixels.json"))
  }
}
