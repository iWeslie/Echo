import SwiftUI

/// One group of a settings pane: its heading, one sentence of explanation, what sits behind
/// 了解更多, and the stored values its controls read or write.
///
/// Keys are written the way they are stored. A bare name is a `UserDefaults` key;
/// `engine:config.x` is a field of the engine's `/v1/config`; `engine:robot.x` a field of
/// `/v1/robot/config`; `engine:projects.location` the studio project folder;
/// `keychain:x` a keychain account; `system:loginItem` the login item macOS keeps.
struct SettingsGroup: Identifiable, Equatable {
  let id: String
  var title = ""
  var note = ""
  var more = ""
  var keys: [String] = []
  /// Shown behind 通用 > 高级… instead of on the pane itself.
  var advanced = false
}

/// A pane of the settings window. The views take their order, headings and notes from
/// `SettingsCategory.all`; only the controls inside each group are written in the views.
struct SettingsCategory: Identifiable {
  let id: String
  let title: String
  let icon: String
  let color: Color
  let groups: [SettingsGroup]

  static func pane(_ id: String) -> SettingsCategory { all.first { $0.id == id } ?? all[0] }
  func group(_ id: String) -> SettingsGroup { groups.first { $0.id == id } ?? SettingsGroup(id: id) }

  static let all: [SettingsCategory] = [
    .init(id: "general", title: String(localized: "通用"), icon: "gearshape", color: .gray, groups: [
      .init(id: "appearance", keys: ["appearance", InterfaceLanguage.preferenceKey, "system:loginItem"]),
      .init(id: "audio", title: String(localized: "音频设备"), keys: ["inputDevice", "outputDevice"]),
      .init(id: "about"),
      .init(id: "more", keys: [SettingsLayout.guideSeenKey]),
      .init(
        id: "debug", title: String(localized: "调试"), note: String(localized: "排查完成后关闭这个开关，就会停止新增听写调试、性能和运行日志。"),
        more: String(localized: "开关的状态会保留到下次启动。"),
        keys: [DebugModePreferences.mode], advanced: true),
      .init(id: "performance", title: String(localized: "当前性能"), advanced: true),
      .init(
        id: "debugContent", title: String(localized: "记录内容"),
        keys: [DictationTextTrace.preferenceKey, DebugModePreferences.performance], advanced: true),
      .init(
        id: "debugExport", title: String(localized: "查看与导出"),
        note: String(localized: "调试记录全部保存在这台 Mac 上，不保存录音或剪贴板。"),
        more: String(localized: "日志自动轮换：文字最多 8 MB，性能和运行事件各最多 4 MB。系统崩溃摘要只包含 Echo 报告的时间和版本等信息；异常退出标记也可能来自强制退出或关机。"),
        advanced: true),
      .init(id: "focusProbe", title: String(localized: "焦点恢复验证"), advanced: true),
      .init(
        id: "robot", title: String(localized: "机器人桥接"),
        keys: ["engine:robot.enabled", "engine:robot.port", "engine:robot.token", "keychain:robot"],
        advanced: true),
      .init(id: "diagnostics", title: String(localized: "诊断"), advanced: true),
      .init(
        id: "projects", title: String(localized: "工作室项目位置"),
        note: String(localized: "可以移到外置磁盘。"),
        more: String(localized: "迁移时会校验文件和数据库，并在原位置保留一份恢复副本；原始导入文件仍在原处。"),
        keys: ["engine:projects.location"], advanced: true),
    ]),
    .init(id: "dictation", title: String(localized: "听写"), icon: "waveform", color: .blue, groups: [
      .init(
        id: "shortcut", title: String(localized: "快捷键"), note: String(localized: "按住说话，松开结束。"),
        more: String(localized: "松开后，已经说出的内容会继续识别完。使用右 Option、右 Command 或自定义组合键时，可以改成按一下开始、再按一下结束，也可以调整按住多久才开始听写。"),
        keys: [
          "shortcut", "customKeyCode", "customKeyFlags", "customKeyLabel", "hotkeyToggle",
          "holdThreshold", "hudPosition",
        ]),
      .init(
        id: "cleanup", title: String(localized: "文字整理"), note: SettingsLayout.correctionNote,
        more: String(localized: "清理语气词会边说边去掉常见的停顿词和口头重复，保留数字、否定表达，以及引号和代码里的原文，不改写整句；它在这台 Mac 上完成，不需要额外的模型，修改后从下一次听写生效。纠错需要已下载的对话模型。"),
        keys: ["removeFillers", "contextCorrection"]),
      .init(
        id: "recognition", title: String(localized: "识别"), note: String(localized: "听写不保留按下快捷键之前的声音，空闲时不打开麦克风。"),
        more: String(localized: "使用 Fn 听写时，只用这一次的语音和热词，不读取之前的文字。“快速完成”在 Mac 不忙时最多再等约 3 秒，个别错词可能来不及修正；“完整复核”更有助于修正错词，长段语音要多等一会儿。Mac 繁忙时，两种方式都会直接给出已经识别好的完整文字。热词只填常用的人名或专有名词，也可以留空。"),
        keys: ["engine:config.asr_language", "insertionMode", "readContext", "twoPass", "fullRefinement", "hotwords"]),
      .init(
        id: "history", title: String(localized: "历史"), note: String(localized: "听写历史只保存在这台 Mac 上。"),
        keys: ["saveHistory", "engine:config.history_enabled", "engine:config.history_days"]),
      .init(
        id: "rules", title: String(localized: "应用规则"), note: String(localized: "听写直接输入文字，不经过剪贴板。"),
        more: String(localized: "听写不会自动拷贝文字，也不会通过剪贴板粘贴；没能输入的文字会完整保留在听写页。你可以为个别应用单独设置输入方式，或在那个应用里停用听写。"),
        keys: ["appRules"]),
    ]),
    .init(id: "models", title: String(localized: "模型"), icon: "square.stack.3d.up.fill", color: .purple, groups: [
      .init(
        id: "source", title: String(localized: "下载来源"),
        note: String(localized: "ModelScope 提供七个主模型，辅助模型仍从发布者处下载；镜像须兼容 Hugging Face。"),
        more: String(localized: "所有模型都在这台 Mac 上运行。"),
        keys: ["engine:config.download_endpoint", "engine:config.download_source"]),
      .init(id: "profile", title: String(localized: "模型档位"), keys: ["engine:config.memory_profile"]),
      .init(
        id: "asr", title: String(localized: "听写识别"), note: String(localized: "Fn 听写和对话都用这里选的模型。"),
        more: String(localized: "“更准”是 1.7B 模型，“更快”是 0.6B 模型；切换后，旧模型会从内存释放。2026-11 在这台 Mac 上实测（211 段中文和中英混说）：0.6B 的内存约为 1.7B 的一半，识别快约 40%，错字率 5.4% 对 4.9%，同音字和人名更容易出错。"),
        keys: ["engine:config.asr_model"]),
      .init(
        id: "tts", title: String(localized: "默认语音合成"), note: String(localized: "对话使用这里选的模型，朗读页在页面上方单独选择千问或 Breeze。"),
        keys: ["engine:config.tts_model", "qwenTTSModel"]),
      .init(id: "memory", title: String(localized: "内存")),
      .init(
        id: "download", title: String(localized: "下载"), note: String(localized: "首次下载需要网络，下载完成后识别、对话和合成都可以离线使用。")),
      .init(id: "catalog.asr", title: String(localized: "语音识别")),
      .init(id: "catalog.llm", title: String(localized: "对话")),
      .init(id: "catalog.tts", title: String(localized: "语音合成")),
      .init(id: "catalog.aligner", title: String(localized: "时间对齐")),
      .init(id: "catalog.vad", title: String(localized: "语音活动检测")),
      .init(id: "catalog.speaker", title: String(localized: "说话人匹配")),
      .init(id: "catalog.overlap", title: String(localized: "重叠说话检测")),
      .init(id: "catalog.separation", title: String(localized: "人声分离")),
    ]),
    .init(id: "conversation", title: String(localized: "对话"), icon: "bubble.left.and.bubble.right.fill", color: .green, groups: [
      .init(
        id: "local", title: String(localized: "对话模型"), note: String(localized: "千问开源模型在这台 Mac 上运行，不需要账号或 API Key。"),
        keys: ["defaultVoice", "engine:config.cleanup_enabled"]),
      .init(
        id: "prompt", title: String(localized: "系统提示词"), note: String(localized: "回复会直接转成语音，建议使用简短的口语句子。"),
        keys: ["engine:config.system_prompt"]),
      .init(id: "save"),
    ]),
    .init(id: "privacy", title: String(localized: "隐私"), icon: "hand.raised.fill", color: .indigo, groups: [
      .init(id: "permissions", title: String(localized: "系统权限")),
      .init(
        id: "keyboard", title: String(localized: "键盘"), note: String(localized: "使用 Fn 听写时，把系统的“按下地球键时”设为“不执行任何操作”。")),
      .init(id: "data", title: String(localized: "数据")),
    ]),
  ]
}

