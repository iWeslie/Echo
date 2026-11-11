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

  // MARK: Grid runs

  static let gridRunJSON = """
    {
      "id": "grid_test", "title": "语气词", "preset": "fillers", "voice_id": "voice_x",
      "voice_name": "测试音色", "model": "tts-breeze", "seed": null,
      "created_at": "2026-11-01T00:00:00Z", "sample_rate": 24000, "audio": "audio.wav",
      "source": "grid",
      "groups": [{"id": "happy", "name": "开心"}, {"id": "sad", "name": "低落"}],
      "sentences": [
        {"index": 0, "text": "嗯……好呀", "start": 0, "end": 1, "group": "sad", "label": "嗯……"},
        {"index": 1, "text": "哈哈", "start": 1, "end": 2, "group": "happy", "label": "哈哈"},
        {"index": 2, "text": "哎呀", "start": 2, "end": 3, "group": "angry"},
        {"index": 3, "text": "好的", "start": 3, "end": 4, "group": "happy"},
        {"index": 4, "text": "唔", "start": 4, "end": 5},
        {"index": 5, "text": "嗯", "start": 5, "end": 6, "group": "sad", "label": "嗯"}
      ]
    }
    """

  /// A grid run folder in a temporary root with six seconds of silence.
  private func gridRoot() throws -> URL {
    let root = FileManager.default.temporaryDirectory
      .appendingPathComponent("voice-review-grid-\(UUID().uuidString)", isDirectory: true)
    let folder = root.appendingPathComponent("grid_test")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    try VoiceReviewStore.wav(Data(count: 24000 * 2 * 6), rate: 24000)
      .write(to: folder.appendingPathComponent("audio.wav"))
    try Data(Self.gridRunJSON.utf8).write(to: folder.appendingPathComponent("run.json"))
    return root
  }

  func testGridRunDecodesGroupsAndLabels() throws {
    let run = try JSONDecoder().decode(VoiceReviewRun.self, from: Data(Self.gridRunJSON.utf8))
    XCTAssertTrue(run.isGrid)
    XCTAssertFalse(run.isMaterial)
    XCTAssertEqual(run.groups, [.init(id: "happy", name: "开心"), .init(id: "sad", name: "低落")])
    XCTAssertEqual(run.sentences[0].group, "sad")
    XCTAssertEqual(run.sentences[0].label, "嗯……")
    XCTAssertNil(run.sentences[2].label)
    XCTAssertNil(run.sentences[4].group)
  }

  func testOldRunAndMarksWithoutGridFieldsStillDecode() throws {
    let old = """
      {"id": "review_old", "title": "日常", "preset": "daily", "voice_id": "v", "voice_name": "n",
       "model": "tts-breeze", "seed": 42, "created_at": "2026-10-28T00:00:00Z",
       "sample_rate": 24000, "audio": "audio.wav", "source": "tool",
       "sentences": [{"index": 0, "text": "第一句。", "start": 0, "end": 1.5}]}
      """
    let run = try JSONDecoder().decode(VoiceReviewRun.self, from: Data(old.utf8))
    XCTAssertFalse(run.isGrid)
    XCTAssertNil(run.groups)
    XCTAssertNil(run.sentences[0].group)
    XCTAssertNil(run.sentences[0].label)
    let marks = try JSONDecoder().decode(
      [String: VoiceReviewMark].self,
      from: Data(#"{"0": {"problem": true, "note": "换人", "updated_at": "2026-10-28T00:00:00Z"}}"#.utf8))
    XCTAssertEqual(marks["0"]?.problem, true)
    XCTAssertEqual(marks["0"]?.note, "换人")
    XCTAssertNil(marks["0"]?.verdict)
  }

  func testGridSectionsFollowGroupOrderWithUnknownUnderOther() throws {
    let run = try JSONDecoder().decode(VoiceReviewRun.self, from: Data(Self.gridRunJSON.utf8))
    let sections = VoiceReviewGrid.sections(run, marks: [:], showRejected: false)
    XCTAssertEqual(sections.map(\.name), ["开心", "低落", "其他"])
    XCTAssertEqual(sections.map { $0.items.map(\.index) }, [[1, 3], [0, 5], [2, 4]])
    XCTAssertEqual(sections.map(\.kept), [2, 2, 2])
    XCTAssertEqual(VoiceReviewGrid.queue(run, marks: [:]), [1, 3, 0, 5, 2, 4])
    // Without groups every clip lands under 其他, in run order.
    let bare = try JSONDecoder().decode(
      VoiceReviewRun.self,
      from: Data(Self.gridRunJSON.replacingOccurrences(of: #""groups""#, with: #""unused""#).utf8))
    XCTAssertEqual(
      VoiceReviewGrid.sections(bare, marks: [:], showRejected: false).map(\.name), ["其他"])
  }

  func testVerdictsPersistAndRejectedClipsLeaveGridAndQueue() throws {
    let root = try gridRoot()
    defer { try? FileManager.default.removeItem(at: root) }
    let review = VoiceReviewStore(root: root)
    review.reload()
    review.select("grid_test")
    XCTAssertEqual(review.selected?.isGrid, true)
    XCTAssertEqual(review.autoplayQueue, [1, 3, 0, 5, 2, 4])

    review.setVerdict(1, VoiceReviewMark.like)
    review.setVerdict(0, VoiceReviewMark.reject)
    review.setVerdict(5, VoiceReviewMark.reject)
    XCTAssertEqual(review.autoplayQueue, [1, 3, 2, 4])
    let visible = review.gridSections(showRejected: false)
    XCTAssertEqual(visible.map(\.name), ["开心", "其他"], "A section whose clips are all rejected is hidden")
    XCTAssertFalse(visible.flatMap(\.items).contains { [0, 5].contains($0.index) })
    let all = review.gridSections(showRejected: true)
    XCTAssertEqual(all.map(\.name), ["开心", "低落", "其他"])
    XCTAssertEqual(all[1].rejected, 2)
    XCTAssertEqual(all[1].kept, 0)
    XCTAssertEqual(review.autoplayQueue, [1, 3, 2, 4], "Showing rejected clips does not queue them")
    XCTAssertFalse(review.playing)
    XCTAssertFalse(review.autoplaying)

    // Saved in marks.json keyed by sentence index.
    let saved = try JSONSerialization.jsonObject(
      with: Data(contentsOf: root.appendingPathComponent("grid_test/marks.json"))) as? [String: [String: Any]]
    XCTAssertEqual(saved?["1"]?["verdict"] as? String, "like")
    XCTAssertEqual(saved?["0"]?["verdict"] as? String, "reject")
    XCTAssertEqual(saved?["0"]?["problem"] as? Bool, false)

    let reloaded = VoiceReviewStore(root: root)
    reloaded.reload()
    let run = try XCTUnwrap(reloaded.runs.first)
    XCTAssertEqual(reloaded.counts(run), VoiceReviewCounts(["1": .init(problem: false, note: "", updated_at: "", verdict: "like"),
      "0": .init(problem: false, note: "", updated_at: "", verdict: "reject"),
      "5": .init(problem: false, note: "", updated_at: "", verdict: "reject")]))
    XCTAssertEqual(reloaded.counts(run).likes, 1)
    XCTAssertEqual(reloaded.counts(run).rejects, 2)
    reloaded.select("grid_test")
    XCTAssertEqual(reloaded.verdict(1), "like")
    XCTAssertEqual(reloaded.verdict(0), "reject")
    // Undoing a rejection puts the clip back; clearing every verdict empties the entry.
    reloaded.setVerdict(0, nil)
    XCTAssertEqual(reloaded.autoplayQueue, [1, 3, 0, 2, 4])
    XCTAssertNil(reloaded.mark(0))
  }

  func testRejectReasonCatalogShipsWithUniqueIDsAndFiveSeverities() throws {
    let catalog = VoiceReviewReasons.shared
    XCTAssertEqual(catalog.severity.map(\.value), [1, 2, 3, 4, 5])
    let ids = catalog.categories.flatMap(\.reasons).map(\.id)
    XCTAssertGreaterThanOrEqual(ids.count, 40)
    XCTAssertEqual(Set(ids).count, ids.count, "Reason ids must be unique")
    for id in ["identity.whole", "identity.partial", "start.noise", "end.silence_long", "end.noise"] {
      XCTAssertTrue(ids.contains(id), id)
    }
    XCTAssertEqual(catalog.name("identity.whole"), "整条换人，不像我")
    XCTAssertEqual(catalog.name("gone.reason"), "gone.reason", "Unknown ids still display")
    // The source copy the tools read is the same file.
    let tool = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("VoiceDock/Resources/VoiceReviewReasons.json")
    let bundled = try XCTUnwrap(Bundle.main.url(forResource: "VoiceReviewReasons", withExtension: "json"))
    XCTAssertEqual(try Data(contentsOf: tool), try Data(contentsOf: bundled))
  }

  func testRejectDetailsPersistCountAndClearWithTheVerdict() throws {
    let root = try gridRoot()
    defer { try? FileManager.default.removeItem(at: root) }
    let review = VoiceReviewStore(root: root)
    review.reload()
    review.select("grid_test")
    review.setVerdict(5, VoiceReviewMark.reject)
    XCTAssertFalse(try XCTUnwrap(review.mark(5)).hasRejectDetails)
    review.setRejectDetails(0, reasons: ["identity.partial", "end.silence_long"], severity: 5,
      note: "  结尾像别人在笑  ")
    XCTAssertEqual(review.verdict(0), VoiceReviewMark.reject, "Explaining a clip rejects it")
    XCTAssertEqual(review.autoplayQueue, [1, 3, 2, 4])
    let counts = VoiceReviewCounts(review.marks)
    XCTAssertEqual(counts.rejects, 2)
    XCTAssertEqual(counts.explained, 1)

    let saved = try JSONSerialization.jsonObject(
      with: Data(contentsOf: root.appendingPathComponent("grid_test/marks.json"))) as? [String: [String: Any]]
    XCTAssertEqual(saved?["0"]?["reasons"] as? [String], ["identity.partial", "end.silence_long"])
    XCTAssertEqual(saved?["0"]?["severity"] as? Int, 5)
    XCTAssertEqual(saved?["0"]?["note"] as? String, "结尾像别人在笑")
    XCTAssertNil(saved?["5"]?["reasons"])

    let reloaded = VoiceReviewStore(root: root)
    reloaded.reload()
    reloaded.select("grid_test")
    XCTAssertEqual(reloaded.mark(0)?.reasons, ["identity.partial", "end.silence_long"])
    XCTAssertEqual(reloaded.mark(0)?.severity, 5)
    // Restoring the clip drops its reasons; the entry disappears entirely.
    reloaded.setVerdict(0, nil)
    XCTAssertNil(reloaded.mark(0))
    // Rejecting with nothing chosen keeps a plain rejection.
    reloaded.setRejectDetails(3, reasons: [], severity: nil, note: " ")
    XCTAssertEqual(reloaded.verdict(3), VoiceReviewMark.reject)
    XCTAssertNil(reloaded.mark(3)?.reasons)
    XCTAssertFalse(try XCTUnwrap(reloaded.mark(3)).hasRejectDetails)
  }
}
