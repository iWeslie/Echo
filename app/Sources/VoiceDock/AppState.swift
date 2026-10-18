import AVFoundation
import AppKit
import Carbon
import SwiftUI

@MainActor final class PendingHeldDictation {
  let began = ProcessInfo.processInfo.systemUptime
  let audio = BufferedDictationAudio()
  let target = TextInsertion()
  var released = false
  var captureStarted = 0.0
  var targetReady = 0.0
}

@MainActor final class AppState: ObservableObject {
  let engine = EngineClient()
  let permissions = PermissionsCenter()
  let capture = AudioCapture()
  lazy var playback = AudioPlayback(engine: capture.engine)
  var insertion = TextInsertion()
  let hotkey = HotkeyService()
  let hud = HUDController()
  @Published var studioRevision = UUID()
  @Published var studioEditing = false
  @Published var compactNavigationExpanded = false
  @Published var inspectorSpaceRequested = UUID()
  lazy var clipEdits = ClipEditHistory(
    apply: { [weak self] changes in
      guard let self else { return }
      for change in changes {
        var body = change.value
        body["project_id"] = change.project
        let _: Clip = try await self.engine.call(
          "/v1/clips/\(change.clip)", method: "PATCH", body: body)
      }
    }, changed: { [weak self] in self?.studioRevision = UUID() },
    busy: { [weak self] value in self?.studioEditing = value },
    failure: { [weak self] value in self?.error = value })
  @Published var page: Page = .dictation
  @Published var newProjectRequested = false
  @Published var newVoiceRequested = false
  @Published var benchmarkRequested = false
  @Published var error: String?
  @Published var memoryPressureNotice: String?
  @Published var projects: [Project] = []
  @Published var voices: [Voice] = []
  @Published var history: [HistoryEntry] = []
  @Published var metrics: [Metric] = []
  @Published var selectedVoice = UserDefaults.standard.string(forKey: "defaultVoice") ?? "" {
    didSet {
      UserDefaults.standard.set(selectedVoice, forKey: "defaultVoice")
      if oldValue != selectedVoice { selectedReference = 0 }
    }
  }
  @Published var selectedReference = 0
  @Published var recording = false
  @Published var transcript = ""
  @Published var hypothesis = DictationHypothesis(text: "", stableScalars: 0)
  @Published var rms: Double = 0
  @Published var synthesizing = false
  @Published var remotePlaying = false
  @Published var remoteVoiceName = ""
  var playbackRelay: URLSessionWebSocketTask?
  var relayTask: Task<Void, Never>?
  var remotePlaybackID = ""
  var remoteTurnID = ""
  var remoteBegan = 0.0
  var relayPlaybackTimes: [String: [String: Double]] = [:]
  @Published var segments: [String] = []
  @Published var playingIndex = 0
  @Published var firstAudio: Double = 0
  @Published var rtf: Double = 0
  @Published var duration: Double = 0
  @Published var audioPath = ""
  @Published var conversation: [ChatLine] = []
  @Published var conversationMic = false
  @Published var conversing = false
  @Published var conversationStage = "准备就绪"
  @Published var activeJob: Job?
  private var speechGeneration = UUID()
  private var conversationGeneration = UUID()
  private var dictationGeneration = UUID()
  private let dictationDiagnostics: DictationDiagnostics
  private var permissionWatchTask: Task<Void, Never>?
  private var dictationStarting = false
  @Published private var dictationStopRequested = false
  private var dictationStopSent = false
  private var queuedDictations: [PendingHeldDictation] = []
  @Published private var queuedCapture: PendingHeldDictation?
  private var activeBufferedCapture: PendingHeldDictation?
  var asrSocket: URLSessionWebSocketTask?
  var ttsSocket: URLSessionWebSocketTask?
  var conversationSocket: URLSessionWebSocketTask?
  var audioContinuation: AsyncStream<Data>.Continuation?
  var audioSender: Task<Void, Error>?
  var stable = StableText()
  var dictationMode = "stream"
  var dictationTarget = true
  var capturingDictation: Bool { queuedCapture != nil || (recording && !dictationStopRequested) }
  var conversationAcceptAudio = false
  var conversationTurnID = ""
  private var memoryPressure: DispatchSourceMemoryPressure?
  @AppStorage("hotwords") var hotwords = "Qwen, MLX, SwiftUI, VoiceDock"
  @AppStorage("readContext") var readContext = true
  @AppStorage("twoPass") var twoPass = true
  @AppStorage("fullRefinement") var fullRefinement = false
  @AppStorage("contextCorrection") var contextCorrection = true
  @AppStorage("removeFillers") var removeFillers = true
  @AppStorage("insertionMode") var insertionMode = "stream"
  @AppStorage("saveHistory") var saveHistory = true
  struct ChatLine: Identifiable {
    let id = UUID()
    let user: Bool
    var text: String
  }
  init(dictationDiagnostics: DictationDiagnostics = DictationDiagnostics()) {
    self.dictationDiagnostics = dictationDiagnostics
    let pressure = DispatchSource.makeMemoryPressureSource(
      eventMask: [.warning, .critical], queue: .main)
    pressure.setEventHandler { [weak self] in
      Task { @MainActor in
        guard let self, self.engine.port > 0 else { return }
        _ = try? await self.engine.raw("/v1/system/memory-pressure")
        self.memoryPressureNotice = "系统内存紧张，已暂停后台处理并释放空闲模型。"
      }
    }
    pressure.resume()
    memoryPressure = pressure
    hotkey.onPress = { [weak self] in
      guard let self else { return }
      if self.usesHeldFn {
        if !self.recording || self.dictationStopRequested { self.queueHeldDictation() }
        return
      }
      guard !self.recording else { return }
      self.insertion.lockTarget(readContext: self.readContext)
      self.hud.anchor = self.insertion.caretRect()
      self.hud.show("按住开始听写")
    }
    hotkey.onDown = { [weak self] in
      guard let self else { return }
      if self.usesHeldFn {
        Task { await self.resumeQueuedDictation() }
      } else {
        Task { await self.beginDictation(preserveTarget: true) }
      }
    }
    hotkey.onUp = { [weak self] in self?.endDictation() }
    hotkey.onCancel = { [weak self] in self?.cancelDictation() }
  }
  func boot() async {
    let defaults = UserDefaults.standard
    let shortcut = defaults.string(forKey: "shortcut") ?? "fn"
    hotkey.custom = shortcut == "custom"
    hotkey.customCode = Int64(defaults.integer(forKey: "customKeyCode"))
    hotkey.customFlags = UInt64(defaults.integer(forKey: "customKeyFlags"))
    hotkey.keyCode = shortcut == "fn" ? 63 : shortcut == "option" ? 61 : 54
    hotkey.toggle = shortcut != "fn" && defaults.bool(forKey: "hotkeyToggle")
    hotkey.holdMs = shortcut == "fn" ? 0 :
      defaults.object(forKey: "holdThreshold") == nil ? 250 : defaults.integer(forKey: "holdThreshold")
    await engine.start()
    guard engine.port > 0 else { return }
    startPlaybackRelay()
    permissionWatchTask?.cancel()
    permissionWatchTask = Task { [weak self] in
      while !Task.isCancelled {
        try? await Task.sleep(for: .seconds(2))
        guard !Task.isCancelled, let self else { return }
        let hadMic = self.permissions.microphone
        self.permissions.refresh()
        self.hotkey.start()
        if !hadMic && self.permissions.microphone { self.prepareMicrophone() }
      }
    }
    do {
      _ = try await engine.raw(
        "/v1/config", body: ["history_enabled": saveHistory])
      let available = engine.health?.models ?? []
      if available.first(where: { $0.id == "asr-standard" })?.state == "missing",
        available.first(where: { $0.id == "asr-light" })?.state == "installed"
      {
        _ = try await engine.raw("/v1/config", body: ["asr_model": "asr-light"])
      }
      await refresh()
      hotkey.start()
      prepareMicrophone()
      Task { [weak self] in
        // Only cached local models; warmup neither records nor downloads.
        await self?.prepareRecognition()
      }
    } catch { self.error = error.localizedDescription }
  }
  func contextCorrectionStatus(_ health: Health?) -> String {
    guard contextCorrection else { return "已关闭" }
    guard let state = health?.context_correction else { return "准备中" }
    if !state.available { return "需要本地语言模型" }
    if state.paused { return "暂时暂停" }
    if state.idle == true { return "待用 · 按住 Fn 时准备" }
    return state.ready ? "已就绪" : "准备中"
  }
  func prepareRecognition() async {
    _ = try? await engine.raw("/v1/asr/prepare", body: ["contextual_revision": contextCorrection])
    for _ in 0..<30 {
      engine.health = try? await engine.get("/v1/health")
      if !contextCorrection || engine.health?.context_correction?.ready == true
        || engine.health?.context_correction?.available == false { break }
      try? await Task.sleep(for: .seconds(1))
      if Task.isCancelled { break }
    }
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
  func prepareMicrophone() {
    permissions.refresh()
    if permissions.microphone && !recording && queuedCapture == nil && !conversationMic && !conversing {
      // Configure the graph without starting microphone I/O.
      try? capture.prepare()
    }
  }
  func parkMicrophone() {
    // A completed older socket must not stop the newer physical hold.
    if queuedCapture == nil { capture.stop() }
  }
  private var usesHeldFn: Bool { !hotkey.custom && hotkey.keyCode == 63 && !hotkey.toggle }
  private func queueHeldDictation() {
    guard queuedCapture == nil, hotkey.fnAudioWindow.isHeld else { return }
    guard permissions.microphone else {
      UserDefaults.standard.set("privacy", forKey: "settingsTab")
      page = .settings
      error = "请先在设置中授权麦克风"
      return
    }
    guard !IsSecureEventInputEnabled() else { return }
    guard queuedDictations.count < 4 else {
      error = "前面的听写仍在处理，请稍候再说。"
      return
    }
    let pending = PendingHeldDictation()
    queuedDictations.append(pending)
    queuedCapture = pending
    do {
      if !remotePlaybackID.isEmpty { cancelRemotePlayback() }
      if conversationMic { setConversationMicrophone(false) }
      let audio = pending.audio
      let levels = DictationCaptureLevels()
      // Start I/O before synchronous AX queries: a slow editor must not discard
      // the beginning of a short utterance. Host-time clipping still gates Fn.
      try capture.start(window: hotkey.fnAudioWindow) { [weak self, weak pending] frame, level in
        let accepted = audio.append(frame, level: level)
        guard !accepted || levels.record(level) else { return }
        Task { @MainActor in
          guard let self, let pending else { return }
          if !accepted && audio.overflowed &&
            (self.queuedCapture === pending || self.activeBufferedCapture === pending) {
            self.error = "听写等待时间过长，已停止收音；已收到的内容会继续处理。"
            self.endDictation()
          }
          guard !pending.released,
            self.queuedCapture === pending || self.activeBufferedCapture === pending else { return }
          self.rms = level
          self.hud.state.rms = level
        }
      }
      pending.captureStarted = ProcessInfo.processInfo.systemUptime
      pending.target.lockTarget(readContext: false)
      pending.targetReady = ProcessInfo.processInfo.systemUptime
      guard pending.target.rule.enabled, !pending.target.secure else {
        capture.stop()
        pending.audio.finish()
        queuedCapture = nil
        queuedDictations.removeAll { $0 === pending }
        return
      }
      hud.anchor = pending.target.caretRect()
      if hotkey.fnAudioWindow.isHeld {
        hud.show("正在聆听")
        hud.state.listening = true
      } else {
        // The physical release can arrive while AX is blocked on this actor.
        pending.released = true
        capture.stop()
        pending.audio.finish()
      }
    } catch {
      capture.stop()
      pending.audio.finish()
      queuedCapture = nil
      queuedDictations.removeAll { $0 === pending }
      self.error = error.localizedDescription
      hud.hide()
    }
  }
  private func resumeQueuedDictation() async {
    guard !recording, !queuedDictations.isEmpty else { return }
    let pending = queuedDictations.removeFirst()
    if queuedCapture === pending { queuedCapture = nil }
    insertion = pending.target
    await beginDictation(preserveTarget: true, buffered: pending)
  }
  private func finishDictationHUD(_ text: String, error: Bool = false) {
    if queuedCapture == nil { hud.finish(text, error: error) }
  }
  func beginDictation(
    insert: Bool = true, forConversation: Bool = false, preserveTarget: Bool = false,
    buffered: PendingHeldDictation? = nil
  ) async {
    let strictFn = buffered != nil || (preserveTarget && !hotkey.custom && hotkey.keyCode == 63 && !hotkey.toggle)
    guard !recording else {
      if strictFn && dictationStopRequested { queueHeldDictation() }
      return
    }
    if strictFn && buffered == nil && !hotkey.fnAudioWindow.isHeld { return }
    if !remotePlaybackID.isEmpty { cancelRemotePlayback() }
    let generation = UUID()
    dictationGeneration = generation
    permissions.refresh()
    guard permissions.microphone || buffered != nil else {
      UserDefaults.standard.set("privacy", forKey: "settingsTab")
      page = .settings
      error = "请先在设置中授权麦克风"
      return
    }
    if conversationMic { setConversationMicrophone(false) }
    if !preserveTarget { insertion.lockTarget(readContext: readContext) }
    guard insertion.rule.enabled else {
      hud.finish("此应用已关闭听写")
      return
    }
    guard !insertion.secure else {
      hud.show("安全输入已开启")
      hud.finish("密码框不允许听写", error: true)
      return
    }
    stable = StableText()
    transcript = ""
    hypothesis = DictationHypothesis(text: "", stableScalars: 0)
    dictationDiagnostics.begin(focus: insertion.focusStatus, beganAt: buffered?.began)
    if let buffered {
      dictationDiagnostics.queuedFor(milliseconds: (ProcessInfo.processInfo.systemUptime - buffered.began) * 1000)
      dictationDiagnostics.captureStarted(milliseconds: (buffered.captureStarted - buffered.began) * 1000,
        targetReadyMS: (buffered.targetReady - buffered.began) * 1000)
    }
    dictationMode = insertionMode
    dictationTarget = insert
    if queuedCapture == nil && buffered?.released != true { hud.show("正在连接本地识别") }
    recording = true
    dictationStarting = true
    dictationStopRequested = buffered?.released ?? false
    dictationStopSent = false
    audioContinuation = nil
    audioSender = nil
    activeBufferedCapture = buffered
    do {
      let ws = try engine.socket("/v1/asr/stream")
      asrSocket = ws
      let captureLevels = DictationCaptureLevels()
      let stream: AsyncStream<Data>
      if let buffered {
        stream = buffered.audio.stream
        audioContinuation = buffered.audio.continuation
      } else {
        stream = AsyncStream<Data>(bufferingPolicy: .bufferingOldest(3000)) { audioContinuation = $0 }
        let continuation = audioContinuation
        try capture.start(voiceProcessing: forConversation, window: strictFn ? hotkey.fnAudioWindow : nil) { [weak self] frame, level in
          if case .dropped = continuation?.yield(frame) {
            continuation?.finish()
            Task { @MainActor in
              guard let self, self.dictationGeneration == generation else { return }
              self.error = "处理暂时跟不上，已停止录音。请等本段完成后再试。"
              self.endDictation()
            }
          }
          guard captureLevels.record(level) else { return }
          Task { @MainActor in
            guard let self, self.dictationGeneration == generation, !self.dictationStopRequested else { return }
            self.rms = level
            self.hud.state.rms = level
            let stats = captureLevels.statistics
            self.dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
          }
        }
      }
      if queuedCapture == nil {
        hud.state.text = "正在聆听"
        hud.state.listening = !dictationStopRequested
      }
      dictationDiagnostics.note("listening")
      try await engine.send(
        ws,
        [
          "type": "start", "sample_rate": 16000, "format": "pcm_s16le", "language": "zh-en",
          "two_pass": twoPass, "auto_endpoint": forConversation || (!strictFn && hotkey.toggle),
          "bounded_refinement": !fullRefinement,
          "remove_fillers": removeFillers,
          "contextual_revision": !forConversation && dictationMode == "stream" && contextCorrection,
          "context": [
            "hotwords": hotwords.components(separatedBy: ",").map {
              $0.trimmingCharacters(in: .whitespaces)
            }, "app": insertion.appName, "window_title": strictFn ? "" : insertion.windowTitle,
            "before_text": strictFn ? "" : insertion.beforeText,
            "recent": !strictFn && readContext && insertion.rule.readContext
              ? Array(history.prefix(3)).map(\.text) : [],
          ],
        ])
      guard dictationGeneration == generation else {
        ws.cancel(with: .goingAway, reason: nil)
        return
      }
      audioSender = DictationAudioSender.start(stream) { try await ws.send(.data($0)) }
      dictationStarting = false
      if dictationStopRequested { finishActiveDictation() }
      Task { [weak self] in
        guard let self else { return }
        let liveWriter = LatestDictationWriter { [weak self] update in
          guard let self, self.dictationGeneration == generation else { return }
          await self.applyDictationPartial(update.text, stableScalars: update.stableScalars,
            insert: insert, generation: generation)
        }
        defer {
          liveWriter.cancel()
          ws.cancel(with: .normalClosure, reason: nil)
          if asrSocket === ws { asrSocket = nil }
        }
        do {
          while true {
            let message = try await ws.receive()
            guard dictationGeneration == generation else { return }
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
                self.hypothesis = DictationHypothesis(
                  text: hypothesis, stableScalars: event["stable_len"] as? Int ?? 0)
                hud.state.hypothesis = self.hypothesis
                dictationDiagnostics.receivedPartial(text: hypothesis,
                  contextualReview: event["contextual_review"] as? Bool ?? false)
                liveWriter.submit(text: hypothesis, stableScalars: event["stable_len"] as? Int ?? 0)
              }
              if kind == "final", let final = event["text"] as? String {
                dictationDiagnostics.processingSummary(event)
                dictationDiagnostics.contextReview(event["context_review"] as? [String: Any])
                dictationDiagnostics.languagePolicy(event["language_policy"] as? [String: Any])
                await liveWriter.flush()
                guard dictationGeneration == generation else { return }
                transcript = final
                hypothesis = DictationHypothesis(
                  text: final, stableScalars: final.unicodeScalars.count)
                if let buffered {
                  let stats = buffered.audio.statistics
                  dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
                } else {
                  let stats = captureLevels.statistics
                  dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
                }
                parkMicrophone()
                audioContinuation?.finish()
                if insert && insertion.liveRevisionChosen {
                  let result = await insertion.reviseLive(final, finalizing: true)
                  guard dictationGeneration == generation else {
                    ws.cancel(with: .normalClosure, reason: nil)
                    return
                  }
                  if case .updated = result {
                    finishDictationHUD(final.isEmpty ? "没有检测到语音" : "已完成")
                  } else {
                    insertion.copy(final)
                    finishDictationHUD("输入区已变化，完整结果已复制", error: true)
                  }
                } else if insert {
                  let (delta, corrected) =
                    dictationMode != "final" ? stable.finalize(final) : (final, false)
                  if corrected {
                    insertion.copy(final)
                    let completedTarget = insertion
                    if queuedCapture == nil {
                      hud.offer("识别结果已修正", button: "替换") {
                        if !completedTarget.replaceInserted(with: final) { completedTarget.copy(final) }
                      }
                    }
                  } else if let issue = insertion.insert(delta) {
                    finishDictationHUD(issue, error: true)
                  } else if insertion.usedFallback {
                    insertion.copy(final)
                    finishDictationHUD("完整结果已复制")
                  } else {
                    finishDictationHUD(final.isEmpty ? "没有检测到语音" : "已完成")
                  }
                } else {
                  finishDictationHUD("识别完成")
                }
                if forConversation && !final.isEmpty { await sendConversation(final) }
                dictationDiagnostics.note("finished", insertion: insertion.liveRevisionChosen ? insertion.liveRevisionStatus : insertion.usedFallback ? "copied" : insert ? "fallback_write_sent" : "preview_only", characters: final.count)
                recording = false
                activeBufferedCapture = nil
                prepareMicrophone()
                await resumeQueuedDictation()
                await refresh()
                break
              }
            }
          }
        } catch {
          guard dictationGeneration == generation else { return }
          recording = false
          parkMicrophone()
          prepareMicrophone()
          audioContinuation?.finish()
          audioSender?.cancel()
          finishDictationHUD(error.localizedDescription, error: true)
          self.error = error.localizedDescription
          dictationDiagnostics.note("recognition_error")
          activeBufferedCapture = nil
          await resumeQueuedDictation()
        }
        ws.cancel(with: .normalClosure, reason: nil)
        if asrSocket === ws { asrSocket = nil }
      }
    } catch {
      guard dictationGeneration == generation else { return }
      dictationStarting = false
      recording = false
      parkMicrophone()
      audioContinuation?.finish()
      audioSender?.cancel()
      asrSocket?.cancel(with: .goingAway, reason: nil)
      asrSocket = nil
      prepareMicrophone()
      finishDictationHUD(error.localizedDescription, error: true)
      self.error = error.localizedDescription
      dictationDiagnostics.note("capture_or_connection_error")
      activeBufferedCapture = nil
      await resumeQueuedDictation()
    }
  }
  private func applyDictationPartial(_ text: String, stableScalars: Int, insert: Bool, generation: UUID) async {
    let began = ProcessInfo.processInfo.systemUptime
    var liveHandled = false
    if insert && dictationMode == "stream" {
      let result = await insertion.reviseLive(text)
      guard dictationGeneration == generation else { return }
      switch result {
      case .updated, .blocked: liveHandled = true
      case .unsupported: break
      }
    }
    if insert && dictationMode != "final" && !liveHandled {
      var length = stableScalars
      if dictationMode == "sentence" {
        let prefix = Array(text.unicodeScalars.prefix(length))
        length = prefix.lastIndex(where: { "。！？；.!?;\n".unicodeScalars.contains($0) }).map { $0 + 1 } ?? 0
      }
      let delta = stable.append(text, stableLength: length)
      if let message = insertion.insert(delta) { hud.state.text = message }
    }
    dictationDiagnostics.partial(characters: text.count,
      insertion: liveHandled ? insertion.liveRevisionStatus : insertion.usedFallback ? "copied" : "fallback_write_sent",
      writeDurationMS: (ProcessInfo.processInfo.systemUptime - began) * 1000)
  }
  func endDictation() {
    if let pending = queuedCapture {
      pending.released = true
      capture.stop()
      pending.audio.finish()
      queuedCapture = nil
      hud.state.listening = false
      hud.state.rms = 0
      hud.hide()
      return
    }
    guard recording else {
      // A very short press can release before the async start task runs.
      hud.hide()
      return
    }
    activeBufferedCapture?.released = true
    finishActiveDictation()
  }
  private func finishActiveDictation() {
    if queuedCapture == nil { hud.hide() }
    dictationDiagnostics.note("finishing")
    dictationStopRequested = true
    if queuedCapture == nil {
      hud.state.listening = false
      hud.state.rms = 0
    }
    parkMicrophone()
    audioContinuation?.finish()
    hud.state.text = "正在收尾"
    guard let ws = asrSocket else {
      recording = false
      hud.hide()
      return
    }
    guard !dictationStarting, !dictationStopSent else { return }
    dictationStopSent = true
    let sender = audioSender
    Task {
      do {
        try await sender?.value
        try await engine.send(ws, ["type": "stop"])
      } catch { if asrSocket === ws { self.error = error.localizedDescription } }
    }
  }
  func cancelDictation() {
    if let pending = queuedCapture {
      pending.released = true
      capture.stop()
      pending.audio.finish()
      queuedCapture = nil
      queuedDictations.removeAll { $0 === pending }
      hud.hide()
      return
    }
    for pending in queuedDictations { pending.audio.finish() }
    queuedDictations.removeAll()
    activeBufferedCapture = nil
    dictationDiagnostics.note("cancelled")
    insertion.cancelLiveRevision()
    dictationStarting = false
    dictationStopRequested = true
    dictationGeneration = UUID()
    parkMicrophone()
    audioContinuation?.finish()
    audioSender?.cancel()
    asrSocket?.cancel(with: .goingAway, reason: nil)
    asrSocket = nil
    recording = false
    prepareMicrophone()
    hud.hide()
  }
  func synthesize(_ text: String, speed: Double = 1, volume: Double = 1) async {
    guard !synthesizing else { return }
    guard !selectedVoice.isEmpty else {
      error = "先从参考录音创建一个音色，即可开始合成"
      page = .voices
      return
    }
    let generation = UUID()
    speechGeneration = generation
    synthesizing = true
    segments = []
    firstAudio = 0
    rtf = 0
    duration = 0
    audioPath = ""
    playback.beginStream()
    playback.onStart = nil
    playback.onFinish = { [weak self] _ in
      guard let self, self.speechGeneration == generation else { return }
      self.synthesizing = false
    }
    playback.onSegment = { [weak self] index in self?.playingIndex = index }
    playback.volume = Float(volume)
    do {
      let ws = try engine.socket("/v1/tts/stream")
      ttsSocket = ws
      let began = ProcessInfo.processInfo.systemUptime
      try await engine.send(
        ws,
        [
          "type": "start", "voice_id": selectedVoice, "reference_index": selectedReference,
          "sample_rate": 24000,
          "split": "sentence", "speed": speed,
        ])
      try await engine.send(ws, ["type": "text", "delta": text])
      try await engine.send(ws, ["type": "end"])
      while true {
        let message = try await ws.receive()
        guard speechGeneration == generation else { return }
        switch message {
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
            playback.segment = event["index"] as? Int ?? 0
          }
          if kind == "segment_done" {
            if firstAudio == 0 { firstAudio = event["first_audio_ms"] as? Double ?? 0 }
            rtf = event["rtf"] as? Double ?? 0
            duration += event["duration_s"] as? Double ?? 0
          }
          if kind == "done" || kind == "cancelled" {
            audioPath = event["audio_path"] as? String ?? ""
            playback.finishStream()
            if segments.isEmpty { synthesizing = false }
            ws.cancel(with: .normalClosure, reason: nil)
            return
          }
        @unknown default: break
        }
      }
    } catch {
      guard speechGeneration == generation else { return }
      self.error = error.localizedDescription
      synthesizing = false
    }
  }
  func cancelSpeech() {
    cancelRemotePlayback()
    speechGeneration = UUID()
    playback.stop()
    if let ws = ttsSocket { Task { try? await engine.send(ws, ["type": "cancel"]) } }
    ttsSocket?.cancel(with: .goingAway, reason: nil)
    synthesizing = false
    ttsSocket = nil
  }
  func startConversation() async {
    guard !conversing, !synthesizing else { return }
    if !remotePlaybackID.isEmpty { cancelRemotePlayback() }
    let generation = UUID()
    conversationGeneration = generation
    guard !selectedVoice.isEmpty else {
      error = "请先创建并选择音色"
      return
    }
    do {
      let ws = try engine.socket("/v1/converse")
      conversationSocket = ws
      conversing = true
      conversationStage = "正在加载本地对话"
      conversationAcceptAudio = false
      try await engine.send(
        ws, ["type": "start", "voice_id": selectedVoice, "reference_index": selectedReference])
      while conversing {
        let message = try await ws.receive()
        guard conversationGeneration == generation else { return }
        switch message {
        case .data(let data):
          if conversationAcceptAudio {
            conversationStage = "正在回应"
            try playback.append(data)
          }
        case .string(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          switch event["type"] as? String {
          case "ready":
            conversationStage = "等待输入"
            permissions.refresh()
            if permissions.microphone { setConversationMicrophone(true) }
          case "user_final":
            conversationTurnID = event["turn_id"] as? String ?? ""
            conversationAcceptAudio = false
            playback.beginStream()
            let turn = conversationTurnID
            playback.onStart = { [weak self] time in
              self?.reportPlayback("playback_started", turn: turn, time: time)
            }
            playback.onFinish = { [weak self] time in
              self?.reportPlayback("playback_finished", turn: turn, time: time)
            }
            playback.onSegment = nil
            let heard = event["text"] as? String ?? ""
            if conversation.last?.text != heard {
              conversation.append(ChatLine(user: true, text: heard))
            }
            conversationStage = "正在思考"
          case "user_partial": conversationStage = event["text"] as? String ?? "正在聆听"
          case "error":
            throw NSError(
              domain: "Conversation", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? "对话失败"])
          case "segment": conversationAcceptAudio = true
          case "llm_delta":
            if conversation.last?.user != false {
              conversation.append(ChatLine(user: false, text: ""))
            }
            conversation[conversation.count - 1].text += event["delta"] as? String ?? ""
          case "turn_done":
            playback.finishStream()
            conversationStage = conversationMic ? "正在聆听" : "等待输入"
            await refresh()
          case "barge_in":
            conversationAcceptAudio = false
            playback.stop()
            conversationStage = "已打断"
          default: break
          }
        @unknown default: break
        }
      }
    } catch {
      guard conversationGeneration == generation else { return }
      setConversationMicrophone(false)
      playback.stop()
      self.error = error.localizedDescription
      conversing = false
      conversationStage = "连接已结束"
    }
  }
  func reportPlayback(_ type: String, turn: String, time: Double) {
    guard let ws = conversationSocket else { return }
    Task {
      try? await engine.send(
        ws, ["type": type, "turn_id": turn, "client_mono_ms": time, "clock": "mac_uptime"])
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
  func setConversationMicrophone(_ enabled: Bool) {
    if !enabled {
      conversationMic = false
      if conversing && conversationStage == "正在聆听" { conversationStage = "等待输入" }
      audioContinuation?.finish()
      audioSender?.cancel()
      capture.stop()
      prepareMicrophone()
      return
    }
    permissions.refresh()
    guard permissions.microphone else {
      UserDefaults.standard.set("privacy", forKey: "settingsTab")
      page = .settings
      error = "请在设置中授权麦克风，即可使用语音对话。"
      return
    }
    guard let ws = conversationSocket, conversing else { return }
    do {
      let stream = AsyncStream<Data>(bufferingPolicy: .bufferingOldest(250)) {
        audioContinuation = $0
      }
      let continuation = audioContinuation
      audioSender = Task { for await frame in stream { try await ws.send(.data(frame)) } }
      try capture.start(voiceProcessing: true) { [weak self] frame, level in
        if case .dropped = continuation?.yield(frame) {
          Task { @MainActor in
            self?.setConversationMicrophone(false)
            self?.error = "音频发送阻塞，请重新开启麦克风"
          }
        }
        Task { @MainActor in self?.rms = level }
      }
      conversationMic = true
      if conversationStage == "等待输入" { conversationStage = "正在聆听" }
    } catch { self.error = error.localizedDescription }
  }
  func stopConversation() {
    conversationGeneration = UUID()
    setConversationMicrophone(false)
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
      try await engine.awaitJob(job) {
        activeJob = $0
        Task { engine.health = try? await engine.get("/v1/health") }
      }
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
      do { try FileExport.copy(URL(fileURLWithPath: audioPath), to: url) } catch {
        self.error = error.localizedDescription
      }
    }
  }
}
