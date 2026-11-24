import AVFoundation
import AppKit
import Carbon
import XCTest
@testable import VoiceDock

private final class HeldBackendFixture: HeldCaptureBackend, @unchecked Sendable {
  private let lock = NSLock()
  private let emitsTail: Bool
  private var onFrame: (@Sendable (Data, Double) -> Void)?
  private var active: HeldDictationSession?
  private var starts: [UUID] = []
  private var stops: [UUID] = []
  private var startFailures = 0
  private var routeFailures = 0
  var started: [UUID] { lock.lock(); defer { lock.unlock() }; return starts }
  var stopped: [UUID] { lock.lock(); defer { lock.unlock() }; return stops }
  init(emitsTail: Bool = true) { self.emitsTail = emitsTail }
  func failStart(times: Int) { lock.lock(); startFailures = times; lock.unlock() }
  func failRoute(times: Int = 1) { lock.lock(); routeFailures = times; lock.unlock() }
  func start(_ session: HeldDictationSession, frame: @escaping @Sendable (Data, Double) -> Void) throws {
    lock.lock(); defer { lock.unlock() }
    if routeFailures > 0 { routeFailures -= 1; throw NSError(domain: "VoiceDock.AudioGraph", code: 32) }
    if startFailures > 0 { startFailures -= 1; throw NSError(domain: NSOSStatusErrorDomain, code: 1) }
    starts.append(session.id); active = session; onFrame = frame
  }
  func emit(_ byte: UInt8, level: Double = 0.1) {
    lock.lock(); let frame = onFrame; lock.unlock()
    frame?(Data(repeating: byte, count: 640), level)
  }
  func stop() {
    lock.lock()
    let frame = onFrame
    if let active { stops.append(active.id) }
    active = nil; onFrame = nil
    lock.unlock()
    if emitsTail { frame?(Data(repeating: 255, count: 640), 0.1) } // Clipped/padded capture tail.
  }
  func waitForStarts(_ count: Int) -> Bool {
    for _ in 0..<1000 { if started.count >= count { return true }; usleep(1000) }
    return false
  }
}

final class HeldDictationRecorderTests: XCTestCase {
  func testSuccessfulStartWithoutCallbacksRebuildsGraphAndRestoresWaveAndPCM() async throws {
    let stalled = HeldBackendFixture(emitsTail: false)
    let healthy = HeldBackendFixture(emitsTail: false)
    let wave = WaveAudioSignal()
    let recorder = HeldDictationRecorder(frameTimeout: .milliseconds(180)) {
      stalled.started.isEmpty ? stalled : healthy
    }
    recorder.configure(enabled: true) { session, level in wave.record(session, rms: level) }
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    wave.begin(session)
    defer { recorder.discard(session) }
    XCTAssertTrue(stalled.waitForStarts(1))
    XCTAssertTrue(healthy.waitForStarts(1))
    XCTAssertEqual(stalled.stopped, [session.id])
    XCTAssertEqual(healthy.started, [session.id])
    XCTAssertEqual(session.captureHealth["pcm_stalls"], 1)
    XCTAssertEqual(session.captureHealth["restarts"], 1)
    XCTAssertEqual(wave.level, 0)
    healthy.emit(42)
    XCTAssertGreaterThan(wave.level, 0)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var result = Data()
    for await frame in session.audio.stream { result.append(frame) }
    XCTAssertEqual(result, Data(repeating: 42, count: 640))
    XCTAssertNil(session.failure)
  }

