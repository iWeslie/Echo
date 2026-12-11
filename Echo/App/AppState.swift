import AVFoundation
import AppKit
import Carbon
import SwiftUI

@MainActor final class PendingHeldDictation {
  let session: HeldDictationSession
  let target: TextInsertion
  let insert: Bool
  var began: Double { session.began }
  var audio: BufferedDictationAudio { session.audio }
  var released: Bool { !session.window.isHeld }
  var captureStarted: Double { session.captureStarted }
  var targetReady = 0.0
  init(_ session: HeldDictationSession, target: TextInsertion? = nil, insert: Bool = true) {
    self.insert = insert
    self.session = session
    self.target = target ?? TextInsertion()
  }
}

@MainActor final class AppState: ObservableObject {
  let engine = EngineClient()
  let debug: DebugModeController
  let permissions = PermissionsCenter()
  let capture = AudioCapture()
  lazy var playback = AudioPlayback(engine: capture.engine)
  let voiceReview = VoiceReviewStore()
  var insertion = TextInsertion()
  let hotkey:HotkeyService
  let hud:HUDController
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
  /// Counts explicit navigation (menu, shortcut), including to the page already shown, so
  /// the sidebar can reveal a page whose group was collapsed by hand.
  @Published private(set) var navigationRequests = 0
  func go(to page: Page) {
    self.page = page
    navigationRequests += 1
  }
  @Published var newProjectRequested = false
  @Published var newVoiceRequested = false
  @Published var benchmarkRequested = false
  @Published var error: String?
  @Published var memoryPressureNotice: String?
  @Published var dictationQueueNotice: String?
  @Published var unwrittenDictation = ""
  var pendingDictationCount: Int { queuedDictations.count }
  @Published var projects: [Project] = []
  @Published var voices: [Voice] = []
  @Published var selectedTTSModel = "tts-quality"
  @Published var switchingSpeechModel = false
  @Published var switchingASRModel = false
  @Published var trainingBreeze = false
  private var loadingTTSModel: String?
  private var targetTTSModel: String?
  private var speechModelTask: Task<Void, Never>?
  @Published var breezeOptions = BreezeOptions() {
    didSet { if oldValue != breezeOptions { saveSpeechOptionsSoon() } }
  }
  private var speechSettingsLoaded = false
  private var speechOptionsTask: Task<Void, Never>?
  var designingVoice: Bool { selectedTTSModel == "tts-breeze" && breezeOptions.mode == "design" }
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
  var transcript: String {
    get { dictationPresentation.transcript }
    set { dictationPresentation.transcript = newValue }
  }
  var hypothesis: DictationHypothesis {
    get { dictationPresentation.hypothesis }
    set { dictationPresentation.hypothesis = newValue }
  }
  let dictationPresentation = DictationPresentation()
  var rms: Double {
    get { dictationPresentation.level.rms }
    set { dictationPresentation.level.rms = newValue }
  }
  @Published var synthesizing = false
  @Published var preparingSpeech = false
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
  /// 高级试听: the take being generated (progress) and the last finished one (replay).
  @Published var bufferedTake = BufferedSpeechTake()
  @Published var lastBufferedTake: BufferedSpeechTake?
  /// 高级试听: a finished sentence is audible right now.
  @Published var sentencePlaying = false
  /// 高级试听: playback caught up with generation and waits for the next sentence.
  @Published var waitingForSentence = false
  @Published var conversation: [ChatLine] = []
  @Published var conversationMic = false
  @Published var conversing = false
  @Published var conversationStage = String(localized: "准备就绪")
  @Published var activeJob: Job?
  private var speechGeneration = UUID()
  private var conversationGeneration = UUID()
  private var dictationGeneration = UUID()
  private let dictationDiagnostics: DictationDiagnostics
  private var permissionWatchTask: Task<Void, Never>?
  private var dictationStarting = false
  @Published private var dictationStopRequested = false
  private var dictationStopSent = false
  @Published private var queuedDictations: [PendingHeldDictation] = []
  var pendingDictationIDs: [UUID] { queuedDictations.map { $0.session.id } }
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
  private var systemPressure = DictationSystemPressure()
  @AppStorage("hotwords") var hotwords = ""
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
  init(dictationDiagnostics: DictationDiagnostics = DictationDiagnostics(
    textTrace: DictationTextTrace(enableIfUnconfigured: true), controls: .standard),
    debug: DebugModeController = DebugModeController()) {
    let visualSignal=WaveAudioSignal()
    hotkey=HotkeyService(visualSignal:visualSignal);hud=HUDController(signal:visualSignal)
    self.dictationDiagnostics = dictationDiagnostics
    self.debug = debug
    hud.onLifecycle = { [weak self] event,id in self?.debug.record("siri_"+event,capture:id) }
    DictationHotwords.removeLegacyDemo(from: .standard)
    let pressure = DispatchSource.makeMemoryPressureSource(
      eventMask: [.normal, .warning, .critical], queue: .main)
    pressure.setEventHandler { [weak self] in
      // Snapshot on the source's main queue, before deferring network work.
      MainActor.assumeIsolated {
        guard let self else { return }
        self.systemPressure.record(self.memoryPressure?.data ?? [])
        guard let level = self.systemPressure.level else { return }
        self.memoryPressureNotice = level == "normal" ? nil : String(localized: "Mac 正忙，已暂时跳过纠错。")
        self.debug.record("system_memory_pressure", values: ["level": level == "critical" ? 2 : level == "warning" ? 1 : 0])
        Task { @MainActor [weak self] in await self?.syncMemoryPressure() }
      }
    }
    pressure.resume()
    memoryPressure = pressure
    engine.onConnected = { [weak self] in await self?.syncMemoryPressure() }
    hotkey.onPress = { [weak self] in
      guard let self else { return }
      if self.usesHeldFn {
        self.debug.record("fn_actor_press", values: ["recording": self.recording ? 1 : 0,
          "queued": self.queuedDictations.count, "physical_pending": self.hotkey.fnRecorder.pendingCount],
          capture: self.hotkey.eventSession?.id)
        if let session = self.hotkey.eventSession { self.queueHeldDictation(session) }
        else if self.hotkey.fnRecorder.pendingCount >= 32 {
          self.dictationQueueNotice = String(localized: "已有 32 段等待处理，请等前面的听写完成。")
        }
        return
      }
      guard !self.recording else { return }
      self.insertion.lockTarget(readContext: self.readContext)
      self.hud.anchor = UserDefaults.standard.string(forKey: "hudPosition") == "caret"
        ? self.insertion.caretRect() : nil
      self.hud.show(String(localized: "按住开始听写"))
    }
    hotkey.onDown = { [weak self] in
      guard let self else { return }
      if self.usesHeldFn {
        Task { await self.resumeQueuedDictation() }
      } else {
        Task { await self.beginDictation(preserveTarget: true) }
      }
    }
    hotkey.onUp = { [weak self] in
      guard let self else { return }
      if let session = self.hotkey.eventSession { self.releaseHeldDictation(session) }
      else if !self.usesHeldFn { self.endDictation() }
      else { self.hud.hide() }
    }
    hotkey.onCancel = { [weak self] in
      guard let self else { return }
      if let session = self.hotkey.eventSession { self.cancelHeldDictation(session) }
      else if !self.usesHeldFn { self.cancelDictation() }
    }
    let animationSignal = hud.state.animationSignal
    let meterGate = DictationUIUpdateGate()
    hotkey.fnRecorder.configure(enabled: false) { [weak self, animationSignal] session, level in
      animationSignal.record(session, rms: level)
      guard meterGate.schedule(at: ProcessInfo.processInfo.systemUptime) else { return }
      Task { @MainActor in
        defer { meterGate.complete() }
        guard let self else { return }
        let pending = self.queuedCapture ?? self.activeBufferedCapture
        guard pending?.session === session else { return }
        if session.failure != nil { self.dictationQueueNotice = String(localized: "这次录音不完整。请查看听写记录，然后再试一次。") }
        if self.activeBufferedCapture?.session === session {
          let stats = session.audio.statistics
          self.dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
        }
        guard session.window.isHeld else { return }
        self.rms = level
        self.hud.state.rms = level
      }
    }
  }
  private func syncMemoryPressure() async {
    guard engine.port > 0 else { return }
    systemPressure.refresh()
    guard let level = systemPressure.level else { return }
    memoryPressureNotice = level == "normal" ? nil : String(localized: "Mac 正忙，已暂时跳过纠错。")
    _ = try? await engine.raw("/v1/system/memory-pressure", body: ["level": level])
  }
  func boot() async {
    hud.prepare(armed:true)

    let defaults = UserDefaults.standard
    let shortcut = defaults.string(forKey: "shortcut") ?? "fn"
    hotkey.custom = shortcut == "custom"
    hotkey.customCode = Int64(defaults.integer(forKey: "customKeyCode"))
    hotkey.customFlags = UInt64(defaults.integer(forKey: "customKeyFlags"))
    hotkey.keyCode = shortcut == "fn" ? 63 : shortcut == "option" ? 61 : 54
    hotkey.toggle = shortcut != "fn" && defaults.bool(forKey: "hotkeyToggle")
    hotkey.holdMs = shortcut == "fn" ? 0 :
      defaults.object(forKey: "holdThreshold") == nil ? 250 : defaults.integer(forKey: "holdThreshold")
    debug.start(engine: engine)
    debug.attach(to: hotkey)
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
    } catch { if !Self.isCancellation(error) { self.error = error.localizedDescription } }
  }
  func exportDebugReport(includeText: Bool) async throws -> URL {
    await dictationDiagnostics.flush()
    var memory: Data?
    if var request = try? engine.request("/v1/system/memory?limit=720") {
      request.timeoutInterval = 3
      if let (data, response) = try? await URLSession.shared.data(for: request), data.count <= 2 * 1024 * 1024,
        (response as? HTTPURLResponse)?.statusCode == 200,
        let report = try? JSONDecoder().decode(MemoryHistoryReport.self, from: data) {
        memory = try? JSONEncoder().encode(report)
      }
    }
    return try await debug.export(includeText: includeText, memory: memory)
  }
  func contextCorrectionStatus(_ health: Health?) -> String {
    guard contextCorrection else { return String(localized: "已关闭") }
    guard let state = health?.context_correction else { return String(localized: "准备中") }
    if !state.available { return String(localized: "需要下载本地模型") }
    if state.paused { return String(localized: "已暂停") }
    if state.idle == true { return String(localized: "待用 · 听写时准备") }
    return state.ready ? String(localized: "已就绪") : String(localized: "准备中")
  }
  func prepareRecognition() async {
    _ = try? await engine.raw("/v1/asr/prepare", body: ["contextual_revision": contextCorrection])
    for _ in 0..<30 {
      engine.health = try? await engine.get("/v1/health")
      if !contextCorrection || engine.health?.context_correction?.ready == true
        || engine.health?.context_correction?.available == false
        || engine.health?.context_correction?.paused == true { break }
      try? await Task.sleep(for: .seconds(1))
      if Task.isCancelled { break }
    }
  }
  static func isCancellation(_ error: Error) -> Bool {
    if error is CancellationError { return true }
    if let urlError = error as? URLError, urlError.code == .cancelled { return true }
    let nsError = error as NSError
    if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return true }
    if nsError.domain == "Swift.CancellationError" { return true }
    return false
  }
  func refresh() async {
    do {
      engine.health = try await engine.get("/v1/health")
      projects = try await engine.get("/v1/projects")
      voices = try await engine.get("/v1/voices")
      history = try await engine.get("/v1/history")
      metrics = try await engine.get("/v1/metrics")
      // Also covers a saved default whose voice was deleted (e.g. the retired weslie).
      if selectedVoice.isEmpty || (!voices.isEmpty && !voices.contains(where: { $0.id == selectedVoice })) {
        selectedVoice = voices.first?.id ?? ""
      }
      if !switchingSpeechModel { selectedTTSModel = engine.health?.active_tts ?? selectedTTSModel }
      if !speechSettingsLoaded { await loadSpeechSettings() }
    } catch { if !Self.isCancellation(error) { self.error = error.localizedDescription } }
    permissions.refresh()
  }
  func perform(_ work: @MainActor () async throws -> Void) async {
    do { try await work() }
    catch { if !Self.isCancellation(error) { self.error = error.localizedDescription } }
  }
  func loadSpeechSettings() async {
    guard let value = try? await engine.raw("/v1/config", method: "GET") else { return }
    if !switchingSpeechModel { selectedTTSModel = value["tts_model"] as? String ?? selectedTTSModel }
    if let raw = value["breeze"], let data = try? JSONSerialization.data(withJSONObject: raw),
      let options = try? JSONDecoder().decode(BreezeOptions.self, from: data) {
      speechSettingsLoaded = false
      breezeOptions = options
    }
    speechSettingsLoaded = true
  }
  private func saveSpeechOptionsSoon() {
    guard speechSettingsLoaded else { return }
    speechOptionsTask?.cancel()
    speechOptionsTask = Task { [weak self] in
      do { try await Task.sleep(for: .milliseconds(400)) } catch { return }
      guard let self, !Task.isCancelled else { return }
      do { _ = try await engine.raw("/v1/config", body: ["breeze": breezeOptions.dictionary]) }
      catch { if !Self.isCancellation(error) { self.error = error.localizedDescription } }
    }
  }
  func selectTTSModel(_ id: String) async {
    guard !trainingBreeze, !recording, !synthesizing, !conversing,
      engine.health?.models.contains(where: { $0.id == id && $0.role == "tts" }) == true
    else { return }
    if loadingTTSModel == id {
      targetTTSModel = nil
      if let task = speechModelTask { await task.value }
      return
    }
    targetTTSModel = id
    if let task = speechModelTask {
      await task.value
      return
    }
    switchingSpeechModel = true
    let task = Task<Void, Never> { @MainActor [weak self] in
      await self?.runSpeechModelSwitchLoop()
    }
    speechModelTask = task
    await task.value
  }
  private func runSpeechModelSwitchLoop() async {
    switchingSpeechModel = true
    defer {
      switchingSpeechModel = false
      loadingTTSModel = nil
      targetTTSModel = nil
      speechModelTask = nil
    }
    while let id = targetTTSModel {
      targetTTSModel = nil
      guard !trainingBreeze, !recording, !synthesizing, !conversing,
        let model = engine.health?.models.first(where: { $0.id == id && $0.role == "tts" })
      else { break }
      if selectedTTSModel == id, engine.health?.active_tts == id, model.state == "loaded" {
        continue
      }
      let previous = selectedTTSModel
      loadingTTSModel = id
      do {
        if model.state == "missing" || model.state == "error" {
          let job: Job = try await engine.call("/v1/models/\(id)/download", method: "POST", body: [:])
          try await engine.awaitJob(job) { activeJob = $0 }
        }
        guard !recording && !synthesizing && !conversing else { break }
        _ = try await engine.raw("/v1/config", body: ["tts_model": id])
        let job: Job = try await engine.call("/v1/models/\(id)/load", method: "POST", body: [:])
        try await engine.awaitJob(job) { activeJob = $0 }
        selectedTTSModel = id
        loadingTTSModel = nil
        if id != Self.breezeTTSModel { UserDefaults.standard.set(id, forKey: "qwenTTSModel") }
        if let next = targetTTSModel, next != id {
          engine.health = try? await engine.get("/v1/health")
        } else {
          await refresh()
        }
      } catch {
        loadingTTSModel = nil
        _ = try? await engine.raw("/v1/config", body: ["tts_model": previous])
        selectedTTSModel = previous
        if !Self.isCancellation(error) {
          self.error = error.localizedDescription
        }
        break
      }
    }
  }
  static let breezeTTSModel = "tts-breeze"
  /// The Qwen model the 试听 page defaults to (Tools/qwen_stream_bench.py, 2026-11-02, weslie2 on an
  /// M4 Air): tts-standard streamed without gaps at about half of tts-quality's compute (RTF 0.43 vs
  /// 0.62), first packet 99 vs 221 ms, and scored the highest speaker similarity; tts-light dropped
  /// the mixed-language preset (runaway generation). A voice whose Qwen fine-tune pins another model
  /// still uses that model (see qwenModel(for:)).
  static let recommendedQwenTTSModel = "tts-standard"
  /// 试听 speaks with Qwen and 高级试听 with Breeze; entering either page loads its family
  /// (the engine keeps one speech model resident), restoring the last Qwen model the user picked.
  func ensureSpeechFamily(breeze: Bool) async {
    let target = breeze ? Self.breezeTTSModel : qwenModel(for: selectedVoice)
    let current = targetTTSModel ?? loadingTTSModel ?? selectedTTSModel
    guard (current == Self.breezeTTSModel) != breeze || (!breeze && current != target)
    else {
      if let task = speechModelTask { await task.value }
      return
    }
    await selectTTSModel(target)
  }
  /// A voice whose Qwen fine-tune pins a model (weslie2: tts-quality) can only speak there;
  /// the engine refuses the others. Otherwise use the user's last Qwen pick or the default.
  func qwenModel(for voiceID: String) -> String {
    if let pinned = voices.first(where: { $0.id == voiceID })?.requiredQwenModel { return pinned }
    let current = selectedTTSModel == Self.breezeTTSModel ? nil : selectedTTSModel
    return current ?? UserDefaults.standard.string(forKey: "qwenTTSModel") ?? Self.recommendedQwenTTSModel
  }
  func trainBreezeVoice(_ id: String) async {
    guard !trainingBreeze, !recording, !synthesizing, !conversing else { return }
    trainingBreeze = true
    defer { trainingBreeze = false }
    await perform {
      let job: Job = try await engine.call("/v1/voices/\(id)/breeze/train", method: "POST", body: ["epochs": 3])
      try await engine.awaitJob(job) { activeJob = $0 }
      await refresh()
    }
  }
  func prepareMicrophone() {
    // Focus/permission notifications must not reconfigure a graph currently
    // playing queued speech: stopping it can strand the last audio buffers.
    guard !synthesizing else { return }
    // Held Fn owns a separate capture graph. Preparing the unused legacy
    // graph after each release can conflict with the active hardware route.
    guard !usesHeldFn else { return }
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
  func queueHeldDictation(_ session: HeldDictationSession, target: TextInsertion? = nil, insert: Bool = true) {
    debug.record("hold_received", values: ["recording": recording ? 1 : 0, "queued": queuedDictations.count], capture: session.id)
    guard !session.isCancelled else { debug.record("hold_cancelled_before_queue", capture: session.id); hotkey.fnRecorder.discard(session); return }
    if recording && activeBufferedCapture == nil && !dictationStopRequested { finishActiveDictation() }
    if !remotePlaybackID.isEmpty { cancelRemotePlayback() }
    if conversationMic { setConversationMicrophone(false) }
    guard queuedDictations.count < 32 else {
      hotkey.fnRecorder.discard(session)
      dictationQueueNotice = String(localized: "已有 32 段等待处理，本次未收音。请等前面的听写完成。")
      return
    }
    let pending = PendingHeldDictation(session, target: target, insert: insert)
    queuedDictations.append(pending)
    if session.window.isHeld {
      queuedCapture = pending
      hud.show(String(localized: "正在聆听"),session:session);hud.state.listening=true
    }
    // Microphone I/O has already started on its own queue. AX cannot gate it.
    if target == nil { pending.target.lockTarget(readContext: false, caretGeneration: session.caretGeneration) }
    pending.targetReady = ProcessInfo.processInfo.systemUptime
    debug.record("hold_target_ready", values: ["secure": pending.target.secure ? 1 : 0,
      "enabled": pending.target.rule.enabled ? 1 : 0].merging(pending.target.targetPreparation) { _, new in new }, capture: session.id)
    guard pending.target.rule.enabled, !pending.target.secure else {
      hotkey.fnRecorder.discard(session)
      if queuedCapture === pending { queuedCapture = nil }
      queuedDictations.removeAll { $0 === pending }
      hud.release(session)
      return
    }
    // The bottom waveform needs no editor bounds. Avoid a synchronous AX
    // round-trip before starting recognition unless caret placement is selected.
    hud.anchor = UserDefaults.standard.string(forKey: "hudPosition") == "caret"
      ? pending.target.caretRect() : nil
  }
  private func releaseHeldDictation(_ session: HeldDictationSession) {
    if queuedCapture?.session === session { queuedCapture = nil }
    hud.release(session)
    if activeBufferedCapture?.session === session { finishActiveDictation() }
    else { Task { await resumeQueuedDictation() } }
  }
  func cancelHeldDictation(_ session: HeldDictationSession) {
    if let pending = queuedDictations.first(where: { $0.session === session }) {
      queuedDictations.removeAll { $0 === pending }
      hotkey.fnRecorder.discard(session)
      if queuedCapture === pending { queuedCapture = nil }
      hud.release(session)
      Task { await resumeQueuedDictation() }
    } else if activeBufferedCapture?.session === session {
      cancelDictation(onlyActive: true)
    } else {
      hotkey.fnRecorder.discard(session)
    }
  }
  func resumeQueuedDictation() async {
    guard !recording, !queuedDictations.isEmpty else {
      if !queuedDictations.isEmpty { debug.record("hold_waiting_previous", values: ["queued": queuedDictations.count]) }
      return
    }
    let pending = queuedDictations.removeFirst()
    if queuedCapture === pending { queuedCapture = nil }
    debug.record("hold_dequeued", capture: pending.session.id)
    insertion = pending.target
    await beginDictation(insert: pending.insert, preserveTarget: true, buffered: pending)
  }
  private func finishDictationHUD(_ text: String, error: Bool = false) {
    if queuedCapture == nil { hud.finish(text, error: error) }
  }
  func retainUnwrittenDictation(_ text: String, issue: String) {
    guard !text.isEmpty else { return }
    if !unwrittenDictation.isEmpty { unwrittenDictation += "\n\n" }
    unwrittenDictation += text
    dictationQueueNotice = issue + String(localized: "，完整结果留在听写页，剪贴板没有改动。")
    finishDictationHUD(String(localized: "完整结果留在听写页"), error: true)
  }
  func beginTestDictation() async {
    guard !recording, queuedCapture == nil else { return }
    guard usesHeldFn else { await beginDictation(insert: false); return }
    permissions.refresh()
    guard permissions.microphone else {
      error = String(localized: "请先在系统设置里授权麦克风")
      return
    }
    // Exercise the same capture backend, boundaries, recovery and queue as Fn.
    // Preview needs no editor lookup and must never insert into another app.
    guard let session = hotkey.fnRecorder.press(at: ProcessInfo.processInfo.systemUptime) else {
      error = String(localized: "听写还没准备好。请在“设置 > 隐私”里查看快捷键监听状态。")
      return
    }
    queueHeldDictation(session, target: TextInsertion(), insert: false)
    await resumeQueuedDictation()
  }
  func beginDictation(
    insert: Bool = true, forConversation: Bool = false, preserveTarget: Bool = false,
    buffered: PendingHeldDictation? = nil
  ) async {
    let strictFn = buffered != nil || (preserveTarget && !hotkey.custom && hotkey.keyCode == 63 && !hotkey.toggle)
    guard !recording else {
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
      error = String(localized: "请先在系统设置里授权麦克风")
      return
    }
    if conversationMic { setConversationMicrophone(false) }
    if !preserveTarget { insertion.lockTarget(readContext: readContext) }
    guard insertion.rule.enabled else {
      hud.finish(String(localized: "此应用已关闭听写"))
      return
    }
    guard !insertion.secure else {
      hud.show(String(localized: "安全输入已开启"))
      hud.finish(String(localized: "密码框不允许听写"), error: true)
      return
    }
    stable = StableText()
    transcript = ""
    hypothesis = DictationHypothesis(text: "", stableScalars: 0)
    debug.record("recognition_starting", capture: buffered?.session.id)
    dictationDiagnostics.begin(focus: insertion.focusStatus, beganAt: buffered?.began,
      application: insertion.bundleIdentifier, preparation: insertion.targetPreparation)
    insertion.onWriteEvent = { [weak self] event in
      guard let self, self.dictationGeneration == generation else { return }
      self.dictationDiagnostics.writeEvent(event)
    }
    if let buffered {
      dictationDiagnostics.captureOutcome(buffered.session)
      let stats = buffered.audio.statistics
      dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
      if buffered.session.failure != nil { dictationQueueNotice = String(localized: "这次录音不完整。请查看听写记录，然后再试一次。") }
      dictationDiagnostics.queuedFor(milliseconds: (ProcessInfo.processInfo.systemUptime - buffered.began) * 1000)
      dictationDiagnostics.captureStarted(milliseconds: (buffered.captureStarted - buffered.began) * 1000,
        targetReadyMS: (buffered.targetReady - buffered.began) * 1000)
    }
    dictationMode = insertionMode
    dictationTarget = insert
    if queuedCapture == nil && buffered == nil { hud.show(String(localized: "正在准备识别")) }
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
              self.error = String(localized: "处理暂时跟不上，已停止录音。请等本段完成后再试。")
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
        hud.state.text = String(localized: "正在聆听")
        hud.state.listening = !dictationStopRequested
      }
      dictationDiagnostics.note("listening")
      try await engine.send(
        ws,
        [
          "type": "start", "sample_rate": 16000, "format": "pcm_s16le", "language": "zh-en",
          "two_pass": twoPass, "auto_endpoint": forConversation || (!strictFn && hotkey.toggle),
          "bounded_refinement": !fullRefinement,
          "diagnostics_progress": DebugModePreferences.enabled(.standard),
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
      if buffered != nil {
        let sender = audioSender
        Task { [weak self] in
          do {
            try await sender?.value
            guard let self, self.dictationGeneration == generation else { return }
            if !self.dictationStopSent { self.finishActiveDictation() }
          } catch { /* The receive/error path owns recovery for this session. */ }
        }
      }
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
                  userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? String(localized: "识别失败")])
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
              if kind == "progress" {
                let frames = buffered?.audio.statistics.frames ?? captureLevels.statistics.frames
                dictationDiagnostics.processingProgress(event, capturedFrames: frames)
              }
              if kind == "final", let final = event["text"] as? String {
                dictationDiagnostics.recognizedFinal(final)
                dictationDiagnostics.processingSummary(event)
                dictationDiagnostics.contextReview(event["context_review"] as? [String: Any])
                dictationDiagnostics.languagePolicy(event["language_policy"] as? [String: Any])
                await liveWriter.flush(droppingPending: true)
                guard dictationGeneration == generation else { return }
                transcript = final
                hypothesis = DictationHypothesis(
                  text: final, stableScalars: final.unicodeScalars.count)
                if let buffered {
                  let stats = buffered.audio.statistics
                  dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
                  dictationDiagnostics.captureOutcome(buffered.session)
                } else {
                  let stats = captureLevels.statistics
                  dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
                }
                parkMicrophone()
                audioContinuation?.finish()
                if insert && !insertion.liveRevisionChosen {
                  await insertion.prepareFinalTarget()
                  guard dictationGeneration == generation else { return }
                }
                if insert && insertion.liveRevisionChosen {
                  let result = await insertion.reviseLive(final, finalizing: true)
                  guard dictationGeneration == generation else {
                    ws.cancel(with: .normalClosure, reason: nil)
                    return
                  }
                  if case .updated = result {
                    finishDictationHUD(final.isEmpty ? String(localized: "没有检测到语音") : String(localized: "已完成"))
                  } else {
                    retainUnwrittenDictation(final, issue: String(localized: "没能确认文字已输入"))
                  }
                } else if insert {
                  let (delta, corrected) =
                    dictationMode != "final" ? stable.finalize(final) : (final, false)
                  if corrected {
                    retainUnwrittenDictation(final, issue: String(localized: "识别结果已修正"))
                    let completedTarget = insertion
                    if queuedCapture == nil {
                      hud.offer(String(localized: "识别结果已修正"), button: String(localized: "替换")) {
                        _ = completedTarget.replaceInserted(with: final)
                      }
                    }
                  } else if let issue = insertion.insert(delta) {
                    retainUnwrittenDictation(final, issue: String(localized: "输入未完成"))
                    finishDictationHUD(issue, error: true)
                  } else if insertion.writeFailed {
                    retainUnwrittenDictation(final, issue: String(localized: "输入未完成"))
                  } else {
                    finishDictationHUD(final.isEmpty ? String(localized: "没有检测到语音") : String(localized: "已完成"))
                  }
                } else {
                  finishDictationHUD(String(localized: "识别完成"))
                }
                // The final words are in; a Return held since release may go now.
                DictationCommitWindow.shared.end()
                if forConversation && !final.isEmpty { await sendConversation(final) }
                dictationDiagnostics.editorObservation(insertion.writeObservation,
                  preparationRefreshes: insertion.preparationRefreshes,
                  focusRecovery: insertion.focusRecoveryObservation)
                dictationDiagnostics.note("finished", insertion: insertion.liveRevisionChosen ? insertion.liveRevisionStatus : insertion.writeFailed ? "retained_in_app" : insert ? "direct_write_sent" : "preview_only", characters: final.count)
                recording = false
                if let activeBufferedCapture { hotkey.fnRecorder.complete(activeBufferedCapture.session) }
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
          if let activeBufferedCapture { hotkey.fnRecorder.discard(activeBufferedCapture.session) }
          parkMicrophone()
          prepareMicrophone()
          audioContinuation?.finish()
          audioSender?.cancel()
          finishDictationHUD(error.localizedDescription, error: true)
          DictationCommitWindow.shared.end()
          if buffered != nil { dictationQueueNotice = String(localized: "一段听写未完成，后续段落会继续处理。") }
          else { self.error = error.localizedDescription }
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
      if let activeBufferedCapture { hotkey.fnRecorder.discard(activeBufferedCapture.session) }
      parkMicrophone()
      audioContinuation?.finish()
      audioSender?.cancel()
      asrSocket?.cancel(with: .goingAway, reason: nil)
      asrSocket = nil
      prepareMicrophone()
      finishDictationHUD(error.localizedDescription, error: true)
      if buffered != nil { dictationQueueNotice = String(localized: "一段听写连接失败，后续段落会继续处理。") }
      else { self.error = error.localizedDescription }
      dictationDiagnostics.note("capture_or_connection_error")
      activeBufferedCapture = nil
      await resumeQueuedDictation()
    }
  }
  private func applyDictationPartial(_ text: String, stableScalars: Int, insert: Bool, generation: UUID) async {
    if insert && (insertion.commitsFinalOnly || dictationMode == "final") {
      dictationDiagnostics.partial(characters: text.count, insertion: "waiting_for_final", writeDurationMS: 0)
      return
    }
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
    dictationDiagnostics.editorObservation(insertion.writeObservation,
      preparationRefreshes: insertion.preparationRefreshes,
      focusRecovery: insertion.focusRecoveryObservation)
    dictationDiagnostics.partial(characters: text.count,
      insertion: liveHandled ? insertion.liveRevisionStatus : insertion.writeFailed ? "awaiting_final_in_app" : "direct_write_sent",
      writeDurationMS: (ProcessInfo.processInfo.systemUptime - began) * 1000)
  }
  func endDictation() {
    if let pending = queuedCapture {
      _ = hotkey.fnRecorder.release(at: ProcessInfo.processInfo.systemUptime)
      releaseHeldDictation(pending.session)
      return
    }
    guard recording else { hud.hide(); return }
    if let activeBufferedCapture, !activeBufferedCapture.released {
      _ = hotkey.fnRecorder.release(at: ProcessInfo.processInfo.systemUptime)
    }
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
    // The I/O queue flushes the clipped tail before finishing a physical hold.
    if activeBufferedCapture == nil { audioContinuation?.finish() }
    hud.state.text = String(localized: "正在收尾")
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
      } catch {
        if asrSocket === ws {
          if activeBufferedCapture != nil { dictationQueueNotice = String(localized: "本段发送失败，后续段落会继续处理。") }
          else { self.error = error.localizedDescription }
          ws.cancel(with: .goingAway, reason: nil)
        }
      }
    }
  }
  func cancelDictation(onlyActive: Bool = false) {
    if !onlyActive, let pending = queuedCapture {
      cancelHeldDictation(pending.session)
      return
    }
    if let activeBufferedCapture {
      hotkey.fnRecorder.discard(activeBufferedCapture.session)
      let stats = activeBufferedCapture.audio.statistics
      dictationDiagnostics.bufferedAudio(frames: stats.frames, peak: stats.peak)
      dictationDiagnostics.captureOutcome(activeBufferedCapture.session)
    }
    activeBufferedCapture = nil
    dictationDiagnostics.note("cancelled")
    let rollback = insertion.cancelLiveRevision()
    dictationStarting = false
    dictationStopRequested = true
    dictationGeneration = UUID()
    let cancelledGeneration = dictationGeneration
    parkMicrophone()
    audioContinuation?.finish()
    audioSender?.cancel()
    asrSocket?.cancel(with: .goingAway, reason: nil)
    asrSocket = nil
    recording = rollback != nil
    if queuedCapture == nil { hud.hide() }
    Task {
      await rollback?.value
      guard dictationGeneration == cancelledGeneration else { return }
      recording = false
      prepareMicrophone()
      await resumeQueuedDictation()
    }
  }
  func synthesize(_ text: String, speed: Double = 1, volume: Double = 1) async {
    guard !synthesizing, !switchingSpeechModel, !trainingBreeze else { return }
    guard !selectedVoice.isEmpty || designingVoice else {
      error = String(localized: "请先创建一个音色，然后就可以朗读。")
      page = .voices
      return
    }
    let generation = UUID()
    speechGeneration = generation
    synthesizing = true
    preparingSpeech = true
    segments = []
    firstAudio = 0
    rtf = 0
    duration = 0
    audioPath = ""
    // Output can start the shared graph. Remove an idle prepared input tap
    // first, so speech playback does not wake capture/conversion work.
    if !capturingDictation && !conversationMic { capture.park() }
    playback.beginStream()
    playback.onStart = { [weak self] _ in
      guard let self, self.speechGeneration == generation else { return }
      self.preparingSpeech = false
    }
    playback.onFinish = { [weak self] _ in
      guard let self, self.speechGeneration == generation else { return }
      self.synthesizing = false
      self.preparingSpeech = false
    }
    playback.onSegment = { [weak self] index in self?.playingIndex = index }
    playback.volume = Float(volume)
    do {
      let sink = try playback.activeStreamSink()
      let ws = try engine.socket("/v1/tts/stream")
      ttsSocket = ws
      defer {
        ws.cancel(with: .normalClosure, reason: nil)
        if ttsSocket === ws { ttsSocket = nil }
      }
      let began = ProcessInfo.processInfo.systemUptime
      try await engine.send(
        ws,
        [
          "type": "start", "voice_id": selectedVoice, "reference_index": selectedReference,
          "sample_rate": 24000,
          "split": "sentence", "speed": speed, "breeze": breezeOptions.dictionary,
        ])
      try await engine.send(ws, ["type": "text", "delta": text])
      try await engine.send(ws, ["type": "end"])
      for try await message in SpeechSocketPackets.messages(ws, sink: sink) {
        guard speechGeneration == generation else { return }
        switch message {
        case .firstAudio(let received):
          if firstAudio == 0 { firstAudio = (received - began) * 1000 }
        case .event(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          let kind = event["type"] as? String
          if kind == "error" {
            throw NSError(
              domain: "TTS", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? String(localized: "朗读失败")])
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
            preparingSpeech = false
            if kind == "done", firstAudio > 0 { playback.finishStream() }
            else { playback.stop(); synthesizing = false }
            ws.cancel(with: .normalClosure, reason: nil)
            return
          }
        }
      }
    } catch {
      guard speechGeneration == generation else { return }
      if !Self.isCancellation(error) { self.error = error.localizedDescription }
      playback.stop()
      synthesizing = false
      preparingSpeech = false
    }
  }
  /// 高级试听: every sentence plays only once it is completely generated.
  /// Live playback stutters when the machine is loaded and Breeze falls
  /// behind real time. Here a finished sentence plays whole while later ones
  /// keep generating; a slow sentence only adds a pause between sentences.
  func synthesizeBySentence(_ text: String, volume: Double = 1) async {
    guard !synthesizing, !switchingSpeechModel, !trainingBreeze else { return }
    guard !selectedVoice.isEmpty || designingVoice else {
      error = String(localized: "请先创建一个音色，然后就可以朗读。")
      page = .voices
      return
    }
    cancelRemotePlayback()
    let generation = UUID()
    speechGeneration = generation
    playback.stop()
    synthesizing = true
    preparingSpeech = true
    sentencePlaying = false
    waitingForSentence = false
    segments = []
    playingIndex = 0
    firstAudio = 0
    rtf = 0
    duration = 0
    audioPath = ""
    bufferedTake = BufferedSpeechTake()
    var take = BufferedSpeechTake()
    var gate = SentencePCMGate()
    if !capturingDictation && !conversationMic { capture.park() }
    playback.onStart = nil
    playback.onSegment = { [weak self] row in
      guard let self, self.speechGeneration == generation else { return }
      self.playingIndex = row
      self.sentencePlaying = true
      self.waitingForSentence = false
    }
    playback.onWaiting = { [weak self] in
      guard let self, self.speechGeneration == generation else { return }
      self.sentencePlaying = false
      self.waitingForSentence = true
    }
    playback.onFinish = { [weak self] _ in
      guard let self, self.speechGeneration == generation else { return }
      self.finishSentenceSpeech()
    }
    playback.volume = Float(volume)
    do {
      try playback.beginSentences()
      let ws = try engine.socket("/v1/tts/stream")
      ttsSocket = ws
      defer {
        ws.cancel(with: .normalClosure, reason: nil)
        if ttsSocket === ws { ttsSocket = nil }
      }
      let began = ProcessInfo.processInfo.systemUptime
      try await engine.send(
        ws,
        [
          "type": "start", "voice_id": selectedVoice, "reference_index": selectedReference,
          "sample_rate": 24000,
          "split": "sentence", "speed": 1.0, "breeze": breezeOptions.dictionary,
        ])
      // final=true: the engine splits everything now and announces the count.
      try await engine.send(ws, ["type": "text", "delta": text, "final": true])
      try await engine.send(ws, ["type": "end"])
      var finished = false
      for try await packet in SpeechSocketPackets.buffered(ws) {
        guard speechGeneration == generation else { return }
        switch packet {
        case .audio(let pcm):
          if firstAudio == 0 { firstAudio = (ProcessInfo.processInfo.systemUptime - began) * 1000 }
          take.receive(pcmBytes: pcm.count)
          gate.receive(pcm)
        case .event(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          let kind = take.apply(event)
          if kind == "error" {
            throw NSError(
              domain: "TTS", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? String(localized: "朗读失败")])
          }
          if kind == "segment" { segments = take.texts }
          if kind == "segment_done" {
            rtf = event["rtf"] as? Double ?? 0
            duration = take.duration
          }
          bufferedTake = take
          for sentence in gate.apply(event) {
            playback.enqueueSentence(sentence.pcm, row: sentence.row)
          }
          if kind == "cancelled" {
            playback.stop()
            finishSentenceSpeech()
            return
          }
          if kind == "done" { finished = true }
        }
      }
      guard speechGeneration == generation else { return }
      guard finished, take.receivedSeconds > 0 else {
        throw NSError(domain: "TTS", code: 2,
          userInfo: [NSLocalizedDescriptionKey: String(localized: "没有生成任何声音")])
      }
      audioPath = take.audioPath
      duration = take.duration
      if !take.audioPath.isEmpty { lastBufferedTake = take }
      preparingSpeech = false
      playback.finishSentences()
    } catch {
      guard speechGeneration == generation else { return }
      if !Self.isCancellation(error) { self.error = error.localizedDescription }
      playback.stop()
      finishSentenceSpeech()
    }
  }
  private func finishSentenceSpeech() {
    synthesizing = false
    preparingSpeech = false
    sentencePlaying = false
    waitingForSentence = false
  }
  /// Replays the last finished 高级试听 take from its file.
  func replayBufferedSpeech(volume: Double = 1) {
    guard !synthesizing, !conversing, let take = lastBufferedTake else { return }
    guard FileManager.default.fileExists(atPath: take.audioPath) else {
      lastBufferedTake = nil
      error = String(localized: "上一次生成的音频已经不在了，请重新朗读。")
      return
    }
    cancelRemotePlayback()
    let generation = UUID()
    speechGeneration = generation
    do { try playBufferedTake(take, volume: volume, generation: generation) } catch {
      self.error = error.localizedDescription
      playback.stop()
      finishSentenceSpeech()
    }
  }
  private func playBufferedTake(_ take: BufferedSpeechTake, volume: Double, generation: UUID) throws {
    segments = take.texts
    audioPath = take.audioPath
    duration = take.duration
    bufferedTake = take
    lastBufferedTake = take
    if !capturingDictation && !conversationMic { capture.park() }
    let plan = take.playbackPlan
    playback.onStart = nil
    playback.onWaiting = nil
    playback.onFinish = { [weak self] _ in
      guard let self, self.speechGeneration == generation else { return }
      self.finishSentenceSpeech()
    }
    playback.onSegment = { [weak self] position in
      guard let self, self.speechGeneration == generation, plan.rows.indices.contains(position) else { return }
      self.playingIndex = plan.rows[position]
      self.sentencePlaying = true
    }
    playback.volume = Float(volume)
    synthesizing = true
    preparingSpeech = false
    try playback.playFile(URL(fileURLWithPath: take.audioPath), segmentDurations: plan.durations)
  }
  func cancelSpeech() {
    cancelRemotePlayback()
    speechGeneration = UUID()
    playback.stop()
    if let ws = ttsSocket { Task { try? await engine.send(ws, ["type": "cancel"]) } }
    ttsSocket?.cancel(with: .goingAway, reason: nil)
    finishSentenceSpeech()
    ttsSocket = nil
  }
  func startConversation() async {
    guard !conversing, !synthesizing, !switchingSpeechModel, !trainingBreeze else { return }
    if !remotePlaybackID.isEmpty { cancelRemotePlayback() }
    let generation = UUID()
    conversationGeneration = generation
    guard !selectedVoice.isEmpty || designingVoice else {
      error = String(localized: "请先创建并选择一个音色。")
      return
    }
    do {
      let ws = try engine.socket("/v1/converse")
      conversationSocket = ws
      conversing = true
      conversationStage = String(localized: "正在准备对话")
      conversationAcceptAudio = false
      try await engine.send(
        ws, ["type": "start", "voice_id": selectedVoice, "reference_index": selectedReference,
             "breeze": breezeOptions.dictionary])
      while conversing {
        let message = try await ws.receive()
        guard conversationGeneration == generation else { return }
        switch message {
        case .data(let data):
          if conversationAcceptAudio {
            conversationStage = String(localized: "正在回应")
            try await playback.append(data)
          }
        case .string(let text):
          guard let data = text.data(using: .utf8),
            let event = try JSONSerialization.jsonObject(with: data) as? [String: Any]
          else { continue }
          switch event["type"] as? String {
          case "ready":
            conversationStage = String(localized: "等待输入")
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
            conversationStage = String(localized: "正在思考")
          case "user_partial": conversationStage = event["text"] as? String ?? String(localized: "正在聆听")
          case "error":
            throw NSError(
              domain: "Conversation", code: 1,
              userInfo: [NSLocalizedDescriptionKey: event["message"] as? String ?? String(localized: "对话失败")])
          case "segment": conversationAcceptAudio = true
          case "llm_delta":
            if conversation.last?.user != false {
              conversation.append(ChatLine(user: false, text: ""))
            }
            conversation[conversation.count - 1].text += event["delta"] as? String ?? ""
          case "turn_done":
            playback.finishStream()
            conversationStage = conversationMic ? String(localized: "正在聆听") : String(localized: "等待输入")
            await refresh()
          case "barge_in":
            conversationAcceptAudio = false
            playback.stop()
            conversationStage = String(localized: "已打断")
          default: break
          }
        @unknown default: break
        }
      }
    } catch {
      guard conversationGeneration == generation else { return }
      setConversationMicrophone(false)
      playback.stop()
      if !Self.isCancellation(error) { self.error = error.localizedDescription }
      conversing = false
      conversationStage = String(localized: "连接已结束")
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
    conversationStage = String(localized: "正在思考")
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
      if conversing && conversationStage == String(localized: "正在聆听") { conversationStage = String(localized: "等待输入") }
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
      error = String(localized: "请先在系统设置里授权麦克风，然后就可以语音对话。")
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
            self?.error = String(localized: "声音没能送出。请重新打开麦克风。")
          }
        }
        Task { @MainActor in self?.rms = level }
      }
      conversationMic = true
      if conversationStage == String(localized: "等待输入") { conversationStage = String(localized: "正在聆听") }
    } catch { self.error = error.localizedDescription }
  }
  func stopConversation() {
    conversationGeneration = UUID()
    setConversationMicrophone(false)
    interruptConversation()
    conversationSocket?.cancel(with: .normalClosure, reason: nil)
    conversationSocket = nil
    conversing = false
    conversationStage = String(localized: "准备就绪")
  }
  /// 听写识别模型: saves the choice in the engine's settings (so it survives a restart)
  /// and warms the new model, which replaces the old one in memory.
  func selectASRModel(_ id: String) async {
    guard !switchingASRModel, !recording, !conversing, engine.health?.active_asr != id,
      let model = engine.health?.models.first(where: { $0.id == id && $0.role == "asr" }),
      model.state != "missing", model.state != "error"
    else { return }
    switchingASRModel = true
    defer { switchingASRModel = false }
    await perform {
      _ = try await engine.raw("/v1/config", body: ["asr_model": id])
      await prepareRecognition()
      await refresh()
    }
  }
  func runModel(_ model: EngineModel, action: String) async {
    if model.role == "tts" && action == "load" {
      await selectTTSModel(model.id)
      return
    }
    if model.role == "asr" && action == "load" {
      await selectASRModel(model.id)
      return
    }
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
    panel.nameFieldStringValue = "Echo.wav"
    if panel.runModal() == .OK, let url = panel.url {
      do { try FileExport.copy(URL(fileURLWithPath: audioPath), to: url) } catch {
        self.error = error.localizedDescription
      }
    }
  }
}
