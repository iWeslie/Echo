import Foundation

extension AppState {
  func startPlaybackRelay() {
    guard relayTask == nil else { return }
    relayTask = Task { [weak self] in
      guard let self else { return }
      while !Task.isCancelled {
        do {
          let ws = try engine.socket("/v1/playback/sink")
          playbackRelay = ws
          while !Task.isCancelled {
            switch try await ws.receive() {
            case .data(let data):
              guard remotePlaying else { continue }
              if firstAudio == 0 {
                firstAudio = (ProcessInfo.processInfo.systemUptime - remoteBegan) * 1000
              }
              try await playback.append(data)
            case .string(let text):
              guard let data = text.data(using: .utf8),
                let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
              else { continue }
              await handleRelay(event)
            @unknown default: break
            }
          }
        } catch {
          if remotePlaying {
            playback.stop()
            synthesizing = false
            remotePlaying = false
          }
          remotePlaybackID = ""
          playbackRelay = nil
          try? await Task.sleep(for: .seconds(1))
        }
      }
    }
  }

  private func handleRelay(_ event: [String: Any]) async {
    let kind = event["type"] as? String ?? ""
    let id = event["id"] as? String ?? ""
    if kind == "remote_start" {
      guard !synthesizing, !conversing, !recording else {
        relayReceipt("rejected", id: id)
        return
      }
      remotePlaybackID = id
      remoteVoiceName = voices.first { $0.id == event["voice_id"] as? String }?.name ?? String(localized: "机器人任务")
      prepareRemoteStream(turn: "")
      relayReceipt("accepted", id: id)
      return
    }
    guard !id.isEmpty, id == remotePlaybackID else { return }
    if kind == "remote_end" {
      playback.stop()
      remotePlaying = false
      synthesizing = false
      remotePlaybackID = ""
      return
    }
    guard kind == "remote_event", let value = event["event"] as? [String: Any] else { return }
    switch value["type"] as? String {
    case "playback_plan":
      if let milliseconds = value["startup_buffer_ms"] as? Double,
        let sink = try? playback.activeStreamSink() {
        sink.reserveStartupBuffer(milliseconds: milliseconds)
      }
    case "user_final":
      guard !synthesizing || remotePlaying, !conversing, !recording else {
        cancelRemotePlayback()
        return
      }
      prepareRemoteStream(turn: value["turn_id"] as? String ?? "")
    case "segment":
      remotePlaying = true
      synthesizing = true
      segments.append(value["text"] as? String ?? "")
      playback.segment = value["index"] as? Int ?? 0
    case "segment_done":
      rtf = value["rtf"] as? Double ?? 0
      duration += value["duration_s"] as? Double ?? 0
    case "done", "turn_done":
      audioPath = value["audio_path"] as? String ?? ""
      playback.finishStream()
      if segments.isEmpty {
        relayReceipt(
          "playback_finished", id: id, turn: remoteTurnID,
          time: ProcessInfo.processInfo.systemUptime * 1000)
        remotePlaying = false
        synthesizing = false
      }
    case "playback_complete":
      await refresh()
    case "barge_in", "cancelled":
      playback.stop()
      remotePlaying = false
      synthesizing = false
    case "error":
      playback.stop()
      remotePlaying = false
      synthesizing = false
      error = value["message"] as? String ?? String(localized: "机器人播放失败")
    default: break
    }
  }

  private func prepareRemoteStream(turn: String) {
    remoteTurnID = turn
    remoteBegan = ProcessInfo.processInfo.systemUptime
    remotePlaying = true
    synthesizing = true
    segments = []
    playingIndex = 0
    duration = 0
    firstAudio = 0
    rtf = 0
    audioPath = ""
    if !capturingDictation && !conversationMic { capture.park() }
    playback.beginStream()
    let id = remotePlaybackID
    playback.onStart = { [weak self] time in
      self?.relayReceipt("playback_started", id: id, turn: turn, time: time)
    }
    playback.onFinish = { [weak self] time in
      guard let self, self.remotePlaybackID == id else { return }
      self.relayReceipt("playback_finished", id: id, turn: turn, time: time)
      self.remotePlaying = false
      self.synthesizing = false
    }
    playback.onSegment = { [weak self] index in self?.playingIndex = index }
  }

  func relayReceipt(_ type: String, id: String, turn: String = "", time: Double? = nil) {
    if let time, type == "playback_started" || type == "playback_finished" {
      relayPlaybackTimes[id, default: [:]][type] = time
      if relayPlaybackTimes.count > 20, let oldest = relayPlaybackTimes.keys.first {
        relayPlaybackTimes.removeValue(forKey: oldest)
      }
    }
    guard let ws = playbackRelay else { return }
    Task {
      var value: [String: Any] = ["type": type, "id": id, "turn_id": turn, "clock": "mac_uptime"]
      if let time { value["client_mono_ms"] = time }
      try? await engine.send(ws, value)
    }
  }

  func cancelRemotePlayback() {
    guard !remotePlaybackID.isEmpty else { return }
    relayReceipt("cancel", id: remotePlaybackID)
    remotePlaybackID = ""
    remotePlaying = false
    synthesizing = false
    playback.stop()
  }
}
