import XCTest
@testable import Echo

/// Wording and small decisions on 朗读 and 对话 that do not need a rendered view.
final class SpeechPageTests: XCTestCase {
  func testMetricsUsePlainNamesAndKeepTheOriginalTermInHelp() {
    XCTAssertEqual(SpeechMetric.allCases.map(\.name), ["开始出声用时", "生成速度", "音频时长"])
    XCTAssertEqual(SpeechMetric.allCases.map(\.originalTerm), ["首包延迟", "实时系数", "生成时长"])
    for metric in SpeechMetric.allCases {
      XCTAssertTrue(metric.help.contains(metric.originalTerm), metric.name)
      XCTAssertFalse(metric.name.contains(metric.originalTerm), metric.name)
    }
    XCTAssertTrue(SpeechMetric.speed.help.contains("RTF"))
  }

  func testMetricValuesKeepTheirNumbersAndUnits() {
    XCTAssertEqual(SpeechMetric.firstSound.value(412.4), "412 ms")
    XCTAssertEqual(SpeechMetric.speed.value(0.434), "0.43")
    XCTAssertEqual(SpeechMetric.audioLength.value(7.46), "7.5 秒")
    for metric in SpeechMetric.allCases { XCTAssertEqual(metric.value(0), "—", metric.name) }
  }

  func testPrimaryButtonReadsAloudAndStops() {
    XCTAssertEqual(ReadAloudAction.title(reading: false), "朗读")
    XCTAssertEqual(ReadAloudAction.title(reading: true), "停止")
    XCTAssertEqual(ReadAloudAction.symbol(reading: false), "play.fill")
    XCTAssertEqual(ReadAloudAction.symbol(reading: true), "stop.fill")
  }

  func testPrimaryButtonHelpFollowsTheModelAndTheState() {
    XCTAssertEqual(ReadAloudAction.help(model: .qwen, reading: false), "边生成边朗读（⌘↩）")
    XCTAssertEqual(ReadAloudAction.help(model: .qwen, reading: true), "停止朗读")
    // 千问 has no separate generating phase to stop.
    XCTAssertEqual(ReadAloudAction.help(model: .qwen, reading: true, generating: true), "停止朗读")
    XCTAssertEqual(ReadAloudAction.help(model: .breeze, reading: false), "逐句生成，每句完整后朗读（⌘↩）")
    XCTAssertEqual(ReadAloudAction.help(model: .breeze, reading: true, generating: true), "停止生成和朗读")
    XCTAssertEqual(ReadAloudAction.help(model: .breeze, reading: true, generating: false), "停止朗读")
  }

  func testConversationSubtitleReportsModelLoadingFirst() {
    XCTAssertEqual(ConversationCopy.subtitle(switchingModel: false, conversing: false, stage: "准备就绪"), "对话在这台 Mac 上处理")
    XCTAssertEqual(ConversationCopy.subtitle(switchingModel: false, conversing: true, stage: "正在聆听"), "正在聆听")
    XCTAssertEqual(ConversationCopy.subtitle(switchingModel: true, conversing: false, stage: "准备就绪"), "正在准备所选模型…")
  }

  func testEmptyConversationSaysWhatIsMissing() {
    XCTAssertEqual(
      ConversationCopy.emptyDescription(voiceCount: 0, voiceSelected: false, designingVoice: false),
      "先创建一个音色，再开始对话。")
    XCTAssertEqual(
      ConversationCopy.emptyDescription(voiceCount: 2, voiceSelected: false, designingVoice: false),
      "先在工具栏的“更多”里选择音色，再开始对话。")
    let ready = "可以输入文字，也可以开启麦克风直接说话。"
    XCTAssertEqual(ConversationCopy.emptyDescription(voiceCount: 2, voiceSelected: true, designingVoice: false), ready)
    // A designed voice needs no saved voice.
    XCTAssertEqual(ConversationCopy.emptyDescription(voiceCount: 0, voiceSelected: false, designingVoice: true), ready)
  }

  func testConversationStartsOnlyWithAVoiceAndAnIdleEngine() {
    func canStart(voice: Bool = true, designing: Bool = false, synthesizing: Bool = false,
                  training: Bool = false, switching: Bool = false) -> Bool {
      ConversationCopy.canStart(voiceSelected: voice, designingVoice: designing, synthesizing: synthesizing,
                                training: training, switchingModel: switching)
    }
    XCTAssertTrue(canStart())
    XCTAssertFalse(canStart(voice: false))
    XCTAssertTrue(canStart(voice: false, designing: true))
    XCTAssertFalse(canStart(synthesizing: true))
    XCTAssertFalse(canStart(training: true))
    XCTAssertFalse(canStart(switching: true))
  }
}
