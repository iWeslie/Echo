import Foundation

struct Project: Codable, Identifiable, Sendable {
  let id: String
  let name: String
  let created_at: String
}
struct EngineModel: Codable, Identifiable, Sendable {
  let id: String
  let name: String
  let role: String
  let repo: String
  let size_gb: Double
  let state: String
  let downloaded_bytes: Int?
  let total_bytes: Int?
}
struct Health: Codable, Sendable {
  struct ContextCorrection: Codable, Sendable {
    let ready: Bool
    let available: Bool
    let paused: Bool
    var idle: Bool? = nil
  }
  let status: String
  let version: String
  let models: [EngineModel]
  let memory_mb: Double
  let data_root: String
  var active_tts: String? = nil
  /// The recognition model Fn dictation and 对话 use (asr-standard 1.7B / asr-light 0.6B).
  var active_asr: String? = nil
  var context_correction: ContextCorrection? = nil
}
struct Voice: Codable, Identifiable, Sendable {
  struct BreezeFineTune: Codable, Sendable {
    let status: String
    let training_clips: Int
    let validation_clips: Int
    let reviewed_seconds: Double
    /// false once the reference it was trained on is replaced (the engine then skips it).
    var enabled: Bool? = nil
  }
  struct Evaluation: Codable, Sendable {
    let speaker_sim: Double
    let cer: Double
    let rtf: Double
    let first_audio_ms: Double
  }
  struct Reference: Codable, Sendable {
    let audio: String
    let text: String
    let emotion: String
    let duration_s: Double
    /// Optional display name, e.g. "新参考 · 两句（2026-11-03）".
    var label: String? = nil
    /// Where a reference assembled from confirmed clips came from (Tools/reference_install.py).
    var sources: Sources? = nil
    struct Sources: Codable, Sendable {
      struct Clip: Codable, Sendable {
        let file: String
        let text: String
      }
      let clips: [Clip]
      var created_at: String? = nil
    }
  }
  struct Source: Codable, Sendable {
    let type: String
    let project_id: String?
    let third_party_media: Bool
  }
  let id: String
  let name: String
  let mode: String
  let references: [Reference]
  let source: Source
  let usage_ack: Bool
  let eval: Evaluation?
  var breeze_fine_tune: BreezeFineTune? = nil
  /// The Qwen voice fine-tune; the engine applies it only on the model it was trained on.
  struct QwenFineTune: Codable, Sendable {
    var enabled: Bool? = nil
    let base_model: String
  }
  var fine_tune: QwenFineTune? = nil
  /// The Qwen model this voice must use, if its fine-tune pins one.
  var requiredQwenModel: String? { fine_tune?.enabled == false ? nil : fine_tune?.base_model }
  /// The Breeze fine-tune the engine will actually apply (nil when absent or disabled).
  var activeBreezeFineTune: BreezeFineTune? { breeze_fine_tune?.enabled == false ? nil : breeze_fine_tune }
  /// A fine-tune exists but was switched off because the reference changed.
  var fineTunesNeedRetraining: Bool { breeze_fine_tune?.enabled == false || fine_tune?.enabled == false }
}
struct Clip: Codable, Identifiable, Sendable {
  let id: String
  let media_id: String
  let start_ms: Int
  let end_ms: Int
  let text: String
  let dur_s: Double
  let score: Double
  let status: String
  let speaker_cluster: String
  let seed: Int
  let lufs: Double
  let clip_ratio: Double
  let snr_db: Double?
  let accomp_ratio: Double?
  let overlap: Int?
  let start_sample: Int?
  let end_sample: Int?
  let subtitle_text: String?
  let subtitle_difference: Double?
  let tags: String?
  var quality_issues: [String]? = nil
  var verification_state: String? = nil
}
extension Clip {
  var awaitingVerification:Bool { verification_state == "pending" || verification_state == "failed" }
  static func firstCandidate(in clips:[Clip],mediaID:String?) -> Clip? {
    clips.filter { $0.media_id == mediaID && !$0.id.hasPrefix("reference_") }
      .min { $0.start_ms < $1.start_ms }
  }
  var parsedTags: [String] {
    tags?.data(using: .utf8).flatMap { try? JSONDecoder().decode([String].self, from: $0) } ?? []
  }
}

