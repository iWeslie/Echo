import Foundation

/// What the dictation page says in its banners and its empty state. Kept apart from the
/// view so the wording and the choice of privacy pane can be checked without a window.
enum DictationPage {
  /// The one banner shown while a permission dictation needs is missing.
  struct PermissionNotice: Equatable {
    let message: String
    /// The Privacy pane of the first missing permission, as `PermissionsCenter.open` takes it.
    let pane: String
  }

  static let unwrittenMessage = String(localized: "这段文字没能输入。已为你保留，可以手动拷贝。")

  /// Nil when all three are granted. The sentence names every missing permission; the
  /// button goes to the first one, in the order the system asks for them.
  static func permissionNotice(microphone: Bool, monitoring: Bool, accessibility: Bool)
    -> PermissionNotice?
  {
    let missing = [
      (microphone, String(localized: "麦克风"), "Microphone"), (monitoring, String(localized: "输入监控"), "ListenEvent"),
      (accessibility, String(localized: "辅助功能"), "Accessibility"),
    ].filter { !$0.0 }
    guard let first = missing.first, let last = missing.last else { return nil }
    let names =
      missing.count == 1
      ? first.1 : missing.dropLast().map(\.1).joined(separator: "、") + String(localized: "和") + last.1
    return PermissionNotice(message: String(localized: "听写还需要\(names)权限，请在系统设置里允许。"), pane: first.2)
  }

  /// `shortcut` is the name from `DictationShortcut.name()`. A name that starts with a
  /// Latin letter or a digit is set off from the Chinese before it by a space.
  static func emptyStateSentence(shortcut: String) -> String {
    let name = shortcut.trimmingCharacters(in: .whitespaces)
    let latin = name.first.map { $0.isASCII && ($0.isLetter || $0.isNumber) } ?? false
    return String(localized: "按住\(latin ? " " : "")\(name)，开始说话。文字会出现在光标所在的位置。")
  }
}
