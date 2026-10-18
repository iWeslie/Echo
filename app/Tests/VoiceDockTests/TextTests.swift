import XCTest

@testable import VoiceDock

final class TextTests: XCTestCase {
  func testMemoryChartRetainsBriefPeakWhenReducingDayOfSamples() {
    let points = (0..<8640).map {
      MemoryHistoryReport.Point(time: Double($0 * 10), total_mb: $0 == 1234 ? 15000 : 5000, processes: [])
    }
    let report = MemoryHistoryReport(current: points.last, peak_mb: 15000, points: points)
    XCTAssertLessThanOrEqual(report.plotted.count, 720)
    XCTAssertEqual(report.plotted.map(\.total_mb).max(), 15000)
  }
  @MainActor func testReadRequestsNeverCarryJSONBodies() throws {
    let engine = EngineClient()
    engine.port = 1
    let request = try engine.request("/v1/projects/location", method: "GET", body: [:])
    XCTAssertNil(request.httpBody)
    XCTAssertNil(request.value(forHTTPHeaderField: "Content-Type"))
    let write = try engine.request("/v1/config", method: "POST", body: ["history_days": 7])
    XCTAssertNotNil(write.httpBody)
  }
  func testStablePrefixNeverRewrites() {
    var stable = StableText()
    XCTAssertEqual(stable.append("今天一起写代码", stableLength: 4), "今天一起")
    XCTAssertEqual(stable.append("明天再说", stableLength: 4), "")
    XCTAssertTrue(stable.finalize("明天再说").1)
    XCTAssertEqual(stable.finalize("今天一起写代码").0, "写代码")
  }
  func testUnicodeScalarCommitments() {
    var stable = StableText()
    XCTAssertEqual(stable.append("a👩‍💻é后续", stableLength: 4), "a👩‍💻")
    XCTAssertEqual(stable.append("a👩‍💻é后续", stableLength: 6), "é")
    XCTAssertEqual(stable.finalize("a👩‍💻é后续").0, "后续")
  }
  func testIdleSpeechBufferFlushesAtDeadline() {
    var splitter = SentenceSplitter()
    XCTAssertEqual(splitter.feed("今天一起出发", now: 1), [])
    XCTAssertEqual(splitter.feed(now: 1.5), [])
    XCTAssertEqual(splitter.feed(now: 1.601), ["今天一起出发"])
  }
  func testSharedTwoHundredCases() throws {
    struct Case: Decodable {
      let id: String
      let text: String
      let expected: [String]
    }
    let source = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("contracts/sentence-cases.json")
    let cases = try JSONDecoder().decode([Case].self, from: Data(contentsOf: source))
    XCTAssertGreaterThanOrEqual(cases.count, 200)
    for example in cases {
      var splitter = SentenceSplitter()
      var result: [String] = []
      for character in example.text { result += splitter.feed(String(character)) }
      result += splitter.feed("", final: true)
      XCTAssertEqual(result, example.expected, example.id)
    }
  }
}