  func testStallAfterHealthyFramesPreservesTheOriginalUtterance() async throws {
    let backend = HeldBackendFixture(emitsTail: false)
    let recorder = HeldDictationRecorder(frameTimeout: .milliseconds(250), backend: { backend })
    recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.discard(session) }
    XCTAssertTrue(backend.waitForStarts(1))
    var framesBeforeStall = [Data]()
    for byte in UInt8(11)...UInt8(17) {
      backend.emit(byte)
      framesBeforeStall.append(Data(repeating: byte, count: 640))
      try await Task.sleep(for: .milliseconds(50))
    }
    XCTAssertEqual(backend.started, [session.id])
    XCTAssertTrue(backend.waitForStarts(2))
    backend.emit(18)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var frames = [Data]()
    for await frame in session.audio.stream { frames.append(frame) }
    XCTAssertEqual(frames, framesBeforeStall + [Data(repeating: 18, count: 640)])
    XCTAssertEqual(backend.started, [session.id, session.id])
    XCTAssertNil(session.failure)
  }

  func testWatchdogRetryIsBoundedAndNextHoldUsesAFreshBackend() async throws {
    let dead = HeldBackendFixture(emitsTail: false)
    let healthy = HeldBackendFixture(emitsTail: false)
    let recorder = HeldDictationRecorder(frameTimeout: .milliseconds(150)) {
      dead.started.count < 2 ? dead : healthy
    }
    recorder.configure(enabled: true)
    let first = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.discard(first) }
    for _ in 0..<200 where first.failure == nil { try await Task.sleep(for: .milliseconds(5)) }
    XCTAssertEqual(first.failure, "microphone_no_frames")
    XCTAssertEqual(first.captureHealth["pcm_stalls"], 2)
    XCTAssertEqual(first.captureHealth["restarts"], 1)
    XCTAssertTrue(healthy.started.isEmpty)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    for await _ in first.audio.stream { XCTFail("Silent backend returned PCM") }

    let next = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.discard(next) }
    XCTAssertTrue(healthy.waitForStarts(1))
    healthy.emit(19)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var frames = [Data]()
    for await frame in next.audio.stream { frames.append(frame) }
    XCTAssertEqual(frames, [Data(repeating: 19, count: 640)])
    XCTAssertNil(next.failure)
    XCTAssertEqual(next.captureHealth["restarts"], 0)
  }

  func testReleaseCancelsWatchdogEvenWithNoPCM() async throws {
    let backend = HeldBackendFixture(emitsTail: false)
    let recorder = HeldDictationRecorder(frameTimeout: .milliseconds(250), backend: { backend })
    recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.discard(session) }
    XCTAssertTrue(backend.waitForStarts(1))
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    for await _ in session.audio.stream { XCTFail("Silent backend returned PCM") }
    try await Task.sleep(for: .milliseconds(300))
    XCTAssertEqual(backend.started, [session.id])
    XCTAssertEqual(backend.stopped, [session.id])
    XCTAssertEqual(session.captureHealth["pcm_stalls"], 0)
    XCTAssertEqual(session.failure, "microphone_no_frames")
  }

  func testChangedHardwareAtStartRetriesFreshGraphAndKeepsThePhysicalHold() async throws {
    let backend = HeldBackendFixture(); backend.failRoute()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.complete(session) }
    XCTAssertTrue(backend.waitForStarts(1))
    for _ in 0..<100 where session.captureStarted == 0 { try await Task.sleep(for: .milliseconds(2)) }
    XCTAssertNil(session.failure)
    XCTAssertEqual(session.captureHealth["restarts"], 1)
    XCTAssertEqual(backend.started, [session.id])
    backend.emit(42)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var bytes = Data()
    for await data in session.audio.stream { bytes.append(data) }
    XCTAssertEqual(bytes.prefix(640), Data(repeating: 42, count: 640))
  }
  func testRepeatedHardwareStartFailureIsBoundedToOneRetry() async throws {
    let backend = HeldBackendFixture(); backend.failRoute(times: 3)
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    defer { recorder.complete(session) }
    for _ in 0..<100 where session.failure == nil { try await Task.sleep(for: .milliseconds(2)) }
    XCTAssertEqual(session.failure, "microphone_start_failed")
    XCTAssertEqual(session.captureHealth["restarts"], 1)
    recorder.release(at: ProcessInfo.processInfo.systemUptime)
  }
  func testAllZeroCaptureRestartsOnlyOnceAndKeepsSameHoldAndAudioOrder() async throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertTrue(backend.waitForStarts(1))
    for _ in 0..<25 { backend.emit(0, level: 0) }
    XCTAssertTrue(backend.waitForStarts(2))
    for _ in 0..<30 { backend.emit(0, level: 0) }
    backend.emit(7)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var frames = [Data]()
    for await frame in session.audio.stream { frames.append(frame) }
    XCTAssertEqual(backend.started, [session.id, session.id])
    XCTAssertEqual(session.captureHealth["restarts"], 1)
    XCTAssertEqual(frames.count, 58)
    XCTAssertEqual(frames[25], Data(repeating: 255, count: 640))
    XCTAssertEqual(frames[56], Data(repeating: 7, count: 640))
    XCTAssertNil(session.failure)
    recorder.complete(session); recorder.configure(enabled: false)
  }
  func testQuietButNonzeroCaptureNeverRestartsForLaterSilence() async throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertTrue(backend.waitForStarts(1))
    backend.emit(1, level: 0.00000001)
    for _ in 0..<60 { backend.emit(0, level: 0) }
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime)
    for await _ in session.audio.stream {}
    XCTAssertEqual(backend.started, [session.id])
    XCTAssertEqual(session.captureHealth["restarts"], 0)
    recorder.complete(session); recorder.configure(enabled: false)
  }
  func testRawCaptureHealthHandlesInterleavedBuffersWithoutRetainingAudio() throws {
    let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
    defer { session.finishPriorityActivity() }
    let format = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 2, interleaved: true))
    let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 512))
    buffer.frameLength = 512
    let raw = UnsafeMutableAudioBufferListPointer(buffer.mutableAudioBufferList)
    for channel in raw {
      channel.mData!.assumingMemoryBound(to: Float.self).initialize(repeating: 0.1,
        count: Int(channel.mDataByteSize) / MemoryLayout<Float>.size)
    }
    session.observedSource(buffer, device: 42)
    XCTAssertEqual(session.captureHealth["source_buffers"], 1)
    XCTAssertEqual(session.captureHealth["input_device_id"], 42)
    XCTAssertGreaterThan(session.captureHealth["source_peak_ppm"] ?? 0, 90000)
    session.release(at: ProcessInfo.processInfo.systemUptime)
    session.observedSource(buffer, device: 43)
    XCTAssertEqual(session.captureHealth["source_buffers"], 1)
  }
  func testRealtimeActivitySurvivesReleaseUntilQueuedTextCompletes() throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let first = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertTrue(first.realtimePriorityActive)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime)
    XCTAssertTrue(first.realtimePriorityActive)
    let next = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    recorder.complete(first)
    XCTAssertFalse(first.realtimePriorityActive)
    XCTAssertTrue(next.realtimePriorityActive)
    recorder.discard(next)
    XCTAssertFalse(next.realtimePriorityActive)
    recorder.complete(first) // Repeated completion must not end another hold.
    XCTAssertEqual(recorder.pendingCount, 0)
    recorder.configure(enabled: false)
  }

  @MainActor func testPhysicalCapturesSurviveBlockedMainActorAndDelayedConsumption() async throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend })
    recorder.configure(enabled: true)
    let hotkey = HotkeyService(recorder: recorder, secureInput: { false })
    var delivered: [HeldDictationSession] = []
    hotkey.onPress = { if let session = hotkey.eventSession { delivered.append(session) } }
    let done = DispatchSemaphore(value: 0)
    let workerResult = RecordingBuffer()
    DispatchQueue.global(qos: .userInitiated).async {
      let callback: CGEventTapCallBack = voiceDockPhysicalEventCallback
      let ref = Unmanaged.passUnretained(hotkey).toOpaque()
      let source = CGEventSource(stateID: .privateState)!
      source.userData = 0
      func event(_ down: Bool) {
        let event = CGEvent(keyboardEventSource: source, virtualKey: 63, keyDown: down)!
        event.type = .flagsChanged; event.flags = down ? .maskSecondaryFn : []
        _ = callback(OpaquePointer(bitPattern: 1)!, .flagsChanged, event, ref)
      }
      for index in 0..<12 {
        event(true)
        guard backend.waitForStarts(index + 1) else { done.signal(); return }
        backend.emit(UInt8(index))
        usleep(2000)
        event(false)
      }
      workerResult.append(Data([1])); done.signal()
    }
    // Model a synchronous AX call: the main queue cannot handle any press yet.
    XCTAssertEqual(done.wait(timeout: .now() + 5), .success)
    XCTAssertEqual(workerResult.take(), Data([1]))
    XCTAssertEqual(delivered.count, 0)
    for _ in 0..<100 where delivered.count < 12 { try await Task.sleep(for: .milliseconds(5)) }
    XCTAssertEqual(delivered.count, 12)
    XCTAssertEqual(Set(delivered.map(\.id)).count, 12)
    for (index, session) in delivered.enumerated() {
      var data = Data()
      for await frame in session.audio.stream { data.append(frame) }
      XCTAssertEqual(data, Data(repeating: UInt8(index), count: 640) + Data(repeating: 255, count: 640))
      XCTAssertFalse(session.window.isHeld)
      XCTAssertNil(session.failure)
      recorder.complete(session)
    }
    XCTAssertEqual(recorder.pendingCount, 0)
    XCTAssertEqual(backend.started, backend.stopped)
    recorder.configure(enabled: false)
    hotkey.onPress = nil
  }
  @MainActor func testRecorderCollectsBeforeMainActorCanPrepareAnyRecognition() async throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    // Keep this actor blocked until I/O has started and captured an audio frame.
    XCTAssertTrue(backend.waitForStarts(1))
    backend.emit(7)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var result = Data()
    for await frame in session.audio.stream { result.append(frame) }
    XCTAssertEqual(result, Data(repeating: 7, count: 640) + Data(repeating: 255, count: 640))
    recorder.complete(session); recorder.configure(enabled: false)
  }
  @MainActor func testSecureInputCannotStartTheMicrophoneFromPhysicalCallback() async throws {
    let backend = HeldBackendFixture()
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let hotkey = HotkeyService(recorder: recorder, secureInput: { true })
    await Task.detached {
      let source = CGEventSource(stateID: .privateState)!
      source.userData = 0
      let event = CGEvent(keyboardEventSource: source, virtualKey: 63, keyDown: true)!
      event.type = .flagsChanged; event.flags = .maskSecondaryFn
      _ = voiceDockPhysicalEventCallback(OpaquePointer(bitPattern: 1)!, .flagsChanged,
        event, Unmanaged.passUnretained(hotkey).toOpaque())
    }.value
    XCTAssertEqual(recorder.pendingCount, 0)
    XCTAssertTrue(backend.started.isEmpty)
    recorder.configure(enabled: false)
  }
  func testOldCaptureWindowIsNotOverwrittenByTheNextPress() {
    let first = HeldDictationSession(at: 10)
    first.release(at: 10.5)
    let second = HeldDictationSession(at: 11)
    XCTAssertEqual(first.window.allowedSamples(start: 10, count: 100, sampleRate: 100), 0..<50)
    XCTAssertNil(first.window.allowedSamples(start: 11, count: 100, sampleRate: 100))
    XCTAssertTrue(second.window.isHeld)
  }
  func testFailureAndCancelledHoldDoNotPreventTheNextCapture() async throws {
    let backend = HeldBackendFixture(); backend.failStart(times: 2)
    let recorder = HeldDictationRecorder(backend: { backend }); recorder.configure(enabled: true)
    let failed = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    for _ in 0..<100 where failed.failure == nil { try await Task.sleep(for: .milliseconds(5)) }
    XCTAssertEqual(failed.failure, "microphone_start_failed")
    XCTAssertEqual(failed.captureHealth["restarts"], 1)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime, cancel: true)
    recorder.complete(failed)
    let cancelled = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertTrue(backend.waitForStarts(1)); backend.emit(1)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime, cancel: true)
    let next = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertTrue(backend.waitForStarts(2)); backend.emit(2)
    _ = recorder.release(at: ProcessInfo.processInfo.systemUptime)
    var result = Data()
    for await frame in next.audio.stream { result.append(frame) }
    XCTAssertEqual(result, Data(repeating: 2, count: 640) + Data(repeating: 255, count: 640))
    XCTAssertTrue(cancelled.isCancelled)
    XCTAssertFalse(next.isCancelled)
    recorder.complete(cancelled); recorder.complete(next); recorder.configure(enabled: false)
  }
  func testQueuePressureIsBoundedAndOneCompletedHoldRestoresCapacity() throws {
    let backend = HeldBackendFixture(); let recorder = HeldDictationRecorder(backend: { backend })
    recorder.configure(enabled: true)
    var holds: [HeldDictationSession] = []
    for _ in 0..<32 {
      let session = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
      _ = recorder.release(at: ProcessInfo.processInfo.systemUptime); holds.append(session)
    }
    XCTAssertNil(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    XCTAssertEqual(recorder.pendingCount, 32)
    recorder.complete(holds[0])
    let next = try XCTUnwrap(recorder.press(at: ProcessInfo.processInfo.systemUptime))
    recorder.discard(next)
    for hold in holds { recorder.complete(hold) }
    XCTAssertEqual(recorder.pendingCount, 0)
    recorder.configure(enabled: false)
  }
  @MainActor func testCancellingOneQueuedHoldKeepsOlderAndNewerReleasedHolds() {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: directory)); store.recording = true
    let sessions = (0..<3).map { index in
      let session = HeldDictationSession(at: Double(index + 1))
      session.release(at: Double(index + 1) + 0.1)
      session.audio.append(Data([UInt8(index)]), level: 0.1); session.audio.finish()
      store.queueHeldDictation(session, target: TextInsertion())
      return session
    }
    store.cancelHeldDictation(sessions[1])
    XCTAssertEqual(store.pendingDictationIDs, [sessions[0].id, sessions[2].id])
  }
  @MainActor func testActiveCancellationStillDrainsEveryPreviouslyReleasedHoldAfterFailure() async throws {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: directory))
    store.recording = true
    let sessions = (0..<3).map { index in
      let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
      session.release(at: ProcessInfo.processInfo.systemUptime)
      session.audio.append(Data(repeating: UInt8(index), count: 640), level: 0.1); session.audio.finish()
      store.queueHeldDictation(session, target: TextInsertion())
      return session
    }
    store.cancelDictation(onlyActive: true)
    XCTAssertEqual(store.pendingDictationIDs, sessions.map(\.id))
    for _ in 0..<200 where store.recording || store.pendingDictationCount > 0 { try await Task.sleep(for: .milliseconds(5)) }
    // No server is connected in this fixture: all three must be attempted and
    // separately reported, rather than losing the queue when one fails.
    let data = try Data(contentsOf: directory.appendingPathComponent("dictation-sessions.json"))
    let history = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [[String: Any]])
    XCTAssertEqual(history.compactMap { $0["capture_id"] as? String }, sessions.map { $0.id.uuidString })
    XCTAssertEqual(history.filter { $0["capture_id"] != nil }.compactMap { $0["audio_frames_20ms"] as? Int }, [1, 1, 1])
    XCTAssertEqual(store.pendingDictationCount, 0)
  }
}
