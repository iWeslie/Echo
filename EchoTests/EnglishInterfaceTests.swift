import XCTest

@testable import Echo

/// The interface in two languages. The language helpers take the language as an argument
/// and are checked in every run; text that comes from the catalog is checked in English
/// when the suite runs with `-testLanguage en -testRegion US`.
final class EnglishInterfaceTests: XCTestCase {
  private func englishRun() throws {
    try XCTSkipUnless(TestLanguage.english, "Runs with -testLanguage en -testRegion US")
  }

  // MARK: Every run

  func testLanguageCodesAreChineseOrEnglish() {
    XCTAssertEqual(InterfaceLanguage.code("zh-Hans"), "zh-Hans")
    XCTAssertEqual(InterfaceLanguage.code("zh-Hant-TW"), "zh-Hans")
    XCTAssertEqual(InterfaceLanguage.code("en"), "en")
    XCTAssertEqual(InterfaceLanguage.code("fr"), "en", "Any other language gets English")
    XCTAssertEqual(InterfaceLanguage.current, TestLanguage.pick("zh-Hans", "en"))
    XCTAssertEqual(InterfaceLanguage.simplifiedChinese.title, "简体中文")
    XCTAssertEqual(InterfaceLanguage.english.title, "English")
  }

  func testTheChoiceIsStoredForThisAppOnly() throws {
    let suite = "Echo.language." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    XCTAssertEqual(InterfaceLanguage.stored(in: defaults, domain: suite), .english, "English with no choice stored")
    InterfaceLanguage.simplifiedChinese.store(in: defaults)
    XCTAssertEqual(defaults.persistentDomain(forName: suite)?["AppleLanguages"] as? [String], ["zh-Hans"])
    XCTAssertEqual(InterfaceLanguage.stored(in: defaults, domain: suite), .simplifiedChinese)
    InterfaceLanguage.english.store(in: defaults)
    XCTAssertEqual(defaults.persistentDomain(forName: suite)?["AppleLanguages"] as? [String], ["en"])
    XCTAssertEqual(InterfaceLanguage.stored(in: defaults, domain: suite), .english)
    XCTAssertEqual(InterfaceLanguage.allCases, [.english, .simplifiedChinese])
  }

  func testEnglishIsTheDefaultWhateverLanguageTheMacIsIn() throws {
    let suite = "Echo.language." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    // Nothing stored: English is stored for this app, which is what macOS reads at the next start.
    InterfaceLanguage.chooseEnglishUnlessChosen(in: defaults, domain: suite)
    XCTAssertEqual(defaults.persistentDomain(forName: suite)?["AppleLanguages"] as? [String], ["en"])
    // A choice of Chinese stays through later starts.
    InterfaceLanguage.simplifiedChinese.store(in: defaults)
    InterfaceLanguage.chooseEnglishUnlessChosen(in: defaults, domain: suite)
    XCTAssertEqual(defaults.persistentDomain(forName: suite)?["AppleLanguages"] as? [String], ["zh-Hans"])
    XCTAssertEqual(InterfaceLanguage.stored(in: defaults, domain: suite), .simplifiedChinese)
  }

  func testAChangeIsAnnouncedOnlyWhenItDiffersFromWhatIsShown() {
    XCTAssertFalse(InterfaceLanguage.changesOnReopen(.english, shown: "en"))
    XCTAssertTrue(InterfaceLanguage.changesOnReopen(.simplifiedChinese, shown: "en"))
    XCTAssertTrue(InterfaceLanguage.changesOnReopen(.english, shown: "zh-Hans"))
    XCTAssertFalse(InterfaceLanguage.changesOnReopen(.simplifiedChinese, shown: "zh-Hans"))
  }

