import AVFoundation
import Darwin
import Foundation

/// Cancellation-safe, bounded backpressure for the WebSocket reader. A
/// blocking DispatchSemaphore could outlive the stream when stop raced a full
/// audio queue; disposing it with a waiter trapped the app in libdispatch.
final class PCMBufferSlots: @unchecked Sendable {
  private let lock = NSLock()
  private let capacity: Int
  private var available: Int
  private var stopped = false
  private var waiters: [CheckedContinuation<Bool, Never>] = []

  init(capacity: Int) {
    self.capacity = max(1, capacity)
    self.available = max(1, capacity)
  }

  func acquire() async -> Bool {
    await withCheckedContinuation { continuation in
      lock.lock()
      if stopped {
        lock.unlock()
        continuation.resume(returning: false)
      } else if available > 0 {
        available -= 1
        lock.unlock()
        continuation.resume(returning: true)
      } else {
        waiters.append(continuation)
        lock.unlock()
      }
    }
  }

  func release() {
    lock.lock()
    guard !stopped else { lock.unlock(); return }
    let waiter = waiters.isEmpty ? nil : waiters.removeFirst()
    if waiter == nil { available = min(capacity, available + 1) }
    lock.unlock()
    waiter?.resume(returning: true)
  }

  func stop() {
    lock.lock()
    stopped = true
    let pending = waiters
    waiters.removeAll(keepingCapacity: false)
    lock.unlock()
    pending.forEach { $0.resume(returning: false) }
  }

  var waitingCount: Int {
    lock.lock()
    defer { lock.unlock() }
    return waiters.count
  }
}

/// Bounded, in-memory tuning. Do not read a history file on the UI thread or
/// learn a deceptively small budget from an interrupted/very short utterance.
final class PCMStartupBuffer: @unchecked Sendable {
  static let shared = PCMStartupBuffer()
  private let lock = NSLock()
  private var milliseconds = 600.0
  private var lastPressure: UInt32?
  var value: Double { lock.lock(); defer { lock.unlock() }; return milliseconds }
  func selected(pressure: UInt32?) -> Double {
    lock.lock()
    defer { lock.unlock() }
    if let pressure, [1, 2, 4].contains(pressure) { lastPressure = pressure }
    // A quiet earlier reply must not leave only 400ms when a new warning
    // arrives. Unknown readings retain the last known pressure state.
    if lastPressure == 2 || lastPressure == 4 { milliseconds = 800 }
    return milliseconds
  }
  func observe(requiredMs: Double, durationMs: Double) {
    guard requiredMs.isFinite, durationMs.isFinite else { return }
    let desired = min(800, max(400, requiredMs + 100))
    lock.lock()
    defer { lock.unlock() }
    if lastPressure == 2 || lastPressure == 4 { milliseconds = 800 }
    else if desired > milliseconds { milliseconds = desired }
    else if durationMs >= 8000 { milliseconds = max(desired, milliseconds - 50) }
  }
}

/// The graph is configured by AudioPlayback on the main actor. Only PCM
/// conversion, buffer scheduling and completion accounting live on this queue.
/// No capture/graph mutation or synchronous UI callback is allowed here.
final class PCMPlaybackSink: @unchecked Sendable {
  enum Event: Sendable {
    case started(Double)
    case segment(Int)
    case finished(Double, Bool)
  }
  struct Snapshot: Sendable, Codable {
    var scheduled = 0
    var played = 0
    var maximumOutstandingBuffers = 0
    var firstScheduledMs: Double?
    var firstPlayedStartMs: Double?
    var lastPlayedMs: Double?
    var maximumDispatchMs = 0.0
    var maximumSupplyGapMs = 0.0
    var totalSupplyGapMs = 0.0
    var maximumUnbufferedSupplyDeficitMs = 0.0
    var startupBufferMs = 0.0
    var samples = 0
  }
  private let queue = DispatchQueue(label: "VoiceDock streaming PCM", qos: .userInteractive)
  private let player: AVAudioPlayerNode
  private let format: AVAudioFormat
  private let notify: @Sendable (Event) -> Void
  private var startupBufferMs: Double
  private let learnsStartupBuffer: Bool
  private static let maximumOutstandingBuffers = 24
  private let bufferSlots = PCMBufferSlots(capacity: maximumOutstandingBuffers)
  private let stopLock = NSLock()
  private var stopRequested = false
  private var cancelled = false
  private var expectingMore = true
  private var didStart = false
  private var didFinish = false
  private var queued = 0
  private var segments = Set<Int>()
  private var state = Snapshot()
  private var supplyEndMs: Double?
  private var session = ""
  private var recorded = false
  private static let history = DictationTraceWriter(directory:
    AppPaths.dataDirectory.appendingPathComponent("logs"), limit: 1024 * 1024, name: "playback-history")

