import Foundation

enum FileExport {
  static func copy(_ source: URL, to destination: URL) throws {
    // The save panel already asks before replacing. Preserve that choice and keep
    // an existing destination intact if reading or writing the new file fails.
    try Data(contentsOf: source, options: .mappedIfSafe).write(to: destination, options: .atomic)
  }
}
