import Foundation

/// The lab's measurements in plain words. The engineering term each name stands for is
/// kept beside it and shown on hover, so the two can never drift apart across the
/// performance page, the benchmark report and the memory record.
enum MetricName: String, CaseIterable {
  // What is measured.
  case audibleResponse, firstAudio, generationSpeed
  // How a set of turns is summarised.
  case typical, slow, turns, stageTimes, distribution, total
  // The steps of one turn, in order.
  case recognition, firstToken, firstSentence, synthesis, playback
  // Recognition accuracy in a benchmark report.
  case characterErrors, wordErrors
  // The memory record.
  case memoryNow, memoryPeak, processPeak

  /// The steps of one conversation turn, in the order they happen.
  static let stages: [MetricName] = [.recognition, .firstToken, .firstSentence, .synthesis, .playback]

  /// The name shown on the page.
  var plain: String {
    switch self {
    case .audibleResponse: String(localized: "听到回应用时")
    case .firstAudio: String(localized: "开始出声用时")
    case .generationSpeed: String(localized: "生成速度")
    case .typical: String(localized: "通常用时")
    case .slow: String(localized: "较慢时用时")
    case .turns: String(localized: "对话轮数")
    case .stageTimes: String(localized: "各步用时")
    case .distribution: String(localized: "用时分布")
    case .total: String(localized: "总用时")
    case .recognition: String(localized: "识别语音")
    case .firstToken: String(localized: "开始回答")
    case .firstSentence: String(localized: "写完首句")
    case .synthesis: String(localized: "生成声音")
    case .playback: String(localized: "开始播放")
    case .characterErrors: String(localized: "中文错字率")
    case .wordErrors: String(localized: "英文错词率")
    case .memoryNow: String(localized: "现在占用")
    case .memoryPeak: String(localized: "24 小时内最高")
    case .processPeak: String(localized: "本次最高")
    }
  }

  /// The engineering term, for the hover tooltip.
  var term: String {
    switch self {
    case .audibleResponse: String(localized: "出声延迟：从说完到 Mac 开始播放音频")
    case .firstAudio: String(localized: "首包延迟：生成出第一段音频所需的时间")
    case .generationSpeed: String(localized: "实时系数（RTF）：生成用时除以音频时长，数值越小越快")
    case .typical: String(localized: "中位数（P50）")
    case .slow: String(localized: "P90：90% 的轮次不超过这个时间")
    case .turns: String(localized: "对话记录数")
    case .stageTimes: String(localized: "阶段耗时")
    case .distribution: String(localized: "延迟分布：直方图，每档 500 ms")
    case .total: String(localized: "总延迟")
    case .recognition: String(localized: "语音识别（ASR）完成")
    case .firstToken: String(localized: "模型首字（首个 token）")
    case .firstSentence: String(localized: "句子完成：模型生成完第一句")
    case .synthesis: String(localized: "语音合成（TTS）首段音频")
    case .playback: String(localized: "音频播放：播放回调开始")
    case .characterErrors: String(localized: "中文字错误率（CER）")
    case .wordErrors: String(localized: "英文词错误率（WER）")
    case .memoryNow: String(localized: "当前总占用：含系统计入的压缩内存")
    case .memoryPeak: String(localized: "24 小时记录峰值")
    case .processPeak: String(localized: "本次峰值：进程启动以来的最高占用，各进程可能出现在不同时间")
    }
  }
}
