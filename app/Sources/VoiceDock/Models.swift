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
  let status: String
  let version: String
  let models: [EngineModel]
  let memory_mb: Double
  let data_root: String
}
struct Voice: Codable, Identifiable, Sendable {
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
}
struct Media: Codable, Identifiable, Sendable {
  struct Data: Codable, Sendable {
    struct Format: Codable, Sendable { let duration: String? }
    let name: String?
    let size: Int?
    let format: Format
  }
  let id: String
  let path: String
  let data: Data
}
struct Job: Codable, Identifiable, Sendable {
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
  let loss: [Loss]?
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
  case dictation = "听写"
  case studio = "音色工作室"
  case voices = "音色库"
  case playground = "试听"
  case converse = "对话"
  case dashboard = "看板"
  case settings = "设置"
  var id: String { rawValue }
  var icon: String {
    switch self {
    case .dictation: "waveform"
    case .studio: "slider.horizontal.3"
    case .voices: "person.wave.2"
    case .playground: "play.circle"
    case .converse: "bubble.left.and.bubble.right"
    case .dashboard: "chart.bar.xaxis"
    case .settings: "gearshape"
    }
  }
  var caption: String {
    switch self {
    case .dictation: "让想法，直接成为文字。"
    case .studio: "从一段声音，找到独特的表达。"
    case .voices: "每一种声音，都有自己的位置。"
    case .playground: "写下一句话，听见它的样子。"
    case .converse: "从聆听到回应，自然发生。"
    case .dashboard: "让每一次等待，都清晰可见。"
    case .settings: "为你的工作方式，调好每一个细节。"
    }
  }
}

struct StableText {
  var committed = ""
  mutating func append(_ text: String, stableLength: Int) -> String {
    let stable = String(text.unicodeScalars.prefix(max(0, stableLength)))
    guard stable.hasPrefix(committed) else { return "" }
    let delta = String(stable.dropFirst(committed.count))
    committed = stable
    return delta
  }
  mutating func finalize(_ text: String) -> (String, Bool) {
    guard text.hasPrefix(committed) else { return ("", true) }
    let delta = String(text.dropFirst(committed.count))
    committed = text
    return (delta, false)
  }
}

struct SentenceSplitter {
  var buffer = ""
  var emitted = 0
  mutating func feed(_ delta: String, final: Bool = false) -> [String] {
    buffer += delta
    var result: [String] = []
    while !buffer.isEmpty {
      let chars = Array(buffer)
      var cut: Int?
      for i in chars.indices {
        guard "。！？；…!?;\n.".contains(chars[i]), final || i + 1 < chars.count else { continue }
        if chars[i] == "." {
          let before = String(chars[..<i])
          let after = i + 1 < chars.count ? chars[i + 1] : " "
          let token = before.components(separatedBy: .whitespacesAndNewlines).last ?? ""
          if (i > 0 && chars[i - 1].isNumber && after.isNumber) || after.isLetter
            || token.contains("://") || token.contains("@")
            || ["mr", "mrs", "ms", "dr", "prof", "vs", "etc", "e.g", "i.e", "u.s", "u.k"].contains(
              token.lowercased())
          {
            continue
          }
        }
        var end = i + 1
        while end < chars.count && "”’」』）)]}\"'.…".contains(chars[end]) { end += 1 }
        let phrase = String(chars[..<end])
        let zh = phrase.unicodeScalars.filter { (0x3400...0x9fff).contains($0.value) }.count
        let words = phrase.split { !$0.isASCII || !$0.isLetter }.count
        if zh >= (emitted == 0 ? 4 : 6) || words >= 3 {
          cut = end
          break
        }
      }
      if cut == nil {
        let zh = chars.filter {
          $0.unicodeScalars.contains { (0x3400...0x9fff).contains($0.value) }
        }.count
        if zh > 40 {
          let prefix = Array(chars.prefix(41))
          cut = prefix.lastIndex(where: { "，、,:： ".contains($0) }).map { $0 + 1 } ?? prefix.count
        }
      }
      if cut == nil && final { cut = chars.count }
      guard let end = cut else { break }
      let text = String(chars[..<end]).trimmingCharacters(in: .whitespacesAndNewlines)
      buffer = String(chars[end...]).trimmingCharacters(in: .whitespacesAndNewlines)
      if !text.isEmpty {
        result.append(text)
        emitted += 1
      }
    }
    return result
  }
}
