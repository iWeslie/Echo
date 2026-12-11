import Foundation

/// 高级试听 (Breeze) never plays a sentence while it is still being generated:
/// under load Breeze falls behind real time (RTF ≈ 1–1.2) and live playback
/// stutters mid-sentence. The take comes through the normal `/v1/tts/stream`
/// socket; `SentencePCMGate` releases each sentence only once all of its PCM
/// has arrived, and `AudioPlayback.enqueueSentence` plays released sentences
/// back to back while later ones keep generating. A slow sentence therefore
/// costs a pause between sentences, never a stutter inside one.
/// `BufferedSpeechTake` keeps per-sentence byte counts, progress and the
/// finished WAV (`audio_path`, the same samples in the same order) for replay.
struct BufferedSpeechTake: Equatable {
  private(set) var texts: [String] = []
  /// PCM16 bytes received for each entry of `texts`.
  private(set) var bytes: [Int] = []
  /// Sentences whose `segment_done` arrived.
  private(set) var completed = 0
  /// Sentence count announced by `segment_plan` (nil for older engines).
  private(set) var planned: Int?
  private(set) var duration = 0.0
  var audioPath = ""
  private var leadingBytes = 0

  /// Applies one engine event. Returns the event type.
  @discardableResult
  mutating func apply(_ event: [String: Any]) -> String? {
    let kind = event["type"] as? String
    switch kind {
    case "segment_plan":
      if let total = event["total"] as? Int, total >= 0 { planned = total }
    case "segment":
      texts.append(event["text"] as? String ?? "")
      bytes.append(texts.count == 1 ? leadingBytes : 0)
      leadingBytes = 0
    case "segment_done":
      completed += 1
      duration += event["duration_s"] as? Double ?? 0
    case "done":
      audioPath = event["audio_path"] as? String ?? audioPath
    default: break
    }
    return kind
  }

  /// PCM arrives after its `segment` event and in sentence order.
  mutating func receive(pcmBytes count: Int) {
    guard count > 0 else { return }
    if bytes.isEmpty { leadingBytes += count } else { bytes[bytes.count - 1] += count }
  }

  var receivedSeconds: Double { Double(bytes.reduce(leadingBytes, +)) / 48000 }

  /// Durations to schedule from the finished file and, for each scheduled
  /// range, the row in `texts` it belongs to (silent sentences are skipped).
  var playbackPlan: (durations: [Double], rows: [Int]) {
    var durations: [Double] = [], rows: [Int] = []
    for (row, count) in bytes.enumerated() where count > 0 {
      durations.append(Double(count / 2) / 24000)
      rows.append(row)
    }
    return (durations, rows)
  }

  var progress: Double? {
    guard let planned, planned > 0 else { return nil }
    return min(1, Double(completed) / Double(planned))
  }

  var progressText: String {
    if let planned { return String(localized: "已生成 \(min(completed, planned)) / \(planned) 句") }
    return completed == 0 ? String(localized: "正在生成第 1 句") : String(localized: "已生成 \(completed) 句")
  }
}

/// Holds the PCM of the sentence being generated and releases it whole.
///
/// Engine order (all three Breeze paths and Qwen): `segment` k, then all of
/// k's PCM, then — before any PCM of a later sentence — the next `segment`.
/// `segment_done` k can come late (the ordered pair reports both sentences at
/// the end), so a sentence is complete at the first of: its own
/// `segment_done`, the next `segment`, or `done`. Sentences without audio are
/// never released. Rows are positions in `BufferedSpeechTake.texts`; PCM that
/// arrives before the first `segment` belongs to row 0.
struct SentencePCMGate {
  struct Sentence: Equatable {
    let row: Int
    let pcm: Data
  }
  private var rows = 0
  private var openRow: Int?
  private var openIndex: Int?
  private var pending = Data()

  mutating func receive(_ pcm: Data) { pending.append(pcm) }

  /// Applies one engine event; returns the sentences it completes, in order.
  mutating func apply(_ event: [String: Any]) -> [Sentence] {
    switch event["type"] as? String {
    case "segment":
      let ready = close()
      openRow = rows
      openIndex = event["index"] as? Int
      rows += 1
      return ready
    case "segment_done":
      let index = event["index"] as? Int
      guard openRow != nil, index == nil || openIndex == nil || index == openIndex else { return [] }
      return close()
    case "done":
      return close()
    default:
      return []
    }
  }

  private mutating func close() -> [Sentence] {
    guard let row = openRow else { return [] }
    let pcm = pending
    openRow = nil
    openIndex = nil
    pending = Data()
    return pcm.count >= 2 ? [Sentence(row: row, pcm: pcm)] : []
  }
}

extension SpeechSocketPackets {
  enum Buffered: Sendable {
    case audio(Data)
    case event(String)
  }
  /// Reads a TTS socket without a playback sink: binary packets are passed on
  /// as data, events are passed through until done/cancelled/error.
  static func buffered(_ socket: URLSessionWebSocketTask) -> AsyncThrowingStream<Buffered, Error> {
    AsyncThrowingStream { continuation in
      let reader = Task.detached(priority: .userInitiated) {
        do {
          while !Task.isCancelled {
            switch try await socket.receive() {
            case .data(let pcm):
              continuation.yield(.audio(pcm))
            case .string(let text):
              continuation.yield(.event(text))
              let event = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any]
              let kind = event?["type"] as? String
              if kind == "done" || kind == "cancelled" || kind == "error" {
                continuation.finish()
                return
              }
            @unknown default: break
            }
          }
          continuation.finish(throwing: CancellationError())
        } catch { continuation.finish(throwing: error) }
      }
      continuation.onTermination = { @Sendable _ in
        reader.cancel()
        socket.cancel(with: .normalClosure, reason: nil)
      }
    }
  }
}
