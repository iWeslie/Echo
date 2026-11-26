import XCTest
@testable import VoiceDock

/// 设置 → 听写识别: the picker reads the engine's active model and labels both sizes.
final class ASRModelSettingsTests: XCTestCase {
  func testHealthReportsTheActiveRecognitionModel() throws {
    let json = """
      {"status":"ok","version":"0.1.0","models":[],"memory_mb":1,"data_root":"/tmp",
       "active_tts":"tts-standard","active_asr":"asr-light"}
      """
    let health = try JSONDecoder().decode(Health.self, from: Data(json.utf8))
    XCTAssertEqual(health.active_asr, "asr-light")
    let older = try JSONDecoder().decode(Health.self, from: Data(
      #"{"status":"ok","version":"0.1.0","models":[],"memory_mb":1,"data_root":"/tmp"}"#.utf8))
    XCTAssertNil(older.active_asr)
  }

  func testBothSizesSayWhatTheyTradeOff() {
    XCTAssertTrue(ASRModelSection.summary("asr-standard").contains("更准"))
    XCTAssertTrue(ASRModelSection.summary("asr-light").contains("省内存"))
    XCTAssertEqual(ASRModelSection.summary("unknown"), "")
  }
}
