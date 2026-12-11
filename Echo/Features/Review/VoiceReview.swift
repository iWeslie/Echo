import AVFoundation
import Foundation

/// Fixed listening scripts shared with Tools/voice_review_generate.py.
struct VoiceReviewScript: Codable, Identifiable, Sendable {
  let id: String
  let title: String
  let summary: String
  let sentences: [String]

  static let all: [VoiceReviewScript] = {
    guard let url = Bundle.main.url(forResource: "VoiceReviewScripts", withExtension: "json"),
      let data = try? Data(contentsOf: url)
    else { return [] }
    return (try? JSONDecoder().decode([VoiceReviewScript].self, from: data)) ?? []
  }()

  /// The title and summary follow the interface language; the sentences are what the voice reads.
  init(from decoder: Decoder) throws {
    let fields = try decoder.dataFile()
    id = try fields.decode(String.self, forKey: DataFileKey("id"))
    title = try decoder.localizedText("title")
    summary = try decoder.localizedText("summary")
    sentences = try fields.decode([String].self, forKey: DataFileKey("sentences"))
  }
}

/// One generated listening pass: a single continuous WAV plus where each
/// sentence starts and ends in it, as reported by the engine's segment events.
struct VoiceReviewRun: Codable, Identifiable, Sendable {
  struct Sentence: Codable, Identifiable, Equatable, Sendable {
    let index: Int
    let text: String
    let start: Double
    let end: Double
    /// Grid runs only: the group (emotion id, e.g. "happy") and a short capsule label.
    var group: String? = nil
    var label: String? = nil
    var id: Int { index }
  }
  /// Grid runs only: display order and Chinese names of the clip groups.
  struct Group: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let name: String
  }
  let id: String
  let title: String
  let preset: String
  let voice_id: String
  let voice_name: String
  let model: String
  let seed: Int?
  let created_at: String
  let sample_rate: Int
  let audio: String
  let source: String
  let sentences: [Sentence]
  var groups: [Group]? = nil

  /// Episode clips put up for the listener to accept or drop before training.
  var isMaterial: Bool { source == "material" }
  /// Many short clips in one WAV, listened to as a dense grid of capsules.
  var isGrid: Bool { source == "grid" }
}

/// The listener's verdict on one sentence. Only the listener writes these.
struct VoiceReviewMark: Codable, Equatable, Sendable {
  var problem: Bool
  var note: String
  var updated_at: String
  /// Grid runs: "like" or "reject"; nil when the clip is unmarked.
  var verdict: String? = nil
  /// Grid runs, rejected clips: reason ids from VoiceReviewReasons.json. The
  /// free-text 其他原因 is `note`.
  var reasons: [String]? = nil
  /// Grid runs, rejected clips: subjective severity 1–5 (5 matters most).
  var severity: Int? = nil

  static let like = "like"
  static let reject = "reject"

  var isEmpty: Bool {
    !problem && note.isEmpty && verdict == nil && (reasons ?? []).isEmpty && severity == nil
  }
  /// A rejected clip with at least one reason, a severity or a written note.
  var hasRejectDetails: Bool { !(reasons ?? []).isEmpty || severity != nil || !note.isEmpty }
}

/// The three things a listener can do to a sentence or clip, with the one name and the
/// one symbol each has everywhere on the review page. Display only: what is stored
/// (`problem`, "like", "reject") stays in VoiceReviewMark.
enum VoiceReviewAction: String, CaseIterable, Sendable {
  case flag, like, reject

  var title: String {
    switch self {
    case .flag: String(localized: "标记")
    case .like: String(localized: "喜欢")
    case .reject: String(localized: "剔除")
    }
  }

  /// The outline symbol; the active state uses its filled variant.
  var symbol: String {
    switch self {
    case .flag: "flag"
    case .like: "heart"
    case .reject: "xmark.circle"
    }
  }

  func symbol(active: Bool) -> String { active ? symbol + ".fill" : symbol }

  /// What the control does next: the action itself, or taking it back.
  func title(active: Bool) -> String { active ? undoTitle : title }

  /// Taking the action back, e.g. 取消剔除.
  var undoTitle: String {
    switch self {
    case .flag: String(localized: "取消标记")
    case .like: String(localized: "取消喜欢")
    case .reject: String(localized: "取消剔除")
    }
  }

