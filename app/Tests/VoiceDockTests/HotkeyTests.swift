import AppKit
import XCTest
@testable import VoiceDock

final class HotkeyTests: XCTestCase {
  @MainActor func testOwnDictationKeystrokesCannotCancelFnHold() async {
    let hotkey = HotkeyService()
    hotkey.holdMs = 0
    var started = 0
    var ended = 0
    var cancelled = 0
    hotkey.onDown = { started += 1 }
    hotkey.onUp = { ended += 1 }
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    for _ in 0..<400 {
      if started == 1 { break }
      try? await Task.sleep(for: .milliseconds(5))
    }
    hotkey.handle(type: .keyDown, code: 0, flags: 0, sourceTag: VoiceDockInputEvent.tag)
    hotkey.handle(type: .keyUp, code: 0, flags: 0, sourceTag: VoiceDockInputEvent.tag)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(started, 1)
    XCTAssertEqual(ended, 1)
    XCTAssertEqual(cancelled, 0)
  }
  @MainActor func testRealTypingStillCancelsFnHold() async {
    let hotkey = HotkeyService()
    hotkey.holdMs = 0
    var cancelled = 0
    var started = 0
    hotkey.onDown = { started += 1 }
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    for _ in 0..<400 {
      if started == 1 { break }
      try? await Task.sleep(for: .milliseconds(5))
    }
    XCTAssertEqual(started, 1)
    hotkey.handle(type: .keyDown, code: 0, flags: 0)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(cancelled, 1)
  }
  @MainActor func testFnStartsSynchronouslyWithoutHoldDelay() {
    let hotkey = HotkeyService()
    var count = 0
    hotkey.onDown = { count += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: CGEventFlags.maskSecondaryFn.rawValue)
    XCTAssertEqual(count, 1)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
  }
  @MainActor func testUnmatchedFnReleaseCannotCancelAnotherSession() {
    let hotkey = HotkeyService()
    var cancelled = 0
    hotkey.onCancel = { cancelled += 1 }
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    hotkey.handle(type: .flagsChanged, code: 63, flags: 0)
    XCTAssertEqual(cancelled, 0)
  }
  @MainActor func testAnotherPressCannotRetargetPendingRecognition() {
    let store = AppState()
    store.recording = true
    store.insertion.appName = "original target"
    store.hotkey.onPress?()
    XCTAssertEqual(store.insertion.appName, "original target")
    XCTAssertFalse(store.hud.isPresented)
  }
  @MainActor func testReleasedHUDCannotReappearForLateCorrection() {
    let hud = HUDController()
    hud.show("正在聆听")
    XCTAssertTrue(hud.isPresented)
    hud.hide()
    hud.offer("后到的修正", button: "替换") {}
    XCTAssertFalse(hud.isPresented)
  }
}
