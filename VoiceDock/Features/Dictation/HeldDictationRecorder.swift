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
  func didStart(at seconds: Double) { lock.lock(); startTime = seconds; lock.unlock() }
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
  var captureHealth: [String: Int] {
    lock.lock(); defer { lock.unlock() }
    return ["source_buffers": sourceBuffers, "source_peak_ppm": Int(min(sourcePeak, 100) * 1_000_000),
      "input_device_id": Int(inputDevice), "zero_frames_before_recovery": max(0, zeroFrames),
      "recovery_requested": recoveryRequested ? 1 : 0, "restarts": restarts,
      "capture_error_code": errorCode]
  }
}

protocol HeldCaptureBackend: AnyObject {
  func prepare() throws
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws
  func stop()
}

/// Accessed exclusively on HeldDictationRecorder's I/O queue, never on the event
/// tap or main thread. This graph is separate from conversation/playback audio.
final class NativeHeldCaptureBackend: HeldCaptureBackend {
  private var engine = AVAudioEngine()
  private var box: AudioConverterBox?
  private var preparedDevice: AudioDeviceID?
  private var preparedRoute: AudioInputRoute?
  func prepare() throws {
    let selected = try AudioDevices.inputSelection()
    let route = AudioInputRoute(device: selected, format: try AudioDevices.captureFormat(engine.inputNode))
    guard preparedRoute != route else { return }
    if preparedDevice != nil { stop(); engine = AVAudioEngine() }
    try AudioDevices.select(engine.inputNode, preference: "inputDevice")
    let format = try AudioDevices.captureFormat(engine.inputNode)
    try VDAudioSafety.prepare(engine) // No microphone I/O before a physical press.
    preparedDevice = selected
    preparedRoute = AudioInputRoute(device: selected, format: format)
  }
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws {
    try prepare()
    guard session.window.isHeld else { session.fail("released_before_capture_start"); return }
    let input = engine.inputNode
    let format = try AudioDevices.captureFormat(input)
    let converter = try AudioConverterBox(input: format, window: session.window, onFrame: frame)
    let selectedDevice = preparedDevice ?? 0
    try VDAudioSafety.installInputTap(input, format: format, bufferSize: 512) { buffer, time in
      session.observedSource(buffer, device: selectedDevice)
      converter.process(buffer, at: time)
    }
    box = converter
    guard session.window.isHeld else { session.fail("released_before_capture_start"); return }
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
  private let lock = NSLock()
  private let io = DispatchQueue(label: "VoiceDock held microphone", qos: .userInitiated)
  private let makeBackend: @Sendable () -> any HeldCaptureBackend
  private var backend: (any HeldCaptureBackend)? // I/O queue only.
  private var running: HeldDictationSession? // I/O queue only.
  private var enabled = false
  private var outstanding = Set<UUID>()
  private var physical: HeldDictationSession? // Protected by lock.
  private var update: (@Sendable (HeldDictationSession, Double) -> Void)?
  init(backend: @escaping @Sendable () -> any HeldCaptureBackend = { NativeHeldCaptureBackend() }) {
    makeBackend = backend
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
    if enabled { io.async { try? self.device().prepare() } }
    lock.unlock()
  }
  func press(at seconds: Double) -> HeldDictationSession? {
    lock.lock(); defer { lock.unlock() }
    guard enabled, physical == nil, outstanding.count < 32 else { return nil }
    let session = HeldDictationSession(at: seconds)
    physical = session
    outstanding.insert(session.id)
    let update = self.update
    io.async {
      guard session.window.isHeld, !session.isCancelled else {
        session.fail("released_before_capture_start")
        session.audio.finish()
        update?(session, 0)
        return
      }
      do {
        self.running = session
        let levels = DictationCaptureLevels()
        let receive = self.receive(session, levels: levels, update: update)
        do { try self.device().start(session, frame: receive) }
        catch {
          let audioError = error as NSError
          guard audioError.domain == "VoiceDock.AudioGraph", [31, 32].contains(audioError.code),
            session.window.isHeld, !session.isCancelled else { throw error }
          self.backend?.stop()
          self.backend = nil
          session.didRestartCapture()
          // One fresh graph, same physical hold and audio queue. Never start
          // after release or retry a permanently unavailable device forever.
          try self.device().start(session, frame: receive)
        }
        if session.failure == nil { session.didStart(at: ProcessInfo.processInfo.systemUptime) }
        else { self.stop(session); update?(session, 0) }
      } catch {
        session.fail("microphone_start_failed", errorCode: (error as NSError).code)
        self.stop(session)
        update?(session, 0)
      }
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
  private func device() -> any HeldCaptureBackend {
    if let backend { return backend }
    let made = makeBackend(); backend = made; return made
  }
  private func stop(_ session: HeldDictationSession) {
    if running === session {
      backend?.stop()
      running = nil
    }
    session.audio.finish()
  }
  private func receive(_ session: HeldDictationSession, levels: DictationCaptureLevels,
                       update: (@Sendable (HeldDictationSession, Double) -> Void)?) -> @Sendable (Data, Double) -> Void {
    { [weak recorder = self] data, level in
      let accepted = session.audio.append(data, level: level)
      if !accepted && session.audio.overflowed {
        session.fail("capture_queue_full")
        if let recorder { recorder.io.async { recorder.stop(session) } }
      }
      if accepted, session.window.isHeld, session.needsCaptureRecovery(level: level), let recorder {
        recorder.io.async { recorder.recover(session, levels: levels, update: update) }
      }
      if !accepted || levels.record(level) { update?(session, level) }
    }
  }
  private func recover(_ session: HeldDictationSession, levels: DictationCaptureLevels,
                       update: (@Sendable (HeldDictationSession, Double) -> Void)?) {
    guard running === session, session.window.isHeld, !session.isCancelled else { return }
    backend?.stop()
    backend = nil
    do {
      let next = device()
      session.didRestartCapture()
      try next.start(session, frame: receive(session, levels: levels, update: update))
    } catch {
      session.fail("microphone_recovery_failed", errorCode: (error as NSError).code)
      stop(session)
      update?(session, 0)
    }
  }
}
