import AVFoundation
import Carbon
import Foundation

/// One physical press owns both boundaries and its PCM. Later presses cannot
/// change this window, even if the UI is still busy with an earlier editor call.
final class HeldDictationSession: @unchecked Sendable {
  let id = UUID()
  let began: Double
  let caretGeneration = DictationCaretInteractions.shared.generation
  let window = HeldAudioWindow()
  let audio = BufferedDictationAudio()
  private let lock = NSLock()
  private var startTime = 0.0
  private var issue: String?
  private var cancelled = false
  private var priorityActivity: NSObjectProtocol?
  private var sourceBuffers = 0
  private var sourcePeak = 0.0
  private var zeroFrames = 0
  private var recoveryRequested = false
  private var restarts = 0
  private var pcmStalls = 0
  private var inputDevice: UInt32 = 0
  private var errorCode = 0
  init(at seconds: Double) {
    began = seconds
    window.press(at: seconds)
    // This also covers queued audio and final editor acknowledgment after
    // release. Allow normal system sleep; never hold an assertion while idle.
    priorityActivity = ProcessInfo.processInfo.beginActivity(
      options: [.userInitiatedAllowingIdleSystemSleep, .latencyCritical],
      reason: "Realtime dictation and SiriGlass feedback")
  }
  deinit { finishPriorityActivity() }
  func finishPriorityActivity() {
    lock.lock(); let activity = priorityActivity; priorityActivity = nil; lock.unlock()
    if let activity { ProcessInfo.processInfo.endActivity(activity) }
  }
  var realtimePriorityActive: Bool { lock.lock(); defer { lock.unlock() }; return priorityActivity != nil }
  func release(at seconds: Double, cancel: Bool = false) {
    window.release(at: seconds)
    lock.lock(); cancelled = cancelled || cancel; lock.unlock()
  }
  func didStart(at seconds: Double) {
    lock.lock(); defer { lock.unlock() }
    if startTime == 0 { startTime = seconds }
  }
  func fail(_ reason: String, errorCode: Int = 0) {
    lock.lock(); issue = reason; self.errorCode = errorCode; lock.unlock()
  }
  var captureStarted: Double { lock.lock(); defer { lock.unlock() }; return startTime }
  var failure: String? { lock.lock(); defer { lock.unlock() }; return issue }
  var isCancelled: Bool { lock.lock(); defer { lock.unlock() }; return cancelled }
  func observedSource(_ buffer: AVAudioPCMBuffer, device: UInt32) {
    guard window.isHeld else { return }
    var peak = 0.0
    if buffer.format.commonFormat == .pcmFormatFloat32 {
      for channel in UnsafeMutableAudioBufferListPointer(buffer.mutableAudioBufferList) {
        guard let data = channel.mData else { continue }
        let samples = data.assumingMemoryBound(to: Float.self)
        for frame in Swift.stride(from: 0, to: Int(channel.mDataByteSize) / MemoryLayout<Float>.size, by: 16) {
          let sample = Double(samples[frame])
          if sample.isFinite { peak = max(peak, abs(sample)) }
        }
      }
    }
    lock.lock(); sourceBuffers += 1; sourcePeak = max(sourcePeak, peak); inputDevice = device; lock.unlock()
  }
  func needsCaptureRecovery(level: Double) -> Bool {
    lock.lock(); defer { lock.unlock() }
    if level > 0 { zeroFrames = -1; return false }
    guard zeroFrames >= 0, !recoveryRequested else { return false }
    zeroFrames += 1
    guard zeroFrames >= 25 else { return false }
    recoveryRequested = true
    return true
  }
  func didRestartCapture() { lock.lock(); restarts += 1; lock.unlock() }
  func didStall() { lock.lock(); pcmStalls += 1; lock.unlock() }
  var captureHealth: [String: Int] {
    lock.lock(); defer { lock.unlock() }
    return ["source_buffers": sourceBuffers, "source_peak_ppm": Int(min(sourcePeak, 100) * 1_000_000),
      "input_device_id": Int(inputDevice), "zero_frames_before_recovery": max(0, zeroFrames),
      "recovery_requested": recoveryRequested ? 1 : 0, "restarts": restarts, "pcm_stalls": pcmStalls,
      "capture_error_code": errorCode]
  }
}

