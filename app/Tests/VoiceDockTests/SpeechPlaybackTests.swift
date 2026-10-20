import AVFoundation
import XCTest
@testable import VoiceDock

final class SpeechPlaybackTests: XCTestCase {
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
