import XCTest

@testable import VoiceDock

final class FileExportTests: XCTestCase {
  func testConfirmedOverwriteAndMissingSourcePreserveDestination() throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    let source = directory.appendingPathComponent("source.wav")
    let target = directory.appendingPathComponent("export.wav")
    let bytes = Data([82, 73, 70, 70, 1, 2, 3])
    try bytes.write(to: source)
    try Data("old export".utf8).write(to: target)
    try FileExport.copy(source, to: target)
    XCTAssertEqual(try Data(contentsOf: target), bytes)
    XCTAssertThrowsError(
      try FileExport.copy(directory.appendingPathComponent("missing"), to: target))
    XCTAssertEqual(try Data(contentsOf: target), bytes)
  }
}
