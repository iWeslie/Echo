import AVFoundation
import AppKit
import ApplicationServices
import Carbon
import SwiftUI

@MainActor final class PermissionsCenter: ObservableObject {
  @Published var microphone = false
  @Published var accessibility = false
  @Published var monitoring = false
  init() { refresh() }
  func refresh() {
    microphone = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    accessibility = AXIsProcessTrusted()
    monitoring = CGPreflightListenEventAccess()
  }
  /// True until macOS has asked the person about the microphone for this app.
  var microphoneNeverAsked: Bool { AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined }
  func requestMic() async {
    let status = AVCaptureDevice.authorizationStatus(for: .audio)
    if status == .denied || status == .restricted {
      open("Microphone")
    } else {
      _ = await AVCaptureDevice.requestAccess(for: .audio)
    }
    refresh()
  }
  func requestAX() {
    let opts = ["AXTrustedCheckOptionPrompt": true]
    _ = AXIsProcessTrustedWithOptions(opts as CFDictionary)
    refresh()
  }
  func requestMonitoring() {
    _ = CGRequestListenEventAccess()
    refresh()
    if !monitoring { open("ListenEvent") }
  }
  func open(_ pane: String) {
    if let url = URL(
      string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)")
    {
      NSWorkspace.shared.open(url)
    }
  }
}

final class AudioConverterBox: @unchecked Sendable {
  private(set) var converter: AVAudioConverter
  let format: AVAudioFormat
  let onFrame: @Sendable (Data, Double) -> Void
  var pending = Data()
  private let lock = NSLock()
  private var finished = false
  private var window: HeldAudioWindow?
  private var windowGeneration: Int?
  init(input: AVAudioFormat, window: HeldAudioWindow? = nil, onFrame: @escaping @Sendable (Data, Double) -> Void) throws {
    guard
      let format = AVAudioFormat(
        commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false),
      let converter = AVAudioConverter(from: input, to: format)
    else { throw NSError(domain: "Audio", code: 1) }
    self.converter = converter
    self.format = format
    self.onFrame = onFrame
    self.window = window
    windowGeneration = window?.generation
  }
  func process(_ source: AVAudioPCMBuffer, at time: AVAudioTime? = nil) {
    lock.lock()
    defer { lock.unlock() }
    guard !finished else { return }
    if !source.format.isEqual(converter.inputFormat) {
      guard source.format.sampleRate.isFinite, source.format.sampleRate > 0,
        source.format.channelCount > 0,
        let replacement = AVAudioConverter(from: source.format, to: format) else { return }
      converter = replacement
    }
    var buffer = source
    if let window {
      guard let time, time.isHostTimeValid,
        let span = window.allowedSamples(start: AVAudioTime.seconds(forHostTime: time.hostTime),
          count: Int(source.frameLength), sampleRate: source.format.sampleRate, generation: windowGeneration),
        let clipped = AVAudioPCMBuffer(pcmFormat: source.format, frameCapacity: AVAudioFrameCount(span.count)) else { return }
      clipped.frameLength = AVAudioFrameCount(span.count)
      let bytesPerFrame = Int(source.format.streamDescription.pointee.mBytesPerFrame)
      let input = UnsafeMutableAudioBufferListPointer(source.mutableAudioBufferList)
      let output = UnsafeMutableAudioBufferListPointer(clipped.mutableAudioBufferList)
      for channel in 0..<min(input.count, output.count) {
        guard let from = input[channel].mData, let to = output[channel].mData else { continue }
        memcpy(to, from.advanced(by: span.lowerBound * bytesPerFrame), span.count * bytesPerFrame)
      }
      buffer = clipped
    }
    let capacity = AVAudioFrameCount(
      Double(buffer.frameLength) * 16000 / buffer.format.sampleRate + 32)
    guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return }
    var supplied = false
    var error: NSError?
    converter.convert(to: output, error: &error) { _, status in
      if supplied {
        status.pointee = .noDataNow
        return nil
      }
      supplied = true
      status.pointee = .haveData
      return buffer
    }
    guard error == nil, let floats = output.floatChannelData?[0], output.frameLength > 0 else {
      return
    }
    var pcm = [Int16]()
    pcm.reserveCapacity(Int(output.frameLength))
    var energy: Double = 0
    for i in 0..<Int(output.frameLength) {
      let x = floats[i]
      energy += Double(x * x)
      pcm.append(Int16(max(-32767, min(32767, x * 32767))))
    }
    pending.append(pcm.withUnsafeBytes { Data($0) })
    let rms = sqrt(energy / Double(output.frameLength))
    while pending.count >= 640 {
      onFrame(Data(pending.prefix(640)), rms)
      pending.removeFirst(640)
    }
  }
  func reset(window: HeldAudioWindow?) {
    lock.lock(); defer { lock.unlock() }
    converter.reset()
    pending = Data()
    finished = false
    self.window = window
    windowGeneration = window?.generation
  }
  func finish() {
    lock.lock()
    defer { lock.unlock() }
    guard !finished else { return }
    finished = true
    if !pending.isEmpty {
      pending.append(Data(repeating: 0, count: 640 - pending.count))
      onFrame(pending, 0)
      pending = Data()
    }
  }

}

final class AudioRing: @unchecked Sendable {
  private let lock = NSLock()
  private var handler: (@Sendable (Data, Double) -> Void)?
  func feed(_ frame: Data, level: Double) {
    lock.lock()
    defer { lock.unlock() }
    handler?(frame, level)
  }
  func activate(_ callback: @escaping @Sendable (Data, Double) -> Void) {
    lock.lock()
    defer { lock.unlock() }
    handler = callback
  }
  func park() {
    lock.lock()
    handler = nil
    lock.unlock()
  }
}

@MainActor final class AudioCapture {
  let engine = AVAudioEngine()
  private var box: AudioConverterBox?
  private var ring = AudioRing()
  private var processing = false
  private var preparedRoute: AudioInputRoute?
  func prepare(voiceProcessing: Bool = false, window: HeldAudioWindow? = nil) throws {
    let device = try AudioDevices.inputSelection()
    let route = AudioInputRoute(device: device, format: try AudioDevices.captureFormat(engine.inputNode))
    if processing == voiceProcessing, preparedRoute == route, let box {
      // start() may hand a still-running graph to the next Fn hold. Always
      // bind its converter to the new window generation before accepting audio.
      box.reset(window: window)
      return
    }
    stop()
    ring = AudioRing()
    let input = engine.inputNode
    try AudioDevices.select(input, preference: "inputDevice")
    if input.isVoiceProcessingEnabled != voiceProcessing {
      try input.setVoiceProcessingEnabled(voiceProcessing)
    }
    processing = voiceProcessing
    try AudioDevices.select(engine.outputNode, preference: "outputDevice")
    let format = try AudioDevices.captureFormat(input)
    let router = ring
    let box = try AudioConverterBox(input: format, window: window) { frame, level in
      router.feed(frame, level: level)
    }
    try VDAudioSafety.installInputTap(input, format: format, bufferSize: 512) { @Sendable buffer, time in
      box.process(buffer, at: time)
    }
    self.box = box
    do { try VDAudioSafety.prepare(engine) }
    catch { stop(); throw error }
    preparedRoute = AudioInputRoute(device: device, format: format)
  }
  func start(voiceProcessing: Bool = false, window: HeldAudioWindow? = nil, onFrame: @escaping @Sendable (Data, Double) -> Void)
    throws
  {
    try prepare(voiceProcessing: voiceProcessing, window: window)
    ring.activate(onFrame)
    try VDAudioSafety.start(engine)
  }
  func park() { stop() }
  func stop() {
    engine.stop()
    if box != nil { engine.inputNode.removeTap(onBus: 0) }
    box?.finish()
    ring.park()
    box = nil
    preparedRoute = nil
  }
}

