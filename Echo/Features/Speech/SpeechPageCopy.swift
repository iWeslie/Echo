import Foundation

/// The figures 朗读 reports after a take, under the names the page shows. The engineering
/// term each name replaces stays reachable in the hover text.
enum SpeechMetric: CaseIterable {
  case firstSound, speed, audioLength

  var name: String {
    switch self {
    case .firstSound: String(localized: "开始出声用时")
    case .speed: String(localized: "生成速度")
    case .audioLength: String(localized: "音频时长")
    }
  }

  /// What the figure was called before; reports and the engine still use these.
  var originalTerm: String {
    switch self {
    case .firstSound: String(localized: "首包延迟")
    case .speed: String(localized: "实时系数")
    case .audioLength: String(localized: "生成时长")
    }
  }

  var help: String {
    switch self {
    case .firstSound: String(localized: "从开始朗读到发出第一声的时间（\(originalTerm)）")
    case .speed: String(localized: "每生成 1 秒音频所用的秒数，越小越快（\(originalTerm)，RTF）")
    case .audioLength: String(localized: "这次生成的音频总长度（\(originalTerm)）")
    }
  }

  /// The figure with its unit, or a dash before the first take.
  func value(_ raw: Double) -> String {
    guard raw > 0 else { return "—" }
    switch self {
    case .firstSound: return String(format: "%.0f ms", raw)
    case .speed: return String(format: "%.2f", raw)
    case .audioLength: return String(format: String(localized: "%.1f 秒"), raw)
    }
  }
}

/// The primary button of both 朗读 workbenches.
enum ReadAloudAction {
  static func title(reading: Bool) -> String { reading ? String(localized: "停止") : String(localized: "朗读") }
  static func symbol(reading: Bool) -> String { reading ? "stop.fill" : "play.fill" }

  /// `generating` only applies to Breeze, where finished sentences play while later ones
  /// are still being generated.
  static func help(model: ReadAloudModel, reading: Bool, generating: Bool = false) -> String {
    if reading { return model == .breeze && generating ? String(localized: "停止生成和朗读") : String(localized: "停止朗读") }
    return model == .breeze ? String(localized: "逐句生成，每句完整后朗读（⌘↩）") : String(localized: "边生成边朗读（⌘↩）")
  }
}

/// Wording on 对话 that depends on state.
enum ConversationCopy {
  static let idleSubtitle = String(localized: "对话在这台 Mac 上处理")

  static func subtitle(switchingModel: Bool, conversing: Bool, stage: String) -> String {
    if switchingModel { return String(localized: "正在准备所选模型…") }
    return conversing ? stage : idleSubtitle
  }

  /// The one line under the empty page's title: what is still missing, or how to talk.
  static func emptyDescription(voiceCount: Int, voiceSelected: Bool, designingVoice: Bool) -> String {
    if voiceSelected || designingVoice { return String(localized: "可以输入文字，也可以开启麦克风直接说话。") }
    return voiceCount == 0 ? String(localized: "先创建一个音色，再开始对话。") : String(localized: "先在工具栏的“更多”里选择音色，再开始对话。")
  }

  /// 开始对话 needs a voice (or a designed one) and an engine that is not busy with speech.
  static func canStart(
    voiceSelected: Bool, designingVoice: Bool, synthesizing: Bool, training: Bool, switchingModel: Bool
  ) -> Bool {
    (voiceSelected || designingVoice) && !synthesizing && !training && !switchingModel
  }
}