enum SettingsLayout {
  /// Where the window remembers its pane. Other pages write a pane id here before opening it.
  static let selectionKey = "settingsTab"
  /// The first-run guide's "seen" flag, cleared by 通用 > 重新打开首次引导….
  static let guideSeenKey = "welcomed"
  /// What 高级… stores as the pane; 调试模式 and 高级 used to be panes of their own.
  static let advancedID = "advanced"
  static let formerPaneIDs: Set<String> = ["debug", "advanced"]

  static let footnote = String(localized: "一切都在这台 Mac 上完成")
  static let correctionNote = String(localized: "根据上下文修正同音字和英文拼写。Mac 繁忙时会自动跳过。")

  struct Route: Equatable {
    let pane: String
    let advanced: Bool
  }

  /// A stored pane id, including the two that are no longer panes, to what is shown.
  static func route(for stored: String) -> Route {
    if formerPaneIDs.contains(stored) { return Route(pane: "general", advanced: true) }
    if SettingsCategory.all.contains(where: { $0.id == stored }) { return Route(pane: stored, advanced: false) }
    return Route(pane: "general", advanced: false)
  }

  /// Every stored value the window can reach.
  static var keys: Set<String> {
    Set(SettingsCategory.all.flatMap { $0.groups.flatMap(\.keys) }).union([selectionKey])
  }
}