  func testListsAndUnitsReadRightInEachLanguage() {
    XCTAssertEqual(InterfaceLanguage.sentenceList(["A"], language: "en"), "A")
    XCTAssertEqual(InterfaceLanguage.sentenceList(["A", "B"], language: "en"), "A and B")
    XCTAssertEqual(InterfaceLanguage.sentenceList(["A", "B", "C"], language: "en"), "A, B, and C")
    XCTAssertEqual(InterfaceLanguage.sentenceList(["甲", "乙"], language: "zh-Hans"), "甲和乙")
    XCTAssertEqual(InterfaceLanguage.sentenceList(["甲", "乙", "丙"], language: "zh-Hans"), "甲、乙和丙")
    XCTAssertEqual(InterfaceLanguage.sentenceList([], language: "en"), "")
    XCTAssertEqual(InterfaceLanguage.series(["A", "B"], language: "en"), "A, B")
    XCTAssertEqual(InterfaceLanguage.series(["甲", "乙"], language: "zh-Hans"), "甲、乙")
    XCTAssertEqual(InterfaceLanguage.unit("clips", count: 1, language: "en"), "clip")
    XCTAssertEqual(InterfaceLanguage.unit("clips", count: 2, language: "en"), "clips")
    XCTAssertEqual(InterfaceLanguage.unit("条", count: 1, language: "zh-Hans"), "条")
    XCTAssertEqual(InterfaceLanguage.gap(beside: "⌘", language: "en"), " ")
    XCTAssertEqual(InterfaceLanguage.gap(beside: "⌘", language: "zh-Hans"), "")
    XCTAssertEqual(InterfaceLanguage.gap(beside: "F", language: "zh-Hans"), " ")
  }