  /// The state of a sentence or clip the action was applied to, e.g. 已剔除.
  var appliedTitle: String {
    switch self {
    case .flag: String(localized: "已标记")
    case .like: String(localized: "已喜欢")
    case .reject: String(localized: "已剔除")
    }
  }

  /// A total in the run list or a header, e.g. "剔除 3 条".
  func summary(_ count: Int, unit: String) -> String {
    String(localized: "\(title) \(count) \(InterfaceLanguage.unit(unit, count: count))")
  }
}

/// Why a grid clip was rejected: categories × reasons and the severity scale,
/// from Resources/VoiceReviewReasons.json (also read by Tools/voice_review_reasons.py).
struct VoiceReviewReasons: Codable, Sendable {
  struct Reason: Codable, Identifiable, Hashable, Sendable {
    let id: String
    let name: String
  }
  struct Category: Codable, Identifiable, Sendable {
    let id: String
    let name: String
    let reasons: [Reason]
  }
  struct Severity: Codable, Identifiable, Sendable {
    let value: Int
    let name: String
    let hint: String
    var id: Int { value }
  }
  let severity: [Severity]
  let categories: [Category]

  static let shared: VoiceReviewReasons = {
    guard let url = Bundle.main.url(forResource: "VoiceReviewReasons", withExtension: "json"),
      let data = try? Data(contentsOf: url),
      let value = try? JSONDecoder().decode(VoiceReviewReasons.self, from: data)
    else { return VoiceReviewReasons(severity: [], categories: []) }
    return value
  }()

  init(severity: [Severity], categories: [Category]) {
    self.severity = severity
    self.categories = categories
  }

  /// Display name for a reason id (the id itself when unknown).
  func name(_ id: String) -> String {
    for category in categories {
      if let reason = category.reasons.first(where: { $0.id == id }) { return reason.name }
    }
    return id
  }
}

// Names and hints follow the interface language (`name_en`, `hint_en` in the file).
extension VoiceReviewReasons.Reason {
  init(from decoder: Decoder) throws {
    id = try decoder.dataFile().decode(String.self, forKey: DataFileKey("id"))
    name = try decoder.localizedText("name")
  }
}

extension VoiceReviewReasons.Category {
  init(from decoder: Decoder) throws {
    let fields = try decoder.dataFile()
    id = try fields.decode(String.self, forKey: DataFileKey("id"))
    name = try decoder.localizedText("name")
    reasons = try fields.decode([VoiceReviewReasons.Reason].self, forKey: DataFileKey("reasons"))
  }
}

extension VoiceReviewReasons.Severity {
  init(from decoder: Decoder) throws {
    value = try decoder.dataFile().decode(Int.self, forKey: DataFileKey("value"))
    name = try decoder.localizedText("name")
    hint = try decoder.localizedText("hint")
  }
}

/// Pure grid logic (sections, filtering, autoplay order), kept free of audio for tests.
enum VoiceReviewGrid {
  struct Section: Identifiable, Equatable {
    let id: String
    let name: String
    /// Clips shown in this section, in run order.
    let items: [VoiceReviewRun.Sentence]
    /// Clips in this group that are not rejected.
    let kept: Int
    let rejected: Int
  }

  static let otherID = "__other__"
  static let otherName = String(localized: "其他")

  static func isRejected(_ index: Int, _ marks: [String: VoiceReviewMark]) -> Bool {
    marks[String(index)]?.verdict == VoiceReviewMark.reject
  }

  /// Sections in `groups` order; clips with a missing or unknown group go under 其他.
  /// Rejected clips are left out unless `showRejected`. Empty sections are dropped.
  static func sections(
    _ run: VoiceReviewRun, marks: [String: VoiceReviewMark], showRejected: Bool
  ) -> [Section] {
    var seen = Set<String>()
    let groups = (run.groups ?? []).filter { seen.insert($0.id).inserted }
    var buckets: [String: [VoiceReviewRun.Sentence]] = [:]
    for sentence in run.sentences {
      let key = sentence.group.flatMap { seen.contains($0) ? $0 : nil } ?? otherID
      buckets[key, default: []].append(sentence)
    }
    let ordered = groups.map { ($0.id, $0.name) } + [(otherID, otherName)]
    return ordered.compactMap { id, name in
      let all = buckets[id] ?? []
      let rejected = all.filter { isRejected($0.index, marks) }.count
      let items = showRejected ? all : all.filter { !isRejected($0.index, marks) }
      guard !items.isEmpty else { return nil }
      return Section(id: id, name: name, items: items, kept: all.count - rejected, rejected: rejected)
    }
  }

