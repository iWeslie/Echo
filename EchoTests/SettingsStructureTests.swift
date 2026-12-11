import XCTest
@testable import Echo

/// 设置 was regrouped from seven panes to five. Nothing that is stored may move with it:
/// the panes are a table of groups and the stored values each group exposes, and this
/// checks the table against what the window reached before the regrouping.
final class SettingsStructureTests: XCTestCase {
  /// Every stored value the seven-pane settings window read or wrote, taken from its code
  /// (SettingsView, ShortcutRecorder, AppRules, MaintenanceViews, and the AppState, voice
  /// and speech-model controls it embedded) before the regrouping. Bare names are
  /// UserDefaults keys; the prefixes are explained on `SettingsGroup`.
  private let formerKeys: Set<String> = [
    // The window itself
    "settingsTab",
    // 通用
    "appearance", "inputDevice", "outputDevice", "system:loginItem",
    // 听写
    "shortcut", "hotkeyToggle", "customKeyCode", "customKeyFlags", "customKeyLabel", "holdThreshold",
    "hudPosition", "removeFillers", "insertionMode", "readContext", "contextCorrection", "twoPass",
    "fullRefinement", "hotwords", "saveHistory", "appRules",
    "engine:config.history_enabled", "engine:config.history_days",
    // 本地模型
    "engine:config.download_endpoint", "engine:config.download_source", "engine:config.memory_profile",
    "engine:config.asr_model", "engine:config.tts_model", "qwenTTSModel",
    // 语音对话
    "defaultVoice", "engine:config.cleanup_enabled", "engine:config.system_prompt",
    // 调试模式
    "debugModeEnabled", "debugPerformanceEnabled", "dictationTextTraceEnabled",
    // 高级
    "engine:robot.enabled", "engine:robot.port", "engine:robot.token", "keychain:robot",
    "engine:projects.location",
  ]

  private func sentenceCount(_ text: String) -> Int {
    text.split(whereSeparator: { "。！？".contains($0) }).filter { !$0.allSatisfy(\.isWhitespace) }.count
  }

  func testEveryFormerKeyIsStillReachableAndOnlyTheGuideFlagIsNew() {
    // Added since: the guide flag, the interface language and the recognition language.
    let added: Set<String> = ["welcomed", "AppleLanguages", "engine:config.asr_language"]
    XCTAssertEqual(SettingsLayout.keys.subtracting(formerKeys), added)
    XCTAssertEqual(formerKeys.subtracting(SettingsLayout.keys), [])
    XCTAssertEqual(SettingsLayout.keys, formerKeys.union(added))
  }

  func testKeyConstantsStillSpellTheStoredNames() {
    XCTAssertEqual(SettingsLayout.selectionKey, "settingsTab")
    XCTAssertEqual(SettingsLayout.guideSeenKey, "welcomed")
    XCTAssertEqual(DebugModePreferences.mode, "debugModeEnabled")
    XCTAssertEqual(DebugModePreferences.performance, "debugPerformanceEnabled")
    XCTAssertEqual(DictationTextTrace.preferenceKey, "dictationTextTraceEnabled")
  }

  func testThereAreFivePanesInOrder() {
    XCTAssertEqual(SettingsCategory.all.map(\.id), ["general", "dictation", "models", "conversation", "privacy"])
    XCTAssertEqual(SettingsCategory.all.map(\.title), ["通用", "听写", "模型", "对话", "隐私"])
  }

  func testDictationHasExactlyItsFiveGroups() {
    let dictation = SettingsCategory.pane("dictation")
    XCTAssertEqual(dictation.groups.map(\.title), ["快捷键", "文字整理", "识别", "历史", "应用规则"])
    XCTAssertFalse(dictation.groups.contains(where: \.advanced))
  }

  func testDictationGroupsExplainThemselvesInOneSentence() {
    for group in SettingsCategory.pane("dictation").groups {
      // The correction copy is fixed by the brief and has two short sentences.
      let limit = group.note == SettingsLayout.correctionNote ? 2 : 1
      XCTAssertLessThanOrEqual(sentenceCount(group.note), limit, group.title)
      XCTAssertFalse(group.note.isEmpty, group.title)
    }
    XCTAssertEqual(sentenceCount("按住说话，松开结束。"), 1)
    XCTAssertEqual(sentenceCount("一句。两句。"), 2)
    XCTAssertEqual(sentenceCount(""), 0)
  }

  @MainActor func testFixedCopy() {
    XCTAssertEqual(SettingsLayout.footnote, "一切都在这台 Mac 上完成")
    let dictation = SettingsCategory.pane("dictation")
    XCTAssertEqual(dictation.group("shortcut").note, "按住说话，松开结束。")
    XCTAssertEqual(dictation.group("cleanup").note, "根据上下文修正同音字和英文拼写。Mac 繁忙时会自动跳过。")
    XCTAssertEqual(ASRModelSection.summary("asr-standard"), "更准（约 2.8 GB 内存）")
    XCTAssertEqual(ASRModelSection.summary("asr-light"), "更快（约 1.4 GB 内存）")
    // The measurement notes moved behind 了解更多.
    let asr = SettingsCategory.pane("models").group("asr")
    XCTAssertTrue(asr.more.contains("211 段"))
    XCTAssertFalse(asr.note.contains("211"))
  }