  func testDataFilesGiveNamesInTheAskedLanguage() throws {
    for language in ["en", "zh-Hans"] {
      let decoder = JSONDecoder()
      decoder.userInfo[.interfaceLanguage] = language
      let url = try XCTUnwrap(Bundle.main.url(forResource: "VoiceReviewReasons", withExtension: "json"))
      let reasons = try decoder.decode(VoiceReviewReasons.self, from: Data(contentsOf: url))
      let han: (Character) -> Bool = { $0.unicodeScalars.contains { (0x3400...0x9FFF).contains($0.value) } }
      XCTAssertEqual(reasons.categories.count, 8)
      XCTAssertEqual(reasons.categories.flatMap(\.reasons).count, 49)
      let names = reasons.categories.map(\.name) + reasons.categories.flatMap { $0.reasons.map(\.name) }
        + reasons.severity.flatMap { [$0.name, $0.hint] }
      for text in names {
        XCTAssertFalse(text.isEmpty)
        // A sound tag such as [笑] is quoted as the voice model reads it.
        let plain = text.replacingOccurrences(of: #"\[[^\]]*\]"#, with: "", options: .regularExpression)
        if language == "en" { XCTAssertFalse(plain.contains(where: han), text) }
      }
      if language == "zh-Hans" { XCTAssertTrue(names.contains { $0.contains(where: han) }) }
      let scripts = try decoder.decode(
        [VoiceReviewScript].self,
        from: Data(contentsOf: try XCTUnwrap(Bundle.main.url(forResource: "VoiceReviewScripts", withExtension: "json"))))
      XCTAssertEqual(scripts.count, 4)
      for script in scripts {
        XCTAssertEqual((script.title + script.summary).contains(where: han), language != "en", script.title)
        XCTAssertFalse(script.sentences.isEmpty, "What the voice reads stays as written")
      }
    }
    XCTAssertEqual(InterfaceLanguage.pick("中文", nil, language: "en"), "中文", "A missing English name falls back")
    XCTAssertEqual(InterfaceLanguage.pick("中文", "English", language: "zh-Hans"), "中文")
  }

  func testEnglishErrorSentencesAreShownAsWrittenOnlyInEnglish() {
    let sentence = "Download the speech recognition model first."
    XCTAssertEqual(ErrorPresentation.describe(sentence, engineReady: true, english: true).message, sentence)
    XCTAssertNil(ErrorPresentation.describe(sentence, engineReady: true, english: true).detail)
    XCTAssertEqual(ErrorPresentation.describe(sentence, engineReady: true, english: false).detail, sentence)
    for technical in [
      "Error Domain=NSCocoaErrorDomain Code=260 \"The file doesn’t exist.\"", "Traceback (most recent call last): boom",
      "KeyError: 'asr_model'", "HTTP 500", "unexpected_keyword in {json}",
    ] {
      let shown = ErrorPresentation.describe(technical, engineReady: true, english: true)
      XCTAssertEqual(shown.detail, technical, technical)
      XCTAssertNotEqual(shown.message, technical)
    }
    let microphone = ErrorPresentation.describe("Allow microphone access in System Settings first", engineReady: true, english: true)
    XCTAssertEqual(microphone.recovery, .openMicrophoneSettings)
    XCTAssertEqual(ErrorPresentation.describe("请先在系统设置里授权麦克风", engineReady: true, english: true).recovery, .openMicrophoneSettings)
    XCTAssertEqual(ErrorPresentation.describe("The request timed out.", engineReady: true, english: true).recovery, .reconnectEngine)
  }

  // MARK: English run

  func testNavigationAndSettingsAreNamedInEnglish() throws {
    try englishRun()
    XCTAssertEqual(SettingsCategory.all.map(\.title), ["General", "Dictation", "Models", "Conversation", "Privacy"])
    XCTAssertEqual(
      SettingsCategory.pane("dictation").groups.map(\.title), ["Shortcut", "Text Cleanup", "Recognition", "History", "App Rules"])
    let han: (Character) -> Bool = { $0.unicodeScalars.contains { (0x3400...0x9FFF).contains($0.value) } }
    for page in Page.allCases { XCTAssertFalse(page.title.isEmpty || page.title.contains(where: han), page.title) }
    for category in SettingsCategory.all {
      for group in category.groups {
        for text in [group.title, group.note, group.more] { XCTAssertFalse(text.contains(where: han), text) }
      }
    }
    XCTAssertEqual(String(localized: "跟随系统"), "Match System")
  }

  func testSentencesBuiltInCodeReadAsEnglish() throws {
    try englishRun()
    XCTAssertEqual(
      DictationPage.permissionNotice(microphone: false, monitoring: false, accessibility: false)?.message,
      "Dictation still needs Microphone, Input Monitoring, and Accessibility access. Allow it in System Settings.")
    XCTAssertEqual(
      DictationPage.permissionNotice(microphone: true, monitoring: false, accessibility: false)?.message,
      "Dictation still needs Input Monitoring and Accessibility access. Allow it in System Settings.")
    XCTAssertNil(DictationPage.permissionNotice(microphone: true, monitoring: true, accessibility: true))
    XCTAssertEqual(
      OnboardingReadiness.missing(granted: [.microphone], recognitionReady: false),
      "You can’t dictate yet. Missing: Input Monitoring access, Accessibility access, speech recognition model.")
    XCTAssertEqual(DictationPage.emptyStateSentence(shortcut: "Fn"), "Hold Fn and start speaking. Text appears at the cursor.")
    XCTAssertEqual(
      DictationPage.emptyStateSentence(shortcut: "⌘ Space"), "Hold ⌘ Space and start speaking. Text appears at the cursor.")
    XCTAssertEqual(
      OnboardingStep.tryInstruction(shortcut: "Right ⌘", toggles: true),
      "Press Right ⌘ once to start speaking, then press again to finish.")
    XCTAssertEqual(OnboardingStep.tryInstruction(shortcut: "Fn", toggles: false), "Hold Fn to talk, release to finish.")
    XCTAssertEqual(StudioShortcut.playPause.hint, "Play or pause (Space)")
    XCTAssertEqual(ModelRow.actionLabel(state: "loaded", name: "Whisper"), "Unload Whisper")
    XCTAssertEqual(ModelRow.actionLabel(state: "installed", name: "Whisper"), "Load Whisper")
    XCTAssertEqual(ModelRow.actionLabel(state: "error", name: "Whisper"), "Retry Downloading Whisper")
  }

  func testReviewActionsHaveWholeEnglishNames() throws {
    try englishRun()
    XCTAssertEqual(VoiceReviewAction.allCases.map(\.title), ["Flag", "Like", "Discard"])
    XCTAssertEqual(VoiceReviewAction.allCases.map { $0.title(active: true) }, ["Unflag", "Unlike", "Undo Discard"])
    XCTAssertEqual(VoiceReviewAction.allCases.map(\.appliedTitle), ["Flagged", "Liked", "Discarded"])
    XCTAssertEqual(VoiceReviewAction.reject.summary(3, unit: "clips"), "Discard: 3 clips")
    XCTAssertEqual(VoiceReviewAction.flag.summary(1, unit: "sentences"), "Flag: 1 sentence")
  }

  func testRecognitionModelNotesAndStatesAreEnglish() throws {
    try englishRun()
    XCTAssertEqual(ASRModelSection.note("asr-parakeet-en"), "English only. Fast.")
    XCTAssertFalse(ASRModelSection.note("asr-whisper-turbo").isEmpty)
    XCTAssertEqual(ASRModelSection.note("asr-whisper-large"), "The full model for many languages. Larger and slower than Turbo.")
    XCTAssertEqual(ASRModelSection.note("asr-standard"), "")
    XCTAssertEqual(ModelDownloads.stateName("missing"), "Not Downloaded")
    XCTAssertEqual(ModelDownloads.purpose("asr"), "Speech Recognition")
    XCTAssertEqual(BreezeExpression.allFillerGroups.map(\.name).first, "Happy")
    XCTAssertEqual(VoiceReviewScript.all.count, 4)
  }
}
