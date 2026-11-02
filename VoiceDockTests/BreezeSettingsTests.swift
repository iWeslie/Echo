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

  /// The panel's filler chips and the generated grid review share Resources/BreezeFillers.json.
  func testFillerListShipsWithEveryEmotionGroupAndSoundActions() throws {
    let groups = BreezeExpression.allFillerGroups
    XCTAssertGreaterThanOrEqual(groups.count, 12)
    XCTAssertEqual(Set(groups.map(\.id)).count, groups.count)
    let presets = Set(BreezeExpression.emotions.map(\.id))
    for group in groups {
      XCTAssertTrue(presets.contains(group.emotion), group.id)
      XCTAssertFalse(group.chips.isEmpty, group.id)
      XCTAssertGreaterThanOrEqual(group.lines.count, 4, group.id)
      XCTAssertTrue(group.emotion != "custom" || !group.instruction.isEmpty, group.id)
      for line in group.lines { XCTAssertLessThanOrEqual(line.text.count, 14, line.text) }
    }
    XCTAssertTrue(BreezeExpression.events.contains("[笑]"))
    XCTAssertFalse(BreezeExpression.fillerGroups.contains { $0.id == "events" })
  }

  /// weslie2's Qwen fine-tune only exists on tts-quality; 试听 must not land on another model.
  func testQwenFineTunePinsTheModelUnlessDisabled() throws {
    func voice(_ tune: String) throws -> Voice {
      let json = """
        {"id":"v","name":"v","mode":"m","references":[],"source":{"type":"import","project_id":null,"third_party_media":true},
         "usage_ack":true,"eval":null\(tune)}
        """
      return try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    }
    XCTAssertEqual(try voice(#","fine_tune":{"enabled":true,"base_model":"tts-quality","sha256":"x"}"#).requiredQwenModel, "tts-quality")
    XCTAssertNil(try voice(#","fine_tune":{"enabled":false,"base_model":"tts-quality"}"#).requiredQwenModel)
    XCTAssertNil(try voice("").requiredQwenModel)
  }
}