@MainActor final class AudioPlayback {
  private let engine: AVAudioEngine
  private let shared: Bool
  private let player = AVAudioPlayerNode()
  private var ready = false
  private var generation = 0
  private var queued = 0
  private var priorityActivity: NSObjectProtocol?
  private var pcmSink: PCMPlaybackSink?
  private var streamError: Error?
  private let startupBufferMs: Double?
  var realtimePriorityActive: Bool { priorityActivity != nil }
  private func endPriorityActivity() {
    if let priorityActivity { ProcessInfo.processInfo.endActivity(priorityActivity) }
    priorityActivity = nil
  }
  var segment = 0
  var onStart: ((Double) -> Void)?
  var onFinish: ((Double) -> Void)?
  var onSegment: ((Int) -> Void)?
  var volume: Float = 1 { didSet { player.volume = volume } }
  init(engine: AVAudioEngine? = nil, startupBufferMs: Double? = nil) {
    self.shared = engine != nil
    self.engine = engine ?? AVAudioEngine()
    self.startupBufferMs = startupBufferMs
  }
  func beginStream() {
    stop()
    priorityActivity = ProcessInfo.processInfo.beginActivity(
      options: [.userInitiatedAllowingIdleSystemSleep, .latencyCritical],
      reason: "Streaming speech playback")
    streamError = nil
    do {
      guard let format = AVAudioFormat(commonFormat: .pcmFormatFloat32,
        sampleRate: 24000, channels: 1, interleaved: false) else { return }
      if !shared { try AudioDevices.select(engine.outputNode, preference: "outputDevice") }
      engine.attach(player)
      engine.connect(player, to: engine.mainMixerNode, format: format)
      ready = true
      if !engine.isRunning { try VDAudioSafety.start(engine) }
      player.play()
      let version = generation
      pcmSink = PCMPlaybackSink(player: player, format: format, startupBufferMs: startupBufferMs) { [weak self] event in
        Task { @MainActor in
          guard let self, self.generation == version else { return }
          switch event {
          case .started(let time): self.onStart?(time)
          case .segment(let index): self.onSegment?(index)
          case .finished(let time, let played):
            self.endPriorityActivity()
            if played { self.onFinish?(time) }
          }
        }
      }
    } catch { streamError = error }
  }
  func finishStream() {
    if let pcmSink {
      pcmSink.finish()
      if pcmSink.snapshot().scheduled == 0 { endPriorityActivity() }
      return
    }
    endPriorityActivity()
  }
  func append(_ data: Data) async throws {
    let sink = try activeStreamSink()
    await sink.append(data, segment: segment)
  }
  func activeStreamSink() throws -> PCMPlaybackSink {
    if let streamError { throw streamError }
    guard let pcmSink else {
      throw NSError(domain: "Echo", code: 26,
        userInfo: [NSLocalizedDescriptionKey: String(localized: "还没有开始播放")])
    }
    return pcmSink
  }
  // File playback keeps the same main-actor graph ownership. Live PCM is
  // scheduled by PCMPlaybackSink while the UI actor may be occupied.
  func playFile(_ url: URL, segmentDurations: [Double]) throws {
    stop()
    let file = try AVAudioFile(forReading: url)
    let format = file.processingFormat
    guard file.length > 0, format.sampleRate == 24000, format.channelCount == 1 else {
      throw NSError(domain: "Echo", code: 24,
        userInfo: [NSLocalizedDescriptionKey: String(localized: "音频文件需要是 24 kHz 单声道")])
    }
    if !shared { try AudioDevices.select(engine.outputNode, preference: "outputDevice") }
    engine.attach(player)
    engine.connect(player, to: engine.mainMixerNode, format: format)
    ready = true
    if !engine.isRunning { try VDAudioSafety.start(engine) }
    var counts: [AVAudioFramePosition] = []
    var remaining = file.length
    for duration in segmentDurations where remaining > 0 {
      let count = min(remaining, AVAudioFramePosition(max(0, duration) * 24000 + 0.5))
      if count > 0 { counts.append(count); remaining -= count }
    }
    if remaining > 0 {
      if counts.isEmpty { counts = [remaining] }
      else { counts[counts.count - 1] += remaining }
    }
    let version = generation
    var offset: AVAudioFramePosition = 0
    // AVAudioPlayerNode streams file ranges internally; never read a long
    // synthesis into one giant in-memory PCM buffer.
    for (index, count) in counts.enumerated() {
      guard count <= AVAudioFramePosition(UInt32.max) else {
        stop()
        throw NSError(domain: "Echo", code: 25,
          userInfo: [NSLocalizedDescriptionKey: String(localized: "这一段音频太长")])
      }
      queued += 1
      player.scheduleSegment(file, startingFrame: offset, frameCount: AVAudioFrameCount(count),
        at: nil, completionCallbackType: .dataPlayedBack) { @Sendable [weak self] _ in
          let end = ProcessInfo.processInfo.systemUptime * 1000
          Task { @MainActor in
            guard let self, self.generation == version else { return }
            self.queued = max(0, self.queued - 1)
            if self.queued == 0 { self.onFinish?(end) }
            else { self.onSegment?(index + 1) }
          }
        }
      offset += count
    }
    onSegment?(0)
    onStart?(ProcessInfo.processInfo.systemUptime * 1000)
    player.play()
  }
  // Sentence queue (高级试听): each sentence is scheduled only once it is
  // complete, as one buffer, so it plays through without depending on the
  // producer keeping up. Sentences play back to back; if the next one is not
  // ready the player idles (`onWaiting`) and starts it the moment it arrives.
  private var sentenceInputOpen = false
  private var sentenceRows: [Int] = []
  private var sentenceStarted = false
  private var sentenceFormat: AVAudioFormat?
  /// Called when every released sentence has played but more are expected.
  var onWaiting: (() -> Void)?
  func beginSentences() throws {
    stop()
    guard let format = AVAudioFormat(commonFormat: .pcmFormatFloat32,
      sampleRate: 24000, channels: 1, interleaved: false) else { return }
    if !shared { try AudioDevices.select(engine.outputNode, preference: "outputDevice") }
    engine.attach(player)
    engine.connect(player, to: engine.mainMixerNode, format: format)
    ready = true
    if !engine.isRunning { try VDAudioSafety.start(engine) }
    player.play()
    sentenceFormat = format
    sentenceInputOpen = true
  }
  /// Schedules one complete sentence (24 kHz mono PCM16) after those already queued.
  func enqueueSentence(_ pcm: Data, row: Int) {
    let count = pcm.count / 2
    guard ready, sentenceInputOpen, count > 0, let sentenceFormat,
      let buffer = AVAudioPCMBuffer(pcmFormat: sentenceFormat,
        frameCapacity: AVAudioFrameCount(count)),
      let samples = buffer.floatChannelData?[0] else { return }
    buffer.frameLength = AVAudioFrameCount(count)
    pcm.withUnsafeBytes { raw in
      for index in 0..<count {
        samples[index] = Float(Int16(littleEndian:
          raw.loadUnaligned(fromByteOffset: index * 2, as: Int16.self))) / 32768
      }
    }
    let version = generation
    let idle = queued == 0
    queued += 1
    sentenceRows.append(row)
    player.scheduleBuffer(buffer, at: nil, completionCallbackType: .dataPlayedBack) {
      @Sendable [weak self] _ in
      let end = ProcessInfo.processInfo.systemUptime * 1000
      Task { @MainActor in
        guard let self, self.generation == version else { return }
        self.queued = max(0, self.queued - 1)
        if !self.sentenceRows.isEmpty { self.sentenceRows.removeFirst() }
        if let next = self.sentenceRows.first { self.onSegment?(next) }
        else if self.sentenceInputOpen { self.onWaiting?() }
        else { self.onFinish?(end) }
      }
    }
    if idle {
      if !sentenceStarted {
        sentenceStarted = true
        onStart?(ProcessInfo.processInfo.systemUptime * 1000)
      }
      onSegment?(row)
    }
  }
  /// No more sentences: finishes now if everything has already played.
  func finishSentences() {
    guard sentenceInputOpen else { return }
    sentenceInputOpen = false
    if queued == 0 { onFinish?(ProcessInfo.processInfo.systemUptime * 1000) }
  }
  func stop() {
    generation += 1
    sentenceInputOpen = false
    sentenceRows = []
    sentenceStarted = false
    pcmSink?.stop()
    pcmSink = nil
    streamError = nil
    endPriorityActivity()
    queued = 0
    player.stop()
    if !shared { engine.stop() }
    if ready {
      engine.disconnectNodeOutput(player)
      engine.detach(player)
    }
    ready = false
  }
}

enum EchoInputEvent {
  static let tag: Int64 = 0x564F494345444F43
}

/// "Speak, release Fn, press Return" must not send a message before the final
/// words land. After a release, a Return (and every key after it, to keep order)
/// waits until the final text is written, or at most `limit` seconds, and is
/// then replayed unchanged. Other keys and clicks pass through untouched.
final class DictationCommitWindow: @unchecked Sendable {
  static let shared = DictationCommitWindow()
  static let limit: TimeInterval = 1.0
  private let lock = NSLock()
  private var generation: UInt64 = 0
  private var open = false
  private var held: [CGEvent] = []
  var tap: CFMachPort?
  /// Replays events; tests substitute a recorder.
  var replay: ([CGEvent]) -> Void = { events in
    for event in events {
      event.setIntegerValueField(.eventSourceUserData, value: EchoInputEvent.tag)
      event.post(tap: .cgSessionEventTap)
    }
  }

  static func isReturn(_ code: Int64) -> Bool { code == 36 || code == 76 }

  func begin() {
    lock.lock()
    generation &+= 1
    let current = generation
    open = true
    lock.unlock()
    if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
    DispatchQueue.global(qos: .userInteractive).asyncAfter(deadline: .now() + Self.limit) { [weak self] in
      self?.end(ifGeneration: current)
    }
  }

  func end() { end(ifGeneration: nil) }

  private func end(ifGeneration expected: UInt64?) {
    lock.lock()
    guard open, expected == nil || expected == generation else { lock.unlock(); return }
    open = false
    let events = held
    held.removeAll()
    lock.unlock()
    if let tap { CGEvent.tapEnable(tap: tap, enable: false) }
    if !events.isEmpty {
      // The input monitor ignored these real keys while they were deferred.
      // A final result arriving after replay no longer owns the old caret.
      DictationCaretInteractions.shared.invalidate()
      replay(events)
    }
  }

  /// True when the physical monitor should treat this key as already handled:
  /// a held Return is not the user moving the caret away from the dictation.
  func defers(type: CGEventType, code: Int64) -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard open, type == .keyDown || type == .keyUp else { return false }
    return !held.isEmpty || Self.isReturn(code)
  }

  /// Called from the active tap; returns true when the event is held back.
  func hold(_ event: CGEvent, type: CGEventType) -> Bool {
    guard type == .keyDown || type == .keyUp,
      event.getIntegerValueField(.eventSourceUserData) != EchoInputEvent.tag
    else { return false }
    let code = event.getIntegerValueField(.keyboardEventKeycode)
    lock.lock(); defer { lock.unlock() }
    guard open, !held.isEmpty || (type == .keyDown && Self.isReturn(code)),
      let copy = event.copy()
    else { return false }
    held.append(copy)
    return true
  }
}

nonisolated func echoCommitEventCallback(
  _ proxy: CGEventTapProxy, _ type: CGEventType, _ event: CGEvent,
  _ ref: UnsafeMutableRawPointer?
) -> Unmanaged<CGEvent>? {
  let window = DictationCommitWindow.shared
  if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
    // Never leave keys stranded: give back anything held, then stop holding.
    window.end()
    return Unmanaged.passUnretained(event)
  }
  return window.hold(event, type: type) ? nil : Unmanaged.passUnretained(event)
}

