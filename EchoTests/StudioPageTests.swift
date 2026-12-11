import AppKit
import XCTest
@testable import Echo

final class StudioPageTests: XCTestCase {
  func testShortcutTableListsEveryStudioKeyOnce() {
    let rows = StudioShortcut.all
    XCTAssertEqual(rows.count, 14)
    XCTAssertEqual(Set(rows.map(\.id)).count, rows.count, "A key may appear once per part of the studio")
    for row in rows {
      XCTAssertFalse(row.key.trimmingCharacters(in: .whitespaces).isEmpty, row.id)
      XCTAssertFalse(row.action.trimmingCharacters(in: .whitespaces).isEmpty, row.id)
      XCTAssertEqual(row.hint, "\(row.action)（\(row.key)）")
    }
  }

  func testEveryPartOfTheHelpPanelHasRowsAndNothingIsLeftOut() {
    for context in StudioShortcut.Context.allCases {
      XCTAssertFalse(context.title.isEmpty)
      XCTAssertFalse(StudioShortcut.rows(in: context).isEmpty, context.rawValue)
    }
    XCTAssertEqual(
      StudioShortcut.Context.allCases.flatMap(StudioShortcut.rows(in:)), StudioShortcut.all,
      "The panel shows the table in its own order, grouped by part")
    XCTAssertEqual(StudioShortcut.Context.allCases.map(\.title), ["时间线", "素材列表", "处理选项", "项目与片段", "弹窗"])
  }

  func testSameKeyInTwoPartsNamesDifferentActions() {
    let deletes = StudioShortcut.all.filter { $0.key == "Delete" }
    XCTAssertEqual(deletes.map(\.context), [.timeline, .mediaList])
    XCTAssertEqual(Set(deletes.map(\.action)).count, 2)
  }

  /// The timeline rows and the timeline's key handling must name the same keys, in both directions.
  @MainActor func testTimelineRowsMatchTheKeysTheTimelineHandles() throws {
    func command(_ code: UInt16, flags: NSEvent.ModifierFlags = [], editing: Bool = false) throws -> String? {
      let event = try XCTUnwrap(
        NSEvent.keyEvent(
          with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0, windowNumber: 0, context: nil,
          characters: "x", charactersIgnoringModifiers: "x", isARepeat: false, keyCode: code))
      return StudioTimelineInputView.keyCommand(event, editingText: editing)
    }
    var handled: Set<UInt16> = []
    for code in UInt16(0)..<128 where try command(code) != nil { handled.insert(code) }
    let listed = StudioShortcut.all.flatMap(\.keyCodes)
    XCTAssertEqual(Set(listed).count, listed.count, "One key code belongs to one row")
    XCTAssertEqual(Set(listed), handled)
    XCTAssertTrue(StudioShortcut.all.filter { $0.context != .timeline }.allSatisfy { $0.keyCodes.isEmpty })

    let expected: [(StudioShortcut, String)] = [
      (.playPause, "play"), (.previousFrame, "left"), (.nextFrame, "right"),
      (.markIn, "in"), (.markOut, "out"), (.deleteRange, "delete"),
    ]
    for (row, name) in expected {
      XCTAssertFalse(row.keyCodes.isEmpty, row.id)
      for code in row.keyCodes {
        XCTAssertEqual(try command(code), name, row.id)
        // The panel's one sentence says typing is left alone; modified keys belong to the menus.
        XCTAssertNil(try command(code, editing: true), row.id)
        XCTAssertNil(try command(code, flags: .command), row.id)
      }
    }
  }

  /// Marking, deleting and multi-selecting are switched off while checking clips; the rows say so.
  func testRowsLimitedToChoosingClipsSaySo() {
    let limited: [StudioShortcut] = [.markIn, .markOut, .deleteRange, .extendSelection]
    for row in StudioShortcut.all {
      XCTAssertEqual(row.detail.isEmpty, !limited.contains(row), row.id)
    }
  }
}
