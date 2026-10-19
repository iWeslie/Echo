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
  func fail(_ reason: String) { lock.lock(); issue = reason; lock.unlock() }
  var captureStarted: Double { lock.lock(); defer { lock.unlock() }; return startTime }
  var failure: String? { lock.lock(); defer { lock.unlock() }; return issue }
  var isCancelled: Bool { lock.lock(); defer { lock.unlock() }; return cancelled }
}

protocol HeldCaptureBackend: AnyObject {
  func prepare() throws
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws
  func stop()
}

/// Accessed exclusively on HeldDictationRecorder's I/O queue, never on the event
/// tap or main thread. This graph is separate from conversation/playback audio.
final class NativeHeldCaptureBackend: HeldCaptureBackend {
  private let engine = AVAudioEngine()
  private var box: AudioConverterBox?
  private var preparedDevice: String?
  func prepare() throws {
    let selected = UserDefaults.standard.string(forKey: "inputDevice") ?? ""
    guard preparedDevice != selected else { return }
    try AudioDevices.select(engine.inputNode, preference: "inputDevice")
    let format = engine.inputNode.outputFormat(forBus: 0)
    guard format.sampleRate > 0 else {
      throw NSError(domain: "Audio", code: 2, userInfo: [NSLocalizedDescriptionKey: "没有可用的麦克风"])
    }
    engine.prepare() // Prepare only; no microphone I/O before a physical press.
    preparedDevice = selected
  }
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws {
    try prepare()
    guard session.window.isHeld else { session.fail("released_before_capture_start"); return }
    let input = engine.inputNode
    let format = input.outputFormat(forBus: 0)
    let converter = try AudioConverterBox(input: format, window: session.window, onFrame: frame)
    box = converter
    input.installTap(onBus: 0, bufferSize: 512, format: format) { buffer, time in
      converter.process(buffer, at: time)
    }
    guard session.window.isHeld else { session.fail("released_before_capture_start"); return }
    try engine.start()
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
        try self.device().start(session) { [weak recorder = self] data, level in
          let accepted = session.audio.append(data, level: level)
          if !accepted && session.audio.overflowed {
            session.fail("capture_queue_full")
            if let recorder { recorder.io.async { recorder.stop(session) } }
          }
          if !accepted || levels.record(level) { update?(session, level) }
        }
        if session.failure == nil { session.didStart(at: ProcessInfo.processInfo.systemUptime) }
        else { self.stop(session); update?(session, 0) }
      } catch {
        session.fail("microphone_start_failed")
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
}