enum DictationUnicodeInput {
  /// Direct text events preserve the user's input source. Selecting ASCII
  /// around every partial causes the system's input-source indicators to flash.
  static func send(_ text: String, post: (CGEvent) -> Void) -> Bool {
    guard let source = CGEventSource(stateID: .hidSystemState) else { return false }
    let units = Array(text.utf16)
    var offset = 0
    while offset < units.count {
      var end = min(offset + 20, units.count)
      if end < units.count && (0xD800...0xDBFF).contains(units[end - 1]) { end -= 1 }
      let chunk = Array(units[offset..<end])
      guard let down = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: true),
        let up = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: false)
      else { return false }
      for event in [down, up] {
        chunk.withUnsafeBufferPointer { buffer in
          event.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: buffer.baseAddress!)
        }
        // Physical Fn/modifier state must not turn dictated text into shortcuts.
        event.flags = []
        event.setIntegerValueField(.eventSourceUserData, value: EchoInputEvent.tag)
        post(event)
      }
      offset = end
    }
    return true
  }
}

/// Read only the already locked field's focus/value on a serial input queue.
/// Never traverse the editor tree or retain its original text in diagnostics.
final class DictationReadbackQueue: @unchecked Sendable {
  static let shared = DictationReadbackQueue()
  private let queue = DispatchQueue(label: "Echo input readback", qos: .userInteractive)
  func perform(_ read: @escaping @Sendable () -> DictationEditorSnapshot) async -> DictationEditorSnapshot {
    await withCheckedContinuation { continuation in
      queue.async { continuation.resume(returning: autoreleasepool(invoking: read)) }
    }
  }
}

private final class FocusedEditorReader: @unchecked Sendable {
  private let element: AXUIElement
  private let application: AXUIElement
  private let targetPID: pid_t
  private let placeholder: String?
  init(element: AXUIElement, pid: pid_t, placeholder: String?) {
    self.element = element; application = AXUIElementCreateApplication(pid); self.placeholder = placeholder
    targetPID = pid
  }
  func snapshot() async -> DictationEditorSnapshot {
    await DictationReadbackQueue.shared.perform { [self] in
          // Bound an unresponsive editor's AX request; retry only observation,
          // never an ambiguous keyboard send. Neither call runs on main.
          // Yield between short observations instead of spending up to 700 ms
          // in one read. The writer retains its full final confirmation window.
          AXUIElementSetMessagingTimeout(application, 0.06)
          AXUIElementSetMessagingTimeout(element, 0.06)
          let lookup = DictationFocusLookup.read(pid: targetPID, enableBridge: false)
          guard lookup.result == .success else { return .unavailable }
          guard let focused = lookup.element, CFEqual(focused, element) else { return .focusChanged }
          var raw: CFTypeRef?
          guard AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &raw) == .success,
            let text = raw as? String else { return .unavailable }
          return .value(EditorTextValue.actual(text, placeholder: placeholder))
    }
  }
}

struct DictationFocusLookup: @unchecked Sendable {
  let result: AXError
  let element: AXUIElement?
  let bridgeResult: AXError?
  var observation: [String: Int] = [:]
  /// Reading the application's own role activates Chromium's native AX APIs
  /// immediately. Manual activation can be unsupported or delayed by two
  /// seconds; neither case justifies querying an editor tree or blindly typing.
  static func probe(pid: pid_t, enableBridge: Bool,
                    applicationFocus: () -> (AXError, AXUIElement?),
                    applicationRole: () -> AXError,
                    manualBridge: () -> AXError?,
                    focusedApplication: () -> (AXError, pid_t),
                    focusedElement: () -> (AXError, AXUIElement?)) -> Self {
    var (result, element) = applicationFocus()
    var observation = ["first_application_query_result": Int(result.rawValue)]
    var bridge: AXError?
    if [.noValue, .cannotComplete].contains(result) || (result == .success && element == nil) {
      observation["application_role_query_result"] = Int(applicationRole().rawValue)
      (result, element) = applicationFocus()
      observation["role_retry_query_result"] = Int(result.rawValue)
      if enableBridge, [.noValue, .cannotComplete].contains(result) || (result == .success && element == nil) {
        bridge = manualBridge()
        observation["manual_bridge_posted"] = bridge == nil ? 0 : 1
        if bridge != nil { (result, element) = applicationFocus() }
      }
    }
    return resolve(pid: pid, primary: Self(result: result, element: element,
      bridgeResult: bridge, observation: observation),
      focusedApplication: focusedApplication, focusedElement: focusedElement)
  }
  /// Resolve the two focused-element APIs without traversing any UI tree.
  /// A global result is accepted only if its focused host matches before and
  /// after the read. Renderer-owned elements remain valid under that host.
  static func resolve(pid: pid_t, primary: Self,
                      focusedApplication: () -> (AXError, pid_t),
                      focusedElement: () -> (AXError, AXUIElement?)) -> Self {
    var initial = primary
    initial.observation["application_query_result"] = Int(primary.result.rawValue)
    if primary.result == .success, primary.element != nil { return initial }
    if primary.result == .success {
      initial = Self(result: .noValue, element: nil, bridgeResult: primary.bridgeResult,
        observation: initial.observation)
    }
    guard pid > 0, [.noValue, .cannotComplete].contains(initial.result) else { return initial }
    let (hostResult, hostPID) = focusedApplication()
    initial.observation["system_application_query_result"] = Int(hostResult.rawValue)
    initial.observation["system_application_matches"] = hostResult == .success && hostPID == pid ? 1 : 0
    guard hostResult == .success, hostPID == pid else { return initial }
    let (focusResult, focus) = focusedElement()
    initial.observation["system_focus_query_result"] = Int(focusResult.rawValue)
    let (afterResult, afterPID) = focusedApplication()
    initial.observation["system_application_still_matches"] = afterResult == .success && afterPID == pid ? 1 : 0
    guard afterResult == .success, afterPID == pid, focusResult == .success, let focus else { return initial }
    initial.observation["system_focus_used"] = 1
    return Self(result: .success, element: focus, bridgeResult: primary.bridgeResult,
      observation: initial.observation)
  }
  static func read(pid: pid_t, enableBridge: Bool) -> Self {
    let application = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(application, 0.08)
    let system = AXUIElementCreateSystemWide()
    AXUIElementSetMessagingTimeout(system, 0.08)
    return probe(pid: pid, enableBridge: enableBridge, applicationFocus: {
      var value: CFTypeRef?
      let status = AXUIElementCopyAttributeValue(application, kAXFocusedUIElementAttribute as CFString, &value)
      let element: AXUIElement? = value.flatMap {
        CFGetTypeID($0) == AXUIElementGetTypeID() ? unsafeBitCast($0, to: AXUIElement.self) : nil
      }
      return (status, element)
    }, applicationRole: {
      var role: CFTypeRef?
      return AXUIElementCopyAttributeValue(application, kAXRoleAttribute as CFString, &role)
    }, manualBridge: {
      guard bridgeRequests.reserve(pid: pid) else { return nil }
      return AXUIElementSetAttributeValue(application, "AXManualAccessibility" as CFString, kCFBooleanTrue)
    },
      focusedApplication: {
        var value: CFTypeRef?
        let status = AXUIElementCopyAttributeValue(system, kAXFocusedApplicationAttribute as CFString, &value)
        guard status == .success, let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return (status, 0) }
        var focusedPID: pid_t = 0
        let pidResult = AXUIElementGetPid(unsafeBitCast(value, to: AXUIElement.self), &focusedPID)
        return (pidResult, focusedPID)
      }, focusedElement: {
        var value: CFTypeRef?
        let status = AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute as CFString, &value)
        let focused: AXUIElement? = value.flatMap {
          CFGetTypeID($0) == AXUIElementGetTypeID() ? unsafeBitCast($0, to: AXUIElement.self) : nil
        }
        return (status, focused)
      })
  }
  private final class BridgeGate: @unchecked Sendable {
    private let lock = NSLock()
    private var requests = DictationBridgeRequests()
    func reserve(pid: pid_t) -> Bool {
      lock.lock(); defer { lock.unlock() }
      return requests.reserve(pid: pid, now: ProcessInfo.processInfo.systemUptime)
    }
  }
  private static let bridgeRequests = BridgeGate()
  static func lookup(pid: pid_t, enableBridge: Bool) async -> Self {
    await withCheckedContinuation { continuation in
      queue.async { continuation.resume(returning: read(pid: pid, enableBridge: enableBridge)) }
    }
  }
  private static let queue = DispatchQueue(label: "Echo focus recovery", qos: .userInteractive)
}

