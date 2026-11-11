import AVFoundation
import XCTest
@testable import VoiceDock

/// 高级试听 plays each Breeze sentence only once it is completely generated.
final class BufferedSpeechTests: XCTestCase {
  private func take(_ events: [Any]) -> BufferedSpeechTake {
    var take = BufferedSpeechTake()
    for item in events {
      if let bytes = item as? Int { take.receive(pcmBytes: bytes) }
      else if let event = item as? [String: Any] { take.apply(event) }
    }
    return take
  }

  func testProgressCountsFinishedSentencesAgainstThePlan() {
    var value = BufferedSpeechTake()
    XCTAssertNil(value.progress)
    XCTAssertEqual(value.progressText, "正在生成第 1 句")
    value.apply(["type": "segment_plan", "total": 3])
    XCTAssertEqual(value.progressText, "已生成 0 / 3 句")
    value.apply(["type": "segment", "index": 0, "text": "嗯，我想想……"])
    value.receive(pcmBytes: 4800)
    value.apply(["type": "segment_done", "index": 0, "duration_s": 0.1])
    XCTAssertEqual(value.progressText, "已生成 1 / 3 句")
    XCTAssertEqual(try XCTUnwrap(value.progress), 1.0 / 3, accuracy: 1e-9)
    XCTAssertEqual(value.audioPath, "")
    value.apply(["type": "done", "audio_path": "/tmp/x.wav"])
    XCTAssertEqual(value.audioPath, "/tmp/x.wav")
  }

  func testOlderEngineWithoutPlanStillReportsProgress() {
    let value = take([["type": "segment", "text": "a"], 960, ["type": "segment_done"]])
    XCTAssertNil(value.progress)
    XCTAssertEqual(value.progressText, "已生成 1 句")
  }

  func testPCMIsAttributedToTheSentenceItFollowsAndSilentSentencesAreSkipped() {
    let value = take([
      ["type": "segment_plan", "total": 4],
      ["type": "segment", "index": 0, "text": "一"], 24000, 24000,
      ["type": "segment_done", "duration_s": 1.0],
      ["type": "segment", "index": 1, "text": "[笑]"],
      ["type": "segment_done", "duration_s": 0.0],
      ["type": "segment", "index": 2, "text": "二"], 12000,
      ["type": "segment_done", "duration_s": 0.25],
      ["type": "segment", "index": 3, "text": "三"], 4800,
      ["type": "segment_done", "duration_s": 0.1],
    ])
    XCTAssertEqual(value.texts, ["一", "[笑]", "二", "三"])
    let plan = value.playbackPlan
    XCTAssertEqual(plan.durations, [1.0, 0.25, 0.1])
    XCTAssertEqual(plan.rows, [0, 2, 3], "Highlight must land on the row, not the scheduled range")
    XCTAssertEqual(value.receivedSeconds, 1.35, accuracy: 1e-9)
    XCTAssertEqual(value.duration, 1.35, accuracy: 1e-9)
    XCTAssertEqual(value.progressText, "已生成 4 / 4 句")
  }

  func testAudioBeforeTheFirstSegmentEventBelongsToTheFirstSentence() {
    let value = take([960, ["type": "segment", "text": "a"], 960])
    XCTAssertEqual(value.playbackPlan.durations, [0.04])
  }

