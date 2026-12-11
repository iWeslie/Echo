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
    case .audibleResponse: "听到回应用时"
    case .firstAudio: "开始出声用时"
    case .generationSpeed: "生成速度"
    case .typical: "通常用时"
    case .slow: "较慢时用时"
    case .turns: "对话轮数"
    case .stageTimes: "各步用时"
    case .distribution: "用时分布"
    case .total: "总用时"
    case .recognition: "识别语音"
    case .firstToken: "开始回答"
    case .firstSentence: "写完首句"
    case .synthesis: "生成声音"
    case .playback: "开始播放"
    case .characterErrors: "中文错字率"
    case .wordErrors: "英文错词率"
    case .memoryNow: "现在占用"
    case .memoryPeak: "24 小时内最高"
    case .processPeak: "本次最高"
    }
  }

  /// The engineering term, for the hover tooltip.
  var term: String {
    switch self {
    case .audibleResponse: "出声延迟：从说完到 Mac 开始播放音频"
    case .firstAudio: "首包延迟：生成出第一段音频所需的时间"
    case .generationSpeed: "实时系数（RTF）：生成用时除以音频时长，数值越小越快"
    case .typical: "中位数（P50）"
    case .slow: "P90：90% 的轮次不超过这个时间"
    case .turns: "对话记录数"
    case .stageTimes: "阶段耗时"
    case .distribution: "延迟分布：直方图，每档 500 ms"
    case .total: "总延迟"
    case .recognition: "语音识别（ASR）完成"
    case .firstToken: "模型首字（首个 token）"
    case .firstSentence: "句子完成：模型生成完第一句"
    case .synthesis: "语音合成（TTS）首段音频"
    case .playback: "音频播放：播放回调开始"
    case .characterErrors: "中文字错误率（CER）"
    case .wordErrors: "英文词错误率（WER）"
    case .memoryNow: "当前总占用：含系统计入的压缩内存"
    case .memoryPeak: "24 小时记录峰值"
    case .processPeak: "本次峰值：进程启动以来的最高占用，各进程可能出现在不同时间"
    }
  }
}
