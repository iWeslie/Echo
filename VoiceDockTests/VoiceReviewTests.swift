import XCTest
@testable import VoiceDock

@MainActor final class VoiceReviewTests: XCTestCase {
  func testScriptsShipWithTheAppAndMatchTheToolCopy() throws {
    let source = TestPaths.repositoryRoot.appendingPathComponent("VoiceDock/Resources/VoiceReviewScripts.json")
    let scripts = try JSONDecoder().decode([VoiceReviewScript].self, from: Data(contentsOf: source))
    XCTAssertEqual(VoiceReviewScript.all.map(\.id), scripts.map(\.id))
    XCTAssertGreaterThanOrEqual(scripts.count, 4)
    XCTAssertEqual(Set(scripts.map(\.id)).count, scripts.count)
    for script in scripts { XCTAssertGreaterThanOrEqual(script.sentences.count, 10, script.id) }
  }

  func testRunPlaysBySentenceAndKeepsListenerMarks() throws {
    let root = FileManager.default.temporaryDirectory
      .appendingPathComponent("voice-review-\(UUID().uuidString)", isDirectory: true)
    defer { try? FileManager.default.removeItem(at: root) }
    let folder = root.appendingPathComponent("review_test")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    // Two seconds of silence split into a one-second and a half-second sentence.
    let pcm = Data(count: 24000 * 2 * 2)
    let wav = VoiceReviewStore.wav(pcm, rate: 24000)
    XCTAssertEqual(wav.count, 44 + pcm.count)
    XCTAssertEqual(String(decoding: wav.prefix(4), as: UTF8.self), "RIFF")
    try wav.write(to: folder.appendingPathComponent("audio.wav"))
    let run = VoiceReviewRun(
      id: "review_test", title: "测试", preset: "daily", voice_id: "voice_x", voice_name: "测试音色",
      model: "tts-breeze", seed: 42, created_at: "2026-10-28T00:00:00Z", sample_rate: 24000,
      audio: "audio.wav", source: "tool",
      sentences: [
        .init(index: 0, text: "第一句。", start: 0, end: 1),
        .init(index: 1, text: "第二句。", start: 1, end: 2),
      ])
    try JSONEncoder().encode(run).write(to: folder.appendingPathComponent("run.json"))

    let review = VoiceReviewStore(root: root)
    review.reload()
    XCTAssertEqual(review.runs.map(\.id), ["review_test"])
    review.select("review_test")
    XCTAssertEqual(review.duration, 2, accuracy: 0.01)
    XCTAssertFalse(review.peaks.isEmpty)
    XCTAssertEqual(review.currentIndex, 0)
    review.seek(to: 1.2)
    XCTAssertEqual(review.currentIndex, 1)
    review.step(-1)
    XCTAssertEqual(review.currentIndex, 0)

    review.setProblem(1, true)
    review.setNote(1, "后半句换人")
    let reloaded = VoiceReviewStore(root: root)
    reloaded.reload()
    reloaded.select("review_test")
    XCTAssertEqual(reloaded.mark(1)?.problem, true)
    XCTAssertEqual(reloaded.mark(1)?.note, "后半句换人")
    XCTAssertEqual(reloaded.problemCount(run), 1)
    // Clearing both the flag and the note removes the entry entirely.
    reloaded.setProblem(1, false)
    reloaded.setNote(1, "")
    XCTAssertNil(reloaded.mark(1))
  }
}
