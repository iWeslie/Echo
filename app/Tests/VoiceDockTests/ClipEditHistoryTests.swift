import AppKit
import XCTest

@testable import VoiceDock

final class ClipEditHistoryTests: XCTestCase {
  @MainActor func testNativeUndoRedoPreservesOrderAcrossAsyncWrites() async {
    var value = "edited"
    var writes: [String] = []
    var errors: [String] = []
    let history = ClipEditHistory(
      apply: { changes in
        try await Task.sleep(for: .milliseconds(10))
        for change in changes {
          value = change.value["text"] as! String
          writes.append(value)
        }
      }, changed: {}, busy: { _ in }, failure: { errors.append($0) })
    let manager = UndoManager()
    manager.groupsByEvent = false
    manager.beginUndoGrouping()
    history.record(
      [
        .init(
          project: "test", clip: "clip", value: ["text": "original"], inverse: ["text": "edited"])
      ], name: "编辑片段", manager: manager)
    manager.endUndoGrouping()
    XCTAssertEqual(manager.undoActionName, "编辑片段")
    manager.undo()
    XCTAssertTrue(manager.canRedo)
    // Redo is available synchronously, even if the first database write is pending.
    manager.redo()
    await history.waitUntilIdle()
    XCTAssertEqual(writes, ["original", "edited"])
    XCTAssertEqual(value, "edited")
    XCTAssertTrue(errors.isEmpty)
    manager.undo()
    await history.waitUntilIdle()
    XCTAssertEqual(value, "original")
  }

  @MainActor func testFailedWriteClearsStaleHistoryAndReportsFailure() async {
    var failures = 0
    let history = ClipEditHistory(
      apply: { _ in throw CocoaError(.fileWriteNoPermission) }, changed: {}, busy: { _ in },
      failure: { _ in failures += 1 })
    let manager = UndoManager()
    manager.groupsByEvent = false
    manager.beginUndoGrouping()
    history.record(
      [.init(project: "test", clip: "clip", value: ["deleted": 1], inverse: ["deleted": 0])],
      name: "建立片段", manager: manager)
    manager.endUndoGrouping()
    manager.undo()
    await history.waitUntilIdle()
    XCTAssertEqual(failures, 1)
    XCTAssertFalse(manager.canRedo)
    XCTAssertFalse(manager.canUndo)
  }
}