  /// Clip indices continuous play goes through: every non-rejected clip, in section order.
  static func queue(_ run: VoiceReviewRun, marks: [String: VoiceReviewMark]) -> [Int] {
    sections(run, marks: marks, showRejected: false).flatMap { $0.items.map(\.index) }
  }
}

/// Totals shown in the run list.
struct VoiceReviewCounts: Equatable {
  var problems = 0
  var likes = 0
  var rejects = 0
  /// Rejected clips that carry reasons, a severity or a note.
  var explained = 0

  init(_ marks: [String: VoiceReviewMark]) {
    for mark in marks.values {
      if mark.problem { problems += 1 }
      if mark.verdict == VoiceReviewMark.like { likes += 1 }
      if mark.verdict == VoiceReviewMark.reject {
        rejects += 1
        if mark.hasRejectDetails { explained += 1 }
      }
    }
  }
}

@MainActor final class VoiceReviewStore: ObservableObject {
  @Published private(set) var runs: [VoiceReviewRun] = []
  @Published private(set) var selected: VoiceReviewRun?
  @Published private(set) var marks: [String: VoiceReviewMark] = [:]
  @Published private(set) var peaks: [Float] = []
  @Published private(set) var playing = false
  @Published private(set) var position: Double = 0
  @Published private(set) var duration: Double = 0
  @Published var singleSentence = false
  @Published private(set) var generating: String?
  @Published private(set) var progress: Double = 0
  /// Grid runs: the clip last started from the grid (highlighted while it plays).
  @Published private(set) var clipIndex: Int?
  @Published private(set) var autoplaying = false
  private var autoplay: Task<Void, Never>?
  /// Silence between clips during continuous play.
  static let autoplayGap: Duration = .milliseconds(300)
  private var player: AVAudioPlayer?
  private var stopAt: Double?
  private var ticker: Task<Void, Never>?
  private var generation: Task<Void, Never>?

  private let customRoot: URL?

  init(root: URL? = nil) { customRoot = root }

  var root: URL {
    customRoot ?? AppPaths.dataDirectory.appendingPathComponent("voice-reviews", isDirectory: true)
  }

  var currentIndex: Int? {
    guard let selected else { return nil }
    return selected.sentences.last { $0.start <= position + 0.001 }?.index
  }

  func problemCount(_ run: VoiceReviewRun) -> Int { counts(run).problems }

  /// Problem/like/reject totals from a run's saved marks.json.
  func counts(_ run: VoiceReviewRun) -> VoiceReviewCounts {
    if run.id == selected?.id { return VoiceReviewCounts(marks) }
    guard let data = try? Data(contentsOf: folder(run.id).appendingPathComponent("marks.json")),
      let marks = try? JSONDecoder().decode([String: VoiceReviewMark].self, from: data)
    else { return VoiceReviewCounts([:]) }
    return VoiceReviewCounts(marks)
  }

  func reload() {
    let folders = (try? FileManager.default.contentsOfDirectory(
      at: root, includingPropertiesForKeys: nil)) ?? []
    runs = folders.compactMap { folder in
      guard let data = try? Data(contentsOf: folder.appendingPathComponent("run.json")) else {
        return nil
      }
      return try? JSONDecoder().decode(VoiceReviewRun.self, from: data)
    }.sorted { $0.created_at > $1.created_at }
    if let selected, !runs.contains(where: { $0.id == selected.id }) { select(nil) }
  }

  func select(_ id: String?) {
    stop()
    clipIndex = nil
    guard let id, let run = runs.first(where: { $0.id == id }) else {
      selected = nil; marks = [:]; peaks = []; duration = 0; position = 0
      return
    }
    selected = run
    position = 0
    let folder = folder(run.id)
    if let data = try? Data(contentsOf: folder.appendingPathComponent("marks.json")) {
      marks = (try? JSONDecoder().decode([String: VoiceReviewMark].self, from: data)) ?? [:]
    } else {
      marks = [:]
    }
    let audio = folder.appendingPathComponent(run.audio)
    player = try? AVAudioPlayer(contentsOf: audio)
    player?.prepareToPlay()
    duration = player?.duration ?? run.sentences.last?.end ?? 0
    peaks = Self.peaks(audio, buckets: 1600)
  }