  private struct Receipt: Encodable {
    let session: String
    let created_at: Double
    let cancelled: Bool
    let playback: Snapshot
  }
  private func record(cancelled: Bool) {
    guard !recorded, !session.isEmpty else { return }
    recorded = true
    if var data = try? JSONEncoder().encode(Receipt(session: session,
      created_at: Date().timeIntervalSince1970, cancelled: cancelled, playback: state)) {
      data.append(0x0A)
      Self.history.append(data)
    }
  }
  func associate(session: String) {
    queue.async { [self] in self.session = String(session.prefix(100)) }
  }

  init(player: AVAudioPlayerNode, format: AVAudioFormat, startupBufferMs: Double? = nil,
       notify: @escaping @Sendable (Event) -> Void) {
    self.player = player
    self.format = format
    self.notify = notify
    let selected = startupBufferMs ?? PCMStartupBuffer.shared.selected(pressure: Self.systemPressure())
    self.startupBufferMs = selected.isFinite ? min(800, max(0, selected)) : 600
    self.learnsStartupBuffer = startupBufferMs == nil
    state.startupBufferMs = self.startupBufferMs
  }
  private static func systemPressure() -> UInt32? {
    var level: UInt32 = 0
    var size = MemoryLayout<UInt32>.size
    guard sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, nil, 0) == 0,
      size == MemoryLayout<UInt32>.size, [1, 2, 4].contains(level) else { return nil }
    return level
  }
  func reserveStartupBuffer(milliseconds: Double) {
    guard milliseconds.isFinite, milliseconds >= 0 else { return }
    queue.async { [self] in
      guard !cancelled, !didFinish, state.firstScheduledMs == nil else { return }
      startupBufferMs = max(startupBufferMs, min(4000, milliseconds))
      state.startupBufferMs = startupBufferMs
    }
  }
  func append(_ data: Data, segment: Int) async {
    let arrived = ProcessInfo.processInfo.systemUptime * 1000
    guard await bufferSlots.acquire() else { return }
    queue.async { [self] in
      guard !cancelled, !didFinish else { bufferSlots.release(); return }
      let count = data.count / 2
      guard count > 0,
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)),
        let samples = buffer.floatChannelData?[0] else { bufferSlots.release(); return }
      buffer.frameLength = AVAudioFrameCount(count)
      data.withUnsafeBytes { raw in
        for index in 0..<count {
          samples[index] = Float(Int16(littleEndian:
            raw.loadUnaligned(fromByteOffset: index * 2, as: Int16.self))) / 32768
        }
      }
      let now = ProcessInfo.processInfo.systemUptime * 1000
      state.maximumDispatchMs = max(state.maximumDispatchMs, now - arrived)
      let first = state.firstScheduledMs == nil
      if first {
        // Loading the voice can create pressure after this sink was opened.
        // Refresh before scheduling the first buffer, never during playback.
        if learnsStartupBuffer {
          startupBufferMs = max(startupBufferMs,
            PCMStartupBuffer.shared.selected(pressure: Self.systemPressure()))
          state.startupBufferMs = startupBufferMs
        }
        state.firstScheduledMs = now
      }
      // Keep the original clock too: resetting the deadline after each hole
      // hides cumulative supply debt and understates the startup buffer needed.
      let unbufferedEnd = state.firstScheduledMs! + Double(state.samples) / 24
      state.maximumUnbufferedSupplyDeficitMs = max(state.maximumUnbufferedSupplyDeficitMs,
        now - unbufferedEnd)
      state.scheduled += 1
      state.samples += count
      queued += 1
      state.maximumOutstandingBuffers = max(state.maximumOutstandingBuffers, queued)
      let duration = Double(count) / 24
      if let supplyEndMs {
        let gap = max(0, now - supplyEndMs)
        state.maximumSupplyGapMs = max(state.maximumSupplyGapMs, gap)
        state.totalSupplyGapMs += gap
      }
      supplyEndMs = max(supplyEndMs ?? (now + startupBufferMs), now) + duration
      // Schedule on the audio host clock. The existing player/render thread
      // starts this buffer without a UI callback, polling loop, or complete file.
      let start = first && startupBufferMs > 0 ? AVAudioTime(hostTime:
        mach_absolute_time() + AVAudioTime.hostTime(forSeconds: startupBufferMs / 1000)) : nil
      player.scheduleBuffer(buffer, at: start, completionCallbackType: .dataPlayedBack) {
        @Sendable [weak self] _ in
        let end = ProcessInfo.processInfo.systemUptime * 1000
        self?.completed(segment: segment, duration: duration, end: end)
      }
    }
  }
  private func completed(segment: Int, duration: Double, end: Double) {
    queue.async { [self] in
      guard !cancelled else { return }
      if !didStart {
        didStart = true
        state.firstPlayedStartMs = end - duration
        notify(.started(end - duration))
      }
      if segments.insert(segment).inserted { notify(.segment(segment)) }
      queued = max(0, queued - 1)
      state.played += 1
      state.lastPlayedMs = end
      bufferSlots.release()
      finishIfDrained()
    }
  }
  private func finishIfDrained() {
    guard !cancelled, !expectingMore, queued == 0, !didFinish else { return }
    didFinish = true
    if learnsStartupBuffer && state.samples > 0 {
      PCMStartupBuffer.shared.observe(requiredMs: state.maximumUnbufferedSupplyDeficitMs,
        durationMs: Double(state.samples) / 24)
    }
    record(cancelled: false)
    notify(.finished(ProcessInfo.processInfo.systemUptime * 1000, didStart))
  }
  func finish() {
    queue.async { [self] in
      expectingMore = false
      finishIfDrained()
    }
  }
  func stop() {
    // Drain already submitted scheduling work before the owner detaches the
    // player. Late completion blocks see cancelled and cannot finish a retry.
    stopLock.lock()
    stopRequested = true
    stopLock.unlock()
    bufferSlots.stop()
    queue.sync { cancelled = true; record(cancelled: true) }
  }
  func snapshot() -> Snapshot { queue.sync { state } }
}

