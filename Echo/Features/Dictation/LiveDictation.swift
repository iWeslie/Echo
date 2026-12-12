import Foundation
import AppKit
import CryptoKit
import SwiftUI

/// Live words and audio levels notify only their respective small surfaces.
@MainActor final class DictationInputLevel: ObservableObject {
  @Published var rms: Double = 0
}
@MainActor final class DictationPresentation: ObservableObject {
  let level = DictationInputLevel()
  @Published var transcript = ""
  @Published var hypothesis = DictationHypothesis(text: "", stableScalars: 0)
}

enum DictationHotwords {
  static func removeLegacyDemo(from defaults: UserDefaults) {
    guard !defaults.bool(forKey: "removedDemoHotwordsV1") else { return }
    let words = (defaults.string(forKey: "hotwords") ?? "")
      .split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
    if words == ["qwen", "mlx", "swiftui", "voicedock"] {
      defaults.removeObject(forKey: "hotwords")
    }
    defaults.set(true, forKey: "removedDemoHotwordsV1")
  }
}

/// Bounded PCM mailbox. Normal capture sends immediately; when a socket falls
/// behind, its next send contains adjacent retained frames instead of replaying
/// one 20 ms network operation at a time. Backpressure stays on the producer.
private actor DictationAudioPackets {
  private var frames: [Data] = []
  private var bytes = 0
  private var ended = false
  private var failure: Error?
  private var readers: [CheckedContinuation<Void, Never>] = []
  private var writers: [CheckedContinuation<Void, Never>] = []
  func append(_ frame: Data) async throws {
    while bytes >= 32000 && !ended {
      await withCheckedContinuation { writers.append($0) }
    }
    try Task.checkCancellation()
    if let failure { throw failure }
    guard !ended else { throw CancellationError() }
    frames.append(frame); bytes += frame.count
    let waiting = readers; readers.removeAll(); waiting.forEach { $0.resume() }
  }
  func finish(_ error: Error? = nil) {
    ended = true; failure = error
    let waiting = readers + writers
    readers.removeAll(); writers.removeAll(); waiting.forEach { $0.resume() }
  }
  func next() async throws -> Data? {
    while frames.isEmpty && !ended {
      await withCheckedContinuation { readers.append($0) }
    }
    try Task.checkCancellation()
    if let failure { throw failure }
    guard !frames.isEmpty else { return nil }
    var packet = Data()
    while let frame = frames.first, packet.isEmpty || packet.count + frame.count <= 32000 {
      packet.append(frame); bytes -= frame.count; frames.removeFirst()
    }
    let waiting = writers; writers.removeAll(); waiting.forEach { $0.resume() }
    return packet
  }
}

enum DictationAudioSender {
  nonisolated static func start(
    _ stream: AsyncStream<Data>, send: @escaping @Sendable (Data) async throws -> Void
  ) -> Task<Void, Error> {
    Task.detached(priority: .userInitiated) {
      let packets = DictationAudioPackets()
      let producer = Task.detached(priority: .userInitiated) {
        do {
          for await frame in stream { try await packets.append(frame) }
          await packets.finish()
        } catch { await packets.finish(error) }
      }
      try await withTaskCancellationHandler {
        do {
          while let packet = try await packets.next() { try await send(packet) }
        } catch {
          producer.cancel(); await packets.finish(error); await producer.value
          throw error
        }
        await producer.value
      } onCancel: {
        producer.cancel()
        Task { await packets.finish(CancellationError()) }
      }
    }
  }
}

final class DictationCaptureLevels: @unchecked Sendable {
  private let lock = NSLock()
  private var frames = 0
  private var peak = 0.0
  func record(_ level: Double) -> Bool {
    lock.lock(); defer { lock.unlock() }
    frames += 1
    peak = max(peak, level)
    return frames % 3 == 1
  }
  var statistics: (frames: Int, peak: Double) {
    lock.lock(); defer { lock.unlock() }
    return (frames, peak)
  }
}

/// Captures the next physical hold while the previous utterance is finishing.
/// Each hold owns its stream, so release never closes another utterance's audio.
final class BufferedDictationAudio: @unchecked Sendable {
  let stream: AsyncStream<Data>
  let continuation: AsyncStream<Data>.Continuation
  private let lock = NSLock()
  private var ended = false
  private var didOverflow = false
  private var frames = 0
  private var peak = 0.0
  private var lastFrame: DispatchTime?
  init(capacity: Int = 3000) {
    let pair = AsyncStream<Data>.makeStream(bufferingPolicy: .bufferingOldest(capacity))
    stream = pair.stream
    continuation = pair.continuation
  }
  @discardableResult func append(_ data: Data, level: Double) -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard !ended else { return false }
    if case .dropped = continuation.yield(data) {
      didOverflow = true
      ended = true
      continuation.finish()
      return false
    }
    frames += 1
    peak = max(peak, level)
    lastFrame = .now()
    return true
  }
  func finish() {
    lock.lock(); defer { lock.unlock() }
    ended = true
    continuation.finish()
  }
  var statistics: (frames: Int, peak: Double) {
    lock.lock(); defer { lock.unlock() }
    return (frames, peak)
  }
  var lastFrameTime: DispatchTime? {
    lock.lock(); defer { lock.unlock() }
    return lastFrame
  }
  var overflowed: Bool {
    lock.lock(); defer { lock.unlock() }
    return didOverflow
  }
}