  // MARK: Playback

  func toggle() { playing ? pause() : play() }

  func play(from time: Double? = nil, until end: Double? = nil) {
    guard let player else { return }
    if let time { player.currentTime = max(0, min(time, duration)) }
    if player.currentTime >= duration - 0.01 { player.currentTime = 0 }
    stopAt = end
    player.play()
    playing = true
    ticker?.cancel()
    ticker = Task { [weak self] in
      while !Task.isCancelled {
        try? await Task.sleep(for: .milliseconds(30))
        guard let self else { return }
        self.tick()
      }
    }
  }

  /// Pauses playback and ends continuous play.
  func pause() {
    stopAutoplay()
    halt()
  }

  private func halt() {
    player?.pause()
    playing = false
    ticker?.cancel()
    ticker = nil
    if let player { position = player.currentTime }
  }

  func stop() {
    pause()
    player?.currentTime = 0
    position = 0
  }

  func seek(to time: Double) {
    let time = max(0, min(time, duration))
    player?.currentTime = time
    position = time
    if playing {
      // A seek leaves single-sentence mode pointing at the sentence now under the playhead.
      stopAt = singleSentence ? sentence(at: time)?.end : nil
    }
  }

  /// Plays from a sentence; `single` (default: the 只播当前句 setting) stops at its end.
  func playSentence(_ index: Int, single: Bool? = nil) {
    guard let sentence = selected?.sentences.first(where: { $0.index == index }) else { return }
    play(from: sentence.start, until: (single ?? singleSentence) ? sentence.end : nil)
    position = sentence.start
  }

  func step(_ offset: Int) {
    guard let sentences = selected?.sentences, !sentences.isEmpty else { return }
    let current = sentences.firstIndex { $0.index == currentIndex } ?? -1
    let target = max(0, min(sentences.count - 1, current + offset))
    if playing { playSentence(sentences[target].index) } else { seek(to: sentences[target].start) }
  }

  private func sentence(at time: Double) -> VoiceReviewRun.Sentence? {
    selected?.sentences.last { $0.start <= time + 0.001 }
  }

  private func tick() {
    guard let player else { return }
    position = player.currentTime
    if let stopAt, position >= stopAt {
      halt()
      seek(to: stopAt)
    } else if !player.isPlaying {
      playing = false
      ticker?.cancel()
      ticker = nil
      if position <= 0.01 { position = duration }
    }
  }

  // MARK: Grid

  /// Grid sections for the selected run.
  func gridSections(showRejected: Bool) -> [VoiceReviewGrid.Section] {
    guard let selected else { return [] }
    return VoiceReviewGrid.sections(selected, marks: marks, showRejected: showRejected)
  }

  /// Clip order for continuous play: visible, non-rejected clips.
  var autoplayQueue: [Int] {
    guard let selected else { return [] }
    return VoiceReviewGrid.queue(selected, marks: marks)
  }

  /// Plays just one clip, ending any continuous play.
  func playClip(_ index: Int) {
    stopAutoplay()
    startClip(index)
  }

  private func startClip(_ index: Int) {
    guard let sentence = selected?.sentences.first(where: { $0.index == index }) else { return }
    clipIndex = index
    playSentence(index, single: true)
    position = sentence.start
  }

  /// Plays every non-rejected clip in grid order with a short gap, starting at `index`.
  func startAutoplay(from index: Int? = nil) {
    stopAutoplay()
    halt()
    let queue = autoplayQueue
    guard !queue.isEmpty, player != nil else { return }
    let begin = index.flatMap { queue.firstIndex(of: $0) } ?? 0
    autoplaying = true
    autoplay = Task { [weak self] in
      for (offset, index) in queue[begin...].enumerated() {
        guard let self, !Task.isCancelled else { return }
        // A clip rejected while continuous play runs is skipped.
        if VoiceReviewGrid.isRejected(index, self.marks) { continue }
        if offset > 0 {
          try? await Task.sleep(for: Self.autoplayGap)
          guard !Task.isCancelled else { return }
        }
        self.startClip(index)
        while self.playing && !Task.isCancelled {
          try? await Task.sleep(for: .milliseconds(30))
        }
      }
      guard let self, !Task.isCancelled else { return }
      self.autoplaying = false
      self.autoplay = nil
      self.clipIndex = nil
    }
  }