struct Media: Codable, Identifiable, Sendable {
  struct Data: Codable, Sendable {
    struct Format: Codable, Sendable { let duration: String? }
    struct Stream: Codable, Sendable { let codec_type: String }
    var streams: [Stream]? = nil
    let name: String?
    let size: Int?
    let format: Format
  }
  let id: String
  let path: String
  let data: Data
}
struct ProjectStorage: Codable, Sendable {
  let bytes: Int64
  let reclaimable_bytes: Int64
  let removed_bytes: Int64?
  let preserved_media: Int
}

struct Job: Codable, Identifiable, Sendable {
  struct Options: Codable, Sendable {
    let clean_recording: Bool?
    let single_speaker: Bool?
    var action: String? = nil
  }
  let project_id: String?
  let media_id: String?
  let options: Options?
  struct Loss: Codable, Sendable {
    let step: Int
    let value: Double
  }
  let id: String
  let state: String
  let progress: Double
  let message: String
  let stage: Int?
  let log: [String]?
  var matched_count: Int? = nil
  var review_revision: Int? = nil
  let loss: [Loss]?
  let results: [DiagnosticCheck]?
}

struct DiagnosticCheck: Codable, Identifiable, Sendable {
  var id: String { name }
  let name: String
  let status: String
  let detail: String
}
struct HistoryEntry: Codable, Identifiable, Sendable {
  let id: String
  let text: String
  let app: String
  let created_at: String
  let latency: Double
  let raw_text: String?
}
struct Metric: Codable, Identifiable, Sendable {
  let input_kind: String?
  let id: String
  let response_ms: Double?
  let user_end: Double
  let asr_final: Double?
  let playback_started: Double?
  let playback_finished: Double?
  let audible_response_ms: Double?
  let llm_first_token: Double?
  let first_sentence: Double?
  let tts_first_audio: Double?
}

enum Page: String, CaseIterable, Identifiable {
  /// Development pages, kept in the sidebar's collapsible 实验室 group.
  var isLab: Bool { self == .review || self == .dashboard }
  // Raw values are stable identifiers (layout evidence names); the visible name is `title`.
  case dictation, studio, voices, review
  case playground = "readAloud"
  case converse, dashboard, settings
  var id: String { rawValue }
  var title: String {
    switch self {
    case .dictation: String(localized: "听写")
    case .studio: String(localized: "工作室")
    case .voices: String(localized: "音色库")
    case .review: String(localized: "听感复核")
    case .playground: String(localized: "朗读")
    case .converse: String(localized: "对话")
    case .dashboard: String(localized: "性能")
    case .settings: String(localized: "设置")
    }
  }
  var icon: String {
    switch self {
    case .dictation: "waveform"
    case .studio: "slider.horizontal.3"
    case .voices: "person.wave.2"
    case .review: "ear"
    case .playground: "play.circle"
    case .converse: "bubble.left.and.bubble.right"
    case .dashboard: "chart.bar.xaxis"
    case .settings: "gearshape"
    }
  }
}

/// The two speech models behind the 朗读 page. Raw values are saved in preferences.
enum ReadAloudModel: String, CaseIterable, Identifiable {
  case qwen, breeze
  static let preferenceKey = "readAloudModel"
  var id: String { rawValue }
  var title: String { self == .qwen ? String(localized: "千问") : "Breeze" }
  /// The one-word character of the model, shown beside its name.
  var tier: String { self == .qwen ? String(localized: "标准") : String(localized: "表现力") }
  var detail: String { self == .qwen ? String(localized: "边生成边播放") : String(localized: "可调情绪和语气，逐句播放") }
  /// Why the model cannot be switched right now, if it cannot.
  static func switchBlockedReason(synthesizing: Bool) -> String? {
    synthesizing ? String(localized: "正在朗读。结束后才能切换语音模型。") : nil
  }
}

struct StableText {
  var committed = ""
  mutating func append(_ text: String, stableLength: Int) -> String {
    let stable = String(String.UnicodeScalarView(text.unicodeScalars.prefix(max(0, stableLength))))
    guard stable.unicodeScalars.starts(with: committed.unicodeScalars) else { return "" }
    let delta = String(
      String.UnicodeScalarView(stable.unicodeScalars.dropFirst(committed.unicodeScalars.count)))
    committed = stable
    return delta
  }
  mutating func finalize(_ text: String) -> (String, Bool) {
    guard text.unicodeScalars.starts(with: committed.unicodeScalars) else { return ("", true) }
    let delta = String(
      String.UnicodeScalarView(text.unicodeScalars.dropFirst(committed.unicodeScalars.count)))
    committed = text
    return (delta, false)
  }
}

