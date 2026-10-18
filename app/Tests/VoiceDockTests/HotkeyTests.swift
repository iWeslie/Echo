import AppKit
import Darwin
import XCTest
@testable import VoiceDock

final class HotkeyTests: XCTestCase {
  @MainActor func testRealCEventCallbackRunsOnBackgroundThreadWithoutActorTrap() async {
    let hotkey = HotkeyService()
    let result = await Task.detached {
      let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
      let ref = Unmanaged.passUnretained(hotkey).toOpaque()
      let physicalSource = CGEventSource(stateID: .privateState)!
      let ownSource = CGEventSource(stateID: .privateState)!
      ownSource.userData = VoiceDockInputEvent.tag
      var states: [Bool] = []
      for _ in 0..<20 {
        let event = CGEvent(keyboardEventSource: physicalSource, virtualKey: 63, keyDown: true)!
        event.type = .flagsChanged
        event.flags = .maskSecondaryFn
        _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, event, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
        let own = CGEvent(keyboardEventSource: ownSource, virtualKey: 0, keyDown: true)!
        _ = callback(OpaquePointer(bitPattern: 1)!, .keyDown, own, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
        let release = CGEvent(keyboardEventSource: physicalSource, virtualKey: 63, keyDown: false)!
        release.type = .flagsChanged
        release.flags = []
        _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, release, ref)
        states.append(hotkey.fnAudioWindow.isHeld)
      }
      return (pthread_main_np() != 0, states, hotkey.fnAudioWindow.generation)
    }.value
    XCTAssertFalse(result.0)
    XCTAssertEqual(result.1, Array(repeating: [true, true, false], count: 20).flatMap { $0 })
    XCTAssertEqual(result.2, 20)
  }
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
