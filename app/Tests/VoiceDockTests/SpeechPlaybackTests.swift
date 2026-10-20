import XCTest
@testable import VoiceDock

final class SpeechPlaybackTests: XCTestCase {
  @MainActor func testShortUtteranceBelowReserveStillPlaysWhenStreamEnds() async throws {
    let playback = AudioPlayback()
    defer { playback.stop() }
    var began: Double?, ended: Double?
    playback.onStart = { began = $0 }
    playback.onFinish = { ended = $0 }
    playback.beginStream(prebufferSeconds: 0.72)
    try playback.append(Data(repeating: 0, count: 4800))
    try await Task.sleep(for: .milliseconds(180))
    XCTAssertNil(began)
    playback.finishStream()
    for _ in 0..<40 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertNotNil(began)
    XCTAssertNotNil(ended)
    XCTAssertGreaterThan(try XCTUnwrap(ended), try XCTUnwrap(began))
  }

  @MainActor func testInitialReserveAbsorbsDelayedPacketAndRetainsEverySample() async throws {
    let playback = AudioPlayback()
    defer { playback.stop() }
    var began: Double?, ended: Double?
    playback.onStart = { began = $0 }
    playback.onFinish = { ended = $0 }
    playback.beginStream(prebufferSeconds: 0.72)
    try playback.append(Data(repeating: 0, count: 19200)) // 400 ms
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertNil(began)
    try playback.append(Data(repeating: 0, count: 19200))
    playback.finishStream()
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(try XCTUnwrap(ended) - XCTUnwrap(began), 800, accuracy: 150)

    // Cancelling a not-yet-started reserve must not fire a stale finish later.
    began = nil; ended = nil
    playback.beginStream(prebufferSeconds: 0.72)
    try playback.append(Data(repeating: 0, count: 4800))
    playback.stop()
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertNil(began)
    XCTAssertNil(ended)
  }
}