  func testGroupIdentifiersAreUniqueWithinAPaneAndEachKeyHasOneHome() {
    var seen: [String: String] = [:]
    for pane in SettingsCategory.all {
      XCTAssertEqual(Set(pane.groups.map(\.id)).count, pane.groups.count, pane.id)
      for group in pane.groups {
        for key in group.keys {
          XCTAssertNil(seen[key], "\(key) is in \(seen[key] ?? "") and \(pane.id).\(group.id)")
          seen[key] = "\(pane.id).\(group.id)"
        }
      }
    }
  }

  func testFormerDebugAndAdvancedPanesLiveBehindGeneralAdvanced() {
    let general = SettingsCategory.pane("general")
    let advanced = general.groups.filter(\.advanced)
    XCTAssertEqual(advanced.map(\.title), ["调试", "当前性能", "记录内容", "查看与导出", "焦点恢复验证", "机器人桥接", "诊断", "工作室项目位置"])
    // Only 通用 has an advanced area, and the entry to it is the pane's last group.
    XCTAssertEqual(general.groups.filter { !$0.advanced }.last?.id, "more")
    for pane in SettingsCategory.all where pane.id != "general" {
      XCTAssertFalse(pane.groups.contains(where: \.advanced), pane.id)
    }
    let advancedKeys = Set(advanced.flatMap(\.keys))
    XCTAssertEqual(advancedKeys, [
      "debugModeEnabled", "debugPerformanceEnabled", "dictationTextTraceEnabled",
      "engine:robot.enabled", "engine:robot.port", "engine:robot.token", "keychain:robot",
      "engine:projects.location",
    ])
  }

  func testStoredPaneIdentifiersStillLandSomewhere() {
    for id in ["general", "models", "conversation", "dictation", "privacy"] {
      XCTAssertEqual(SettingsLayout.route(for: id), .init(pane: id, advanced: false))
    }
    XCTAssertEqual(SettingsLayout.route(for: "debug"), .init(pane: "general", advanced: true))
    XCTAssertEqual(SettingsLayout.route(for: "advanced"), .init(pane: "general", advanced: true))
    XCTAssertEqual(SettingsLayout.route(for: SettingsLayout.advancedID), .init(pane: "general", advanced: true))
    XCTAssertEqual(SettingsLayout.route(for: ""), .init(pane: "general", advanced: false))
    XCTAssertEqual(SettingsLayout.route(for: "no-such-pane"), .init(pane: "general", advanced: false))
  }

  func testCatalogueGroupsNameAModelRoleEach() {
    let roles = SettingsCategory.pane("models").groups.map(\.id).filter { $0.hasPrefix("catalog.") }
      .map { String($0.dropFirst("catalog.".count)) }
    XCTAssertEqual(roles, ["asr", "llm", "tts", "aligner", "vad", "speaker", "overlap", "separation"])
  }

  func testEssentialModelsFollowTheActiveChoices() throws {
    func model(_ id: String, _ role: String, _ state: String = "missing") -> String {
      #"{"id":"\#(id)","name":"\#(id)","role":"\#(role)","repo":"r","size_gb":1,"state":"\#(state)"}"#
    }
    let models = [
      model("separator", "separation"), model("vad", "vad", "installed"), model("llm-local", "llm"),
      model("asr-standard", "asr"), model("asr-light", "asr", "installed"), model("tts-light", "tts"),
      model("tts-standard", "tts"), model("tts-breeze", "tts"), model("aligner", "aligner"),
    ].joined(separator: ",")
    let json = #"{"status":"ok","version":"0.1.0","models":[\#(models)],"memory_mb":1,"data_root":"/tmp","active_tts":"tts-light","active_asr":"asr-light"}"#
    let health = try JSONDecoder().decode(Health.self, from: Data(json.utf8))
    XCTAssertEqual(ModelDownloads.essential(health).map(\.id), ["asr-light", "llm-local", "tts-light", "vad"])
    XCTAssertEqual(ModelDownloads.essential(nil).map(\.id), [])
    let older = try JSONDecoder().decode(Health.self, from: Data(
      #"{"status":"ok","version":"0.1.0","models":[\#(models)],"memory_mb":1,"data_root":"/tmp"}"#.utf8))
    XCTAssertEqual(ModelDownloads.essential(older).map(\.id), ["asr-standard", "llm-local", "tts-standard", "vad"])
    XCTAssertEqual(ModelDownloads.stateName("missing"), "未下载")
    XCTAssertEqual(ModelDownloads.stateName("error"), "需要重试")
    XCTAssertEqual(ModelDownloads.purpose("asr"), "语音识别")
  }
}
