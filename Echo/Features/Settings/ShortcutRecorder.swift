import AppKit
import SwiftUI

struct ShortcutRecorder: NSViewRepresentable {
  func makeNSView(context: Context) -> ShortcutButton { ShortcutButton() }
  func updateNSView(_ view: ShortcutButton, context: Context) {}
}

final class ShortcutButton: NSButton {
  private var listening = false
  override var acceptsFirstResponder: Bool { true }
  init() {
    super.init(frame: .zero)
    bezelStyle = .rounded
    title = UserDefaults.standard.string(forKey: "customKeyLabel") ?? String(localized: "录制组合键…")
    target = self
    action = #selector(record)
  }
  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
  @objc private func record() {
    listening = true
    title = String(localized: "按下组合键（Esc 取消）")
    window?.makeFirstResponder(self)
  }
  override func performKeyEquivalent(with event: NSEvent) -> Bool {
    if listening {
      keyDown(with: event)
      return true
    }
    return super.performKeyEquivalent(with: event)
  }
  override func keyDown(with event: NSEvent) {
    guard listening else {
      super.keyDown(with: event)
      return
    }
    if event.keyCode == 53 {
      listening = false
      title = String(localized: "录制组合键…")
      return
    }
    let flags = event.modifierFlags.intersection([.command, .control, .option, .shift])
    guard flags.contains(.command) || flags.contains(.control) || flags.contains(.option) else {
      return
    }
    var mask: CGEventFlags = []
    if flags.contains(.command) { mask.insert(.maskCommand) }
    if flags.contains(.control) { mask.insert(.maskControl) }
    if flags.contains(.option) { mask.insert(.maskAlternate) }
    if flags.contains(.shift) { mask.insert(.maskShift) }
    let label =
      (flags.contains(.control) ? "⌃" : "") + (flags.contains(.option) ? "⌥" : "")
      + (flags.contains(.shift) ? "⇧" : "") + (flags.contains(.command) ? "⌘" : "")
      + (event.keyCode == 49 ? "Space" : (event.charactersIgnoringModifiers ?? "").uppercased())
    UserDefaults.standard.set(Int(event.keyCode), forKey: "customKeyCode")
    UserDefaults.standard.set(Int(mask.rawValue), forKey: "customKeyFlags")
    UserDefaults.standard.set(label, forKey: "customKeyLabel")
    title = label
    listening = false
  }
}
