import Foundation

/// Single source of truth for where the native app keeps local files.
/// Packaged builds carry `EchoDataRoot` in Info.plist (set by
/// Scripts/package.py, normally the project's `Assets/` folder). Development builds
/// carry `EchoDevelopmentRoot` and use the repository's isolated `Build/TestData/`,
/// so running from Xcode never touches the installed app's data. Preferences stay
/// in UserDefaults; only when neither key exists does the app fall back to
/// ~/Library/Application Support/Echo.
enum AppPaths {
  static let developmentRoot: URL? = {
    if let root = ProcessInfo.processInfo.environment["ECHO_ROOT"] {
      return URL(fileURLWithPath: root, isDirectory: true)
    }
    guard let root = Bundle.main.object(forInfoDictionaryKey: "EchoDevelopmentRoot") as? String
    else { return nil }
    return URL(fileURLWithPath: root, isDirectory: true)
  }()

  static var dataDirectory: URL {
    if let data = ProcessInfo.processInfo.environment["ECHO_DATA"] {
      return URL(fileURLWithPath: data, isDirectory: true)
    }
    if let data = Bundle.main.object(forInfoDictionaryKey: "EchoDataRoot") as? String,
      !data.isEmpty
    {
      return URL(fileURLWithPath: data, isDirectory: true)
    }
    if let root = developmentRoot,
      FileManager.default.fileExists(atPath: root.appendingPathComponent("Engine").path)
    {
      return root.appendingPathComponent("Build/TestData", isDirectory: true)
    }
    return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
      .appendingPathComponent("Echo", isDirectory: true)
  }
}
