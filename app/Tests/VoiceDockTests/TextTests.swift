import XCTest

@testable import VoiceDock

final class TextTests: XCTestCase {
  func testStablePrefixNeverRewrites() {
    var stable = StableText()
    XCTAssertEqual(stable.append("今天一起写代码", stableLength: 4), "今天一起")
    XCTAssertEqual(stable.append("明天再说", stableLength: 4), "")
    XCTAssertTrue(stable.finalize("明天再说").1)
    XCTAssertEqual(stable.finalize("今天一起写代码").0, "写代码")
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