@MainActor final class TextInsertion {
  private let pasteboard: NSPasteboard
  private let memory: DictationTargetMemory
  init(pasteboard: NSPasteboard = .general, memory: DictationTargetMemory = .shared) {
    self.pasteboard = pasteboard; self.memory = memory
  }
  var target: AXUIElement?
  var targetPID: pid_t = 0
  private var targetPlaceholder: String?
  private(set) var focusStatus = "not_checked"
  var appName = ""
  private(set) var bundleIdentifier = ""
  var windowTitle = ""
  var beforeText = ""
  var secure = false
  var rule = AppRule(id: "", name: "")
  var writeFailed = false
  var insertedUTF16 = 0
  var initialRange: CFRange?
  private var revision: TrackedTextRevision?
  private var pendingWrite: PendingDictationWrite?
  private var pendingKeyboard = false
  private var pendingTrace = true
  private var caretWriter: CaretOwnedDictationWriter?
  private var targetIdentity = UUID()
  var onWriteEvent: ((DictationWriteEvent) -> Void)?
  private(set) var liveRevisionChosen = false
  private var liveRevisionWritten = false
  private var liveRevisionConfirmed = false
  private var observedLiveSelection: NSRange?
  private var revisionEpoch = 0
  private var axWriteUnavailable = false
  private var originalSelection = ""
  private var preparation = InitialDictationPreparation()
  private var focusRecovery: DictationFocusRecovery?
  private var focusReadContext = false
  private var focusError: AXError = .success
  private var electronBridge = false
  private var bridgeAttempted = false
  private var focusFault: DictationFocusFault?
  private(set) var focusRecoveryObservation: [String: Int] = [:]
  private var targetIsBrowser = false
  private var targetSignature: DictationTargetSignature?
  private var rememberedTarget: DictationTargetMemory.State?
  private var writesOnceAtRelease = false
  private var caretOutsideValue = false
  var preparationRefreshes: Int { preparation.refreshes }
  var commitsFinalOnly: Bool {
    writesOnceAtRelease || DictationKeyboardCompatibility.commitsFinalOnly(application: bundleIdentifier)
  }
  var targetPreparation: [String: Int] {
    ["caret_owned_keyboard": caretWriter == nil ? 0 : 1,
     "once_at_release": writesOnceAtRelease ? 1 : 0,
     "caret_outside_value": caretOutsideValue ? 1 : 0,
     "browser": targetIsBrowser ? 1 : 0,
     "remembered_target": rememberedTarget == nil ? 0 : rememberedTarget == .showsText ? 1 : 2,
     "tracked_revision": revision == nil ? 0 : 1,
     "initial_selection_location": initialRange?.location ?? -1,
     "initial_selection_length": initialRange?.length ?? -1,
     "input_method": rule.method == "ax" ? 1 : rule.method == "unicode" ? 2 : rule.method == "auto" ? 0 : 3,
     "final_only_commit": commitsFinalOnly ? 1 : 0]
  }
  private var focusObservation: [String: Int] = [:]
  private(set) var liveRevisionStatus = "not_attempted"
  private(set) var writeObservation: [String: Int] = [:]
  private func blocked(_ reason: String, observedValue: String? = nil) -> LiveRevisionResult {
    liveRevisionChosen = true
    liveRevisionStatus = reason
    guard writeObservation.isEmpty else { return .blocked }
    writeObservation = focusObservation
    writeObservation["write_issued"] = liveRevisionWritten ? 1 : 0
    writeObservation["preparation_refreshes"] = preparation.refreshes
    // Reuse only values already read by the normal safe-write path. No extra
    // focus, selection, range-string, or editor-structure diagnostic queries.
    if let expected = pendingWrite?.mutation.resultingValue ?? revision?.expectedValue,
      let actual = observedValue {
      writeObservation.merge(DictationWriteObservation.counts(
        expected: expected, actual: actual, selection: nil)) { _, new in new }
    }
    onWriteEvent?(.blocked(reason))
    return .blocked
  }
  enum LiveRevisionResult { case unsupported, updated, blocked }
  private func selectedRange(_ element: AXUIElement) -> NSRange? {
    var ref: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &ref) == .success,
          let ref, CFGetTypeID(ref) == AXValueGetTypeID() else { return nil }
    var range = CFRange()
    guard AXValueGetValue(unsafeBitCast(ref, to: AXValue.self), .cfRange, &range) else { return nil }
    if let targetPlaceholder {
      var raw: CFTypeRef?
      if AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &raw) == .success,
        let text = raw as? String, EditorTextValue.isPlaceholder(text, placeholder: targetPlaceholder) {
        return NSRange(location: 0, length: 0)
      }
    }
    return NSRange(location: range.location, length: range.length)
  }
  private func textValue(_ element: AXUIElement) -> String? {
    var ref: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &ref) == .success else { return nil }
    return (ref as? String).map { EditorTextValue.actual($0, placeholder: targetPlaceholder) }
  }
  private func stillFocused(_ element: AXUIElement) -> Bool {
    let protected = secure || IsSecureEventInputEnabled()
    let sameApplication = NSWorkspace.shared.frontmostApplication?.processIdentifier == targetPID
    focusObservation = ["secure_input": protected ? 1 : 0,
                        "same_application": sameApplication ? 1 : 0]
    guard !protected, sameApplication else { return false }
    let lookup = DictationFocusLookup.read(pid: targetPID, enableBridge: false)
    let sameElement = lookup.element.map { CFEqual($0, element) } == true
    focusObservation["focus_query_result"] = Int(lookup.result.rawValue)
    focusObservation.merge(lookup.observation) { _, new in new }
    focusObservation["same_element"] = sameElement ? 1 : 0
    return lookup.result == .success && sameElement
  }
  private func select(_ range: NSRange, in element: AXUIElement) -> Bool {
    var raw = CFRange(location: range.location, length: range.length)
    guard let value = AXValueCreate(.cfRange, &raw) else { return false }
    return AXUIElementSetAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, value) == .success
  }
  private enum PendingResolution { case ready, waiting, blocked }
  private func settlePending(in target: AXUIElement, attempts: Int) async -> PendingResolution {
    guard let pending = pendingWrite else { return .ready }
    let epoch = revisionEpoch
    for attempt in 0..<attempts {
      if attempt > 0 { try? await Task.sleep(for: .milliseconds(25)) }
      guard epoch == revisionEpoch else { return .blocked }
      guard stillFocused(target), let value = textValue(target) else {
        _ = blocked("focus_changed")
        return .blocked
      }
      switch pending.acknowledge(value) {
      case .applied(let acknowledged):
        if pendingTrace {
          onWriteEvent?(.confirmed(pending, method: pendingKeyboard ? "keyboard_readback" : "ax_readback"))
        }
        revision = acknowledged
        pendingWrite = nil
        liveRevisionConfirmed = true
        insertedUTF16 = acknowledged.range.length
        let caret = NSRange(location: acknowledged.range.location + acknowledged.range.length, length: 0)
        let observed = selectedRange(target) ?? caret
        guard observed.location >= acknowledged.range.location,
          observed.location + observed.length <= caret.location else {
          _ = blocked("selection_moved_outside_dictation")
          return .blocked
        }
        if observed != caret {
          // Restore the end caret after an interior correction, and collapse
          // any inserted selection instead of leaving a blue block.
          var writable: DarwinBoolean = false
          _ = AXUIElementIsAttributeSettable(target, kAXSelectedTextRangeAttribute as CFString, &writable)
          if writable.boolValue && !select(caret, in: target) {
            _ = blocked("caret_restore_failed")
            return .blocked
          }
          for _ in 0..<8 {
            if selectedRange(target) == caret { break }
            try? await Task.sleep(for: .milliseconds(10))
          }
          guard epoch == revisionEpoch else { return .blocked }
          guard selectedRange(target) == caret else {
            _ = blocked("caret_restore_timeout")
            return .blocked
          }
          guard stillFocused(target),
            textValue(target)?.utf16.elementsEqual(acknowledged.expectedValue.utf16) == true else {
            _ = blocked("focus_or_value_changed_after_correction")
            return .blocked
          }
        }
        observedLiveSelection = caret
        liveRevisionStatus = pendingKeyboard ? "keyboard_revision_verified" : "ax_write_verified"
        return .ready
      case .waiting: continue
      case .diverged:
        _ = blocked("write_diverged_expected_\(pending.mutation.resultingValue.utf16.count)_actual_\(value.utf16.count)_before_\(pending.before.expectedValue.utf16.count)_at_\(pending.mutation.range.location)_delta_\(pending.mutation.editReplacement.utf16.count)", observedValue: value)
        return .blocked
      }
    }
    liveRevisionStatus = "waiting_for_editor"
    return .waiting
  }
  func reviseLive(_ text: String, cancelling: Bool = false, finalizing: Bool = false) async -> LiveRevisionResult {
    guard rule.enabled else { return blocked("application_disabled") }
    if commitsFinalOnly {
      if !finalizing { return .updated }
      if text.isEmpty {
        liveRevisionStatus = "verified_unchanged"
        return .updated
      }
      guard focusRecovery?.caretGeneration == DictationCaretInteractions.shared.generation else {
        return blocked("caret_or_focus_changed")
      }
    }
    if !cancelling, !text.isEmpty, target == nil, canRecoverMissingFocus {
      let identity = targetIdentity
      let epoch = revisionEpoch
      await recoverMissingFocus(finalizing: finalizing)
      guard identity == targetIdentity, epoch == revisionEpoch, !Task.isCancelled else { return .blocked }
      if target == nil {
        liveRevisionChosen = true
        liveRevisionStatus = "waiting_for_focus"
        return finalizing ? blocked("focus_unavailable_after_recovery") : .updated
      }
    }
    guard let target, revision != nil,
      ["auto", "ax", "unicode"].contains(rule.method), !writeFailed else {
      if commitsFinalOnly { return blocked("target_not_verifiable") }
      return liveRevisionChosen ? .blocked : .unsupported
    }
    if let writer = caretWriter {
      liveRevisionChosen = true
      let signature = targetSignature
      let updated = await writer.update(text, finalizing: finalizing, cancelling: cancelling)
      if let signature, let lesson = DictationTargetMemory.lesson(confirmed: writer.hasConfirmed,
        status: writer.status, unconfirmedAge: writer.unconfirmedWriteAge) {
        memory.record(lesson, for: signature)
      }
      liveRevisionWritten = writer.hasSent; liveRevisionConfirmed = writer.hasConfirmed
      insertedUTF16 = writer.revision.range.length
      liveRevisionStatus = writer.status
      writeObservation = writer.observation
      return updated ? .updated : .blocked
    }
    let epoch = revisionEpoch
    var rangeSettable: DarwinBoolean = false
    var textSettable: DarwinBoolean = false
    _ = AXUIElementIsAttributeSettable(target, kAXSelectedTextRangeAttribute as CFString, &rangeSettable)
    let canWriteAX = !axWriteUnavailable && rule.method == "ax"
      && AXUIElementIsAttributeSettable(target, kAXSelectedTextAttribute as CFString, &textSettable) == .success
      && textSettable.boolValue
    guard canWriteAX || rule.method != "ax" else {
      return commitsFinalOnly ? blocked("ax_text_not_writable") : .unsupported
    }
    guard stillFocused(target) else { return blocked("focus_changed") }
    switch await settlePending(in: target, attempts: finalizing || cancelling ? 20 : 1) {
    case .ready: break
    case .waiting: return finalizing || cancelling ? blocked("editor_write_timeout") : .updated
    case .blocked: return .blocked
    }
    guard epoch == revisionEpoch, var tracked = revision else { return .blocked }
    guard let current = textValue(target) else { return blocked("target_value_unavailable") }
    guard let selection = selectedRange(target) else { return blocked("selection_unavailable") }
    if !liveRevisionWritten,
       let refreshed = tracked.startingAtCurrentCaret(value: current, selection: selection) {
      // Some web fields finish updating their AX value after Fn-down. Since no
      // text has been sent and both selections are empty, nothing is overwritten.
      tracked = refreshed
      revision = refreshed
      initialRange = CFRange(location: selection.location, length: 0)
    } else {
      guard current.utf16.elementsEqual(tracked.expectedValue.utf16) else {
        return blocked("target_value_changed", observedValue: current)
      }
      if liveRevisionWritten {
        guard tracked.acceptsSelection(selection, observed: observedLiveSelection)
          || (cancelling && selection == tracked.range) else {
          return blocked("selection_changed_\(selection.location)_\(selection.length)")
        }
      } else if selection != tracked.range {
        return blocked("selection_changed_\(selection.location)_\(selection.length)")
      }
    }
    guard let mutation = tracked.mutation(currentValue: current, replacement: text,
      preserveSuffix: rangeSettable.boolValue) else {
      return blocked("target_value_changed")
    }
    if mutation.resultingValue.utf16.elementsEqual(current.utf16) {
      liveRevisionStatus = "verified_unchanged"
      return .updated
    }
    let keyboard = !canWriteAX
    let desiredSelection = keyboard
      ? NSRange(location: mutation.editRange.location + mutation.editRange.length, length: 0)
      : mutation.editRange
    guard let editSpan = Range(mutation.editRange, in: current) else { return blocked("invalid_edit_span") }
    let deletedCharacters = keyboard ? current[editSpan].count : 0
    guard deletedCharacters <= 4096 else { return blocked("revision_too_large") }
    guard selection == desiredSelection || (rangeSettable.boolValue && select(desiredSelection, in: target)) else {
      return liveRevisionConfirmed ? blocked(rangeSettable.boolValue ? "range_write_failed" : "ax_range_not_writable") : .unsupported
    }
    // AX selection is asynchronous in web editors. Never type until it is read
    // back, and never retry an ambiguous text write as an additional insertion.
    for _ in 0..<8 {
      if selectedRange(target) == desiredSelection { break }
      try? await Task.sleep(for: .milliseconds(10))
    }
    guard epoch == revisionEpoch else { return .blocked }
    guard stillFocused(target) else { return blocked("focus_changed_before_write") }
    guard let preparedValue = textValue(target) else { return blocked("value_unavailable_before_write") }
    if !preparedValue.utf16.elementsEqual(current.utf16) {
      if !cancelling,
        let refreshed = preparation.refresh(tracked, value: preparedValue, selection: selectedRange(target),
          writesIssued: liveRevisionWritten, sameTarget: stillFocused(target)) {
        revision = refreshed
        initialRange = CFRange(location: refreshed.range.location, length: 0)
        // No AX text write, deletion or Unicode key has been issued. Recompute
        // from the settled value instead of dropping the whole utterance.
        return await reviseLive(text, finalizing: finalizing)
      }
      return blocked("value_changed_before_write", observedValue: preparedValue)
    }
    let preparedSelection = selectedRange(target)
    guard preparedSelection == desiredSelection else {
      if !cancelling,
        let refreshed = preparation.refresh(tracked, value: preparedValue, selection: preparedSelection,
          writesIssued: liveRevisionWritten, sameTarget: stillFocused(target)) {
        revision = refreshed
        initialRange = CFRange(location: refreshed.range.location, length: 0)
        // The editor can settle its caret without changing AXValue. This is
        // still before the first text/deletion event: prepare again from that
        // collapsed caret, sharing the same two-refresh budget as value changes.
        return await reviseLive(text, finalizing: finalizing)
      }
      return blocked("selection_changed_during_write")
    }
    pendingWrite = PendingDictationWrite(before: tracked, mutation: mutation,
      issuedAt: ProcessInfo.processInfo.systemUptime,
      allowsInitialValueRefresh: !liveRevisionConfirmed,
      allowsIntermediateKeyboardInput: keyboard)
    pendingKeyboard = !canWriteAX
    pendingTrace = !cancelling
    liveRevisionChosen = true
    liveRevisionWritten = true
    if !cancelling { onWriteEvent?(.issued(text, method: canWriteAX ? "ax" : "keyboard")) }
    if canWriteAX {
      guard AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString,
        mutation.editReplacement as CFTypeRef) == .success else {
        pendingWrite = nil
        return blocked("ax_write_failed")
      }
    } else {
      guard postBackspaces(deletedCharacters) else { return blocked("keyboard_delete_failed") }
      let sent = mutation.editReplacement.isEmpty || typeReplacement(mutation.editReplacement)
      guard sent else { return blocked("keyboard_write_failed") }
    }
    switch await settlePending(in: target, attempts: finalizing || cancelling ? 20 : 3) {
    case .ready: return .updated
    case .waiting: return finalizing || cancelling ? blocked("editor_write_timeout") : .updated
    case .blocked: return .blocked
    }
  }
  @discardableResult func cancelLiveRevision() -> Task<Void, Never>? {
    revisionEpoch += 1
    guard liveRevisionWritten else { return nil }
    let epoch = revisionEpoch
    let original = originalSelection
    return Task { [weak self] in
      try? await Task.sleep(for: .milliseconds(60))
      guard let self, self.revisionEpoch == epoch else { return }
      _ = await self.reviseLive(original, cancelling: true)
    }
  }
  func lockTarget(readContext: Bool, caretGeneration: UInt64? = nil) {
    let interaction = caretGeneration ?? DictationCaretInteractions.shared.generation
    targetIdentity = UUID()
    caretWriter = nil
    targetSignature = nil
    rememberedTarget = nil
    writesOnceAtRelease = false
    caretOutsideValue = false
    revisionEpoch += 1
    liveRevisionConfirmed = false
    observedLiveSelection = nil
    axWriteUnavailable = false
    target = nil
    targetPlaceholder = nil
    beforeText = ""
    windowTitle = ""
    writeFailed = false
    insertedUTF16 = 0
    initialRange = nil
    revision = nil
    pendingWrite = nil
    liveRevisionChosen = false
    liveRevisionWritten = false
    originalSelection = ""
    liveRevisionStatus = "not_attempted"
    writeObservation = [:]
    focusObservation = [:]
    preparation = InitialDictationPreparation()
    rule = AppRules.rule(NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "")
    secure = IsSecureEventInputEnabled()
    let front = NSWorkspace.shared.frontmostApplication
    targetPID = front?.processIdentifier ?? 0
    appName = front?.localizedName ?? ""
    bundleIdentifier = front?.bundleIdentifier ?? ""
    targetIsBrowser = DictationBrowsers.contains(bundleIdentifier: bundleIdentifier, bundleURL: front?.bundleURL)
    focusFault = DictationFocusProbe.shared.take(bundle: bundleIdentifier)
    focusRecovery = DictationFocusRecovery(pid: targetPID, caretGeneration: interaction)
    focusReadContext = readContext
    focusRecoveryObservation = [:]
    bridgeAttempted = false
    let frameworks = front?.bundleURL.flatMap {
      try? FileManager.default.contentsOfDirectory(at: $0.appendingPathComponent("Contents/Frameworks"),
        includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])
    }?.filter { $0.pathExtension == "framework" } ?? []
    electronBridge = DictationAccessibilityBridge.shouldEnable(application: bundleIdentifier,
      frameworkNames: frameworks.map(\.lastPathComponent),
      frameworkIdentifiers: frameworks.compactMap { Bundle(url: $0)?.bundleIdentifier },
      principalClass: front?.bundleURL.flatMap { Bundle(url: $0)?.object(forInfoDictionaryKey: "NSPrincipalClass") as? String } ?? "")
    focusRecoveryObservation["bridge_supported"] = electronBridge ? 1 : 0
    acquireFocusedTarget(injectedMissingFocus() ?? DictationFocusLookup.read(pid: targetPID, enableBridge: false),
      readContext: readContext, interaction: interaction)
  }
  private func injectedMissingFocus() -> DictationFocusLookup? {
    guard var fault = focusFault, fault.consume() else { return nil }
    focusFault = fault
    focusRecoveryObservation["controlled_reproduction"] = 1
    focusRecoveryObservation["injected_no_value"] = fault.injected
    return DictationFocusLookup(result: .noValue, element: nil, bridgeResult: nil)
  }
  private var canRecoverMissingFocus: Bool {
    target == nil && focusRecovery != nil && [.noValue, .cannotComplete].contains(focusError)
      && !liveRevisionWritten && !writeFailed && !secure
  }
  func prepareFinalTarget() async {
    if commitsFinalOnly { liveRevisionChosen = true }
    guard canRecoverMissingFocus else { return }
    let identity = targetIdentity
    let epoch = revisionEpoch
    await recoverMissingFocus(finalizing: true)
    guard identity == targetIdentity, epoch == revisionEpoch, !Task.isCancelled else { return }
    // Also cover final-only dictation: reserve the verified path rather than
    // attempting an unobserved fallback when initial focus was unavailable.
    liveRevisionChosen = true
  }
  private func recoverMissingFocus(finalizing: Bool) async {
    let identity = targetIdentity
    let epoch = revisionEpoch
    await DictationFocusRetry.run(finalizing: finalizing) { [self] in
      guard identity == targetIdentity, epoch == revisionEpoch else { return false }
      return await recoverMissingFocusOnce(finalizing: finalizing)
    }
  }
  private func recoverMissingFocusOnce(finalizing: Bool) async -> Bool {
    guard canRecoverMissingFocus, !Task.isCancelled, var recovery = focusRecovery,
      recovery.reserve(now: ProcessInfo.processInfo.systemUptime,
        frontPID: NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0,
        caret: DictationCaretInteractions.shared.generation,
        wrote: liveRevisionWritten, secure: secure || IsSecureEventInputEnabled(), finalizing: finalizing)
    else { return false }
    focusRecovery = recovery
    focusRecoveryObservation["attempts"] = recovery.attempts
    let identity = targetIdentity
    let epoch = revisionEpoch
    let lookup: DictationFocusLookup
    if let injected = injectedMissingFocus() {
      lookup = injected
    } else {
      let enableBridge = electronBridge && !bridgeAttempted
      if enableBridge {
        bridgeAttempted = true
        focusRecoveryObservation["bridge_attempted"] = 1
      }
      focusRecoveryObservation["real_queries", default: 0] += 1
      lookup = await DictationFocusLookup.lookup(pid: recovery.pid, enableBridge: enableBridge)
    }
    guard !Task.isCancelled, identity == targetIdentity, epoch == revisionEpoch, !liveRevisionWritten,
      NSWorkspace.shared.frontmostApplication?.processIdentifier == recovery.pid,
      DictationCaretInteractions.shared.generation == recovery.caretGeneration,
      !secure, !IsSecureEventInputEnabled() else { return false }
    if let bridge = lookup.bridgeResult { focusRecoveryObservation["bridge_result"] = Int(bridge.rawValue) }
    focusRecoveryObservation.merge(lookup.observation) { _, new in new }
    focusRecoveryObservation["last_query_result"] = Int(lookup.result.rawValue)
    acquireFocusedTarget(lookup, readContext: focusReadContext, interaction: recovery.caretGeneration)
    if target != nil { focusRecoveryObservation["recovered"] = 1 }
    return canRecoverMissingFocus
  }
  private func acquireFocusedTarget(_ lookup: DictationFocusLookup, readContext: Bool, interaction: UInt64) {
    focusRecoveryObservation.merge(lookup.observation) { _, new in new }
    focusError = lookup.result == .success && lookup.element == nil ? .noValue : lookup.result
    let focusResult = focusError
    focusStatus = secure ? "secure_input" : "focus_query_\(focusResult.rawValue)"
    if focusResult == .success, let element = lookup.element
    {
      target = element
      AXUIElementSetMessagingTimeout(element, 0.08)
      var placeholder: CFTypeRef?
      if AXUIElementCopyAttributeValue(element, "AXPlaceholderValue" as CFString, &placeholder) == .success {
        targetPlaceholder = placeholder as? String
      }
      if targetPlaceholder == nil {
        var count: CFTypeRef?
        var raw: CFTypeRef?
        if AXUIElementCopyAttributeValue(element, kAXNumberOfCharactersAttribute as CFString, &count) == .success,
          (count as? NSNumber)?.intValue == 0,
          AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &raw) == .success,
          let raw = raw as? String, !raw.isEmpty {
          // An explicit zero character count proves this value is presentation
          // text rather than an existing document, even without a placeholder attribute.
          targetPlaceholder = raw
        }
      }
      // A web editor's AX element can belong to a renderer helper process.
      // Keep the foreground host PID for focus checks and application queries.
      var elementPID: pid_t = 0
      AXUIElementGetPid(element, &elementPID)
      var selected: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &selected)
      if let selected, CFGetTypeID(selected) == AXValueGetTypeID() {
        var range = CFRange()
        if AXValueGetValue(unsafeBitCast(selected, to: AXValue.self), .cfRange, &range) {
          initialRange = range
        }
      }
      var elementRole: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXRoleAttribute as CFString, &elementRole)
      if !["AXTextField", "AXTextArea", "AXComboBox"].contains(elementRole as? String ?? "")
        && initialRange == nil
      {
        target = nil
        focusStatus = "non_editable_\(elementRole as? String ?? "unknown")"
      } else {
        focusStatus = elementPID == targetPID ? "editable" : "editable_remote_renderer"
      }
      var role: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXSubroleAttribute as CFString, &role)
      if (role as? String) == "AXSecureTextField" { secure = true }
      if secure { focusStatus = "secure_input" }
      if !secure, let value = textValue(element), let selection = selectedRange(element) {
        initialRange = CFRange(location: selection.location, length: selection.length)
        revision = TrackedTextRevision(value: value, range: selection)
        if let span = Range(selection, in: value) { originalSelection = String(value[span]) }
        let keyboard = DictationKeyboardCompatibility.usesOwnedCaret(application: bundleIdentifier, method: rule.method)
        if keyboard, revision == nil, let lock = DictationKeyboardCompatibility.lock(
          application: bundleIdentifier, value: value, selection: selection) {
          revision = lock.revision
          caretOutsideValue = !lock.caretInsideValue
        }
        if keyboard, let revision {
          let identity = targetIdentity
          let reader = FocusedEditorReader(element: element, pid: targetPID, placeholder: targetPlaceholder)
          // Two more facts about this same element name the kind of field it
          // is. A page's hidden input differs from its ordinary text boxes.
          var domIdentifier: CFTypeRef?
          var domClasses: CFTypeRef?
          AXUIElementCopyAttributeValue(element, "AXDOMIdentifier" as CFString, &domIdentifier)
          AXUIElementCopyAttributeValue(element, "AXDOMClassList" as CFString, &domClasses)
          let signature = DictationTargetSignature(application: bundleIdentifier,
            role: elementRole as? String ?? "", domIdentifier: domIdentifier as? String ?? "",
            domClasses: domClasses as? [String] ?? [])
          targetSignature = signature
          rememberedTarget = memory.state(for: signature)
          var confirmationWindow = 1.2
          if case .onceAtRelease(let known) = DictationKeyboardCompatibility.commit(
            application: bundleIdentifier, browser: targetIsBrowser, remembered: rememberedTarget,
            caretInsideValue: !caretOutsideValue) {
            writesOnceAtRelease = true
            // A field already known to hide its text is not waited on for long.
            if known { confirmationWindow = 0.25 }
          }
          caretWriter = CaretOwnedDictationWriter(revision: revision, commitsFinalOnly: commitsFinalOnly,
            acceptsUnconfirmedFinal: writesOnceAtRelease, finalConfirmationWindow: confirmationWindow,
            allowed: { [weak self] in
              guard let self, self.targetIdentity == identity,
                DictationCaretInteractions.shared.generation == interaction else { return false }
              return !self.secure && !IsSecureEventInputEnabled()
                && NSWorkspace.shared.frontmostApplication?.processIdentifier == self.targetPID
            }, read: { await reader.snapshot() },
            type: { [weak self] in self?.typeUnicode($0) ?? false },
            delete: { [weak self] in self?.postBackspaces($0) ?? false },
            event: { [weak self] in self?.onWriteEvent?($0) })
        }
      }
      if readContext && rule.readContext && !secure {
        let app = AXUIElementCreateApplication(targetPID)
        var window: CFTypeRef?
        if AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute as CFString, &window)
          == .success, let window
        {
          var title: CFTypeRef?
          AXUIElementCopyAttributeValue(
            unsafeBitCast(window, to: AXUIElement.self), kAXTitleAttribute as CFString, &title)
          windowTitle = title as? String ?? ""
        }
        var value: CFTypeRef?
        AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &value)
        var rangeValue: CFTypeRef?
        AXUIElementCopyAttributeValue(
          element, kAXSelectedTextRangeAttribute as CFString, &rangeValue)
        if let raw = value as? String {
          let text = EditorTextValue.actual(raw, placeholder: targetPlaceholder)
          var range = CFRange()
          var location = (text as NSString).length
          if let rangeValue, CFGetTypeID(rangeValue) == AXValueGetTypeID(),
            AXValueGetValue(unsafeBitCast(rangeValue, to: AXValue.self), .cfRange, &range)
          {
            location = range.location
            initialRange = range
          }
          if EditorTextValue.isPlaceholder(raw, placeholder: targetPlaceholder) {
            location = 0
            initialRange = CFRange(location: 0, length: 0)
          }
          beforeText = (text as NSString).substring(to: min(location, (text as NSString).length))
          beforeText = String(beforeText.suffix(200))
        }
      }
    }
  }
  @discardableResult func insert(_ text: String) -> String? {
    guard !text.isEmpty else { return nil }
    func fail(_ message: String) -> String {
      writeFailed = true
      onWriteEvent?(.blocked("direct_write_failed"))
      return message
    }
    guard !writeFailed else { return String(localized: "输入未完成，完整结果会留在听写页") }
    guard rule.enabled else { return fail(String(localized: "此应用已关闭听写")) }
    guard !secure && !IsSecureEventInputEnabled() else { return fail(String(localized: "安全输入已开启，无法输入到密码框")) }
    guard let target else { return fail(String(localized: "没有找到可以输入的位置，完整结果会留在听写页")) }
    guard stillFocused(target) else { return fail(String(localized: "目标输入区已切换，完整结果会留在听写页")) }
    var settable: DarwinBoolean = false
    if !axWriteUnavailable, ["auto", "ax"].contains(rule.method),
      AXUIElementIsAttributeSettable(target, kAXSelectedTextAttribute as CFString, &settable)
        == .success && settable.boolValue,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, text as CFTypeRef)
        == .success
    {
      insertedUTF16 += text.utf16.count
      onWriteEvent?(.issued(text, method: "ax_unverified"))
      return nil
    }
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == targetPID else {
      return fail(String(localized: "目标窗口已切换，完整结果会留在听写页"))
    }
    // Legacy paste rules also use direct keyboard input. Dictation must never
    // read or write the clipboard, including temporary clipboard leases.
    if ["auto", "unicode", "paste"].contains(rule.method), typeUnicode(text) {
      insertedUTF16 += text.utf16.count
      onWriteEvent?(.issued(text, method: "keyboard_unverified"))
      return nil
    }
    return fail(String(localized: "所选的输入方式不可用，完整结果会留在听写页"))
  }
  func caretRect() -> CGRect? {
    guard let target, let initialRange, !secure else { return nil }
    var range = initialRange
    guard let value = AXValueCreate(.cfRange, &range) else { return nil }
    var bounds: CFTypeRef?
    guard
      AXUIElementCopyParameterizedAttributeValue(
        target, kAXBoundsForRangeParameterizedAttribute as CFString, value, &bounds) == .success,
      let bounds, CFGetTypeID(bounds) == AXValueGetTypeID()
    else { return nil }
    var rect = CGRect.zero
    guard AXValueGetValue(unsafeBitCast(bounds, to: AXValue.self), .cgRect, &rect) else {
      return nil
    }
    rect.origin.y = (NSScreen.screens.first?.frame.maxY ?? 0) - rect.maxY
    return rect
  }
  private func postBackspaces(_ count: Int) -> Bool {
    guard count > 0 else { return true }
    guard let source = CGEventSource(stateID: .hidSystemState) else { return false }
    for _ in 0..<count {
      guard let down = CGEvent(keyboardEventSource: source, virtualKey: 51, keyDown: true),
        let up = CGEvent(keyboardEventSource: source, virtualKey: 51, keyDown: false) else { return false }
      for event in [down, up] {
        event.flags = []
        event.setIntegerValueField(.eventSourceUserData, value: EchoInputEvent.tag)
        event.post(tap: .cghidEventTap)
      }
    }
    return true
  }
  private func typeReplacement(_ text: String) -> Bool {
    if !text.isEmpty { return typeUnicode(text) }
    guard let source = CGEventSource(stateID: .hidSystemState),
      let down = CGEvent(keyboardEventSource: source, virtualKey: 51, keyDown: true),
      let up = CGEvent(keyboardEventSource: source, virtualKey: 51, keyDown: false) else { return false }
    for event in [down, up] {
      event.flags = []
      event.setIntegerValueField(.eventSourceUserData, value: EchoInputEvent.tag)
      event.post(tap: .cghidEventTap)
    }
    return true
  }
  private func typeUnicode(_ text: String) -> Bool {
    DictationUnicodeInput.send(text) { $0.post(tap: .cghidEventTap) }
  }
  func replaceInserted(with final: String) -> Bool {
    guard let target, let original = initialRange, insertedUTF16 > 0, !secure,
      stillFocused(target) else {
      return false
    }
    var range = CFRange(location: original.location, length: insertedUTF16)
    guard let value = AXValueCreate(.cfRange, &range),
      AXUIElementSetAttributeValue(target, kAXSelectedTextRangeAttribute as CFString, value)
        == .success,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, final as CFTypeRef)
        == .success
    else {
      return false
    }
    insertedUTF16 = final.utf16.count
    return true
  }
  func copyByUser(_ text: String) {
    pasteboard.clearContents()
    pasteboard.setString(text, forType: .string)
  }
}

