import AVFoundation
import XCTest
@testable import VoiceDock

final class SpeechPlaybackTests: XCTestCase {
  @MainActor func testFocusPreparationCannotStrandQueuedSpeechOnSharedGraph() async throws {
    let store = AppState()
    defer { store.playback.stop(); store.capture.stop() }
    store.synthesizing = true
    var finished = false
    store.playback.onFinish = { _ in finished = true }
    store.playback.beginStream()
    try store.playback.append(Data(repeating: 0, count: 24000))
    store.playback.finishStream()
    XCTAssertTrue(store.capture.engine.isRunning)
    // This is also called when the user returns to the app during playback.
    store.prepareMicrophone()
    XCTAssertTrue(store.capture.engine.isRunning)
    for _ in 0..<60 where !finished { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(finished, "Focus preparation must leave queued buffers playing")
  }
  @MainActor func testSpeechPriorityCoversPreparationAndEndsOnEmptyFinishOrCancel() {
    let playback = AudioPlayback()
    playback.beginStream()
    XCTAssertTrue(playback.realtimePriorityActive)
    playback.finishStream()
    XCTAssertFalse(playback.realtimePriorityActive)
    playback.beginStream()
    XCTAssertTrue(playback.realtimePriorityActive)
    playback.stop()
    XCTAssertFalse(playback.realtimePriorityActive)
  }
  @MainActor func testStreamingStartsBeforeFinalMessageAndFinishesAfterLastPacket() async throws {
    let playback = AudioPlayback()
    defer { playback.stop() }
    var started = false, finished = false
    var segments: [Int] = []
    playback.onStart = { _ in started = true }
    playback.onFinish = { _ in finished = true }
    playback.onSegment = { segments.append($0) }
    playback.beginStream()
    playback.segment = 0
    try playback.append(Data(repeating: 0, count: 3840)) // 80ms, no file required
    for _ in 0..<30 where !started { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(started, "Streaming must play without an end event or complete WAV")
    XCTAssertFalse(finished)
    playback.segment = 1
    try playback.append(Data(repeating: 0, count: 960)) // short 20ms tail
    playback.finishStream()
    for _ in 0..<30 where !finished { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(finished)
    XCTAssertEqual(segments, [0, 1])
  }

  @MainActor func testCancelledStreamCannotFinishTheNextStream() async throws {
    let playback = AudioPlayback()
    defer { playback.stop() }
    var finishes = 0
    playback.onFinish = { _ in finishes += 1 }
    playback.beginStream()
    try playback.append(Data(repeating: 0, count: 3840))
    playback.finishStream()
    playback.beginStream()
    try await Task.sleep(for: .milliseconds(200))
    XCTAssertEqual(finishes, 0)
    try playback.append(Data(repeating: 0, count: 3840))
    playback.finishStream()
    for _ in 0..<30 where finishes == 0 { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertEqual(finishes, 1)
  }
  private func fixture(seconds: Double = 1, rate: Double = 24000) throws -> URL {
    let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
    let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(seconds * rate))!
    buffer.frameLength = buffer.frameCapacity
    for i in 0..<Int(buffer.frameLength) { buffer.floatChannelData![0][i] = 0 }
    let file = try AVAudioFile(forWriting: path, settings: format.settings)
    try file.write(from: buffer)
    return path
  }
  @MainActor func testCompletedSpeechFilePlaysAtItsActualDurationAcrossSegments() async throws {
    let path = try fixture()
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback()
    defer { playback.stop() }
    var began: Double?, ended: Double?, segments: [Int] = []
    playback.onStart = { began = $0 }
    playback.onFinish = { ended = $0 }
    playback.onSegment = { segments.append($0) }
    try playback.playFile(path, segmentDurations: [0.3, 0.3, 0.4])
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(try XCTUnwrap(ended) - XCTUnwrap(began), 1000, accuracy: 150)
    XCTAssertEqual(segments, [0, 1, 2])
  }
  @MainActor func testFilePlaybackCancelsAndReplaysWithoutStaleCallbacks() async throws {
    let path = try fixture(seconds: 0.2)
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback()
    defer { playback.stop() }
    var finishes = 0
    playback.onFinish = { _ in finishes += 1 }
    try playback.playFile(path, segmentDurations: [])
    playback.stop()
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertEqual(finishes, 0)
    try playback.playFile(path, segmentDurations: [0.1])
    for _ in 0..<40 where finishes == 0 { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(finishes, 1)
  }
  @MainActor func testWrongFormatFileFailsBeforeSchedulingAudio() throws {
    let path = try fixture(rate: 16000)
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback()
    defer { playback.stop() }
    XCTAssertThrowsError(try playback.playFile(path, segmentDurations: [1]))
  }
}
