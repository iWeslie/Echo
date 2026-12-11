import Foundation
import XCTest

@testable import Echo

enum TestPaths {
  /// Repository root; `EchoTests/` sits directly beneath it.
  static let repositoryRoot = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .deletingLastPathComponent()
}

/// The suite runs once per interface language: Simplified Chinese by default, English with
/// `xcodebuild test -testLanguage en -testRegion US`.
enum TestLanguage {
  static var english: Bool { InterfaceLanguage.isEnglish }

  /// The interface text for a Chinese source string, in the language this run is in.
  static func text(_ chinese: String) -> String {
    Bundle.main.localizedString(forKey: chinese, value: chinese, table: nil)
  }

  /// One of two versions of test content.
  static func pick(_ chinese: String, _ english: String) -> String { self.english ? english : chinese }

  /// Evidence from an English run goes beside the Chinese evidence, not over it.
  static func folder(_ name: String) -> String { english ? name + "-en" : name }

  /// Runs of two or more Chinese characters in recognized text, apart from `allowed` content
  /// (text the page shows as data, such as what a voice will say). Text recognition misreads
  /// a character now and then, so a run may differ from the content in one place, or in two
  /// when it is six characters or longer.
  static func chineseLeftovers(_ lines: [String], allowed: [String]) -> [String] {
    let han: (Character) -> Bool = { $0.unicodeScalars.contains { (0x3400...0x9FFF).contains($0.value) } }
    let content = allowed.map { Array($0.filter(han)) }.filter { !$0.isEmpty }
    func matches(_ run: [Character], _ text: [Character]) -> Bool {
      guard text.count >= run.count else { return run.count == 2 && text.count == 1 && run.contains(text[0]) }
      let slack = run.count >= 6 ? 2 : 1
      return (0...(text.count - run.count)).contains { start in
        zip(run, text[start...]).filter { $0 != $1 }.count <= slack
      }
    }
    return lines.filter { line in
      let runs = line.split(whereSeparator: { !han($0) }).map(Array.init).filter { $0.count >= 2 }
      return runs.contains { run in !content.contains { matches(run, $0) } }
    }
  }
}

enum TestDefaults {
  /// Empties a throwaway suite. macOS still writes an empty plist for it into
  /// ~/Library/Preferences after the test returns, so the file itself is deleted
  /// once the whole test bundle has finished.
  static func remove(_ defaults: UserDefaults, suite: String) {
    defaults.removePersistentDomain(forName: suite)
    LeftoverPreferences.shared.track(suite)
  }
}

final class LeftoverPreferences: NSObject, XCTestObservation, @unchecked Sendable {
  static let shared = LeftoverPreferences()
  private let lock = NSLock()
  private var suites: Set<String> = []
  private var registered = false

  func track(_ suite: String) {
    lock.lock()
    suites.insert(suite)
    let register = !registered
    registered = true
    lock.unlock()
    if register {
      if Thread.isMainThread {
        XCTestObservationCenter.shared.addTestObserver(self)
      } else {
        DispatchQueue.main.sync { XCTestObservationCenter.shared.addTestObserver(self) }
      }
    }
  }

  func testBundleDidFinish(_ testBundle: Bundle) {
    lock.lock(); let names = suites; lock.unlock()
    for suite in names { CFPreferencesAppSynchronize(suite as CFString) }
    Thread.sleep(forTimeInterval: 1)
    let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Preferences")
    for suite in names { try? FileManager.default.removeItem(at: folder.appendingPathComponent(suite + ".plist")) }
  }
}
