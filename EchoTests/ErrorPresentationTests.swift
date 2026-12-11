import XCTest

@testable import Echo

/// Error alerts say what happened and what to do, never the app's name or a raw system message.
final class ErrorPresentationTests: XCTestCase {
  func testAConnectionFailureOffersToReconnectAndKeepsTheRawTextAside() {
    let shown = ErrorPresentation.describe("Could not connect to the server.", engineReady: true)
    XCTAssertEqual(shown.title, "无法连接语音引擎")
    XCTAssertEqual(shown.message, "请稍后再试，或选择“重新连接语音引擎”。")
    XCTAssertEqual(shown.recovery, .reconnectEngine)
    XCTAssertEqual(shown.recoveryTitle, "重新连接语音引擎")
    XCTAssertEqual(shown.detail, "Could not connect to the server.")
  }

  func testAnyFailureWhileTheEngineIsDownIsAConnectionFailure() {
    let shown = ErrorPresentation.describe("The operation couldn’t be completed.", engineReady: false)
    XCTAssertEqual(shown.title, "无法连接语音引擎")
    XCTAssertEqual(shown.recovery, .reconnectEngine)
  }

  func testAMissingMicrophoneGrantPointsAtSystemSettings() {
    for raw in ["请先在系统设置里授权麦克风", "请先在系统设置里授权麦克风，然后就可以语音对话。"] {
      let shown = ErrorPresentation.describe(raw, engineReady: true)
      XCTAssertEqual(shown.title, "需要麦克风权限")
      XCTAssertEqual(shown.recovery, .openMicrophoneSettings)
      XCTAssertEqual(shown.recoveryTitle, "打开系统设置…")
      XCTAssertNil(shown.detail)
    }
  }

  func testASentenceWrittenForPeopleIsShownAsItIs() {
    let shown = ErrorPresentation.describe("请先创建并选择一个音色。", engineReady: true)
    XCTAssertEqual(shown.title, "无法继续")
    XCTAssertEqual(shown.message, "请先创建并选择一个音色。")
    XCTAssertEqual(shown.recovery, .none)
    XCTAssertNil(shown.recoveryTitle)
    XCTAssertNil(shown.detail)
  }

  func testSystemTextGoesBehindDetails() {
    let shown = ErrorPresentation.describe("The file “take.wav” couldn’t be opened.", engineReady: true)
    XCTAssertEqual(shown.title, "操作没有完成")
    XCTAssertFalse(shown.message.contains("take.wav"))
    XCTAssertEqual(shown.detail, "The file “take.wav” couldn’t be opened.")
    XCTAssertEqual(shown.recovery, .none)
  }

  func testNoAlertIsTitledWithTheAppName() {
    for raw in ["", "x", "请先创建并选择音色", "timed out"] {
      for ready in [true, false] {
        XCTAssertFalse(ErrorPresentation.describe(raw, engineReady: ready).title.contains("Echo"))
      }
    }
  }
}
