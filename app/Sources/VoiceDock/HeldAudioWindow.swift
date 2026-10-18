import Foundation
import AVFoundation

/// Keep physical release detection independent of slow editor accessibility calls.
/// The process owns the event tap for its entire lifetime.
final class InputEventRunLoop: @unchecked Sendable {
  private let source: CFRunLoopSource
  private init(_ source: CFRunLoopSource) { self.source = source }
  static func install(_ source: CFRunLoopSource) {
    let worker = InputEventRunLoop(source)
    let thread = Thread {
      CFRunLoopAddSource(CFRunLoopGetCurrent(), worker.source, .commonModes)
      CFRunLoopRun()
    }
    thread.name = "VoiceDock physical input"
    thread.qualityOfService = .userInteractive
    thread.start()
  }
}

/// Physical-key timestamps gate microphone samples independently of UI work.
final class HeldAudioWindow: @unchecked Sendable {
  private let lock = NSLock()
  private var down: Int64?
  private var up: Int64?
  private var sequence = 0
  func press(at seconds: Double) {
    lock.lock(); defer { lock.unlock() }
    guard down == nil || up != nil else { return }
    sequence += 1
    down = Int64((seconds * 1_000_000_000).rounded())
    up = nil
  }
  func release(at seconds: Double) {
    lock.lock(); defer { lock.unlock() }
    guard let down, up == nil else { return }
    up = max(down, Int64((seconds * 1_000_000_000).rounded()))
  }
  var isHeld: Bool {
    lock.lock(); defer { lock.unlock() }
    return down != nil && up == nil
  }
  var generation: Int {
    lock.lock(); defer { lock.unlock() }
    return sequence
  }
  func allowedSamples(start: Double, count: Int, sampleRate: Double, generation: Int? = nil) -> Range<Int>? {
    lock.lock(); defer { lock.unlock() }
    guard let down, count > 0, sampleRate > 0,
      generation == nil || generation == sequence else { return nil }
    let startNS = Int64((start * 1_000_000_000).rounded())
    let rate = Int64(sampleRate.rounded())
    guard rate > 0 else { return nil }
    func offset(_ boundary: Int64) -> Int {
      let delta = boundary - startNS
      guard delta > 0 else { return 0 }
      guard delta < (Int64(count) * 1_000_000_000 / rate) + 1 else { return count }
      return min(count, Int((delta * rate + 999_999_999) / 1_000_000_000))
    }
    let lower = offset(down)
    let upper = up.map(offset) ?? count
    return lower < upper ? lower..<upper : nil
  }
}

enum InputAudioClock {
  static func seconds(eventTimestamp: UInt64, hostNow: UInt64 = mach_absolute_time()) -> Double {
    let now = AVAudioTime.seconds(forHostTime: hostNow)
    let event = Double(eventTimestamp) / 1_000_000_000
    // Synthetic events can have a zero timestamp. A callback-time fallback is
    // still immediate and does not depend on the potentially busy main thread.
    return eventTimestamp > 0 && abs(event - now) < 2 ? min(now, event) : now
  }
}
