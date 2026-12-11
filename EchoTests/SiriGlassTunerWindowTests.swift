import AppKit
import SwiftUI
import XCTest
@testable import Echo

/// The tuner window is moved by pressing anywhere that is not a control: the whole transparent
/// stage, and the text and gaps of the inspector.
@MainActor final class SiriGlassTunerWindowTests: XCTestCase {
  private var size = CGSize(width: 1240, height: 680)
  private static let inspectorWidth: CGFloat = 372
  private var window: NSWindow!
  private var host: NSView!

  override func setUp() async throws { try await mount(size) }

  private func mount(_ size: CGSize) async throws {
    self.size = size
    // Never ordered on screen: hit testing only needs the laid-out view tree.
    window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                      styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: true)
    window.isReleasedWhenClosed = false
    host = NSHostingView(rootView: SiriGlassTunerView(model: SiriGlassTunerModel()))
    window.contentView = host
    host.layoutSubtreeIfNeeded()
    try await Task.sleep(for: .milliseconds(300))
    host.layoutSubtreeIfNeeded()
  }

  override func tearDown() async throws {
    window.contentView = nil
    window = nil
    host = nil
  }

  /// `x` from the left edge, `y` from the top edge of the window content.
  private func hit(_ x: CGFloat, _ y: CGFloat) -> NSView? {
    // hitTest takes the superview's coordinates: the window frame view, origin at the bottom left.
    host.hitTest(NSPoint(x: x, y: size.height - y))
  }

  private func movesWindow(_ x: CGFloat, _ y: CGFloat) -> Bool { hit(x, y) is WindowDragArea.DragView }

  func testWholeStageMovesTheWindow() {
    let stage = CGSize(width: size.width - Self.inspectorWidth, height: size.height)
    let panel = SiriGlassTunerModel.hudSize
    // Corners, edges, just outside the dashed frame, and the middle of the light panel itself.
    let points: [(CGFloat, CGFloat)] = [
      (20, 20), (stage.width - 20, 20), (20, stage.height - 20), (stage.width - 20, stage.height - 20),
      (stage.width / 2, 40), (40, stage.height / 2), (stage.width / 2, stage.height - 26),
      (stage.width / 2 - panel.width / 2 - 40, stage.height / 2), (stage.width / 2, stage.height / 2 + panel.height / 2 + 40),
      (stage.width / 2, stage.height / 2), (stage.width / 2 + panel.width / 4, stage.height / 2 - panel.height / 4)]
    for (x, y) in points {
      XCTAssertTrue(movesWindow(x, y), "Pressing the stage at (\(x), \(y)) should move the window; hit \(String(describing: hit(x, y)))")
    }
  }

  func testResizeHandlesStillTakeTheirOwnPress() {
    let centre = CGPoint(x: (size.width - Self.inspectorWidth) / 2, y: size.height / 2)
    let panel = SiriGlassTunerModel.hudSize
    for (sx, sy) in [(-1.0, -1.0), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0)] {
      let x = centre.x + sx * panel.width / 2, y = centre.y + sy * panel.height / 2
      XCTAssertFalse(movesWindow(x, y), "The resize handle at (\(x), \(y)) must resize the panel, not move the window")
    }
  }

  func testInspectorTextAndGapsMoveTheWindowAndControlsDoNot() {
    let left = size.width - Self.inspectorWidth
    // The title sits at the top of the scrolling content, below 40 pt of padding and 18 pt in from the left.
    XCTAssertTrue(movesWindow(left + 40, 50), "Pressing the inspector's title text should move the window")
    var margin = 0, rows = 0, sliderRows = 0, taken = 0
    for y in stride(from: CGFloat(4), to: size.height - 4, by: 6) {
      // The side padding has no control in it; only the divider above the footer is not draggable.
      rows += 1
      if movesWindow(left + 8, y) { margin += 1 }
      // A parameter row: its label and its value move the window, the slider between them does not.
      if movesWindow(left + 40, y), !movesWindow(left + 200, y), movesWindow(size.width - 40, y) { sliderRows += 1 }
      for x in stride(from: left + 24, to: size.width - 24, by: 12) where !movesWindow(x, y) { taken += 1 }
    }
    XCTAssertGreaterThanOrEqual(margin, rows - 2, "The inspector's left margin should move the window from top to bottom")
    XCTAssertGreaterThanOrEqual(sliderRows, 8, "Slider labels and values move the window; the four sliders keep their own presses")
    XCTAssertGreaterThan(taken, 300, "The curve editor, sliders, menus and buttons must still receive their own presses")
  }

  func testSpaceBelowTheInspectorContentMovesATallWindow() async throws {
    window.contentView = nil
    try await mount(CGSize(width: 1240, height: 1100))
    let left = size.width - Self.inspectorWidth
    // The inspector's content is about 600 pt tall; the footer takes the last 80 pt or so.
    for y in stride(from: CGFloat(700), through: 980, by: 40) {
      XCTAssertTrue(movesWindow(left + 180, y), "The empty space at y \(y) below the inspector content should move the window; hit \(String(describing: hit(left + 180, y)))")
    }
  }
}
