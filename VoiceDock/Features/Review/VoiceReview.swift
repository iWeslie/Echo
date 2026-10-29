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
}

/// One generated listening pass: a single continuous WAV plus where each
/// sentence starts and ends in it, as reported by the engine's segment events.
struct VoiceReviewRun: Codable, Identifiable, Sendable {
  struct Sentence: Codable, Identifiable, Sendable {
    let index: Int
    let text: String
    let start: Double
    let end: Double
    var id: Int { index }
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

  /// Episode clips put up for the listener to accept or drop before training.
  var isMaterial: Bool { source == "material" }
}

/// The listener's verdict on one sentence. Only the listener writes these.
struct VoiceReviewMark: Codable, Equatable, Sendable {
  var problem: Bool
  var note: String
  var updated_at: String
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

  func problemCount(_ run: VoiceReviewRun) -> Int {
    guard let data = try? Data(contentsOf: folder(run.id).appendingPathComponent("marks.json")),
      let marks = try? JSONDecoder().decode([String: VoiceReviewMark].self, from: data)
    else { return 0 }
    return marks.values.filter(\.problem).count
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

  func pause() {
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

  func playSentence(_ index: Int) {
    guard let sentence = selected?.sentences.first(where: { $0.index == index }) else { return }
    play(from: sentence.start, until: singleSentence ? sentence.end : nil)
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
      pause()
      seek(to: stopAt)
    } else if !player.isPlaying {
      playing = false
      ticker?.cancel()
      ticker = nil
      if position <= 0.01 { position = duration }
    }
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

  private func save(_ index: Int, _ mark: VoiceReviewMark) {
    guard let selected else { return }
    var mark = mark
    mark.updated_at = ISO8601DateFormatter().string(from: .now)
    if !mark.problem && mark.note.isEmpty { marks[String(index)] = nil } else {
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
            userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "合成失败"])
        case "cancelled": throw CancellationError()
        case "done": break receiving
        default: break
        }
      @unknown default: break
      }
    }
    guard !starts.isEmpty, !pcm.isEmpty else {
      throw NSError(domain: "VoiceReview", code: 2, userInfo: [NSLocalizedDescriptionKey: "没有生成音频"])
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
