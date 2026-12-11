import SwiftUI

/// One key the studio answers to. `all` is the single table behind the 键盘快捷键 panel and
/// the tooltips on the controls those keys drive, so the two cannot drift apart.
struct StudioShortcut: Identifiable, Equatable, Sendable {
  enum Context: String, CaseIterable, Sendable {
    case timeline, mediaList, processing, project, sheet
    var title: String {
      switch self {
      case .timeline: String(localized: "时间线")
      case .mediaList: String(localized: "素材列表")
      case .processing: String(localized: "处理选项")
      case .project: String(localized: "项目与片段")
      case .sheet: String(localized: "弹窗")
      }
    }
  }

  let context: Context
  let key: String
  let action: String
  /// When the key only works in part of the studio.
  var detail = ""
  /// Virtual key codes `StudioTimelineInputView.keyCommand` maps to this row; empty for keys
  /// that reach the studio another way (menu commands, SwiftUI shortcuts, modifier clicks).
  var keyCodes: [UInt16] = []

  var id: String { context.rawValue + " " + key }
  /// Tooltip for the control this key drives.
  var hint: String { String(localized: "\(action)（\(key)）") }

  // Timeline keys: StudioTimelineInputView.keyCommand. They are ignored while a text field has focus.
  static let playPause = StudioShortcut(context: .timeline, key: String(localized: "空格"), action: String(localized: "播放或暂停"), keyCodes: [49])
  static let previousFrame = StudioShortcut(context: .timeline, key: "←", action: String(localized: "后退一帧"), keyCodes: [123])
  static let nextFrame = StudioShortcut(context: .timeline, key: "→", action: String(localized: "前进一帧"), keyCodes: [124])
  static let markIn = StudioShortcut(
    context: .timeline, key: "I", action: String(localized: "把当前帧标记为入点"), detail: String(localized: "仅在选片时可用"), keyCodes: [34])
  static let markOut = StudioShortcut(
    context: .timeline, key: "O", action: String(localized: "把当前帧标记为出点并建立选区"), detail: String(localized: "仅在选片时可用"), keyCodes: [31])
  static let deleteRange = StudioShortcut(
    context: .timeline, key: "Delete", action: String(localized: "删除所选选区"), detail: String(localized: "仅在选片时可用"), keyCodes: [51, 117])
  // StudioTimelineInputController.isAdditiveSelection.
  static let extendSelection = StudioShortcut(
    context: .timeline, key: String(localized: "⌘ 或 ⇧ 点击"), action: String(localized: "加选或取消一段选区"), detail: String(localized: "仅在选片时可用"))
  // The media list's delete command.
  static let removeMedia = StudioShortcut(context: .mediaList, key: "Delete", action: String(localized: "把所选素材移出项目"))
  static let processSeries = StudioShortcut(context: .processing, key: "⌘Return", action: String(localized: "处理整个系列"))
  // The File menu's command, declared with the app's other menu commands.
  static let newProject = StudioShortcut(context: .project, key: "⌘N", action: String(localized: "新建项目"))
  // Clip edits are registered with the window's undo manager (ClipEditHistory).
  static let undo = StudioShortcut(context: .project, key: "⌘Z", action: String(localized: "撤销上一次片段修改"))
  static let redo = StudioShortcut(context: .project, key: "⇧⌘Z", action: String(localized: "重做片段修改"))
  static let confirmSheet = StudioShortcut(context: .sheet, key: "Return", action: String(localized: "执行主操作，例如导入或保存"))
  static let cancelSheet = StudioShortcut(context: .sheet, key: "Esc", action: String(localized: "取消并关闭弹窗"))

  static let all: [StudioShortcut] = [
    playPause, previousFrame, nextFrame, markIn, markOut, deleteRange, extendSelection,
    removeMedia, processSeries, newProject, undo, redo, confirmSheet, cancelSheet,
  ]

  static func rows(in context: Context) -> [StudioShortcut] { all.filter { $0.context == context } }
}

/// The 键盘快捷键 help panel, opened from the studio toolbar.
struct StudioShortcutsPanel: View {
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "键盘快捷键"), subtitle: String(localized: "在输入框里打字时，时间线的按键不会生效。"))
      Form {
        ForEach(StudioShortcut.Context.allCases, id: \.self) { context in
          Section(context.title) {
            ForEach(StudioShortcut.rows(in: context)) { row in
              LabeledContent {
                Text(row.key).font(.system(.callout, design: .rounded).weight(.medium))
                  .foregroundStyle(.primary).padding(.horizontal, 7).padding(.vertical, 2)
                  .background(.quaternary, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
              } label: {
                Text(row.action)
                if !row.detail.isEmpty { Text(row.detail) }
              }
            }
          }
        }
      }.formStyle(.grouped)
    }.frame(width: 400, height: 560)
  }
}
