import XCTest

@testable import Echo

/// The performance page names its measurements in plain words and keeps the engineering
/// term for the hover tooltip.
final class DashboardPageTests: XCTestCase {
  func testTheGlossaryNamesAreUsed() {
    XCTAssertEqual(MetricName.firstAudio.plain, "开始出声用时")
    XCTAssertTrue(MetricName.firstAudio.term.contains("首包延迟"))
    XCTAssertEqual(MetricName.generationSpeed.plain, "生成速度")
    XCTAssertTrue(MetricName.generationSpeed.term.contains("实时系数"))
    XCTAssertTrue(MetricName.generationSpeed.term.contains("RTF"))
  }

  func testTheOtherTermsStayOneHoverAway() {
    let originals: [MetricName: String] = [
      .typical: "中位数", .slow: "P90", .stageTimes: "阶段耗时", .distribution: "延迟分布",
      .total: "总延迟", .recognition: "语音识别", .firstToken: "模型首字", .firstSentence: "句子完成",
      .synthesis: "语音合成", .playback: "音频播放", .characterErrors: "中文字错误率",
      .wordErrors: "英文词错误率", .memoryNow: "当前总占用", .memoryPeak: "24 小时记录峰值",
      .processPeak: "本次峰值",
    ]
    for (metric, original) in originals {
      XCTAssertTrue(metric.term.contains(original), "\(metric) lost its term \(original)")
    }
  }

  func testPlainNamesCarryNoEngineeringTerms() {
    let jargon = [
      "首包", "实时系数", "延迟", "中位数", "峰值", "耗时", "首字", "合成", "错误率", "RTF", "ASR", "TTS",
      "CER", "WER", "P50", "P90", "token",
    ]
    for metric in MetricName.allCases {
      for word in jargon {
        XCTAssertFalse(metric.plain.contains(word), "\(metric.plain) still says \(word)")
      }
      // Latin letters in a plain name would be an abbreviation.
      XCTAssertFalse(
        metric.plain.unicodeScalars.contains { $0.isASCII && $0.properties.isAlphabetic },
        "\(metric.plain) contains an abbreviation")
    }
  }

  func testEveryMeasurementHasItsOwnNameAndADifferentTerm() {
    XCTAssertEqual(Set(MetricName.allCases.map(\.plain)).count, MetricName.allCases.count)
    for metric in MetricName.allCases {
      XCTAssertFalse(metric.plain.isEmpty)
      XCTAssertFalse(metric.term.isEmpty)
      XCTAssertNotEqual(metric.plain, metric.term)
    }
  }

  func testStagesAreTheFiveStepsOfATurnInOrder() {
    XCTAssertEqual(
      MetricName.stages, [.recognition, .firstToken, .firstSentence, .synthesis, .playback])
    XCTAssertEqual(MetricName.stages.map(\.plain), ["识别语音", "开始回答", "写完首句", "生成声音", "开始播放"])
  }
}
