import Foundation

enum TestPaths {
  /// Repository root; `VoiceDockTests/` sits directly beneath it.
  static let repositoryRoot = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .deletingLastPathComponent()
}