  private func fixture(seconds: Double) throws -> URL {
    let path = FileManager.default.temporaryDirectory
      .appendingPathComponent("voicedock-buffered-\(UUID().uuidString).wav")
    let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 24000, channels: 1,
      interleaved: false)!
    let buffer = AVAudioPCMBuffer(pcmFormat: format,
      frameCapacity: AVAudioFrameCount(seconds * 24000))!
    buffer.frameLength = buffer.frameCapacity
    for i in 0..<Int(buffer.frameLength) { buffer.floatChannelData![0][i] = 0 }
    let file = try AVAudioFile(forWriting: path, settings: format.settings)
    try file.write(from: buffer)
    return path
  }

  /// The finished file plays from the start, and every scheduled range maps
  /// back to its row so the list highlights the sentence being heard.
  @MainActor func testFinishedTakePlaysFromStartAndHighlightsEachRow() async throws {
    let path = try fixture(seconds: 0.6)
    defer { try? FileManager.default.removeItem(at: path) }
    let value = take([
      ["type": "segment", "text": "一"], 9600,
      ["type": "segment", "text": "[笑]"],
      ["type": "segment", "text": "二"], 9600,
      ["type": "segment", "text": "三"], 9600,
    ])
    let plan = value.playbackPlan
    let playback = AudioPlayback(startupBufferMs: 0)
    playback.volume = 0
    defer { playback.stop() }
    var rows: [Int] = [], began: Double?, ended: Double?
    playback.onStart = { began = $0 }
    playback.onFinish = { ended = $0 }
    playback.onSegment = { rows.append(plan.rows[$0]) }
    try playback.playFile(path, segmentDurations: plan.durations)
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(rows, [0, 2, 3])
    XCTAssertEqual(try XCTUnwrap(ended) - XCTUnwrap(began), 600, accuracy: 150)
    // Replay: the same take plays again from its first row.
    rows = []; ended = nil
    try playback.playFile(path, segmentDurations: plan.durations)
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(rows, [0, 2, 3])
  }

  // MARK: Sentence gate

  private func pcm(_ samples: Int, _ value: Int16 = 1000) -> Data {
    var data = Data(capacity: samples * 2)
    for _ in 0..<samples { withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) } }
    return data
  }

  func testGateReleasesASentenceOnlyWhenItIsComplete() {
    var gate = SentencePCMGate()
    XCTAssertEqual(gate.apply(["type": "segment_plan", "total": 3]), [])
    XCTAssertEqual(gate.apply(["type": "segment", "index": 0, "text": "一"]), [])
    gate.receive(pcm(100)); gate.receive(pcm(50))
    XCTAssertEqual(gate.apply(["type": "playback_plan"]), [], "Unrelated events never release audio")
    let first = gate.apply(["type": "segment_done", "index": 0])
    XCTAssertEqual(first.map(\.row), [0])
    XCTAssertEqual(first.first?.pcm.count, 300, "The whole sentence is released as one piece")
    // Ordered pair: segment_done for both sentences arrives at the end; the
    // next segment event already closes the previous sentence.
    XCTAssertEqual(gate.apply(["type": "segment", "index": 1, "text": "二"]), [])
    gate.receive(pcm(80))
    let second = gate.apply(["type": "segment", "index": 2, "text": "三"])
    XCTAssertEqual(second.map(\.row), [1])
    XCTAssertEqual(second.first?.pcm.count, 160)
    gate.receive(pcm(40))
    XCTAssertEqual(gate.apply(["type": "segment_done", "index": 1]), [], "A late segment_done must not cut the open sentence")
    XCTAssertEqual(gate.apply(["type": "segment_done", "index": 2]).map(\.row), [2])
    XCTAssertEqual(gate.apply(["type": "done", "audio_path": "/tmp/x.wav"]), [])
  }

  func testGateSkipsSilentSentencesAndKeepsLeadingAudio() {
    var gate = SentencePCMGate()
    gate.receive(pcm(10))
    XCTAssertEqual(gate.apply(["type": "segment", "text": "a"]), [])
    gate.receive(pcm(10))
    XCTAssertEqual(gate.apply(["type": "segment", "text": "[笑]"]).map(\.pcm.count), [40])
    XCTAssertEqual(gate.apply(["type": "segment", "text": "b"]), [], "A sentence without audio is never played")
    gate.receive(pcm(5))
    XCTAssertEqual(gate.apply(["type": "done"]).map(\.row), [2], "done releases the last sentence")
  }

  /// Sentences play back to back, each whole; when the next one is not ready
  /// the queue waits, then plays it as soon as it arrives. Muted.
  @MainActor func testSentenceQueueWaitsBetweenSentencesAndFinishesAfterTheLast() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    playback.volume = 0
    defer { playback.stop() }
    var rows: [Int] = [], waits = 0, began: Double?, ended: Double?
    playback.onStart = { began = $0 }
    playback.onSegment = { rows.append($0) }
    playback.onWaiting = { waits += 1 }
    playback.onFinish = { ended = $0 }
    try playback.beginSentences()
    playback.enqueueSentence(pcm(4800), row: 0)  // 0.2 s
    playback.enqueueSentence(pcm(4800), row: 2)  // queued behind row 0
    XCTAssertEqual(rows, [0])
    XCTAssertNotNil(began)
    for _ in 0..<60 where waits == 0 { try await Task.sleep(for: .milliseconds(25)) }
    XCTAssertEqual(rows, [0, 2])
    XCTAssertEqual(waits, 1, "Played everything released so far, more expected")
    XCTAssertNil(ended)
    playback.enqueueSentence(pcm(2400), row: 3)
    XCTAssertEqual(rows, [0, 2, 3], "A sentence that arrives while idle starts at once")
    playback.finishSentences()
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(25)) }
    XCTAssertNotNil(ended)
    XCTAssertEqual(waits, 1)
  }

  @MainActor func testSentenceQueueFinishesImmediatelyWhenAlreadyDrained() throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    playback.volume = 0
    defer { playback.stop() }
    var ended = false
    playback.onFinish = { _ in ended = true }
    try playback.beginSentences()
    playback.finishSentences()
    XCTAssertTrue(ended)
    ended = false
    playback.finishSentences()
    XCTAssertFalse(ended, "finish is reported once")
  }
}