  func stopAutoplay() {
    autoplay?.cancel()
    autoplay = nil
    autoplaying = false
  }

  /// Space on the grid: pause if anything plays, otherwise continue from the last clip.
  func toggleGrid() {
    if playing || autoplaying { pause() } else { startAutoplay(from: clipIndex) }
  }

  // MARK: Marks

  func mark(_ index: Int) -> VoiceReviewMark? { marks[String(index)] }

  func setProblem(_ index: Int, _ problem: Bool) {
    var mark = marks[String(index)] ?? VoiceReviewMark(problem: false, note: "", updated_at: "")
    mark.problem = problem
    save(index, mark)
  }

  func setNote(_ index: Int, _ note: String) {
    var mark = marks[String(index)] ?? VoiceReviewMark(problem: false, note: "", updated_at: "")
    guard mark.note != note else { return }
    mark.note = note
    save(index, mark)
  }

  /// Sets a grid verdict ("like", "reject" or nil to clear).
  func setVerdict(_ index: Int, _ verdict: String?) {
    var mark = marks[String(index)] ?? VoiceReviewMark(problem: false, note: "", updated_at: "")
    guard mark.verdict != verdict else { return }
    if mark.verdict == VoiceReviewMark.reject {
      mark.reasons = nil
      mark.severity = nil
      mark.note = ""
    }
    mark.verdict = verdict
    save(index, mark)
  }

  func verdict(_ index: Int) -> String? { marks[String(index)]?.verdict }

  /// Rejects a grid clip with its reasons, severity and 其他原因 text.
  func setRejectDetails(_ index: Int, reasons: [String], severity: Int?, note: String) {
    var mark = marks[String(index)] ?? VoiceReviewMark(problem: false, note: "", updated_at: "")
    let cleaned = note.trimmingCharacters(in: .whitespacesAndNewlines)
    let next = (VoiceReviewMark.reject, reasons.isEmpty ? nil : reasons, severity, cleaned)
    guard (mark.verdict, mark.reasons, mark.severity, mark.note) != next else { return }
    (mark.verdict, mark.reasons, mark.severity, mark.note) = next
    save(index, mark)
  }