/// Count revisions without persisting recognized or editor text.
struct DictationRevisionMetrics {
  private var previous = ""
  private(set) var corrections = 0
  private(set) var maximumRevisedCharacters = 0
  private(set) var whitespaceCharacters = 0
  mutating func observe(_ text: String) {
    var common = 0
    for (old, new) in zip(previous, text) {
      guard String(old).utf16.elementsEqual(String(new).utf16) else { break }
      common += 1
    }
    let revised = previous.count - common
    if revised > 0 {
      corrections += 1
      maximumRevisedCharacters = max(maximumRevisedCharacters, revised)
    }
    whitespaceCharacters = text.filter(\.isWhitespace).count
    previous = text
  }
}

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
    let editRange: NSRange
    let editReplacement: String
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
  /// TextEdit can capitalize the first word on a space, even after a successful read.
  /// Require an exact document match apart from one owned ASCII initial.
  static func acceptingInitialCapital(_ value: String, expected: String, owned: NSRange) -> Self? {
    guard owned.length > 0, value.utf16.count == expected.utf16.count,
      let span = Range(owned, in: expected), let first = expected[span].first,
      first.isASCII, first.isLowercase
    else { return nil }
    var capitalized = expected
    capitalized.replaceSubrange(span.lowerBound...span.lowerBound, with: first.uppercased())
    guard value.utf16.elementsEqual(capitalized.utf16) else { return nil }
    return Self(value: value, range: owned)
  }

  /// Before any dictation has been written, accept an editor's asynchronous
  /// value refresh only at a collapsed caret. This inserts without overwriting.
  func startingAtCurrentCaret(value: String, selection: NSRange) -> Self? {
    guard range.length == 0, selection.length == 0 else { return nil }
    return Self(value: value, range: selection)
  }
  func mutation(currentValue: String, replacement: String, preserveSuffix: Bool = true,
                preservePrefix: Bool = true) -> Mutation? {
    guard currentValue.utf16.elementsEqual(expectedValue.utf16),
      let swiftRange = Range(range, in: currentValue)
    else {
      return nil
    }
    var result = currentValue
    result.replaceSubrange(swiftRange, with: replacement)
    // Keep unchanged text on both sides. Revising an early word must not delete
    // and reinsert the whole paragraph that follows it.
    let owned = String(currentValue[swiftRange])
    var prefix = owned.startIndex
    var next = replacement.startIndex
    while preservePrefix, prefix < owned.endIndex, next < replacement.endIndex,
      String(owned[prefix]).utf16.elementsEqual(String(replacement[next]).utf16) {
      prefix = owned.index(after: prefix)
      next = replacement.index(after: next)
    }
    let keptUTF16 = owned[..<prefix].utf16.count
    var oldEnd = owned.endIndex
    var newEnd = replacement.endIndex
    while preserveSuffix, oldEnd > prefix, newEnd > next {
      let oldPrevious = owned.index(before: oldEnd)
      let newPrevious = replacement.index(before: newEnd)
      guard String(owned[oldPrevious]).utf16.elementsEqual(String(replacement[newPrevious]).utf16) else { break }
      oldEnd = oldPrevious
      newEnd = newPrevious
    }
    return Mutation(range: range, replacement: replacement, resultingValue: result,
      editRange: NSRange(location: range.location + keptUTF16, length: owned[prefix..<oldEnd].utf16.count),
      editReplacement: String(replacement[next..<newEnd]))
  }
  mutating func accept(_ mutation: Mutation) {
    expectedValue = mutation.resultingValue
    range = NSRange(location: range.location, length: mutation.replacement.utf16.count)
  }
}

struct HotkeyStatusView: View {
  @ObservedObject var hotkey: HotkeyService
  var body: some View {
    LabeledContent("快捷键监听") {
      VStack(alignment: .trailing, spacing: 4) {
        Text(hotkey.status)
        if let date = hotkey.lastTrigger {
          Text("最近触发：\(date.formatted(date: .omitted, time: .standard))")
            .font(.caption).foregroundStyle(.secondary)
        }
      }
    }
    Button("重新检查") { hotkey.start() }
  }
}


extension TrackedTextRevision {
  func acceptsSelection(_ selection: NSRange, observed: NSRange?) -> Bool {
    selection == observed || selection == NSRange(location: range.location + range.length, length: 0)
  }
}