nonisolated func echoPhysicalEventCallback(
  _ proxy: CGEventTapProxy, _ type: CGEventType, _ event: CGEvent,
  _ ref: UnsafeMutableRawPointer?
) -> Unmanaged<CGEvent>? {
  guard let ref else { return Unmanaged.passUnretained(event) }
  let service = Unmanaged<HotkeyService>.fromOpaque(ref).takeUnretainedValue()
  let code = event.getIntegerValueField(.keyboardEventKeycode)
  let flags = event.flags.rawValue
  let sourceTag = event.getIntegerValueField(.eventSourceUserData)
  // Unicode/deletion events can be numerous during a correction. They must
  // neither invalidate caret ownership nor enqueue no-op work on the UI actor.
  guard sourceTag != EchoInputEvent.tag else { return Unmanaged.passUnretained(event) }
  var heldSession: HeldDictationSession?
  if sourceTag != EchoInputEvent.tag {
    let timestamp = InputAudioClock.seconds(eventTimestamp: event.timestamp)
    // A Return held for the final words is replayed later; it is not the user
    // taking the caret away from the dictation that is still finishing.
    let deferred = DictationCommitWindow.shared.defers(type: type, code: code)
    if !deferred && (type == .keyDown || type == .leftMouseDown || type == .rightMouseDown || type == .otherMouseDown) {
      DictationCaretInteractions.shared.invalidate()
    }
    if type == .flagsChanged && code == 63 {
      if CGEventFlags(rawValue: flags).contains(.maskSecondaryFn) {
        DictationCommitWindow.shared.end()
        service.fnAudioWindow.press(at: timestamp)
        heldSession = service.secureInput() ? nil : service.fnRecorder.press(at: timestamp)
        if let heldSession { service.visualSignal.begin(heldSession) }
        service.physicalTrace.record("physical_fn_down", session: heldSession,
          timestamp: timestamp, pending: service.fnRecorder.pendingCount)
      } else {
        service.fnAudioWindow.release(at: timestamp)
        heldSession = service.fnRecorder.release(at: timestamp)
        if heldSession != nil { DictationCommitWindow.shared.begin() }
        service.physicalTrace.record("physical_fn_up", session: heldSession,
          timestamp: timestamp, pending: service.fnRecorder.pendingCount)
      }
    } else if type == .keyDown && !deferred {
      service.fnAudioWindow.release(at: timestamp)
      heldSession = service.fnRecorder.release(at: timestamp, cancel: true)
    } else if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
      DictationCaretInteractions.shared.invalidate()
      service.fnAudioWindow.release(at: timestamp)
      heldSession = service.fnRecorder.release(at: timestamp)
      heldSession?.fail("input_monitor_interrupted")
      service.physicalTrace.record("physical_monitor_interrupted", session: heldSession,
        timestamp: timestamp, pending: service.fnRecorder.pendingCount)
    }
  }
  let physicalSession = heldSession
  // Dispatch preserves the physical event order; independent actor tasks may
  // otherwise overtake each other when a quick release and next press arrive.
  DispatchQueue.main.async {
    service.eventSession = physicalSession
    service.handle(type: type, code: code, flags: flags, sourceTag: sourceTag)
    service.eventSession = nil
  }
  return Unmanaged.passUnretained(event)
}

