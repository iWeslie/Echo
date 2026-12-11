import XCTest

@testable import Echo

/// The interface text catalog: one language, nothing left over, and every string that code
/// marks for it present. `Tools/sync_string_catalog.py --check` compares it with a full build.
final class StringCatalogTests: XCTestCase {
  private struct Catalog: Decodable {
    struct Entry: Decodable {
      let extractionState: String?
      let localizations: [String: LocalizationValue]?
    }
    struct LocalizationValue: Decodable {}
    let sourceLanguage: String
    let strings: [String: Entry]
  }

  private func catalog() throws -> Catalog {
    let url = TestPaths.repositoryRoot.appendingPathComponent("Echo/Resources/Localizable.xcstrings")
    return try JSONDecoder().decode(Catalog.self, from: Data(contentsOf: url))
  }

  func testTheCatalogHasOneLanguageAndNoLeftovers() throws {
    let catalog = try catalog()
    XCTAssertEqual(catalog.sourceLanguage, "zh-Hans")
    XCTAssertGreaterThan(catalog.strings.count, 1000)
    for (key, entry) in catalog.strings {
      XCTAssertNotEqual(entry.extractionState, "stale", "No longer used: \(key)")
      XCTAssertNotEqual(entry.extractionState, "manual", "Not taken from the source: \(key)")
      for language in (entry.localizations ?? [:]).keys {
        XCTAssertEqual(language, "zh-Hans", "\(key) has a \(language) version")
      }
    }
  }

  /// Every plain `String(localized: "…")` in the app is in the catalog. Strings with
  /// interpolation get a format key from the compiler and are covered by the sync check.
  func testEveryMarkedStringIsInTheCatalog() throws {
    let keys = Set(try catalog().strings.keys)
    let pattern = try NSRegularExpression(pattern: #"String\(localized: "((?:[^"\\]|\\.)*)"\)"#)
    let folder = TestPaths.repositoryRoot.appendingPathComponent("Echo")
    let files = try XCTUnwrap(FileManager.default.enumerator(at: folder, includingPropertiesForKeys: nil))
    var checked = 0
    for case let file as URL in files where file.pathExtension == "swift" {
      let source = try String(contentsOf: file, encoding: .utf8)
      let range = NSRange(source.startIndex..., in: source)
      for match in pattern.matches(in: source, range: range) {
        let literal = String(source[try XCTUnwrap(Range(match.range(at: 1), in: source))])
        if literal.contains("\\(") { continue }
        let key = literal.replacingOccurrences(of: "\\\"", with: "\"").replacingOccurrences(of: "\\n", with: "\n")
          .replacingOccurrences(of: "\\\\", with: "\\")
        XCTAssertTrue(keys.contains(key), "\(file.lastPathComponent): “\(key)” is not in the catalog")
        checked += 1
      }
    }
    XCTAssertGreaterThan(checked, 400)
  }

  /// The app has one language. A catalog without translations compiles to nothing, so the
  /// bundle names Simplified Chinese through its development region.
  func testTheAppBundleIsLocalizedInSimplifiedChineseOnly() {
    XCTAssertEqual(Bundle.main.localizations.filter { $0 != "Base" }, ["zh-Hans"])
    XCTAssertEqual(Bundle.main.developmentLocalization, "zh-Hans")
  }
}
