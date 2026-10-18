import Foundation
import SwiftUI

/// The server's stable length counts Unicode scalars; never split a visible character.
struct DictationHypothesis: Equatable {
  let stable: String
  let provisional: String
  init(text: String, stableScalars: Int) {
    var boundary = text.startIndex
    var count = 0
    for character in text {
      count += character.unicodeScalars.count
      if count > max(0, stableScalars) { break }
      boundary = text.index(after: boundary)
    }
    stable = String(text[..<boundary])
    provisional = String(text[boundary...])
  }
  var attributed: AttributedString {
    var result = AttributedString(stable)
    var pending = AttributedString(provisional)
    pending.underlineStyle = .single
    pending.foregroundColor = .secondary
    result += pending
    return result
  }
  var compact: DictationHypothesis {
    let pending = String(provisional.suffix(100))
    let confirmed = String(stable.suffix(max(0, 100 - pending.count)))
    return DictationHypothesis(
      text: confirmed + pending, stableScalars: confirmed.unicodeScalars.count)
  }
}

/// A revision is valid only while the complete target value still matches our last write.
/// This prevents late ASR updates from replacing text the user has edited or moved.
struct TrackedTextRevision {
  private(set) var expectedValue: String
  private(set) var range: NSRange
  struct Mutation {
    let range: NSRange
    let replacement: String
    let resultingValue: String
  }
  init?(value: String, range: NSRange) {
    guard range.location != NSNotFound, range.location >= 0, range.length >= 0,
      range.location <= value.utf16.count,
      range.length <= value.utf16.count - range.location,
      let swiftRange = Range(range, in: value),
      swiftRange.lowerBound == value.endIndex || value.indices.contains(swiftRange.lowerBound),
      swiftRange.upperBound == value.endIndex || value.indices.contains(swiftRange.upperBound)
    else { return nil }
    expectedValue = value
    self.range = range
  }
  func mutation(currentValue: String, replacement: String) -> Mutation? {
    guard currentValue.utf16.elementsEqual(expectedValue.utf16),
      let swiftRange = Range(range, in: currentValue)
    else {
      return nil
    }
    var result = currentValue
    result.replaceSubrange(swiftRange, with: replacement)
    return Mutation(range: range, replacement: replacement, resultingValue: result)
  }
  mutating func accept(_ mutation: Mutation) {
    expectedValue = mutation.resultingValue
    range = NSRange(location: range.location, length: mutation.replacement.utf16.count)
  }
}

struct HotkeyStatusView: View {
  @ObservedObject var hotkey: HotkeyService
  var body: some View {
    LabeledContent("全局热键") {
      VStack(alignment: .trailing, spacing: 4) {
        Text(hotkey.status)
        if let date = hotkey.lastTrigger {
          Text("最近触发：\(date.formatted(date: .omitted, time: .standard))")
            .font(.caption).foregroundStyle(.secondary)
        }
      }
    }
    Button("重新检查热键监听") { hotkey.start() }
  }
}


extension TrackedTextRevision {
  func acceptsSelection(_ selection: NSRange, observed: NSRange?) -> Bool {
    selection == observed || selection == NSRange(location: range.location + range.length, length: 0)
  }
}

enum TextWriteConfirmation {
  case applied, unchanged, diverged
  static func classify(before: String, after: String, expected: String) -> Self {
    if after.utf16.elementsEqual(expected.utf16) { return .applied }
    if after.utf16.elementsEqual(before.utf16) { return .unchanged }
    return .diverged
  }
}