@MainActor final class HotkeyService: ObservableObject {
  @Published private(set) var status = String(localized: "还没有启动")
  @Published private(set) var lastTrigger: Date?
  var onPress: (() -> Void)?
  var onDown: (() -> Void)?
  var onUp: (() -> Void)?
  var onCancel: (() -> Void)?
  var keyCode: Int64 = 63
  var custom = false
  var customCode: Int64 = 49
  var customFlags: UInt64 = CGEventFlags.maskControl.union(.maskAlternate).rawValue
  var toggle = false
  var holdMs = 0
  nonisolated let fnAudioWindow = HeldAudioWindow()
  nonisolated let physicalTrace = PhysicalDictationTrace()
  nonisolated let fnRecorder: HeldDictationRecorder
  nonisolated let visualSignal:WaveAudioSignal
  var eventSession: HeldDictationSession?
  var physicalRecordingEnabled = true
  nonisolated let secureInput: @Sendable () -> Bool
  init(recorder: HeldDictationRecorder = HeldDictationRecorder(),
       visualSignal:WaveAudioSignal = WaveAudioSignal(),
       secureInput: @escaping @Sendable () -> Bool = { IsSecureEventInputEnabled() }) {
    fnRecorder = recorder
    self.visualSignal=visualSignal
    self.secureInput = secureInput
  }
  private var tap: CFMachPort?
  private var source: CFRunLoopSource?
  private var pending: Task<Void, Never>?
  private var active = false
  private var pressed = false
  func start() {
    fnRecorder.configure(enabled: physicalRecordingEnabled && !custom && keyCode == 63 && !toggle
      && AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
      && CGPreflightListenEventAccess())
    guard CGPreflightListenEventAccess() else {
      status = String(localized: "输入监控权限未生效")
      return
    }
    if let tap {
      if !CGEvent.tapIsEnabled(tap: tap) { CGEvent.tapEnable(tap: tap, enable: true) }
      status = CGEvent.tapIsEnabled(tap: tap) ? String(localized: "监听已启动") : String(localized: "快捷键监听没能恢复，请重新打开 Echo")
      return
    }
    let mask =
      (1 << CGEventType.flagsChanged.rawValue) | (1 << CGEventType.keyDown.rawValue)
      | (1 << CGEventType.keyUp.rawValue) | (1 << CGEventType.leftMouseDown.rawValue)
      | (1 << CGEventType.rightMouseDown.rawValue) | (1 << CGEventType.otherMouseDown.rawValue)
    let ref = Unmanaged.passUnretained(self).toOpaque()
    tap = CGEvent.tapCreate(
      tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
      eventsOfInterest: CGEventMask(mask),
      callback: echoPhysicalEventCallback, userInfo: ref)
    if let tap {
      source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
      if let source { InputEventRunLoop.install(source) }
      CGEvent.tapEnable(tap: tap, enable: true)
      installCommitTap()
      status = String(localized: "监听已启动")
    } else {
      status = String(localized: "无法监听快捷键。请在系统设置里检查输入监控权限。")
    }
  }
  /// Active keyboard tap, enabled only while a released dictation finishes.
  private func installCommitTap() {
    guard DictationCommitWindow.shared.tap == nil,
      let commit = CGEvent.tapCreate(
        tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
        eventsOfInterest: CGEventMask((1 << CGEventType.keyDown.rawValue) | (1 << CGEventType.keyUp.rawValue)),
        callback: echoCommitEventCallback, userInfo: nil)
    else { return }
    CGEvent.tapEnable(tap: commit, enable: false)
    if let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, commit, 0) {
      InputEventRunLoop.install(source)
    }
    DictationCommitWindow.shared.tap = commit
  }
  func handle(type: CGEventType, code: Int64, flags: UInt64, sourceTag: Int64 = 0) {
    guard sourceTag != EchoInputEvent.tag else { return }
    if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
      if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
      pending?.cancel()
      pressed = false
      if active { active = false; onUp?() }
      return
    }
    if custom {
      let modifiers = CGEventFlags(rawValue: flags).intersection([
        .maskCommand, .maskControl, .maskAlternate, .maskShift,
      ]).rawValue
      if type == .keyDown && code == customCode && modifiers == customFlags && !pressed {
        pressed = true
        lastTrigger = Date()
        onPress?()
        if toggle {
          active.toggle()
          if active { onDown?() } else { onUp?() }
        } else {
          active = true
          onDown?()
        }
      } else if type == .keyUp && code == customCode {
        pressed = false
        if !toggle && active {
          active = false
          onUp?()
        }
      }
      return
    }
    if type == .keyDown && pressed {
      pending?.cancel()
      pressed = false
      if active {
        active = false
        onCancel?()
      }
      return
    }
    guard type == .flagsChanged, code == keyCode else { return }
    let mask: CGEventFlags =
      keyCode == 63 ? .maskSecondaryFn : keyCode == 61 ? .maskAlternate : .maskCommand
    let down = CGEventFlags(rawValue: flags).contains(mask)
    if down && !pressed {
      pressed = true
      lastTrigger = Date()
      onPress?()
      if toggle {
        active.toggle()
        if active { onDown?() } else { onUp?() }
        return
      }
      if holdMs == 0 {
        active = true
        onDown?()
        return
      }
      pending = Task {
        try? await Task.sleep(for: .milliseconds(holdMs))
        guard !Task.isCancelled, pressed else { return }
        active = true
        onDown?()
      }
    } else if !down {
      let wasPressed = pressed
      pressed = false
      pending?.cancel()
      if !toggle && active {
        active = false
        onUp?()
      } else if !toggle && wasPressed {
        onCancel?()
      }
    }
  }
}