protocol HeldCaptureBackend: AnyObject {
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws
  func stop()
}

/// Accessed exclusively on HeldDictationRecorder's I/O queue, never on the event
/// tap or main thread. This graph is separate from conversation/playback audio.
final class NativeHeldCaptureBackend: HeldCaptureBackend {
  private let engine = AVAudioEngine()
  private var box: AudioConverterBox?
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws {
    guard session.window.isHeld else { throw CancellationError() }
    let selectedDevice = try AudioDevices.inputSelection()
    let input = engine.inputNode
    try AudioDevices.select(input, preference: "inputDevice")
    let format = try AudioDevices.captureFormat(input)
    let converter = try AudioConverterBox(input: format, window: session.window, onFrame: frame)
    try VDAudioSafety.installInputTap(input, format: format, bufferSize: 512) { buffer, time in
      session.observedSource(buffer, device: selectedDevice)
      converter.process(buffer, at: time)
    }
    box = converter
    guard session.window.isHeld else { throw CancellationError() }
    try VDAudioSafety.start(engine)
  }
  func stop() {
    engine.stop()
    if box != nil { engine.inputNode.removeTap(onBus: 0) }
    box?.finish()
    box = nil
  }
}

final class HeldDictationRecorder: @unchecked Sendable {
  private typealias Update = @Sendable (HeldDictationSession, Double) -> Void

  private final class Capture: @unchecked Sendable {
    let session: HeldDictationSession
    let levels = DictationCaptureLevels()
    let update: Update?
    // These properties are only accessed on the I/O queue.
    var attempt = 0
    var backend: (any HeldCaptureBackend)?
    var watchdog: DispatchSourceTimer?

    init(session: HeldDictationSession, update: Update?) {
      self.session = session
      self.update = update
    }
  }

  private let lock = NSLock()
  private let io = DispatchQueue(label: "VoiceDock held microphone", qos: .userInitiated)
  private let makeBackend: @Sendable () -> any HeldCaptureBackend
  private let frameTimeout: DispatchTimeInterval
  private var running: Capture? // I/O queue only.
  private var enabled = false
  private var outstanding = Set<UUID>()
  private var physical: HeldDictationSession? // Protected by lock.
  private var update: Update?
  init(frameTimeout: DispatchTimeInterval = .milliseconds(500),
       backend: @escaping @Sendable () -> any HeldCaptureBackend = { NativeHeldCaptureBackend() }) {
    makeBackend = backend
    self.frameTimeout = frameTimeout
  }
  func configure(enabled: Bool, update: (@Sendable (HeldDictationSession, Double) -> Void)? = nil) {
    lock.lock()
    self.enabled = enabled
    if let update { self.update = update }
    if !enabled, let physical {
      self.physical = nil
      physical.release(at: ProcessInfo.processInfo.systemUptime, cancel: true)
      io.async { self.stop(physical) }
    }
    lock.unlock()
  }
  func press(at seconds: Double) -> HeldDictationSession? {
    lock.lock(); defer { lock.unlock() }
    guard enabled, physical == nil, outstanding.count < 32 else { return nil }
    let session = HeldDictationSession(at: seconds)
    physical = session
    outstanding.insert(session.id)
    let capture = Capture(session: session, update: update)
    io.async {
      self.running = capture
      self.start(capture)
    }
    return session
  }
  @discardableResult func release(at seconds: Double, cancel: Bool = false) -> HeldDictationSession? {
    lock.lock(); defer { lock.unlock() }
    guard let session = physical else { return nil }
    physical = nil
    session.release(at: seconds, cancel: cancel) // Gate samples before any UI work.
    io.async { self.stop(session) }
    return session
  }
  var pendingCount: Int { lock.lock(); defer { lock.unlock() }; return outstanding.count }
  func complete(_ session: HeldDictationSession) {
    lock.lock(); outstanding.remove(session.id); lock.unlock()
    session.finishPriorityActivity()
  }
  func discard(_ session: HeldDictationSession) {
    lock.lock()
    outstanding.remove(session.id)
    if physical === session { physical = nil }
    session.release(at: ProcessInfo.processInfo.systemUptime, cancel: true)
    io.async { self.stop(session) }
    lock.unlock()
    session.finishPriorityActivity()
  }
  private func start(_ capture: Capture) {
    let session = capture.session
    guard session.window.isHeld, !session.isCancelled else {
      finishReleased(capture)
      return
    }
    capture.attempt += 1
    let attempt = capture.attempt
    do {
      // A stalled graph can still report a successful start. Open a new graph
      // for each hold and dispose of it on the capture queue after release.
      let backend = makeBackend()
      capture.backend = backend
      try backend.start(session, frame: receive(capture, attempt: attempt))
      session.didStart(at: ProcessInfo.processInfo.systemUptime)
      watchFrames(capture, since: .now(), attempt: attempt)
    } catch {
      if !session.window.isHeld || session.isCancelled {
        finishReleased(capture)
      } else if attempt == 1 {
        restart(capture)
      } else {
        session.fail("microphone_start_failed", errorCode: (error as NSError).code)
        stop(session)
        capture.update?(session, 0)
      }
    }
  }

