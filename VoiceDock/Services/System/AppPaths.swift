import Foundation

/// Single source of truth for where the native app keeps local files.
/// Packaged builds use ~/Library/Application Support/VoiceDock. Development
/// builds carry `VoiceDockDevelopmentRoot` in Info.plist and use the repository's
/// isolated `DevData/`, so running from Xcode never touches the installed app's data.
enum AppPaths {
  static let developmentRoot: URL? = {
    if let root = ProcessInfo.processInfo.environment["VOICEDOCK_ROOT"] {
      return URL(fileURLWithPath: root, isDirectory: true)
    }
    guard let root = Bundle.main.object(forInfoDictionaryKey: "VoiceDockDevelopmentRoot") as? String
    else { return nil }
    return URL(fileURLWithPath: root, isDirectory: true)
  }()

  static var dataDirectory: URL {
    if let data = ProcessInfo.processInfo.environment["VOICEDOCK_DATA"] {
      return URL(fileURLWithPath: data, isDirectory: true)
    }
    if let root = developmentRoot,
      FileManager.default.fileExists(atPath: root.appendingPathComponent("Engine").path)
    {
      return root.appendingPathComponent("DevData", isDirectory: true)
    }
    return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
      .appendingPathComponent("VoiceDock", isDirectory: true)
  }
}
