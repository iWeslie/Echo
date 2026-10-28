import XCTest
@testable import VoiceDock

final class BreezeSettingsTests: XCTestCase {
  func testBreezeControlsRoundTripWithoutLosingVoiceModeOrSampling() throws {
    var options = BreezeOptions()
    options.mode = "design"
    options.emotion = "happy"
    options.voice_description = "自然的中文声音"
    options.cfg_scale = 3.5
    options.chunk_ms = 320
    options.use_adapter = false
    let payload = try JSONSerialization.data(withJSONObject: options.dictionary)
    XCTAssertEqual(try JSONDecoder().decode(BreezeOptions.self, from: payload), options)
    XCTAssertEqual(options.dictionary["mode"] as? String, "design")
    XCTAssertEqual(options.dictionary["seed"] as? Int, 42)
    XCTAssertEqual(options.dictionary["use_adapter"] as? Bool, false)
  }
}
