import AVFoundation
import Foundation

private func sendJSON(_ socket: URLSessionWebSocketTask, _ value: [String: Any]) async throws {
  let data = try JSONSerialization.data(withJSONObject: value)
  try await socket.send(.string(String(decoding: data, as: UTF8.self)))
}

private final class PlaybackResult: @unchecked Sendable {
  private let lock = NSLock()
  private var complete = false
  func finish() { lock.lock(); complete = true; lock.unlock() }
  var finished: Bool { lock.lock(); defer { lock.unlock() }; return complete }
}

@main struct NativePairProbe {
  @MainActor static func main() async throws {
    let configURL = URL(fileURLWithPath: CommandLine.arguments[1])
    let config = try JSONSerialization.jsonObject(with: Data(contentsOf: configURL)) as! [String: Any]
    let port = config["port"] as! Int
    let text = config["text"] as! String
    let output = URL(fileURLWithPath: config["output"] as! String)
    let began = ProcessInfo.processInfo.systemUptime * 1000
    let graph = AVAudioEngine()
    let player = AVAudioPlayerNode()
    let muted = config["muted"] as? Bool ?? false
    player.volume = muted ? 0 : 1
    let format = AVAudioFormat(standardFormatWithSampleRate: 24000, channels: 1)!
    graph.attach(player)
    graph.connect(player, to: graph.mainMixerNode, format: format)
    graph.prepare()
    try graph.start()
    player.play()
    let state = PlaybackResult()
    let sink = PCMPlaybackSink(player: player, format: format,
      startupBufferMs: config["startup_buffer_ms"] as? Double) { event in
      if case .finished = event { state.finish() }
    }
    defer { sink.stop(); player.stop(); graph.stop() }
    var request = URLRequest(url: URL(string: "ws://127.0.0.1:\(port)/v1/tts/stream")!)
    request.setValue("Bearer " + (config["token"] as! String), forHTTPHeaderField: "Authorization")
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let socket = session.webSocketTask(with: request)
    let requestBegan = ProcessInfo.processInfo.systemUptime * 1000
    let graphSetupMs = requestBegan - began
    socket.resume()
    var start: [String: Any] = ["type": "start", "voice_id": config["voice_id"]!, "paired": config["paired"]!]
    if let breeze = config["breeze"] { start["breeze"] = breeze }
    try await sendJSON(socket, start)
    let chunks = config["text_chunks"] as? [String] ?? [text]
    let interval = config["text_interval_ms"] as? Double ?? 0
    // The upstream network stream must not wait for this tool's deliberately
    // blocked UI actor, nor finish feeding the entire reply before receiving.
    let feeder = Task.detached(priority: .userInitiated) {
      var bytes = 0
      var receipts: [[String: Double]] = []
      for (index, chunk) in chunks.enumerated() {
        try Task.checkCancellation()
        if index > 0 && interval > 0 {
          try await Task.sleep(for: .milliseconds(interval))
        }
        try await sendJSON(socket, ["type": "text", "delta": chunk])
        bytes += chunk.utf8.count
        let sent = ProcessInfo.processInfo.systemUptime * 1000
        receipts.append(["chunk": Double(index), "bytes_sent": Double(bytes),
          "sent_mono_ms": sent, "elapsed_ms": sent - requestBegan])
      }
      try await sendJSON(socket, ["type": "end"])
      return receipts
    }
    defer { feeder.cancel() }
    let stallMilliseconds = config["ui_stall_ms"] as? Double ?? 300
    let uiStall = Task { @MainActor in
      var count = 0
      guard stallMilliseconds > 0 else { return count }
      while !Task.isCancelled && !state.finished {
        try? await Task.sleep(for: .milliseconds(600))
        guard !Task.isCancelled && !state.finished else { break }
        usleep(UInt32(stallMilliseconds * 1000))
        count += 1
      }
      return count
    }
    defer { uiStall.cancel() }
    var firstPacket: Double?
    var events: [[String: Any]] = []
    for try await notice in SpeechSocketPackets.messages(socket, sink: sink) {
      switch notice {
      case .firstAudio(let received): firstPacket = received * 1000 - requestBegan
      case .event(let raw):
        let event = try JSONSerialization.jsonObject(with: Data(raw.utf8)) as! [String: Any]
        events.append(event)
        if event["type"] as? String == "error" {
          throw NSError(domain: "VoiceDockProbe", code: 1,
            userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "Speech failed"])
        }
      }
    }
    let deadline = ProcessInfo.processInfo.systemUptime + 90
    while !state.finished && ProcessInfo.processInfo.systemUptime < deadline {
      try await Task.sleep(for: .milliseconds(20))
    }
    uiStall.cancel()
    let stalls = await uiStall.value
    let inputReceipts = try await feeder.value
    let playback = sink.snapshot()
    guard state.finished, playback.scheduled > 0, playback.played == playback.scheduled else {
      throw NSError(domain: "VoiceDockProbe", code: 2,
        userInfo: [NSLocalizedDescriptionKey: "Native playback did not completely drain"])
    }
    let snapshot = try JSONSerialization.jsonObject(with: JSONEncoder().encode(playback))
    let report: [String: Any] = ["first_packet_ms": firstPacket ?? 0,
      "first_played_from_request_ms": (playback.firstPlayedStartMs ?? requestBegan) - requestBegan,
      "graph_setup_ms": graphSetupMs,
      "setup_and_first_packet_ms": graphSetupMs + (firstPacket ?? 0),
      "input_receipts": inputReceipts, "text_interval_ms": interval,
      "playback": snapshot, "events": events, "ui_stalls": stalls,
      "ui_stall_ms": stallMilliseconds, "complete": state.finished,
      "muted": muted, "physical_listening_test": false,
      "scope": "Actual AVAudioEngine, production PCM sink and detached WebSocket reader. UI stall duration is explicit; no physical acoustic onset measurement."]
    try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys]).write(to: output)
    print("Native playback complete: \(playback.played)/\(playback.scheduled) buffers; UI stalls \(stalls)")
  }
}
