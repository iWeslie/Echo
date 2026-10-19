import AVFoundation
import XCTest

@testable import VoiceDock

final class MacPlaybackTests: XCTestCase {
  @MainActor func testReleasedQueueUsesRealASRInOrderAndSkipsOnlyCancelledHold() async throws {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    try XCTSkipUnless(FileManager.default.fileExists(atPath: root.appendingPathComponent("outputs/qa/run-held-queue-acceptance").path))
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: temporary, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let data = temporary.appendingPathComponent("data")
    try FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
    try FileManager.default.createSymbolicLink(at: data.appendingPathComponent("models"),
      withDestinationURL: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/VoiceDock/models"))
    let diagnostics = temporary.appendingPathComponent("diagnostics")
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: diagnostics))
    store.engine.dataDirectory = data
    store.hotkey.physicalRecordingEnabled = false
    store.hotkey.onPress = nil; store.hotkey.onDown = nil; store.hotkey.onUp = nil; store.hotkey.onCancel = nil
    await store.boot()
    defer { store.relayTask?.cancel(); store.engine.stop() }
    XCTAssertGreaterThan(store.engine.port, 0)
    let file = try AVAudioFile(forReading: root.appendingPathComponent("outputs/qa/reference16.wav"))
    let captured = RecordingBuffer()
    let converter = try AudioConverterBox(input: file.processingFormat) { pcm, _ in captured.append(pcm) }
    while file.framePosition < file.length {
      let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 16000)!
      try file.read(into: buffer)
      converter.process(buffer)
    }
    converter.finish()
    let pcm = captured.take()
    XCTAssertGreaterThan(pcm.count, 32000)
    var sessions: [HeldDictationSession] = []
    for _ in 0..<4 {
      let session = HeldDictationSession(at: ProcessInfo.processInfo.systemUptime)
      session.didStart(at: session.began)
      for offset in stride(from: 0, to: pcm.count, by: 640) {
        XCTAssertTrue(session.audio.append(Data(pcm[offset..<min(offset + 640, pcm.count)]), level: 0.1))
      }
      session.release(at: ProcessInfo.processInfo.systemUptime); session.audio.finish()
      store.queueHeldDictation(session, target: TextInsertion(), insert: false)
      sessions.append(session)
    }
    store.cancelHeldDictation(sessions[1])
    let expected = [sessions[0], sessions[2], sessions[3]].map { $0.id.uuidString }
    await store.resumeQueuedDictation()
    for _ in 0..<1200 where store.recording || store.pendingDictationCount > 0 {
      try await Task.sleep(for: .milliseconds(100))
    }
    XCTAssertFalse(store.recording); XCTAssertEqual(store.pendingDictationCount, 0)
    let bytes = try Data(contentsOf: diagnostics.appendingPathComponent("dictation-sessions.json"))
    let states = try XCTUnwrap(JSONSerialization.jsonObject(with: bytes) as? [[String: Any]])
    XCTAssertEqual(states.compactMap { $0["capture_id"] as? String }, expected)
    XCTAssertEqual(states.compactMap { $0["stage"] as? String }, ["finished", "finished", "finished"])
    XCTAssertTrue(states.allSatisfy { ($0["recognized_characters"] as? Int ?? 0) > 20 })
    XCTAssertTrue(states.allSatisfy { ($0["insertion"] as? String) == "preview_only" })
    let history: [HistoryEntry] = try await store.engine.get("/v1/history")
    XCTAssertEqual(history.count, 3)
    let report: [String: Any] = ["fixture_audio": true, "microphone_test": false,
      "external_editor_test": false, "original_holds": 4, "cancelled_holds": 1,
      "recognized_holds": history.count, "fifo_verified": states.compactMap { $0["capture_id"] as? String } == expected,
      "numeric_sessions": states]
    try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("outputs/qa/held-queue-real-asr.json"))
  }
  @MainActor func testRealSDKPlaysThroughNativeAudioEngine() async throws {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    try XCTSkipUnless(
      FileManager.default.fileExists(
        atPath: root.appendingPathComponent("outputs/qa/run-native-audio-acceptance").path),
      "Opt-in real local model and speaker acceptance")
    let store = AppState()
    // This playback fixture must never respond to the user's physical Fn key
    // while the installed application is running alongside it.
    store.hotkey.physicalRecordingEnabled = false
    store.hotkey.onPress = nil
    store.hotkey.onDown = nil
    store.hotkey.onUp = nil
    store.hotkey.onCancel = nil
    await store.boot()
    defer {
      store.relayTask?.cancel()
      store.playback.stop()
      store.engine.stop()
    }
    for _ in 0..<100 where store.playbackRelay == nil {
      try await Task.sleep(for: .milliseconds(50))
    }
    XCTAssertNotNil(store.playbackRelay)
    let voice = try XCTUnwrap(store.voices.first { $0.name.contains("系统参考") })
    let token = UUID().uuidString + UUID().uuidString
    let settings = try await store.engine.raw(
      "/v1/robot/config", body: ["enabled": true, "host": "127.0.0.1", "port": 0, "token": token])
    let port = try XCTUnwrap(settings["port"] as? Int)
    let process = Process()
    process.executableURL = store.engine.root.appendingPathComponent("engine/.venv/bin/python")
    process.arguments = [
      store.engine.root.appendingPathComponent("tools/native_mac_client.py").path
    ]
    let input = Pipe()
    let output = Pipe()
    process.standardInput = input
    process.standardOutput = output
    process.standardError = FileHandle.standardError
    try process.run()
    try input.fileHandleForWriting.write(
      contentsOf: JSONSerialization.data(withJSONObject: [
        "base": "http://127.0.0.1:\(port)", "token": token, "voice": voice.id,
      ]))
    try input.fileHandleForWriting.close()
    let data = await Task.detached { output.fileHandleForReading.readDataToEndOfFile() }.value
    process.waitUntilExit()
    XCTAssertEqual(process.terminationStatus, 0)
    let callbacks = Array(store.relayPlaybackTimes.values)
    XCTAssertEqual(callbacks.count, 6)
    for callback in callbacks {
      XCTAssertGreaterThan(
        try XCTUnwrap(callback["playback_finished"]), try XCTUnwrap(callback["playback_started"]))
    }
    await store.refresh()
    let metrics = Array(store.metrics.prefix(4))
    XCTAssertTrue(
      metrics.allSatisfy {
        $0.playback_started != nil && $0.playback_finished != nil && $0.audible_response_ms != nil
      })
    let report: [String: Any] = [
      "sdk": try JSONSerialization.jsonObject(with: data), "native_playback_callbacks": callbacks,
      "conversation_metrics": try JSONSerialization.jsonObject(with: JSONEncoder().encode(metrics)),
      "memory_history": try await store.engine.raw("/v1/system/memory",method: "GET"),
    ]
    try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
      .write(to: store.engine.root.appendingPathComponent("outputs/qa/native-robot-playback.json"))
    _ = try await store.engine.raw("/v1/robot/config", body: ["enabled": false])
  }
}