/// A delayed AX snapshot may settle after preparing the first caret. Refresh
/// only before sending any text, at a collapsed caret in the same target.
struct InitialDictationPreparation {
  private(set) var refreshes = 0
  mutating func refresh(_ revision: TrackedTextRevision, value: String, selection: NSRange?,
                       writesIssued: Bool, sameTarget: Bool) -> TrackedTextRevision? {
    guard !writesIssued, sameTarget, refreshes < 2, let selection,
      let updated = revision.startingAtCurrentCaret(value: value, selection: selection) else { return nil }
    refreshes += 1
    return updated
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

/// Explain a failed confirmation using counts and positions only. Neither the
/// editor value nor the recognition hypothesis is retained in session diagnostics.
enum DictationWriteObservation {
  static func counts(expected: String, actual: String, selection: NSRange?) -> [String: Int] {
    let wanted = Array(expected.utf16)
    let received = Array(actual.utf16)
    var prefix = 0
    while prefix < min(wanted.count, received.count), wanted[prefix] == received[prefix] { prefix += 1 }
    var suffix = 0
    while suffix < min(wanted.count, received.count) - prefix,
      wanted[wanted.count - suffix - 1] == received[received.count - suffix - 1] { suffix += 1 }
    let equal = wanted.elementsEqual(received)
    return [
      "expected_utf16": wanted.count, "actual_utf16": received.count,
      "value_mismatch": equal ? 0 : 1,
      "first_difference_utf16": equal ? -1 : prefix,
      "common_suffix_utf16": suffix,
      "expected_changed_utf16": wanted.count - prefix - suffix,
      "actual_changed_utf16": received.count - prefix - suffix,
      "selection_location": selection?.location ?? -1,
      "selection_length": selection?.length ?? -1,
      "same_after_nbsp_normalization": expected.replacingOccurrences(of: "\u{00A0}", with: " ")
        .utf16.elementsEqual(actual.replacingOccurrences(of: "\u{00A0}", with: " ").utf16) ? 1 : 0,
      "same_after_crlf_normalization": expected.replacingOccurrences(of: "\r\n", with: "\n")
        .utf16.elementsEqual(actual.replacingOccurrences(of: "\r\n", with: "\n").utf16) ? 1 : 0,
    ]
  }
}

/// While an editor applies one write, keep only the newest complete hypothesis.
/// Receiving ASR must never queue obsolete revisions behind a slow editor.
@MainActor final class LatestDictationWriter {
  struct Update {
    let text: String
    let stableScalars: Int
  }
  private var pending: Update?
  private var task: Task<Void, Never>?
  private let apply: @MainActor (Update) async -> Void
  init(apply: @escaping @MainActor (Update) async -> Void) { self.apply = apply }
  func submit(text: String, stableScalars: Int) {
    pending = Update(text: text, stableScalars: stableScalars)
    guard task == nil else { return }
    task = Task { [weak self] in
      guard let self else { return }
      while !Task.isCancelled, let next = self.pending {
        self.pending = nil
        await self.apply(next)
      }
      self.task = nil
    }
  }
  func flush(droppingPending: Bool = false) async {
    // The final hypothesis supersedes every queued partial. An edit already
    // posted to another application must still be acknowledged before it.
    if droppingPending { pending = nil }
    while let task { await task.value }
  }
  func cancel() { pending = nil; task?.cancel() }
}

/// Web text areas may materialize a trailing document newline on the first edit.
/// Only that terminal representation change is tolerated, outside the owned span.
struct PendingDictationWrite {
  let before: TrackedTextRevision
  let mutation: TrackedTextRevision.Mutation
  let issuedAt: TimeInterval
  var allowsInitialValueRefresh = false
  var allowsIntermediateKeyboardInput = false
  var allowsOwnedCaretRelocation = false
  var allowsFirstKeyboardInsertion = false
  enum Acknowledgement {
    case applied(TrackedTextRevision)
    case waiting
    case diverged
  }
  func acknowledge(_ value: String) -> Acknowledgement {
    let expected = mutation.resultingValue
    let owned = NSRange(location: mutation.range.location, length: mutation.replacement.utf16.count)
    let exact = value.utf16.elementsEqual(expected.utf16)
    let terminalNewlineAdded = !expected.hasSuffix("\n")
      && (value.utf16.elementsEqual((expected + "\n").utf16)
        || value.utf16.elementsEqual((expected + "\r\n").utf16))
    let terminalNewlineRemoved = !value.hasSuffix("\n")
      && expected.utf16.elementsEqual((value + "\n").utf16)
      && owned.location + owned.length <= value.utf16.count
    if exact || terminalNewlineAdded || terminalNewlineRemoved,
      let revision = TrackedTextRevision(value: value, range: owned) {
      return .applied(revision)
    }
    if value.utf16.elementsEqual(before.expectedValue.utf16) { return .waiting }
    if allowsIntermediateKeyboardInput,
      let revision = TrackedTextRevision.acceptingInitialCapital(value, expected: expected, owned: owned) {
      return .applied(revision)
    }
    if allowsIntermediateKeyboardInput,
      let edit = Range(mutation.editRange, in: before.expectedValue) {
      let prefix = String(before.expectedValue[..<edit.lowerBound])
      let suffix = String(before.expectedValue[edit.upperBound...])
      let oldTail = String(before.expectedValue[edit])
      let units = Array(value.utf16)
      if units.count >= prefix.utf16.count + suffix.utf16.count,
        units.starts(with: prefix.utf16), units.suffix(suffix.utf16.count).elementsEqual(suffix.utf16) {
        let middleUnits = units.dropFirst(prefix.utf16.count).dropLast(suffix.utf16.count)
        let middle = String(decoding: middleUnits, as: UTF16.self)
        if oldTail.utf16.starts(with: middle.utf16),
          String(oldTail.prefix(middle.count)).utf16.elementsEqual(middle.utf16) { return .waiting }
        // Direct Unicode input can arrive in several events. An exact prefix
        // of our replacement is still in flight, never a reason to resend it.
        let newTail = mutation.editReplacement
        if middle.utf16.count < newTail.utf16.count,
          newTail.utf16.starts(with: middle.utf16),
          String(newTail.prefix(middle.count)).utf16.elementsEqual(middle.utf16) { return .waiting }
      }
    }
    if allowsOwnedCaretRelocation,
      let relocated = ownedInsertion(in: value) { return relocated }
    // A stale selected range can describe a nonempty selection while the real
    // keyboard caret is collapsed. The first key event deletes nothing: accept
    // its exact insertion only if the entire original document is preserved.
    if allowsFirstKeyboardInsertion,
      let inserted = ownedInsertion(in: value, preserving: before.expectedValue) { return inserted }
    // A first edit can replace an editor's stale, presentation-only AX value.
    // Adopt only when the ENTIRE observed field is exactly our newly inserted
    // text (optionally its terminal newline). No other text can be overwritten.
    if allowsInitialValueRefresh, (before.range.length == 0 || allowsFirstKeyboardInsertion),
      !mutation.replacement.isEmpty {
      let inserted = mutation.replacement
      if value.utf16.elementsEqual(inserted.utf16)
        || value.utf16.elementsEqual((inserted + "\n").utf16)
        || value.utf16.elementsEqual((inserted + "\r\n").utf16),
        let refreshed = TrackedTextRevision(value: value,
          range: NSRange(location: 0, length: inserted.utf16.count)) {
        return .applied(refreshed)
      }
    }
    return .diverged
  }
  private func ownedInsertion(in value: String) -> Acknowledgement? {
    // The editor may have reported an ambiguous first caret inside repeated
    // text. Remove only our logical previous span, then require the complete
    // original document to survive around the newly observed owned text.
    guard let span = Range(before.range, in: before.expectedValue) else { return nil }
    var old = before.expectedValue
    old.removeSubrange(span)
    return ownedInsertion(in: value, preserving: old)
  }
  private func ownedInsertion(in value: String, preserving old: String) -> Acknowledgement? {
    let added = value.utf16.count - old.utf16.count
    let full = mutation.replacement
    guard added > 0, added <= full.utf16.count else { return nil }
    let fragment = String(decoding: Array(full.utf16.prefix(added)), as: UTF16.self)
    guard full.utf16.starts(with: fragment.utf16), fragment.utf16.count == added else { return nil }
    var prefix = 0
    for (a, b) in zip(old.utf16, value.utf16) { guard a == b else { break }; prefix += 1 }
    var suffix = 0
    for (a, b) in zip(old.utf16.reversed(), value.utf16.reversed()) { guard a == b else { break }; suffix += 1 }
    let minimum = max(0, old.utf16.count - suffix)
    var candidates: [NSRange] = []
    var search = value.startIndex..<value.endIndex
    for _ in 0..<64 {
      guard let span = value.range(of: fragment, options: .literal, range: search) else { break }
      let range = NSRange(span, in: value)
      if range.location >= minimum, range.location <= prefix {
        candidates.append(range)
        if candidates.count == 2 { break }
      }
      guard span.lowerBound < value.endIndex else { break }
      search = value.index(after: span.lowerBound)..<value.endIndex
    }
    guard !candidates.isEmpty else { return nil }
    if added < full.utf16.count { return .waiting }
    guard candidates.count == 1, let own = candidates.first,
      let revision = TrackedTextRevision(value: value, range: own) else { return nil }
    return .applied(revision)
  }

}

enum DictationKeyboardCompatibility {
  static func usesOwnedCaret(application: String, method: String) -> Bool {
    ["auto", "unicode"].contains(method)
  }

  static func commitsFinalOnly(application: String) -> Bool {
    // Gemini can acknowledge the first Unicode insertion and then diverge
    // when a partial is revised with synthetic backspaces.
    application == "com.google.GeminiMacOS"
  }

  enum Commit: Equatable {
    /// Words appear while speaking; each revision is confirmed by readback.
    case live
    /// One write at release that must be confirmed by readback.
    case verifiedAtRelease
    /// One write at release. The result counts as sent even when the field's
    /// own value never shows it. `known` is false for a first, exploratory use.
    case onceAtRelease(known: Bool)
  }

  /// A field that never shows typed text cannot have its first words revised:
  /// they would stay behind, unconfirmed, and block the rest. Such a field gets
  /// the whole result once. Web pages are where these fields live, so a browser
  /// field is treated that way until it has shown a write once.
  static func commit(application: String, browser: Bool, remembered: DictationTargetMemory.State?,
                     caretInsideValue: Bool = true) -> Commit {
    if commitsFinalOnly(application: application) { return .verifiedAtRelease }
    // Whatever this kind of field did before, right now its value is not the document.
    if !caretInsideValue { return .onceAtRelease(known: true) }
    switch remembered {
    case .hidesText: return .onceAtRelease(known: true)
    case .showsText: return .live
    case nil: return browser ? .onceAtRelease(known: false) : .live
    }
  }
}

extension DictationKeyboardCompatibility {
  /// The starting point for keyboard writing. A caret reported beyond the
  /// field's own value means that value is not the document: a canvas editor's
  /// hidden input reports the canvas caret while holding little or no text.
  /// Such a field can still be typed into, so it gets an unanchored start
  /// instead of falling back to an accessibility write it would discard.
  static func lock(application: String, value: String, selection: NSRange)
    -> (revision: TrackedTextRevision, caretInsideValue: Bool)? {
    if let revision = TrackedTextRevision(value: value, range: selection) { return (revision, true) }
    guard !commitsFinalOnly(application: application), selection.location != NSNotFound,
      selection.location >= 0, selection.length >= 0,
      selection.location + selection.length > value.utf16.count,
      let unanchored = TrackedTextRevision(value: value, range: NSRange(location: 0, length: 0))
    else { return nil }
    return (unanchored, false)
  }
}

/// One kind of input field, named by a digest of facts about the focused
/// element itself. Nothing around the element is read and the facts are not kept.
struct DictationTargetSignature: Equatable, Sendable {
  let key: String
  init(application: String, role: String, domIdentifier: String, domClasses: [String]) {
    let facts = [application, role, domIdentifier, domClasses.sorted().joined(separator: " ")]
      .joined(separator: "\u{1F}")
    key = SHA256.hash(data: Data(facts.utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
  }
}

/// Remembers, per kind of field, whether its accessibility value shows what was
/// typed. Canvas editors such as Figma focus a hidden input whose value is at
/// times the text and at times stale, so one hidden write outweighs any number
/// of confirmed ones: a field once seen hiding text keeps waiting for release.
final class DictationTargetMemory: @unchecked Sendable {
  enum State: String, Sendable { case showsText = "shows", hidesText = "hides" }
  static let shared = DictationTargetMemory()
  static let preferenceKey = "dictationTargetMemory.2"
  /// Entries from before a hidden write became final for its field.
  static let supersededPreferenceKey = "dictationTargetMemory"
  static let capacity = 256
  /// A healthy editor shows a write within about a tenth of a second.
  static let hiddenAfter: TimeInterval = 1.0
  private let defaults: UserDefaults
  private let lock = NSLock()
  private var entries: [String: [String: Any]]
  init(defaults: UserDefaults = .standard) {
    self.defaults = defaults
    defaults.removeObject(forKey: Self.supersededPreferenceKey)
    entries = (defaults.dictionary(forKey: Self.preferenceKey) as? [String: [String: Any]]) ?? [:]
  }
  func state(for signature: DictationTargetSignature) -> State? {
    lock.lock(); defer { lock.unlock() }
    return (entries[signature.key]?["state"] as? String).flatMap(State.init(rawValue:))
  }
  func record(_ state: State, for signature: DictationTargetSignature) {
    lock.lock(); defer { lock.unlock() }
    // Every confirmed word arrives here. Only a change is written to disk.
    let known = entries[signature.key]?["state"] as? String
    guard known != state.rawValue, known != State.hidesText.rawValue else { return }
    entries[signature.key] = ["state": state.rawValue, "changed": Date().timeIntervalSince1970]
    while entries.count > Self.capacity,
      let oldest = entries.min(by: { ($0.value["changed"] as? Double ?? 0) < ($1.value["changed"] as? Double ?? 0) }) {
      entries.removeValue(forKey: oldest.key)
    }
    defaults.set(entries, forKey: Self.preferenceKey)
  }
  /// What one write teaches. `unconfirmedAge` is how long after sending the
  /// field was last read without the text in it.
  static func lesson(confirmed: Bool, status: String, unconfirmedAge: TimeInterval?) -> State? {
    if confirmed { return .showsText }
    if status == CaretOwnedDictationWriter.unconfirmedFinalStatus { return .hidesText }
    if let unconfirmedAge, unconfirmedAge >= hiddenAfter { return .hidesText }
    return nil
  }
}

/// Launch Services names the apps that open web pages.
@MainActor enum DictationBrowsers {
  private static var known: [String: Bool] = [:]
  static func contains(bundleIdentifier: String, bundleURL: URL?) -> Bool {
    if let cached = known[bundleIdentifier] { return cached }
    guard !bundleIdentifier.isEmpty, let bundleURL, let page = URL(string: "https://example.com") else { return false }
    let path = bundleURL.standardizedFileURL.path
    let result = NSWorkspace.shared.urlsForApplications(toOpen: page)
      .contains { $0.standardizedFileURL.path == path }
    known[bundleIdentifier] = result
    return result
  }
}

/// Request the app-level accessibility bridge only for a known Chromium host.
/// Codex ships a renamed framework, so the standard Electron filename alone
/// does not identify every supported host. This policy never inspects editors.
enum DictationAccessibilityBridge {
  static func shouldEnable(application: String, frameworkNames: [String],
                           frameworkIdentifiers: [String] = [], principalClass: String = "") -> Bool {
    if frameworkNames.contains("Electron Framework.framework") { return true }
    if application == "com.tencent.qq", principalClass == "AtomApplication",
      frameworkNames.contains("QQNT.framework") { return true }
    guard application == "com.openai.codex" else { return false }
    return frameworkNames.contains("Codex Framework.framework")
      || frameworkIdentifiers.contains("com.openai.codex.framework")
  }
}

/// Electron defers manual activation for two seconds. Reposting it on every
/// short hold resets that deadline, so share a bounded cooldown across holds.
struct DictationBridgeRequests {
  private var attempts: [pid_t: TimeInterval] = [:]
  mutating func reserve(pid: pid_t, now: TimeInterval) -> Bool {
    guard pid > 0, now.isFinite else { return false }
    if let previous = attempts[pid], now - previous < 5 { return false }
    if attempts.count >= 128, attempts[pid] == nil,
      let oldest = attempts.min(by: { $0.value < $1.value })?.key { attempts.removeValue(forKey: oldest) }
    attempts[pid] = now
    return true
  }
}

/// One outstanding UI meter update at most. The independent Siri drawing
/// signal is updated before this gate and is never throttled by it.
final class DictationUIUpdateGate: @unchecked Sendable {
  private let lock = NSLock()
  private var pending = false
  private var last = -Double.infinity
  func schedule(at now: Double) -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard !pending, now - last >= 0.1 else { return false }
    pending = true; last = now; return true
  }
  func complete() { lock.lock(); pending = false; lock.unlock() }
}

enum DictationEditorSnapshot: Sendable {
  case value(String), focusChanged, unavailable
}

/// A missing initial AX focus is retryable only while this hold still owns the
/// original app/caret and has not posted any edit. Never follow a later click.
/// Explicit, single-hold fault injection. The ordinary path never creates one.
struct DictationFocusFault {
  private(set) var remaining: Int
  private(set) var injected = 0
  init(failures: Int) { remaining = min(13, max(0, failures)) }
  mutating func consume() -> Bool {
    guard remaining > 0 else { return false }
    remaining -= 1; injected += 1
    return true
  }
}

@MainActor final class DictationFocusProbe: ObservableObject {
  static let shared = DictationFocusProbe()
  @Published private(set) var armed = false
  private var expiresAt = -Double.infinity
  private var bundle = ""
  private var failures = 0
  func arm(bundle: String = "com.anthropic.claudefordesktop", failures: Int = 3,
           now: TimeInterval = ProcessInfo.processInfo.systemUptime) {
    self.bundle = bundle; self.failures = failures
    expiresAt = now + 180; armed = true
  }
  func cancel() { armed = false; expiresAt = -.infinity }
  func take(bundle: String, now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> DictationFocusFault? {
    guard armed else { return nil }
    guard now < expiresAt else { cancel(); return nil }
    guard bundle == self.bundle else { return nil }
    cancel()
    return DictationFocusFault(failures: failures)
  }
}

struct DictationFocusRecovery {
  let pid: pid_t
  let caretGeneration: UInt64
  private(set) var attempts = 0
  private var lastAttempt = -Double.infinity
  private var finalized = false
  mutating func reserve(now: TimeInterval, frontPID: pid_t, caret: UInt64,
                        wrote: Bool, secure: Bool, finalizing: Bool) -> Bool {
    guard pid > 0, frontPID == pid, caret == caretGeneration, !wrote, !secure else { return false }
    if finalizing {
      guard !finalized else { return false }
      finalized = true
    } else {
      guard attempts < 12, now - lastAttempt >= 0.1 else { return false }
    }
    attempts += 1; lastAttempt = now
    return true
  }
}

/// Continue a bounded recovery burst even if ASR pauses after its first update.
/// The caller rechecks ownership before and after every asynchronous lookup.
enum DictationFocusRetry {
  @MainActor static func run(finalizing: Bool, attempt: () async -> Bool) async {
    for index in 0..<12 {
      guard !Task.isCancelled, await attempt(), !finalizing else { return }
      if index < 11 {
        do { try await Task.sleep(for: .milliseconds(100)) }
        catch { return }
      }
    }
  }
}

struct DictationSystemPressure {
  private(set) var level: String?
  static func level(forSystemFlags value: UInt32) -> String? {
    // memorystatus exposes dispatch flags, not XNU's internal ordinal levels.
    switch value {
    case 1: return "normal"
    case 2: return "warning"
    case 4: return "critical"
    default: return nil
    }
  }
  mutating func refresh() {
    var flags: UInt32 = 0
    var size = MemoryLayout<UInt32>.size
    if sysctlbyname("kern.memorystatus_vm_pressure_level", &flags, &size, nil, 0) == 0,
      size == MemoryLayout<UInt32>.size, let current = Self.level(forSystemFlags: flags) {
      level = current
    }
  }
  mutating func record(_ event: DispatchSource.MemoryPressureEvent) {
    guard !event.isEmpty else { return }
    level = event.contains(.critical) ? "critical" : event.contains(.warning) ? "warning" : "normal"
  }
}

/// Some custom text fields expose their placeholder as AXValue while empty.
/// It is not document text and disappears after the first actual insertion.
enum EditorTextValue {
  static func isPlaceholder(_ raw: String, placeholder: String?) -> Bool {
    guard let placeholder, !placeholder.isEmpty else { return false }
    return raw.utf16.elementsEqual(placeholder.utf16)
  }
  static func actual(_ raw: String, placeholder: String?) -> String {
    isPlaceholder(raw, placeholder: placeholder) ? "" : raw
  }
}


/// A physical click or key invalidates our assumption about the real caret,
/// synchronously in the event tap before any actor hop. No coordinates or keys
/// are retained, and our own tagged input does not invalidate the generation.
final class DictationCaretInteractions: @unchecked Sendable {
  static let shared = DictationCaretInteractions()
  private let lock = NSLock()
  private var version: UInt64 = 0
  var generation: UInt64 { lock.lock(); defer { lock.unlock() }; return version }
  func invalidate() { lock.lock(); version &+= 1; lock.unlock() }
}

/// Keyboard-tail revisions using exact editor readback. Hosts that cannot
/// revise a tail safely receive a single verified final insertion, and fields
/// that never show typed text receive a single final insertion without one.
@MainActor final class CaretOwnedDictationWriter {
  nonisolated static let unconfirmedFinalStatus = "keyboard_final_unconfirmed"
  private(set) var revision: TrackedTextRevision
  private(set) var status = "not_attempted"
  private(set) var hasSent = false
  private(set) var hasConfirmed = false
  private var failureObservation: [String: Int] = [:]
  private var timings: [String: Int] = [:]
  var observation: [String: Int] { failureObservation.merging(timings) { _, timing in timing } }
  private var pending: PendingDictationWrite?
  private var pendingTrace = true
  private var capitalizedInitial: Character?
  private var failed = false
  private var pendingDiverged = false
  private var divergentReads = 0
  private var recoveredWrites = 0
  private let allowed: () -> Bool
  private let read: () async -> DictationEditorSnapshot
  private let type: (String) -> Bool
  private let delete: (Int) -> Bool
  private let event: (DictationWriteEvent) -> Void
  private let commitsFinalOnly: Bool
  private let acceptsUnconfirmedFinal: Bool
  private let finalConfirmationWindow: TimeInterval
  private var unconfirmedFinal: String?
  private var lastUnconfirmedRead: TimeInterval?
  /// How long after the outstanding write the field was last read without it.
  var unconfirmedWriteAge: TimeInterval? { hasSent && !hasConfirmed ? lastUnconfirmedRead : nil }
  init(revision: TrackedTextRevision, commitsFinalOnly: Bool = false,
       acceptsUnconfirmedFinal: Bool = false, finalConfirmationWindow: TimeInterval = 1.2,
       allowed: @escaping () -> Bool, read: @escaping () async -> DictationEditorSnapshot,
       type: @escaping (String) -> Bool, delete: @escaping (Int) -> Bool,
       event: @escaping (DictationWriteEvent) -> Void) {
    // An unconfirmed write is only acceptable when it is the hold's only write.
    self.commitsFinalOnly = commitsFinalOnly || acceptsUnconfirmedFinal
    self.acceptsUnconfirmedFinal = acceptsUnconfirmedFinal
    self.finalConfirmationWindow = finalConfirmationWindow
    self.revision = revision; self.allowed = allowed; self.read = read
    self.type = type; self.delete = delete; self.event = event
  }
  private func measure(_ name: String, since began: TimeInterval) {
    let elapsed = Int(max(0, ProcessInfo.processInfo.systemUptime - began) * 1000)
    timings[name + "_max_ms"] = max(timings[name + "_max_ms"] ?? 0, elapsed)
    timings[name + "_count"] = (timings[name + "_count"] ?? 0) + 1
  }
  private func isAllowed() -> Bool {
    let began = ProcessInfo.processInfo.systemUptime
    defer { measure("write_guard", since: began) }
    return allowed()
  }
  private func readSnapshot() async -> DictationEditorSnapshot {
    let began = ProcessInfo.processInfo.systemUptime
    defer { measure("editor_read", since: began) }
    return await read()
  }
  private func post(_ body: () -> Bool) -> Bool {
    let began = ProcessInfo.processInfo.systemUptime
    defer { measure("keyboard_post", since: began) }
    return body()
  }
  private func block(_ reason: String, actual: String? = nil) -> Bool {
    let firstFailure = !failed
    status = reason; failed = true
    if failureObservation.isEmpty {
      failureObservation = ["write_issued": hasSent ? 1 : 0, "caret_owned_keyboard": 1]
      if let actual {
        failureObservation.merge(DictationWriteObservation.counts(
          expected: pending?.mutation.resultingValue ?? revision.expectedValue, actual: actual, selection: nil)) { _, new in new }
      }
    }
    if firstFailure { event(.blocked(reason)) }
    return false
  }
  private func noteDivergence(_ value:String,pending:PendingDictationWrite) {
    divergentReads += 1; pendingDiverged = true
    if failureObservation.isEmpty {
      failureObservation=DictationWriteObservation.counts(expected:pending.mutation.resultingValue,actual:value,selection:nil)
      failureObservation["write_issued"]=1;failureObservation["caret_owned_keyboard"]=1
      failureObservation["before_utf16"]=pending.before.expectedValue.utf16.count
      failureObservation["owned_utf16"]=pending.mutation.replacement.utf16.count
      failureObservation["actual_contains_owned_text"]=pending.mutation.replacement.isEmpty ? 0 : (value.range(of:pending.mutation.replacement,options:.literal) == nil ? 0 : 1)
    }
    failureObservation["divergent_readbacks"]=divergentReads
    failureObservation["confirmation_wait_ms"]=Int(max(0,ProcessInfo.processInfo.systemUptime-pending.issuedAt)*1000)
  }
  /// `tolerant` leaves a write that was never confirmed as merely unsettled,
  /// for the caller to accept. Lost focus or caret ownership still fails.
  private func settle(attempts: Int, window: TimeInterval? = nil, tolerant: Bool = false) async -> Bool {
    guard let pending else { return true }
    let deadline = ProcessInfo.processInfo.systemUptime + (window ?? (attempts >= 20 ? 1.2 : 0.12))
    var lastDivergentValue:String?
    for attempt in 0..<attempts {
      if attempt > 0 && ProcessInfo.processInfo.systemUptime >= deadline { break }
      if attempt > 0 { try? await Task.sleep(for: .milliseconds(25)) }
      guard !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
      let snapshot = await readSnapshot()
      guard !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
      if case .focusChanged = snapshot { return block("focus_changed") }
      guard case .value(let value) = snapshot else { continue }
      switch pending.acknowledge(value) {
      case .applied(let confirmed):
        if let span = Range(confirmed.range, in: confirmed.expectedValue),
          confirmed.expectedValue[span].first != pending.mutation.replacement.first {
          capitalizedInitial = pending.mutation.replacement.first
        }
        revision = confirmed; self.pending = nil; hasConfirmed = true
        if pendingDiverged {
          recoveredWrites += 1;failureObservation["recovered_writes"]=recoveredWrites
          failureObservation["confirmation_wait_ms"]=Int(max(0,ProcessInfo.processInfo.systemUptime-pending.issuedAt)*1000)
          pendingDiverged=false
        }
        status = "keyboard_revision_verified"
        if pendingTrace { event(.confirmed(pending, method: "caret_owned_keyboard_readback")) }
        return true
      case .waiting:
        lastUnconfirmedRead = ProcessInfo.processInfo.systemUptime-pending.issuedAt
        continue
      case .diverged:
        lastUnconfirmedRead = ProcessInfo.processInfo.systemUptime-pending.issuedAt
        noteDivergence(value,pending:pending);lastDivergentValue=value
        // Contenteditable AX snapshots can expose an intermediate document
        // during a single Unicode write. Observe until it settles; never post
        // another edit or adopt a mismatching span while this send is pending.
        if !tolerant,ProcessInfo.processInfo.systemUptime-pending.issuedAt >= 1.2 {
          return block("target_value_diverged",actual:value)
        }
      }
    }
    if !tolerant,attempts >= 20,let lastDivergentValue { return block("target_value_diverged",actual:lastDivergentValue) }
    status = "waiting_for_editor"
    return false
  }
  func update(_ text: String, finalizing: Bool = false, cancelling: Bool = false) async -> Bool {
    if commitsFinalOnly && !finalizing {
      if !hasSent { status = "waiting_for_final" }
      return !failed
    }
    // The final result usually equals the text already confirmed in the editor.
    // A Return or click right after release must not turn that into a failure.
    if finalizing, pending == nil, hasConfirmed,
      let span = Range(revision.range, in: revision.expectedValue),
      revision.expectedValue[span].utf16.elementsEqual(text.utf16)
    {
      status = "verified_unchanged"; return true
    }
    guard !failed else { return false }
    if let sent = unconfirmedFinal {
      // The whole result was typed once and is never typed again.
      if !finalizing || sent.utf16.elementsEqual(text.utf16) { return true }
      return block("final_write_already_issued")
    }
    guard !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
    let settlingWrite = pending != nil
    guard await settle(attempts: finalizing || cancelling ? 48 : 1) else {
      if !failed && (finalizing || cancelling) { return block("editor_write_timeout") }
      return !failed
    }
    if commitsFinalOnly && hasSent { return block("final_write_already_issued") }
    if !hasSent && text.isEmpty { status = "verified_unchanged"; return true }
    var observed: String?
    if settlingWrite {
      // The acknowledgment is the fresh, focused snapshot. Do not issue the
      // same two cross-process AX queries again before every next word.
      observed = revision.expectedValue
    } else {
      let deadline = ProcessInfo.processInfo.systemUptime + 1.2
      for attempt in 0..<(finalizing ? 48 : 1) {
        if attempt > 0 && ProcessInfo.processInfo.systemUptime >= deadline { break }
        if attempt > 0 { try? await Task.sleep(for: .milliseconds(25)) }
        let snapshot = await readSnapshot()
        guard !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
        if case .focusChanged = snapshot { return block("focus_changed") }
        if case .value(let value) = snapshot { observed = value; break }
      }
    }
    guard let value = observed else {
      if finalizing { return block("editor_read_timeout") }
      status = "waiting_for_editor"; return true
    }
    if !hasSent, !value.utf16.elementsEqual(revision.expectedValue.utf16),
      let fresh = TrackedTextRevision(value: value, range: NSRange(location: 0, length: 0)) {
      revision = fresh
    }
    if hasConfirmed, !value.utf16.elementsEqual(revision.expectedValue.utf16),
      let adjusted = TrackedTextRevision.acceptingInitialCapital(value,
        expected: revision.expectedValue, owned: revision.range),
      let span = Range(revision.range, in: revision.expectedValue) {
      capitalizedInitial = revision.expectedValue[span].first
      revision = adjusted
    }
    // Keep an observed capital while the same word is being dictated. Undoing
    // it at release would backspace the entire sentence, only for the editor
    // to capitalize it again. A new first word still uses the recognizer's case.
    var replacement = text
    if let initial = capitalizedInitial, text.first == initial,
      let span = Range(revision.range, in: value) {
      var candidate = text
      candidate.replaceSubrange(text.startIndex...text.startIndex, with: initial.uppercased())
      let firstWord = value[span].prefix(while: { $0.isLetter })
      if firstWord.utf16.elementsEqual(candidate.prefix(while: { $0.isLetter }).utf16) {
        replacement = candidate
      } else {
        capitalizedInitial = nil
      }
    } else {
      capitalizedInitial = nil
    }
    let firstKeyboardWrite = !hasSent
    guard let mutation = revision.mutation(currentValue: value, replacement: replacement,
      preserveSuffix: false, preservePrefix: !firstKeyboardWrite) else {
      return block("target_value_changed", actual: value)
    }
    if !firstKeyboardWrite, mutation.resultingValue.utf16.elementsEqual(value.utf16) {
      status = "verified_unchanged"; return true
    }
    guard let span = Range(mutation.editRange, in: value) else { return block("invalid_edit_span") }
    // First input naturally replaces the real keyboard selection. Never send
    // backspaces based on the editor's possibly stale initial selected range.
    let count = firstKeyboardWrite ? 0 : value[span].count
    guard count <= 4096, !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
    pending = PendingDictationWrite(before: revision, mutation: mutation,
      issuedAt: ProcessInfo.processInfo.systemUptime, allowsInitialValueRefresh: !hasConfirmed && !commitsFinalOnly,
      allowsIntermediateKeyboardInput: true, allowsOwnedCaretRelocation: true,
      allowsFirstKeyboardInsertion: firstKeyboardWrite)
    pendingTrace = !cancelling
    hasSent = true
    if !cancelling { event(.issued(text, method: "caret_owned_keyboard")) }
    if count > 0, !post({ delete(count) }) { return block("keyboard_delete_failed") }
    guard !Task.isCancelled, isAllowed() else { return block("caret_or_focus_changed") }
    if !mutation.editReplacement.isEmpty, !post({ type(mutation.editReplacement) }) { return block("keyboard_write_failed") }
    // A field that never shows typed text has still received this single
    // write. Nothing was sent before it and nothing follows it.
    let tolerant = acceptsUnconfirmedFinal && finalizing && firstKeyboardWrite
    guard await settle(attempts: finalizing || cancelling ? 48 : 3,
      window: tolerant ? finalConfirmationWindow : nil, tolerant: tolerant) else {
      if tolerant && !failed {
        unconfirmedFinal = text
        status = Self.unconfirmedFinalStatus
        return true
      }
      if !failed && (finalizing || cancelling) { return block("editor_write_timeout") }
      return !failed
    }
    return true
  }
}
