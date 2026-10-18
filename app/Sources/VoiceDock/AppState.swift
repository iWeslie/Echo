import AVFoundation
import AppKit
import SwiftUI

@MainActor final class AppState: ObservableObject {
  let engine = EngineClient()
  let permissions = PermissionsCenter()
  let capture = AudioCapture()
  let playback = AudioPlayback()
  let insertion = TextInsertion()
  let hotkey = HotkeyService()
  let hud = HUDController()
  @Published var page: Page = .dictation
  @Published var error: String?
  @Published var projects: [Project] = []
  @Published var voices: [Voice] = []
  @Published var history: [HistoryEntry] = []
  @Published var metrics: [Metric] = []
  @Published var selectedVoice = ""
  @Published var recording = false
  @Published var transcript = ""
  @Published var rms: Double = 0
  @Published var synthesizing = false
  @Published var segments: [String] = []
  @Published var playingIndex = 0
  @Published var firstAudio: Double = 0
  @Published var rtf: Double = 0
  @Published var duration: Double = 0
  @Published var audioPath = ""
  @Published var conversation: [ChatLine] = []
  @Published var conversing = false
  @Published var conversationStage = "准备就绪"
  @Published var activeJob: Job?
  var asrSocket: URLSessionWebSocketTask?
  var ttsSocket: URLSessionWebSocketTask?
  var conversationSocket: URLSessionWebSocketTask?
  var audioContinuation: AsyncStream<Data>.Continuation?
  var audioSender: Task<Void, Error>?
  var stable = StableText()
  var dictationMode = "stream"
  var dictationTarget = true
  @AppStorage("hotwords") var hotwords = "Claude, MLX, SwiftUI, VoiceDock"
  @AppStorage("readContext") var readContext = true
  @AppStorage("twoPass") var twoPass = true
  @AppStorage("insertionMode") var insertionMode = "stream"
  @AppStorage("saveHistory") var saveHistory = true
  struct ChatLine: Identifiable {
    let id = UUID()
    let user: Bool
    var text: String
  }
  init() {
    hotkey.onDown = { [weak self] in
      guard let self else { return }
      Task { await self.beginDictation() }
    }
    hotkey.onUp = { [weak self] in self?.endDictation() }
    hotkey.onCancel = { [weak self] in self?.cancelDictation() }
  }
  func boot() async {
    let defaults = UserDefaults.standard
    let shortcut = defaults.string(forKey: "shortcut") ?? "fn"
    hotkey.keyCode = shortcut == "fn" ? 63 : shortcut == "option" ? 61 : 54
    hotkey.toggle = defaults.bool(forKey: "hotkeyToggle")
    hotkey.holdMs =
      defaults.object(forKey: "holdThreshold") == nil
      ? 250 : defaults.integer(forKey: "holdThreshold")
    await engine.start()
    guard engine.port > 0 else { return }
    do {
      let key = Keychain.read()
      _ = try await engine.raw(
        "/v1/config", body: ["claude_key": key, "history_enabled": saveHistory])
      let available = engine.health?.models ?? []
      if available.first(where: { $0.id == "asr-standard" })?.state == "missing",
        available.first(where: { $0.id == "asr-light" })?.state == "installed"
      {
        _ = try await engine.raw("/v1/config", body: ["asr_model": "asr-light"])
      }
      await refresh()
      hotkey.start()
      if let model = (engine.health?.models ?? []).first(where: {
        $0.id == "asr-standard" && $0.state == "installed"
      })
        ?? (engine.health?.models ?? []).first(where: {
          $0.id == "asr-light" && $0.state == "installed"
        })
      {
        Task { await runModel(model, action: "load") }
      }
    } catch { self.error = error.localizedDescription }
  }
  func refresh() async {
    do {
      engine.health = try await engine.get("/v1/health")
      projects = try await engine.get("/v1/projects")
      voices = try await engine.get("/v1/voices")
      history = try await engine.get("/v1/history")
      metrics = try await engine.get("/v1/metrics")
      if selectedVoice.isEmpty { selectedVoice = voices.first?.id ?? "" }
    } catch { self.error = error.localizedDescription }
    permissions.refresh()
  }
  func perform(_ work: @MainActor () async throws -> Void) async {
    do { try await work() } catch { self.error = error.localizedDescription }
  }
  func beginDictation(insert: Bool = true, forConversation: Bool = false) async {
    guard !recording else { return }
    permissions.refresh()
    guard permissions.microphone else {
      page = .settings
      error = "请先在设置中授权麦克风"
      return
    }
    insertion.lockTarget(readContext: readContext)
    guard !insertion.secure else {
      hud.show("安全输入已开启")
      hud.finish("密码框不允许听写", error: true)
      return
    }
    stable = StableText()
    transcript = ""
    dictationMode = insertionMode
    dictationTarget = insert
    hud.show("正在连接本地识别")
    recording = true
    do {
      let ws = try engine.socket("/v1/asr/stream")
      asrSocket = ws
      try await engine.send(
        ws,
        [
          "type": "start", "sample_rate": 16000, "format": "pcm_s16le", "language": "auto",
          "two_pass": twoPass,
          "context": [
            "hotwords": hotwords.components(separatedBy: ",").map {
              $0.trimmingCharacters(in: .whitespaces)
            }, "app": insertion.appName, "before_text": insertion.beforeText,
          ],
        ])
      let stream = AsyncStream<Data>(bufferingPolicy: .bufferingNewest(500)) {
        audioContinuation = $0
      }
      let continuation = audioContinuation
      audioSender = Task { for await frame in stream { try await ws.send(.data(frame)) } }
      try capture.start(voiceProcessing: forConversation) { [weak self] frame, level in
        continuation?.yield(frame)
        Task { @MainActor in
          self?.rms = level
          self?.hud.state.rms = level
        }
      }
      hud.state.text = "正在聆听"
      Task { [weak self] in
        guard let self else { return }
        do {
          while true {
            let message = try await ws.receive()
            guard case .string(let text) = message, let data = text.data(using: .utf8),
              let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            else { continue }
            if let kind = event["type"] as? String {
              if kind == "error" {
                throw NSError(
                  domain: "ASR", code: 1,
                  userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "识别失败"])
              }
              if kind == "partial", let hypothesis = event["text"] as? String {
                transcript = hypothesis
                hud.state.text = String(hypothesis.suffix(26))
                if insert && dictationMode == "stream" {
                  let delta = stable.append(
                    hypothesis, stableLength: event["stable_len"] as? Int ?? 0)
                  if let message = insertion.insert(delta) { hud.state.text = message }
                }
              }
              if kind == "final", let final = event["text"] as? String {
                transcript = final
                if insert {
                  let (delta, corrected) =
                    dictationMode == "stream" ? stable.finalize(final) : (final, false)
                  if corrected {
                    insertion.copy(final)
                    hud.finish("原文有修正，完整结果已复制")
                  } else if let issue = insertion.insert(delta) {
                    hud.finish(issue, error: true)
                  } else {
                    hud.finish(final.isEmpty ? "没有检测到语音" : "已完成")
                  }
                } else {
                  hud.finish("识别完成")
                }
                if forConversation && !final.isEmpty { await sendConversation(final) }
                recording = false
                await refresh()
                break
              }
            }
          }
        } catch {
          recording = false
          capture.stop()
          audioContinuation?.finish()
          hud.finish(error.localizedDescription, error: true)
          self.error = error.localizedDescription
        }
        ws.cancel(with: .normalClosure, reason: nil)
        asrSocket = nil
      }
    } catch {
      recording = false
      capture.stop()
      hud.finish(error.localizedDescription, error: true)
      self.error = error.localizedDescription
    }
  }
  func endDictation() {
    capture.stop()
    audioContinuation?.finish()
    hud.state.text = "正在收尾"
    guard let ws = asrSocket else {
      recording = false
      hud.hide()
      return
    }
    Task {
      do {
        try await audioSender?.value
        try await engine.send(ws, ["type": "stop"])
      } catch { self.error = error.localizedDescription }
    }
  }
  func cancelDictation() {
    capture.stop()
    audioContinuation?.finish()
    audioSender?.cancel()
    asrSocket?.cancel(with: .goingAway, reason: nil)
    asrSocket = nil
    recording = false
    hud.hide()
  }
  func synthesize(_ text: String, speed: Double = 1, volume: Double = 1) async {
    guard !synthesizing else { return }
    guard !selectedVoice.isEmpty else {
      error = "先从参考录音创建一个音色，即可开始合成"
      page = .voices
      return
    }
    synthesizing = true
    segments = []
    firstAudio = 0
    rtf = 0
    duration = 0
    audioPath = ""
    playback.stop()
    playback.volume = Float(volume)
    do {
      let ws = try engine.socket("/v1/tts/stream")
      ttsSocket = ws
      let began = ProcessInfo.processInfo.systemUptime
      try await engine.send(
        ws,
        [
          "type": "start", "voice_id": selectedVoice, "reference": "calm", "sample_rate": 24000,
          "split": "sentence", "speed": speed,
        ])
      try await engine.send(ws, ["type": "text", "delta": text])
      try await engine.send(ws, ["type": "end"])
      while true {
        switch try await ws.receive() {
        case .data(let data):
          if firstAudio == 0 { firstAudio = (ProcessInfo.processInfo.systemUptime - began) * 1000 }
          try playback.append(data)
        case .string(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          let kind = event["type"] as? String
          if kind == "error" {
            throw NSError(
              domain: "TTS", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "合成失败"])
          }
          if kind == "segment" {
            segments.append(event["text"] as? String ?? "")
            playingIndex = event["index"] as? Int ?? 0
          }
          if kind == "segment_done" {
            if firstAudio == 0 { firstAudio = event["first_audio_ms"] as? Double ?? 0 }
            rtf = event["rtf"] as? Double ?? 0
            duration += event["duration_s"] as? Double ?? 0
          }
          if kind == "done" || kind == "cancelled" {
            audioPath = event["audio_path"] as? String ?? ""
            synthesizing = false
            ws.cancel(with: .normalClosure, reason: nil)
            return
          }
        @unknown default: break
        }
      }
    } catch {
      self.error = error.localizedDescription
      synthesizing = false
    }
  }
  func cancelSpeech() {
    playback.stop()
    if let ws = ttsSocket { Task { try? await engine.send(ws, ["type": "cancel"]) } }
    ttsSocket?.cancel(with: .goingAway, reason: nil)
    synthesizing = false
  }
  func startConversation() async {
    guard !selectedVoice.isEmpty else {
      error = "请先创建并选择音色"
      return
    }
    do {
      let ws = try engine.socket("/v1/converse")
      conversationSocket = ws
      conversing = true
      try await engine.send(ws, ["type": "start", "voice_id": selectedVoice])
      while conversing {
        switch try await ws.receive() {
        case .data(let data):
          conversationStage = "正在回应"
          try playback.append(data)
        case .string(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          switch event["type"] as? String {
          case "ready": conversationStage = "正在聆听"
          case "error":
            throw NSError(
              domain: "Conversation", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "对话失败"])
          case "llm_delta":
            if conversation.last?.user != false {
              conversation.append(ChatLine(user: false, text: ""))
            }
            conversation[conversation.count - 1].text += event["delta"] as? String ?? ""
          case "turn_done":
            conversationStage = "正在聆听"
            await refresh()
          case "barge_in":
            playback.stop()
            conversationStage = "已打断"
          default: break
          }
        @unknown default: break
        }
      }
    } catch {
      self.error = error.localizedDescription
      conversing = false
      conversationStage = "连接已结束"
    }
  }
  func sendConversation(_ text: String) async {
    guard let ws = conversationSocket, conversing else { return }
    conversation.append(ChatLine(user: true, text: text))
    conversationStage = "正在思考"
    do { try await engine.send(ws, ["type": "user_text", "text": text]) } catch {
      self.error = error.localizedDescription
    }
  }
  func interruptConversation() {
    playback.stop()
    if let ws = conversationSocket { Task { try? await engine.send(ws, ["type": "barge_in"]) } }
  }
  func stopConversation() {
    interruptConversation()
    conversationSocket?.cancel(with: .normalClosure, reason: nil)
    conversationSocket = nil
    conversing = false
    conversationStage = "准备就绪"
  }
  func runModel(_ model: EngineModel, action: String) async {
    await perform {
      let job: Job = try await engine.call(
        "/v1/models/\(model.id)/\(action)", method: "POST", body: [:])
      try await engine.awaitJob(job) { activeJob = $0 }
      await refresh()
    }
  }
  func pickFile(types: [String] = [], directories: Bool = false) -> URL? {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = directories
    panel.canChooseFiles = true
    panel.allowsMultipleSelection = false
    return panel.runModal() == .OK ? panel.url : nil
  }
  func exportAudio() {
    guard !audioPath.isEmpty else { return }
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "VoiceDock.wav"
    if panel.runModal() == .OK, let url = panel.url {
      do { try FileManager.default.copyItem(at: URL(fileURLWithPath: audioPath), to: url) } catch {
        self.error = error.localizedDescription
      }
    }
  }
}