  private func watchFrames(_ capture: Capture, since startedAt: DispatchTime, attempt: Int) {
    let timer = DispatchSource.makeTimerSource(queue: io)
    capture.watchdog = timer
    timer.setEventHandler { [weak self, weak capture] in
      guard let self, let capture, self.running === capture, capture.attempt == attempt else { return }
      let session = capture.session
      guard session.window.isHeld, !session.isCancelled else { return }
      // Only successfully converted PCM resets the clock. A live audio engine
      // and even callbacks without usable frames are insufficient.
      let last = max(startedAt, session.audio.lastFrameTime ?? startedAt)
      let deadline = last + self.frameTimeout
      if deadline > .now() {
        capture.watchdog?.schedule(deadline: deadline, leeway: .milliseconds(20))
        return
      }
      session.didStall()
      if attempt == 1 {
        self.restart(capture)
      } else {
        session.fail("microphone_no_frames")
        self.stop(session)
        capture.update?(session, 0)
      }
    }
    timer.schedule(deadline: startedAt + frameTimeout, leeway: .milliseconds(20))
    timer.resume()
  }

  private func closeBackend(_ capture: Capture) {
    capture.watchdog?.cancel()
    capture.watchdog = nil
    capture.backend?.stop()
    capture.backend = nil
  }

  private func restart(_ capture: Capture) {
    closeBackend(capture)
    capture.session.didRestartCapture()
    start(capture)
  }

  private func finishReleased(_ capture: Capture) {
    let session = capture.session
    if session.captureStarted == 0, !session.isCancelled {
      session.fail("released_before_capture_start")
    }
    stop(session)
  }

  private func stop(_ session: HeldDictationSession) {
    if let capture = running, capture.session === session {
      running = nil
      closeBackend(capture)
      if session.failure == nil, !session.isCancelled, session.captureStarted > 0,
         session.audio.statistics.frames == 0 {
        session.fail("microphone_no_frames")
        capture.update?(session, 0)
      }
    }
    session.audio.finish()
  }

  private func receive(_ capture: Capture, attempt: Int) -> @Sendable (Data, Double) -> Void {
    { [weak self, weak capture] data, level in
      guard let capture else { return }
      let session = capture.session
      guard session.audio.append(data, level: level) else {
        if session.audio.overflowed, session.failure == nil {
          session.fail("capture_queue_full")
          self?.io.async { [weak self] in self?.stop(session) }
        }
        return
      }
      if attempt == 1, session.window.isHeld, session.needsCaptureRecovery(level: level) {
        self?.io.async { [weak self] in
          guard let self, self.running === capture, capture.attempt == attempt,
                session.window.isHeld, !session.isCancelled,
                session.audio.statistics.peak == 0 else { return }
          self.restart(capture)
        }
      }
      if capture.levels.record(level) { capture.update?(session, level) }
    }
  }
}
