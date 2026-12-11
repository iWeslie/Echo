import Foundation

/// The figures 朗读 reports after a take, under the names the page shows. The engineering
/// term each name replaces stays reachable in the hover text.
enum SpeechMetric: CaseIterable {
  case firstSound, speed, audioLength

  var name: String {
    switch self {
    case .firstSound: "开始出声用时"
    case .speed: "生成速度"
    case .audioLength: "音频时长"
    }
  }

  /// What the figure was called before; reports and the engine still use these.
  var originalTerm: String {
    switch self {
    case .firstSound: "首包延迟"
    case .speed: "实时系数"
    case .audioLength: "生成时长"
    }
  }

  var help: String {
    switch self {
    case .firstSound: "从开始朗读到发出第一声的时间（\(originalTerm)）"
    case .speed: "每生成 1 秒音频所用的秒数，越小越快（\(originalTerm)，RTF）"
    case .audioLength: "这次生成的音频总长度（\(originalTerm)）"
    }
  }

  /// The figure with its unit, or a dash before the first take.
  func value(_ raw: Double) -> String {
    guard raw > 0 else { return "—" }
    switch self {
    case .firstSound: return String(format: "%.0f ms", raw)
    case .speed: return String(format: "%.2f", raw)
    case .audioLength: return String(format: "%.1f 秒", raw)
    }
  }
}

/// The primary button of both 朗读 workbenches.
enum ReadAloudAction {
  static func title(reading: Bool) -> String { reading ? "停止" : "朗读" }
  static func symbol(reading: Bool) -> String { reading ? "stop.fill" : "play.fill" }

  /// `generating` only applies to Breeze, where finished sentences play while later ones
  /// are still being generated.
  static func help(model: ReadAloudModel, reading: Bool, generating: Bool = false) -> String {
    if reading { return model == .breeze && generating ? "停止生成和朗读" : "停止朗读" }
    return model == .breeze ? "逐句生成，每句完整后朗读（⌘↩）" : "边生成边朗读（⌘↩）"
  }
}
