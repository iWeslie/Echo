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

  /// A cleaned copy of a reference shows its label; old records without one keep the tone name.
  func testReferenceLabelsNameCleanedCopies() throws {
    let json = """
      {"id":"v","name":"v","mode":"m","source":{"type":"import","project_id":null,"third_party_media":true},
       "usage_ack":true,"eval":null,"references":[
        {"audio":"ref/calm.wav","text":"t","emotion":"calm","duration_s":7.2},
        {"audio":"ref/new.wav","text":"t","emotion":"calm","duration_s":7.2,"label":"新版 · 去噪（2026-11-03）",
         "derived_from":{"audio":"ref/calm.wav","sha256":"x","method":"m","span_s":[1.25,2.55]}},
        {"audio":"ref/blank.wav","text":"t","emotion":"happy","duration_s":3,"label":"  "}]}
      """
    let voice = try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    XCTAssertEqual(voice.references.map(referenceName), ["平静", "新版 · 去噪（2026-11-03）", "开心"])
    XCTAssertNil(referenceProvenance(voice.references[0]))
    let joined = try JSONDecoder().decode(Voice.Reference.self, from: Data("""
      {"audio":"ref/r.wav","text":"t","emotion":"calm","duration_s":7.5,"label":"新参考 · 两句（2026-11-03）",
       "sources":{"clips":[{"file":"s0003.wav","text":"a"},{"file":"s0004.wav","text":"b"}],"method":"m","sha256":"x",
                  "created_at":"2026-11-03T13:05:00+00:00"}}
      """.utf8))
    XCTAssertEqual(referenceProvenance(joined), "由 2 段确认原声合成：s0003、s0004 · 2026-11-03")
  }

  /// A Breeze fine-tune switched off after the reference changed is not offered.
  func testDisabledBreezeFineTuneIsNotActive() throws {
    func voice(_ tune: String) throws -> Voice {
      let json = """
        {"id":"v","name":"v","mode":"m","references":[],"source":{"type":"import","project_id":null,"third_party_media":true},
         "usage_ack":true,"eval":null\(tune)}
        """
      return try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    }
    let tune = #""status":"preview","training_clips":43,"validation_clips":3,"reviewed_seconds":120"#
    XCTAssertNotNil(try voice(#","breeze_fine_tune":{"# + tune + "}").activeBreezeFineTune)
    let off = try voice(#","breeze_fine_tune":{"# + tune + #","enabled":false},"fine_tune":{"enabled":false,"base_model":"tts-quality"}"#)
    XCTAssertNil(off.activeBreezeFineTune)
    XCTAssertTrue(off.fineTunesNeedRetraining)
    XCTAssertFalse(try voice("").fineTunesNeedRetraining)
  }
}
