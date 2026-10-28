import AVFoundation
import AppKit
import XCTest

@testable import VoiceDock

final class AudioCaptureTests: XCTestCase {
  func testSlowAudioSocketCoalescesBacklogWithoutDroppingOrReorderingPCM() async throws {
    let pair = AsyncStream<Data>.makeStream()
    let received = RecordingBuffer()
    let packets = RecordingBuffer()
    for index in 0..<150 { pair.continuation.yield(Data(repeating: UInt8(index), count: 640)) }
    pair.continuation.finish()
    let sender = DictationAudioSender.start(pair.stream) { frame in
      XCTAssertLessThanOrEqual(frame.count, 32000)
      packets.append(Data([1])); received.append(frame)
      try await Task.sleep(for: .milliseconds(10))
    }
    try await sender.value
    XCTAssertEqual(received.take(), (0..<150).reduce(into: Data()) { $0.append(Data(repeating: UInt8($1), count: 640)) })
    XCTAssertLessThan(packets.take().count, 10)
  }
  func testCancellingIdleAudioSenderDoesNotWaitForAnotherMicrophoneFrame() async {
    let pair = AsyncStream<Data>.makeStream()
    let sender = DictationAudioSender.start(pair.stream) { _ in }
    sender.cancel()
    do { try await sender.value; XCTFail("Cancelled sender must throw") }
    catch { XCTAssertTrue(error is CancellationError) }
    pair.continuation.finish()
  }
  @MainActor func testAudioSenderContinuesWhileEditorBlocksMainThread() {
    let pair = AsyncStream<Data>.makeStream(bufferingPolicy: .bufferingOldest(32))
    let received = RecordingBuffer()
    for i in 0..<20 { pair.continuation.yield(Data([UInt8(i)])) }
    pair.continuation.finish()
    let sender = DictationAudioSender.start(pair.stream) { received.append($0) }
    defer { sender.cancel() }
    // An AX/editor call can block this actor; audio must not need it to drain.
    for _ in 0..<200 {
      if received.take().count == 20 { break }
      usleep(1000)
    }
    XCTAssertEqual(received.take(), Data(0..<20))
  }
  func testVolumeUpdatesAreCoalescedWithoutLosingCaptureStatistics() {
    let levels = DictationCaptureLevels()
    let offered = (0..<300).filter { levels.record(Double($0) / 300) }
    XCTAssertEqual(offered.count, 100)
    XCTAssertEqual(levels.statistics.frames, 300)
    XCTAssertEqual(levels.statistics.peak, 299.0 / 300)
  }
  func testNextHoldRetainsAllCapturedFramesWhilePreviousRecognitionFinishes() async {
    let next = BufferedDictationAudio()
    let data = (0..<120).map { Data([UInt8($0), 0]) }
    for frame in data { XCTAssertTrue(next.append(frame, level: 0.25)) }
    next.finish()
    XCTAssertFalse(next.append(Data([255]), level: 1))
    var received: [Data] = []
    for await frame in next.stream { received.append(frame) }
    XCTAssertEqual(received, data)
    XCTAssertEqual(next.statistics.frames, 120)
    XCTAssertEqual(next.statistics.peak, 0.25)
  }
  func testReleasedHoldsStaySeparatedAndAreConsumedInOrder() async {
    let holds = (0..<3).map { _ in BufferedDictationAudio() }
    for (index, hold) in holds.enumerated() {
      for _ in 0..<5 { hold.append(Data([UInt8(index)]), level: 0.1) }
      hold.finish()
    }
    var received: [[Data]] = []
    for hold in holds {
      var frames: [Data] = []
      for await frame in hold.stream { frames.append(frame) }
      received.append(frames)
    }
    XCTAssertEqual(received, (0..<3).map { Array(repeating: Data([UInt8($0)]), count: 5) })
  }
  func testStalledRecognitionHasBoundedAudioAndExplicitOverflow() async {
    let audio = BufferedDictationAudio(capacity: 2)
    XCTAssertTrue(audio.append(Data([1]), level: 0.1))
    XCTAssertTrue(audio.append(Data([2]), level: 0.2))
    XCTAssertFalse(audio.append(Data([3]), level: 0.3))
    XCTAssertTrue(audio.overflowed)
    var received: [Data] = []
    for await frame in audio.stream { received.append(frame) }
    XCTAssertEqual(received, [Data([1]), Data([2])])
    XCTAssertEqual(audio.statistics.frames, 2)
  }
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
  @MainActor func testConverterRebindsNextHoldAndNeverReplaysEarlierGeneration() throws {
    let window = HeldAudioWindow()
    window.press(at: 30)
    let received = RecordingBuffer()
    let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!
    let box = try AudioConverterBox(input: format, window: window) { frame, _ in received.append(frame) }
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 320)!
    buffer.frameLength = 320
    buffer.floatChannelData![0].initialize(repeating: 0.5, count: 320)
    window.release(at: 30.1)
    window.press(at: 31)
    // A converter still bound to the previous physical hold must reject this.
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 31)))
    XCTAssertTrue(received.take().isEmpty)
    box.reset(window: window)
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 30)))
    XCTAssertTrue(received.take().isEmpty)
    window.release(at: 31.02)
    // Buffered samples remain valid even if Fn was released before consumption.
    box.process(buffer, at: AVAudioTime(hostTime: AVAudioTime.hostTime(forSeconds: 31)))
    box.finish()
    XCTAssertEqual(received.take().count, 640)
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
