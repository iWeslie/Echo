import AVFoundation
import XCTest
@testable import VoiceDock

final class SpeechPlaybackTests: XCTestCase {
  @MainActor func testStreamPlanReservesLeadBeforeAudioAndCannotMoveClockAfterStart() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    playback.volume = 0
    defer { playback.stop() }
    playback.beginStream()
    let sink = try playback.activeStreamSink()
    sink.reserveStartupBuffer(milliseconds: 1600)
    await sink.append(Data(repeating: 0, count: 3840), segment: 0)
    XCTAssertEqual(sink.snapshot().startupBufferMs, 1600)
    sink.reserveStartupBuffer(milliseconds: 2000)
    XCTAssertEqual(sink.snapshot().startupBufferMs, 1600,
      "A later event must not move audio which has already been scheduled")
    sink.stop()
    playback.beginStream()
    XCTAssertEqual(try playback.activeStreamSink().snapshot().startupBufferMs, 0,
      "A stream plan must not change another voice or the next request")
  }
  func testNewPressureRestoresBufferEvenAfterQuietRepliesAndUnknownReadings() {
    let budget = PCMStartupBuffer()
    for _ in 0..<8 { budget.observe(requiredMs: 0, durationMs: 9000) }
    XCTAssertEqual(budget.selected(pressure: 1), 400)
    XCTAssertEqual(budget.selected(pressure: 2), 800)
    budget.observe(requiredMs: 0, durationMs: 9000)
    XCTAssertEqual(budget.selected(pressure: nil), 800, "A failed read must not mean recovery")
    XCTAssertEqual(budget.selected(pressure: 4), 800)
    XCTAssertEqual(budget.selected(pressure: 7), 800)
    XCTAssertEqual(budget.selected(pressure: 1), 800, "Known recovery lowers the budget gradually")
    budget.observe(requiredMs: 0, durationMs: 9000)
    XCTAssertEqual(budget.selected(pressure: nil), 750)
  }
  func testStartupBudgetIsBoundedAndShortRepliesDoNotEraseMeasuredJitter() {
    let budget = PCMStartupBuffer()
    XCTAssertEqual(budget.value, 600)
    budget.observe(requiredMs: 1400, durationMs: 3000)
    XCTAssertEqual(budget.value, 800)
    budget.observe(requiredMs: 0, durationMs: 1000)
    XCTAssertEqual(budget.value, 800, "One short reply cannot establish a sustained supply rate")
    budget.observe(requiredMs: 0, durationMs: 9000)
    XCTAssertEqual(budget.value, 750, "Reduce gradually instead of oscillating on each reply")
    for _ in 0..<20 { budget.observe(requiredMs: 0, durationMs: 9000) }
    XCTAssertEqual(budget.value, 400)
    budget.observe(requiredMs: .infinity, durationMs: 9000)
    XCTAssertEqual(budget.value, 400)
  }

  @MainActor func testHostClockBufferAbsorbsAProducerStallWhileUIIsBlocked() async throws {
    let playback = AudioPlayback(startupBufferMs: 600)
    defer { playback.stop() }
    playback.beginStream()
    let sink = try playback.activeStreamSink()
    let producer = Task.detached(priority: .userInitiated) {
      await sink.append(Data(repeating: 0, count: 3840), segment: 0)
      // No data for 300ms after the first 80ms packet. Unbuffered playback
      // must run dry here; the render host-clock schedule should bridge it.
      try await Task.sleep(for: .milliseconds(300))
      for index in 1..<12 {
        await sink.append(Data(repeating: 0, count: 3840), segment: index / 4)
        try await Task.sleep(for: .milliseconds(20))
      }
      sink.finish()
    }
    usleep(2_000_000)
    let state = sink.snapshot()
    XCTAssertEqual(state.played, 12)
    XCTAssertEqual(state.samples, 12 * 1920)
    XCTAssertGreaterThan(state.maximumUnbufferedSupplyDeficitMs, 180)
    XCTAssertLessThan(state.maximumSupplyGapMs, 30)
    XCTAssertEqual(try XCTUnwrap(state.firstPlayedStartMs) - XCTUnwrap(state.firstScheduledMs),
      600, accuracy: 130)
    print("PCM_STARTUP_BUFFER " + String(decoding: try JSONEncoder().encode(state), as: UTF8.self))
    try await producer.value
  }

  @MainActor func testCancellingBeforeScheduledStartCannotFinishTheReplacement() async throws {
    let playback = AudioPlayback(startupBufferMs: 600)
    defer { playback.stop() }
    var finishes = 0
    playback.onFinish = { _ in finishes += 1 }
    playback.beginStream()
    let previous = try playback.activeStreamSink()
    await previous.append(Data(repeating: 0, count: 3840), segment: 0)
    previous.finish()
    playback.beginStream()
    try await Task.sleep(for: .milliseconds(200))
    XCTAssertEqual(finishes, 0)
    let current = try playback.activeStreamSink()
    await current.append(Data(repeating: 0, count: 3840), segment: 1)
    current.finish()
    for _ in 0..<75 where finishes == 0 { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertEqual(finishes, 1)
    XCTAssertEqual(current.snapshot().played, 1)
    XCTAssertEqual(previous.snapshot().played, 0)
  }

  @MainActor func testPressureSizedBufferBridgesSevenHundredMillisecondProducerPause() async throws {
    let budget = PCMStartupBuffer()
    let playback = AudioPlayback(startupBufferMs: budget.selected(pressure: 2))
    defer { playback.stop() }
    playback.beginStream()
    let sink = try playback.activeStreamSink()
    let producer = Task.detached(priority: .userInitiated) {
      await sink.append(Data(repeating: 0, count: 3840), segment: 0)
      try await Task.sleep(for: .milliseconds(700))
      for index in 1..<12 {
        await sink.append(Data(repeating: 0, count: 3840), segment: index / 4)
        try await Task.sleep(for: .milliseconds(10))
      }
      sink.finish()
    }
    usleep(2_000_000)
    try await producer.value
    let state = sink.snapshot()
    XCTAssertEqual(state.played, 12)
    XCTAssertEqual(state.samples, 23040)
    XCTAssertEqual(state.startupBufferMs, 800)
    XCTAssertGreaterThan(state.maximumUnbufferedSupplyDeficitMs, 600)
    XCTAssertLessThan(state.maximumSupplyGapMs, 30)
    XCTAssertEqual(try XCTUnwrap(state.firstPlayedStartMs) - XCTUnwrap(state.firstScheduledMs),
      800, accuracy: 130)
    print("PCM_PRESSURE_BUFFER " + String(decoding: try JSONEncoder().encode(state), as: UTF8.self))
  }

  func testPCMBufferSlotStopWakesAWaitingProducerWithoutSemaphoreDisposal() async throws {
    let slots = PCMBufferSlots(capacity: 1)
    let occupied = await slots.acquire()
    XCTAssertTrue(occupied)
    let waiting = Task.detached { await slots.acquire() }
    for _ in 0..<100 where slots.waitingCount == 0 {
      try await Task.sleep(for: .milliseconds(2))
    }
    XCTAssertEqual(slots.waitingCount, 1)
    slots.stop()
    let resumed = await waiting.value
    XCTAssertFalse(resumed, "Stopping playback must wake and reject queued PCM producers")
    let afterStop = await slots.acquire()
    XCTAssertFalse(afterStop)
  }

  func testPCMBufferSlotHandoffPreservesBackpressureCapacity() async throws {
    let slots = PCMBufferSlots(capacity: 1)
    let occupied = await slots.acquire()
    XCTAssertTrue(occupied)
    let waiting = Task.detached { await slots.acquire() }
    for _ in 0..<100 where slots.waitingCount == 0 {
      try await Task.sleep(for: .milliseconds(2))
    }
    XCTAssertEqual(slots.waitingCount, 1)
    slots.release()
    let resumed = await waiting.value
    XCTAssertTrue(resumed, "A completed buffer must hand its slot directly to the waiting producer")
    let secondWait = Task.detached { await slots.acquire() }
    for _ in 0..<100 where slots.waitingCount == 0 {
      try await Task.sleep(for: .milliseconds(2))
    }
    XCTAssertEqual(slots.waitingCount, 1)
    slots.stop()
    let secondResumed = await secondWait.value
    XCTAssertFalse(secondResumed)
  }

  @MainActor func testPCMContinuesSchedulingAndPlayingWhileUIActorIsBlocked() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var finished = false
    playback.onFinish = { _ in finished = true }
    playback.beginStream()
    let sink = try playback.activeStreamSink()
    let start = ProcessInfo.processInfo.systemUptime * 1000
    let producer = Task.detached(priority: .userInitiated) {
      // Real 80ms buffers arrive while the UI cannot service any task. They
      // must start and finish on the device before the UI actor is released.
      for index in 0..<12 {
        await sink.append(Data(repeating: 0, count: 3840), segment: index / 4)
        try await Task.sleep(for: .milliseconds(45))
      }
      sink.finish()
    }
    usleep(1_300_000)
    let resumed = ProcessInfo.processInfo.systemUptime * 1000
    let state = sink.snapshot()
    XCTAssertEqual(state.scheduled, 12)
    XCTAssertEqual(state.played, 12, "The audio device must drain while UI callbacks are still blocked")
    XCTAssertLessThan(try XCTUnwrap(state.firstScheduledMs) - start, 150)
    XCTAssertLessThan(try XCTUnwrap(state.lastPlayedMs), resumed)
    XCTAssertLessThan(state.maximumDispatchMs, 100)
    print("PCM_UI_STALL " + String(decoding: try JSONEncoder().encode(state), as: UTF8.self))
    try await producer.value
    for _ in 0..<30 where !finished { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(finished)
  }

  @MainActor func testStreamingPCMQueueIsBoundedAndAppliesBackpressureWithoutDroppingAudio() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var finished = false
    playback.onFinish = { _ in finished = true }
    playback.beginStream()
    let sink = try playback.activeStreamSink()
    let producer = Task.detached(priority: .userInitiated) {
      for index in 0..<32 {
        await sink.append(Data(repeating: 0, count: 3840), segment: index / 4)
      }
      sink.finish()
    }
    try await Task.sleep(for: .milliseconds(120))
    let queued = sink.snapshot()
    XCTAssertLessThan(queued.scheduled, 32, "The receiver must pause when the bounded playback queue fills")
    XCTAssertLessThanOrEqual(queued.maximumOutstandingBuffers, 24)
    await producer.value
    for _ in 0..<180 where !finished { try await Task.sleep(for: .milliseconds(20)) }
    let drained = sink.snapshot()
    XCTAssertEqual(drained.scheduled, 32)
    XCTAssertEqual(drained.played, 32, "Backpressure must preserve every PCM buffer")
    XCTAssertLessThanOrEqual(drained.maximumOutstandingBuffers, 24)
    XCTAssertTrue(finished)
  }

  @MainActor func testCancelledBackgroundSinkCannotScheduleIntoReplacementStream() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    playback.beginStream()
    let old = try playback.activeStreamSink()
    await old.append(Data(repeating: 0, count: 3840), segment: 0)
    playback.beginStream()
    let current = try playback.activeStreamSink()
    let before = old.snapshot().scheduled
    await old.append(Data(repeating: 0, count: 3840), segment: 0)
    old.finish()
    await current.append(Data(repeating: 0, count: 3840), segment: 1)
    current.finish()
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertEqual(old.snapshot().scheduled, before)
    XCTAssertEqual(current.snapshot().scheduled, 1)
    XCTAssertEqual(current.snapshot().played, 1)
  }

  @MainActor func testFocusPreparationCannotStrandQueuedSpeechOnSharedGraph() async throws {
    let store = AppState()
    defer { store.playback.stop(); store.capture.stop() }
    store.synthesizing = true
    var finished = false
    store.playback.onFinish = { _ in finished = true }
    store.playback.beginStream()
    let sink = try store.playback.activeStreamSink()
    try await store.playback.append(Data(repeating: 0, count: 24000))
    store.playback.finishStream()
    XCTAssertTrue(store.capture.engine.isRunning)
    // This is also called when the user returns to the app during playback.
    store.prepareMicrophone()
    XCTAssertTrue(store.capture.engine.isRunning)
    // The pressure-aware startup margin can be 800ms; 500ms of PCM cannot
    // finish inside the old fixed 1.2s deadline. Keep a bounded receipt margin
    // after the actual scheduled startup and complete audio duration.
    let budget = max(1.2, sink.snapshot().startupBufferMs / 1000 + 0.5 + 0.5)
    let deadline = ProcessInfo.processInfo.systemUptime + budget
    while !finished && ProcessInfo.processInfo.systemUptime < deadline {
      try await Task.sleep(for: .milliseconds(20))
    }
    XCTAssertTrue(finished, "Focus preparation must leave queued buffers playing")
    XCTAssertEqual(sink.snapshot().played, sink.snapshot().scheduled)
  }
  @MainActor func testSpeechPriorityCoversPreparationAndEndsOnEmptyFinishOrCancel() {
    let playback = AudioPlayback(startupBufferMs: 0)
    playback.beginStream()
    XCTAssertTrue(playback.realtimePriorityActive)
    playback.finishStream()
    XCTAssertFalse(playback.realtimePriorityActive)
    playback.beginStream()
    XCTAssertTrue(playback.realtimePriorityActive)
    playback.stop()
    XCTAssertFalse(playback.realtimePriorityActive)
  }
  @MainActor func testStreamingStartsBeforeFinalMessageAndFinishesAfterLastPacket() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var started = false, finished = false
    var segments: [Int] = []
    playback.onStart = { _ in started = true }
    playback.onFinish = { _ in finished = true }
    playback.onSegment = { segments.append($0) }
    playback.beginStream()
    playback.segment = 0
    try await playback.append(Data(repeating: 0, count: 3840)) // 80ms, no file required
    for _ in 0..<30 where !started { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(started, "Streaming must play without an end event or complete WAV")
    XCTAssertFalse(finished)
    playback.segment = 1
    try await playback.append(Data(repeating: 0, count: 960)) // short 20ms tail
    playback.finishStream()
    for _ in 0..<30 where !finished { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertTrue(finished)
    XCTAssertEqual(segments, [0, 1])
  }

  @MainActor func testCancelledStreamCannotFinishTheNextStream() async throws {
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var finishes = 0
    playback.onFinish = { _ in finishes += 1 }
    playback.beginStream()
    try await playback.append(Data(repeating: 0, count: 3840))
    playback.finishStream()
    playback.beginStream()
    try await Task.sleep(for: .milliseconds(200))
    XCTAssertEqual(finishes, 0)
    try await playback.append(Data(repeating: 0, count: 3840))
    playback.finishStream()
    for _ in 0..<30 where finishes == 0 { try await Task.sleep(for: .milliseconds(20)) }
    XCTAssertEqual(finishes, 1)
  }
  private func fixture(seconds: Double = 1, rate: Double = 24000) throws -> URL {
    let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
    let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(seconds * rate))!
    buffer.frameLength = buffer.frameCapacity
    for i in 0..<Int(buffer.frameLength) { buffer.floatChannelData![0][i] = 0 }
    let file = try AVAudioFile(forWriting: path, settings: format.settings)
    try file.write(from: buffer)
    return path
  }
  @MainActor func testCompletedSpeechFilePlaysAtItsActualDurationAcrossSegments() async throws {
    let path = try fixture()
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var began: Double?, ended: Double?, segments: [Int] = []
    playback.onStart = { began = $0 }
    playback.onFinish = { ended = $0 }
    playback.onSegment = { segments.append($0) }
    try playback.playFile(path, segmentDurations: [0.3, 0.3, 0.4])
    for _ in 0..<60 where ended == nil { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(try XCTUnwrap(ended) - XCTUnwrap(began), 1000, accuracy: 150)
    XCTAssertEqual(segments, [0, 1, 2])
  }
  @MainActor func testFilePlaybackCancelsAndReplaysWithoutStaleCallbacks() async throws {
    let path = try fixture(seconds: 0.2)
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    var finishes = 0
    playback.onFinish = { _ in finishes += 1 }
    try playback.playFile(path, segmentDurations: [])
    playback.stop()
    try await Task.sleep(for: .milliseconds(250))
    XCTAssertEqual(finishes, 0)
    try playback.playFile(path, segmentDurations: [0.1])
    for _ in 0..<40 where finishes == 0 { try await Task.sleep(for: .milliseconds(50)) }
    XCTAssertEqual(finishes, 1)
  }
  @MainActor func testWrongFormatFileFailsBeforeSchedulingAudio() throws {
    let path = try fixture(rate: 16000)
    defer { try? FileManager.default.removeItem(at: path) }
    let playback = AudioPlayback(startupBufferMs: 0)
    defer { playback.stop() }
    XCTAssertThrowsError(try playback.playFile(path, segmentDurations: [1]))
  }
}