enum SpeechSocketPackets {
  enum Notice: Sendable {
    case firstAudio(Double)
    case event(String)
  }
  static func messages(_ socket: URLSessionWebSocketTask, sink: PCMPlaybackSink)
    -> AsyncThrowingStream<Notice, Error> {
    AsyncThrowingStream { continuation in
      let reader = Task.detached(priority: .userInitiated) {
        var segment = 0
        var receivedAudio = false
        do {
          while !Task.isCancelled {
            switch try await socket.receive() {
            case .data(let pcm):
              if !receivedAudio {
                receivedAudio = true
                continuation.yield(.firstAudio(ProcessInfo.processInfo.systemUptime))
              }
              await sink.append(pcm, segment: segment)
            case .string(let text):
              let data = Data(text.utf8)
              let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
              let kind = event?["type"] as? String
              if kind == "playback_plan", let milliseconds = event?["startup_buffer_ms"] as? Double {
                sink.reserveStartupBuffer(milliseconds: milliseconds)
              }
              if let session = event?["session_id"] as? String { sink.associate(session: session) }
              if kind == "segment" { segment = event?["index"] as? Int ?? 0 }
              if kind == "done" { sink.finish() }
              continuation.yield(.event(text))
              if kind == "done" || kind == "cancelled" || kind == "error" {
                continuation.finish()
                return
              }
            @unknown default: break
            }
          }
          continuation.finish(throwing: CancellationError())
        } catch { continuation.finish(throwing: error) }
      }
      continuation.onTermination = { @Sendable _ in
        reader.cancel()
        socket.cancel(with: .normalClosure, reason: nil)
      }
    }
  }
}
