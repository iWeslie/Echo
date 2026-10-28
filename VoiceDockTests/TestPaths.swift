import Foundation
import XCTest

enum TestPaths {
  /// Repository root; `VoiceDockTests/` sits directly beneath it.
  static let repositoryRoot = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .deletingLastPathComponent()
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
