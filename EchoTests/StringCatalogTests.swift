import XCTest

@testable import Echo

/// The interface text catalog: written in Simplified Chinese, translated into English, with
/// nothing left over and every string that code marks for it present.
/// `Tools/sync_string_catalog.py --check` compares it with a full build.
final class StringCatalogTests: XCTestCase {
  private struct Catalog: Decodable {
    struct Entry: Decodable {
      let extractionState: String?
      let localizations: [String: Localization]?
    }
    struct Unit: Decodable {
      let state: String
      let value: String
    }
    struct Form: Decodable { let stringUnit: Unit }
    struct Variations: Decodable { let plural: [String: Form] }
    struct Localization: Decodable {
      let stringUnit: Unit?
      let variations: Variations?
      /// Every form of the string: one, or one per plural category.
      var values: [String] { (stringUnit.map { [$0.value] } ?? []) + (variations?.plural.values.map(\.stringUnit.value) ?? []) }
    }
    let sourceLanguage: String
    let strings: [String: Entry]
  }

  private func catalog() throws -> Catalog {
    let url = TestPaths.repositoryRoot.appendingPathComponent("Echo/Resources/Localizable.xcstrings")
    return try JSONDecoder().decode(Catalog.self, from: Data(contentsOf: url))
  }

  /// Format specifiers in a string, in argument order: `%2$@ %1$lld` gives ["lld", "@"].
  private func specifiers(_ text: String) throws -> [String] {
    let pattern = try NSRegularExpression(pattern: #"%(?:(\d+)\$)?((?:\.\d+)?(?:lld|ld|d|@|f|u))"#)
    let plain = text.replacingOccurrences(of: "%%", with: "")
    var numbered: [(Int, String)] = []
    for (order, match) in pattern.matches(in: plain, range: NSRange(plain.startIndex..., in: plain)).enumerated() {
      let kind = String(plain[try XCTUnwrap(Range(match.range(at: 2), in: plain))])
      let position = Range(match.range(at: 1), in: plain).flatMap { Int(plain[$0]) } ?? order + 1
      numbered.append((position, kind))
    }
    return numbered.sorted { $0.0 < $1.0 }.map(\.1)
  }

  func testTheCatalogIsChineseWithEnglishAndNoLeftovers() throws {
    let catalog = try catalog()
    XCTAssertEqual(catalog.sourceLanguage, "zh-Hans")
    XCTAssertGreaterThan(catalog.strings.count, 1000)
    for (key, entry) in catalog.strings {
      XCTAssertNotEqual(entry.extractionState, "stale", "No longer used: \(key)")
      XCTAssertNotEqual(entry.extractionState, "manual", "Not taken from the source: \(key)")
      for language in (entry.localizations ?? [:]).keys {
        XCTAssertTrue(["zh-Hans", "en"].contains(language), "\(key) has a \(language) version")
      }
    }
  }

  /// Every string has an English version that takes the same arguments and has no Chinese
  /// left in it. Text made only of symbols or a format may read the same in both languages.
  func testEveryStringHasAnEnglishVersion() throws {
    let han: (Character) -> Bool = { $0.unicodeScalars.contains { (0x3400...0x9FFF).contains($0.value) } }
    var checked = 0
    for (key, entry) in try catalog().strings where !key.isEmpty {
      let english = try XCTUnwrap(entry.localizations?["en"], "No English for “\(key)”")
      let source = entry.localizations?["zh-Hans"]?.values.first ?? key
      XCTAssertFalse(english.values.isEmpty, "Empty English for “\(key)”")
      for value in english.values {
        XCTAssertFalse(value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, "Blank English for “\(key)”")
        XCTAssertFalse(value.contains(where: han), "Chinese left in the English for “\(key)”: \(value)")
        XCTAssertEqual(try specifiers(value), try specifiers(source), "Arguments differ for “\(key)”: \(value)")
        if source.contains(where: han) { XCTAssertNotEqual(value, source) }
        checked += 1
      }
    }
    XCTAssertGreaterThan(checked, 1300)
  }

  /// The built app answers in the language of the run, for a plain string and for one with arguments.
  func testTheAppUsesTheCatalogInTheLanguageOfTheRun() {
    XCTAssertEqual(String(localized: "听写", bundle: .main), TestLanguage.pick("听写", "Dictation"))
    XCTAssertEqual(Page.dictation.title, TestLanguage.pick("听写", "Dictation"))
    XCTAssertEqual(
      ModelRow.actionLabel(state: "missing", name: "Qwen3 ASR"), TestLanguage.pick("下载Qwen3 ASR", "Download Qwen3 ASR"))
    XCTAssertEqual(TestLanguage.text("调试模式"), TestLanguage.pick("调试模式", "Debug Mode"))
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

  /// The app comes in Simplified Chinese and English. English is the development region, so
  /// a Mac set to any other language gets English rather than Chinese.
  func testTheAppBundleIsLocalizedInChineseAndEnglish() {
    XCTAssertEqual(Set(Bundle.main.localizations.filter { $0 != "Base" }), ["zh-Hans", "en"])
    XCTAssertEqual(Bundle.main.developmentLocalization, "en")
    XCTAssertEqual(Bundle.main.preferredLocalizations.first, TestLanguage.pick("zh-Hans", "en"))
    XCTAssertEqual(
      Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") as? String,
      TestLanguage.pick(
        Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") as? String ?? "",
        "Echo uses the microphone for dictation and conversation on this Mac. Dictation audio isn’t saved by default."))
  }
}