@MainActor final class HUDState: ObservableObject {
  nonisolated let animationSignal:WaveAudioSignal
  init(signal:WaveAudioSignal = WaveAudioSignal()) { animationSignal=signal }
  @Published var text = String(localized: "正在聆听")
  @Published var hypothesis: DictationHypothesis?
  @Published var rms: Double = 0 { didSet { animationSignal.setRMS(rms) } }
  @Published var listening = false { didSet { animationSignal.setListening(listening) } }
  @Published var error = false
  @Published var actionTitle: String?
  var action: (() -> Void)?
}
struct DictationMeter: View {
  @ObservedObject var level: DictationInputLevel
  var active = true
  var body: some View { WaveBars(level: active ? level.rms : 0) }
}
struct WaveBars: View {
  var level: Double
  var color: Color = .accentColor
  var count = 28
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    HStack(spacing: 3) {
      ForEach(0..<count, id: \.self) { i in
        Capsule().fill(color).frame(
          width: 3,
          height: reduceMotion
            ? 4 + min(24, level * 90)
            : 4 + min(27, level * 130) * abs(sin(Double(i) * 1.23 + level * 17)))
      }
    }.frame(height: 32).animation(reduceMotion ? nil : .easeOut(duration: 0.1), value: level)
  }
}
struct HUDView: View {
  @ObservedObject var state: HUDState
  var body: some View {
    ZStack {
      if #available(macOS 15.0, *) {
        MetalWaveView(
          levelProvider: { [signal = state.animationSignal] in signal.level },
          activeProvider: { [signal = state.animationSignal] in signal.isActive })
      } else {
        SiriWaveIOS9(level: state.rms, active: state.listening, failed: state.error)
      }
    }
      .frame(width: DictationHUDMetrics.width, height: DictationHUDMetrics.height)
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(state.error ? state.text : String(localized: "正在聆听"))
  }
}
@MainActor final class HUDController {
  let state:HUDState
  init(signal:WaveAudioSignal = WaveAudioSignal()) { state=HUDState(signal:signal) }
  private(set) var panel: NSPanel?
  private(set) var isPresented = false
  var anchor: CGRect?
  private var dismissal: Task<Void, Never>?
  private var physicalSession: HeldDictationSession?
  private var presentationGeneration=0
  private var armed=false
  var onLifecycle: ((String,UUID?)->Void)?
  func prepare(armed:Bool=false) {
    if panel == nil {
      makePanel();panel?.contentView?.layoutSubtreeIfNeeded()
      panel?.contentView?.setSiriGlassPresented(false)
    }
    if armed,!self.armed {
      if #available(macOS 15.0,*),let content=panel?.contentView as? WaveContainerView {
        self.armed=true
        _=content.renderer?.auditPixels(width:64,height:32,scale:1,light:false,level:0.1)
        content.renderer?.arm(with:state.animationSignal)
        positionPanel()
        panel?.orderFrontRegardless();content.setPresented(true)
      }
    }
  }
  func show(_ text: String,session:HeldDictationSession?=nil) {
    if session == nil,physicalSession?.window.isHeld == true { return }
    if let session { guard session.window.isHeld else { return };state.animationSignal.begin(session) }
    dismissal?.cancel();presentationGeneration+=1;physicalSession=session
    state.text = text
    state.listening = false
    state.rms = 0
    state.hypothesis = nil
    state.error = false
    state.actionTitle = nil
    state.action = nil
    panel?.ignoresMouseEvents = true
    prepare()
    positionPanel()
    panel?.contentView?.layoutSubtreeIfNeeded()
    isPresented = true
    if !armed || panel?.isVisible != true {
      panel?.orderFrontRegardless()
      panel?.contentView?.setSiriGlassPresented(true)
    }
    onLifecycle?("present",session?.id)
  }
  private func positionPanel() {
    if UserDefaults.standard.string(forKey: "hudPosition") == "caret", let anchor {
      let screen = NSScreen.screens.first(where: { $0.frame.intersects(anchor) }) ?? NSScreen.main
      let f = screen?.visibleFrame ?? .zero
      panel?.setFrameOrigin(
        NSPoint(
          x: min(max(anchor.minX, f.minX), f.maxX - DictationHUDMetrics.width),
          y: min(max(anchor.minY - DictationHUDMetrics.height - 8, f.minY), f.maxY - DictationHUDMetrics.height)))
    } else if let screen = NSScreen.main {
      let f = screen.visibleFrame
      panel?.setFrameOrigin(NSPoint(x: f.midX - DictationHUDMetrics.width / 2, y: f.minY))
    }
  }
  private func makePanel() {
      let p = NSPanel(
        contentRect: NSRect(x: 0, y: 0, width: DictationHUDMetrics.width, height: DictationHUDMetrics.height),
        styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
      p.isExcludedFromWindowsMenu=true
      p.isFloatingPanel = true
      p.hidesOnDeactivate = false
      p.canHide = false
      p.level = .floating
      p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
      p.backgroundColor = .clear
      p.isOpaque = false
      p.hasShadow = false
      p.animationBehavior = .none
      p.ignoresMouseEvents = true
      let host:NSView
      if #available(macOS 15.0,*),let wave=WaveRenderer.makeView(),
         let renderer=WaveRenderer(view:wave,levelProvider:{ [signal=state.animationSignal] in signal.level },
           activeProvider:{ [signal=state.animationSignal] in signal.isActive }) {
        let content=WaveContainerView(waveView:wave);content.renderer=renderer
        content.setAccessibilityElement(true);content.setAccessibilityLabel(String(localized: "正在聆听"))
        host=content
      } else {
        let fallback=NSHostingView(rootView:HUDView(state:state));fallback.sizingOptions=[];host=fallback
      }
      host.wantsLayer = true
      host.layer?.isOpaque = false
      host.layer?.backgroundColor = NSColor.clear.cgColor
      host.layer?.shadowOpacity = 0
      p.contentView = host
      panel = p
    }
  func release(_ session:HeldDictationSession) {
    guard physicalSession === session,!session.window.isHeld,isPresented else { return }
    isPresented=false;state.listening=false;state.rms=0;state.hypothesis=nil
    dismissal?.cancel()
    let generation=presentationGeneration
    onLifecycle?("exit",session.id)
    dismissal=Task { [weak self] in
      try? await Task.sleep(for:.seconds(WavePresenceMotion.dismissalDelay))
      guard !Task.isCancelled,let self,self.presentationGeneration == generation,
        self.physicalSession === session,!session.window.isHeld else { return }
      self.removePanel()
    }
  }
  func hide() {
    if let session=physicalSession {
      if !session.window.isHeld { release(session) }
      return
    }
    removePanel()
  }
  private func removePanel() {
    let id=physicalSession?.id
    isPresented=false
    if !armed { panel?.orderOut(nil);panel?.contentView?.setSiriGlassPresented(false) }
    state.listening=false;state.rms=0;dismissal?.cancel();physicalSession=nil
    onLifecycle?("hidden",id)
  }
  func offer(_ text: String, button: String, action: @escaping () -> Void) {
    guard isPresented,physicalSession == nil else { return }
    show(text)
    state.actionTitle = button
    state.action = { [weak self] in
      action()
      self?.hide()
    }
    panel?.ignoresMouseEvents = false
    dismissal = Task {
      try? await Task.sleep(for: .seconds(12))
      guard !Task.isCancelled else { return }
      self.hide()
    }
  }
  func finish(_ text: String, error: Bool = false) {
    if let session=physicalSession { release(session);return }
    state.listening = false
    state.rms = 0
    state.hypothesis = nil
    state.text = text
    state.error = error
    dismissal?.cancel()
    dismissal = Task {
      try? await Task.sleep(for: .seconds(error ? 3 : 0.3))
      guard !Task.isCancelled else { return }
      self.hide()
    }
  }
}