  private func save(_ index: Int, _ mark: VoiceReviewMark) {
    guard let selected else { return }
    var mark = mark
    mark.updated_at = ISO8601DateFormatter().string(from: .now)
    if mark.isEmpty { marks[String(index)] = nil } else {
      marks[String(index)] = mark
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    if let data = try? encoder.encode(marks) {
      try? data.write(to: folder(selected.id).appendingPathComponent("marks.json"), options: .atomic)
    }
  }

  // MARK: Generation

  func cancelGeneration() {
    generation?.cancel()
  }

  func generate(
    _ scripts: [VoiceReviewScript], voice: Voice, model: String, breeze: BreezeOptions,
    engine: EngineClient, failure: @escaping @MainActor (String) -> Void
  ) {
    guard generation == nil, !scripts.isEmpty else { return }
    stop()
    generation = Task { [weak self] in
      guard let self else { return }
      defer { self.generating = nil; self.progress = 0; self.generation = nil }
      var last: String?
      for (number, script) in scripts.enumerated() {
        guard !Task.isCancelled else { break }
        self.generating =
          scripts.count > 1 ? "\(script.title)（\(number + 1)/\(scripts.count)）" : script.title
        self.progress = 0
        do {
          last = try await self.generate(
            script, voice: voice, model: model, breeze: breeze, engine: engine)
        } catch is CancellationError {
          break
        } catch {
          if !Task.isCancelled { failure(error.localizedDescription) }
          break
        }
      }
      self.reload()
      if let last { self.select(last) }
    }
  }

  private func generate(
    _ script: VoiceReviewScript, voice: Voice, model: String, breeze: BreezeOptions,
    engine: EngineClient
  ) async throws -> String {
    let ws = try engine.socket("/v1/tts/stream")
    defer { ws.cancel(with: .normalClosure, reason: nil) }
    try await engine.send(
      ws,
      [
        "type": "start", "voice_id": voice.id, "sample_rate": 24000, "split": "sentence",
        "speed": 1.0, "breeze": breeze.dictionary,
      ])
    try await engine.send(ws, ["type": "text", "delta": script.sentences.joined()])
    try await engine.send(ws, ["type": "end"])
    var pcm = Data()
    var starts: [(index: Int, text: String, byte: Int)] = []
    receiving: while true {
      try Task.checkCancellation()
      let message = try await withTaskCancellationHandler {
        try await ws.receive()
      } onCancel: {
        ws.cancel(with: .normalClosure, reason: nil)
      }
      switch message {
      case .data(let data): pcm.append(data)
      case .string(let text):
        guard let event = try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any]
        else { continue }
        switch event["type"] as? String {
        case "segment":
          // Each sentence's PCM follows its segment event, after the previous one closed.
          starts.append((event["index"] as? Int ?? starts.count, event["text"] as? String ?? "", pcm.count))
          progress = min(1, Double(starts.count) / Double(max(1, script.sentences.count)))
        case "error":
          throw NSError(
            domain: "VoiceReview", code: 1,
            userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? String(localized: "合成失败")])
        case "cancelled": throw CancellationError()
        case "done": break receiving
        default: break
        }
      @unknown default: break
      }
    }
    guard !starts.isEmpty, !pcm.isEmpty else {
      throw NSError(domain: "VoiceReview", code: 2, userInfo: [NSLocalizedDescriptionKey: String(localized: "没有生成音频")])
    }
    let rate = 24000.0
    let sentences = starts.enumerated().map { offset, start in
      let end = offset + 1 < starts.count ? starts[offset + 1].byte : pcm.count
      return VoiceReviewRun.Sentence(
        index: offset, text: start.text, start: Double(start.byte) / 2 / rate,
        end: Double(end) / 2 / rate)
    }
    let stamp = Date.now
    let id = "review_" + Self.stamp.string(from: stamp) + "_" + script.id
    let run = VoiceReviewRun(
      id: id, title: script.title, preset: script.id, voice_id: voice.id, voice_name: voice.name,
      model: model, seed: model == "tts-breeze" ? breeze.seed : nil,
      created_at: ISO8601DateFormatter().string(from: stamp), sample_rate: 24000, audio: "audio.wav",
      source: "app", sentences: sentences)
    let folder = folder(id)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    try Self.wav(pcm, rate: 24000).write(to: folder.appendingPathComponent("audio.wav"))
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    try encoder.encode(run).write(to: folder.appendingPathComponent("run.json"))
    return id
  }

  // MARK: Files

  private func folder(_ id: String) -> URL { root.appendingPathComponent(id, isDirectory: true) }

  private static let stamp: DateFormatter = {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.dateFormat = "yyyyMMdd-HHmmss"
    return formatter
  }()

  static func wav(_ pcm: Data, rate: UInt32) -> Data {
    var data = Data()
    func append<T: FixedWidthInteger>(_ value: T) {
      withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) }
    }
    data.append(contentsOf: Array("RIFF".utf8)); append(UInt32(36 + pcm.count))
    data.append(contentsOf: Array("WAVEfmt ".utf8)); append(UInt32(16)); append(UInt16(1))
    append(UInt16(1)); append(rate); append(rate * 2); append(UInt16(2)); append(UInt16(16))
    data.append(contentsOf: Array("data".utf8)); append(UInt32(pcm.count))
    data.append(pcm)
    return data
  }

  /// Peak magnitude per bucket, for drawing the waveform.
  static func peaks(_ url: URL, buckets: Int) -> [Float] {
    guard let file = try? AVAudioFile(forReading: url),
      let buffer = AVAudioPCMBuffer(
        pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)),
      (try? file.read(into: buffer)) != nil, let channel = buffer.floatChannelData?[0]
    else { return [] }
    let frames = Int(buffer.frameLength)
    guard frames > 0 else { return [] }
    let size = max(1, frames / buckets)
    return stride(from: 0, to: frames, by: size).map { begin in
      var peak: Float = 0
      for index in begin..<min(frames, begin + size) { peak = max(peak, abs(channel[index])) }
      return peak
    }
  }
}
