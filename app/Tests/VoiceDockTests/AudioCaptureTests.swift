import AVFoundation
import AppKit
import XCTest

@testable import VoiceDock

final class AudioCaptureTests: XCTestCase {
  @MainActor func testAudioCallbackRunsOffMainActorAndProducesPCMFrames() async throws {
    let received = RecordingBuffer()
    let format = AVAudioFormat(
      commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false)!
    let box = try AudioConverterBox(input: format) { frame, _ in received.append(frame) }
    let callback: @Sendable () -> Void = {
      let buffer = AVAudioPCMBuffer(
        pcmFormat: AVAudioFormat(
          commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false)!,
        frameCapacity: 4800)!
      buffer.frameLength = 4800
      buffer.floatChannelData![0].initialize(repeating: 0.1, count: 4800)
      box.process(buffer)
    }
    await Task.detached(operation: callback).value
    XCTAssertGreaterThanOrEqual(received.take().count, 640)
    XCTAssertEqual(received.take().count % 640, 0)
  }
  @MainActor func testNoPrebufferIsReplayedAndParkDropsLaterFrames() {
    let ring = AudioRing()
    let received = RecordingBuffer()
    ring.feed(Data([1]), level: 1)
    ring.activate { frame, _ in received.append(frame) }
    ring.feed(Data([2]), level: 1)
    ring.park()
    ring.feed(Data([3]), level: 1)
    XCTAssertEqual(received.take(), Data([2]))
  }
  @MainActor func testPhysicalReleaseTrimsBufferAndPadsOnlyCapturedTail() throws {
    let window = HeldAudioWindow()
    window.press(at: 10)
    window.release(at: 10.005)
    let received = RecordingBuffer()
    let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!
    let box = try AudioConverterBox(input: format, window: window) { frame, _ in received.append(frame) }
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 160)!
    buffer.frameLength = 160
    buffer.floatChannelData![0].initialize(repeating: 0.5, count: 160)
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 10)))
    box.finish()
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 10.01)))
    box.finish()
    let data = received.take()
    XCTAssertEqual(data.count, 640)
    let samples = data.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
    XCTAssertEqual(samples.filter { $0 != 0 }.count, 80)
    XCTAssertTrue(samples.dropFirst(80).allSatisfy { $0 == 0 })
  }
  @MainActor func testBufferBeforePressAndAfterReleaseProducesNothing() throws {
    let window = HeldAudioWindow()
    window.press(at: 20)
    window.release(at: 21)
    let received = RecordingBuffer()
    let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!
    let box = try AudioConverterBox(input: format, window: window) { frame, _ in received.append(frame) }
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 320)!
    buffer.frameLength = 320
    buffer.floatChannelData![0].initialize(repeating: 0.8, count: 320)
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 19)))
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 21)))
    box.finish()
    XCTAssertTrue(received.take().isEmpty)
  }

}

final class HeldAudioWindowTests: XCTestCase {
  func testBoundaryClipsBothEndsAndNeverReplaysBeforePress() {
    let window = HeldAudioWindow()
    XCTAssertNil(window.allowedSamples(start: 1, count: 100, sampleRate: 100))
    window.press(at: 1.25)
    window.release(at: 1.75)
    XCTAssertEqual(window.allowedSamples(start: 1, count: 100, sampleRate: 100), 25..<75)
    XCTAssertNil(window.allowedSamples(start: 0, count: 100, sampleRate: 100))
    XCTAssertNil(window.allowedSamples(start: 1.75, count: 100, sampleRate: 100))
  }
  func testNewPressDoesNotIncludePreviousHold() {
    let window = HeldAudioWindow()
    window.press(at: 10)
    window.release(at: 11)
    let previous = window.generation
    window.press(at: 12)
    XCTAssertNil(window.allowedSamples(start: 12, count: 100, sampleRate: 100, generation: previous))
    XCTAssertTrue(window.isHeld)
    XCTAssertNil(window.allowedSamples(start: 10, count: 100, sampleRate: 100))
    XCTAssertEqual(window.allowedSamples(start: 12, count: 100, sampleRate: 100), 0..<100)
    window.release(at: 12.5)
    window.release(at: 14)
    XCTAssertFalse(window.isHeld)
    XCTAssertEqual(window.allowedSamples(start: 12, count: 100, sampleRate: 100), 0..<50)
  }
  func testAudioHostTimeAndEventTimestampUseSameClock() throws {
    let event = try XCTUnwrap(CGEvent(source: nil))
    let host = mach_absolute_time()
    let audioTime = AVAudioTime.seconds(forHostTime: host)
    XCTAssertLessThan(abs(InputAudioClock.seconds(eventTimestamp: event.timestamp, hostNow: host) - audioTime), 0.5)
    XCTAssertEqual(InputAudioClock.seconds(eventTimestamp: 0, hostNow: host), audioTime)
    let earlier = UInt64((audioTime - 0.05) * 1_000_000_000)
    XCTAssertEqual(InputAudioClock.seconds(eventTimestamp: earlier, hostNow: host), audioTime - 0.05, accuracy: 0.000001)
  }
}