struct SentenceSplitter {
  var buffer = ""
  var emitted = 0
  var timeoutMs = 600.0
  var lastFeed = ProcessInfo.processInfo.systemUptime
  private let abbreviations: Set<String> = [
    "mr", "mrs", "ms", "dr", "prof", "vs", "etc", "e.g", "i.e", "u.s", "u.k",
  ]
  private func string(_ scalars: ArraySlice<Unicode.Scalar>) -> String {
    String(String.UnicodeScalarView(scalars))
  }
  private func matches(_ pattern: String, _ text: String) -> [NSTextCheckingResult] {
    (try? NSRegularExpression(pattern: pattern).matches(
      in: text, range: NSRange(text.startIndex..<text.endIndex, in: text))) ?? []
  }
  private func enough(_ text: String) -> Bool {
    text.unicodeScalars.filter { (0x3400...0x9fff).contains($0.value) }.count
      >= (emitted == 0 ? 4 : 6) || matches("[A-Za-z]+", text).count >= 3
  }
  mutating func feed(_ delta: String = "", final: Bool = false, now: TimeInterval? = nil)
    -> [String]
  {
    let clock = now ?? ProcessInfo.processInfo.systemUptime
    if !delta.isEmpty {
      buffer += delta
      lastFeed = clock
    }
    var result: [String] = []
    let punctuation = "。！？；…!?;\n.".unicodeScalars
    let closers = "”’」』）)]}\"'。！？；…!?;\n.".unicodeScalars
    while !buffer.isEmpty {
      let chars = Array(buffer.unicodeScalars)
      var cut: Int?
      for index in chars.indices {
        guard punctuation.contains(chars[index]), final || index + 1 < chars.count else { continue }
        if chars[index] == "." {
          let before = string(chars[..<index])
          let next: Unicode.Scalar = index + 1 < chars.count ? chars[index + 1] : " "
          let token = before.components(separatedBy: .whitespacesAndNewlines).last ?? ""
          let word =
            before.range(of: "[\\p{L}\\p{N}_.]+$", options: .regularExpression).map {
              String(before[$0]).lowercased()
            } ?? ""
          if (index > 0 && CharacterSet.decimalDigits.contains(chars[index - 1])
            && CharacterSet.decimalDigits.contains(next))
            || CharacterSet.alphanumerics.contains(next) || token.contains("://")
            || token.contains("@") || abbreviations.contains(word)
          {
            continue
          }
        }
        var end = index + 1
        while end < chars.count && closers.contains(chars[end]) { end += 1 }
        if end == chars.count && !final { continue }
        if enough(string(chars[..<end])) {
          cut = end
          break
        }
      }
      if cut == nil {
        var limits: [Int] = []
        let chinese = chars.indices.filter { (0x3400...0x9fff).contains(chars[$0].value) }
        if chinese.count > 40 { limits.append(chinese[39] + 1) }
        let words = matches("\\S+\\s*", buffer)
        if words.count > 25, let range = Range(words[24].range, in: buffer) {
          limits.append(
            buffer.unicodeScalars.distance(from: buffer.startIndex, to: range.upperBound))
        }
        if let limit = limits.min() {
          let prefix = chars.prefix(limit)
          cut =
            prefix.lastIndex {
              "，、,;；:：".unicodeScalars.contains($0)
                || CharacterSet.whitespacesAndNewlines.contains($0)
            }.map { $0 + 1 } ?? limit
        }
      }
      if cut == nil && (final || (enough(buffer) && (clock - lastFeed) * 1000 >= timeoutMs)) {
        cut = chars.count
      }
      guard let end = cut else { break }
      let phrase = string(chars[..<end]).trimmingCharacters(in: .whitespacesAndNewlines)
      buffer = string(chars[end...]).trimmingCharacters(in: .whitespacesAndNewlines)
      if !phrase.isEmpty {
        result.append(phrase)
        emitted += 1
      }
    }
    return result
  }
}
