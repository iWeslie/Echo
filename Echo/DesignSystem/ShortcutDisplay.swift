import SwiftUI

/// The dictation shortcut as the person set it, for menus, hints and the first-run guide.
enum DictationShortcut {
  /// Words for a sentence or a menu line.
  static func name(_ defaults: UserDefaults = .standard) -> String {
    switch defaults.string(forKey: "shortcut") ?? "fn" {
    case "option": "右 Option"
    case "command": "右 Command"
    case "custom": "自定义快捷键"
    default: "Fn / 地球键"
    }
  }

  /// What is printed on the key, for a keycap.
  static func keycap(_ defaults: UserDefaults = .standard) -> String {
    switch defaults.string(forKey: "shortcut") ?? "fn" {
    case "option": "右 ⌥"
    case "command": "右 ⌘"
    case "custom": "快捷键"
    default: "Fn"
    }
  }
}

/// A key drawn the way macOS documentation draws one.
struct KeyCap: View {
  let label: String
  var body: some View {
    Text(label).font(.system(.title3, design: .rounded).weight(.medium))
      .padding(.horizontal, 12).padding(.vertical, 7).frame(minWidth: 44)
      .background(.quaternary, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
      .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(.separator))
      .accessibilityLabel(label)
  }
}
