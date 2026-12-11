import XCTest
@testable import Echo

final class EngineLifecycleTests:XCTestCase {
  @MainActor func testCurrentPressureIsReplayedBeforeEachConnectionReturns() async throws {
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("echo-pressure-reconnect-"+UUID().uuidString)
    let client = EngineClient(); client.dataDirectory = temporary
    var pressure = DictationSystemPressure(); pressure.record(.warning)
    var connections = 0
    client.onConnected = { [weak client] in
      guard let client, let level = pressure.level else { return }
      _ = try? await client.raw("/v1/system/memory-pressure", body: ["level": level])
      connections += 1
    }
    defer { client.stop(); try? FileManager.default.removeItem(at: temporary) }
    for expected in 1...2 {
      await client.start()
      XCTAssertEqual(connections, expected)
      let health: Health = try await client.get("/v1/health")
      XCTAssertEqual(health.context_correction?.paused, true)
      client.stop()
    }
  }

  @MainActor func testLateOldProcessExitCannotDisconnectReplacement() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("echo-engine-race-"+UUID().uuidString)
    let client=EngineClient();client.dataDirectory=temporary
    var owned:[Process]=[]
    defer {
      client.stop()
      for process in owned where process.isRunning { process.terminate() }
      try? FileManager.default.removeItem(at:temporary)
    }
    await client.start()
    let old=try XCTUnwrap(client.process);owned.append(old)
    let delayedExit=try XCTUnwrap(old.terminationHandler)
    old.terminationHandler=nil
    client.stop()
    await client.start()
    let replacement=try XCTUnwrap(client.process);owned.append(replacement)
    let port=client.port
    // Deliver the actual old Process handler after its replacement is ready.
    delayedExit(old)
    try await Task.sleep(for:.milliseconds(150))
    XCTAssertTrue(client.process === replacement,"Late old exit cannot discard the new process")
    XCTAssertNotNil(client.health)
    XCTAssertEqual(client.port,port)
    XCTAssertEqual(client.state,"语音引擎已连接")
    client.stop()
    try await Task.sleep(for:.milliseconds(2300))
    if let process=client.process { owned.append(process) }
    XCTAssertNil(client.process,"Stop cannot be undone by an already sleeping recovery task")
  }

  @MainActor func testUnexpectedExitRecoversWithOneReplacement() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("echo-engine-recover-"+UUID().uuidString)
    let client=EngineClient();client.dataDirectory=temporary
    var owned:[Process]=[]
    defer {
      client.stop()
      for process in owned where process.isRunning { process.terminate() }
      try? FileManager.default.removeItem(at:temporary)
    }
    await client.start()
    let failed=try XCTUnwrap(client.process);owned.append(failed)
    failed.terminate()
    for _ in 0..<300 {
      if let current=client.process,current !== failed,client.health != nil { break }
      try await Task.sleep(for:.milliseconds(20))
    }
    let replacement=try XCTUnwrap(client.process);owned.append(replacement)
    XCTAssertFalse(replacement === failed)
    XCTAssertTrue(replacement.isRunning)
    XCTAssertEqual(client.state,"语音引擎已连接")
    try await Task.sleep(for:.milliseconds(250))
    XCTAssertTrue(client.process === replacement)
  }

  @MainActor func testExplicitStopCancelsAutomaticRecovery() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("echo-engine-stop-"+UUID().uuidString)
    let client=EngineClient();client.dataDirectory=temporary
    var owned:[Process]=[]
    defer {
      client.stop()
      for process in owned where process.isRunning { process.terminate() }
      try? FileManager.default.removeItem(at:temporary)
    }
    await client.start()
    let failed=try XCTUnwrap(client.process);owned.append(failed)
    failed.terminate()
    for _ in 0..<100 {
      if client.state == "语音引擎意外退出" { break }
      try await Task.sleep(for:.milliseconds(20))
    }
    XCTAssertEqual(client.state,"语音引擎意外退出")
    client.stop()
    try await Task.sleep(for:.milliseconds(2300))
    if let process=client.process { owned.append(process) }
    XCTAssertNil(client.process)
    XCTAssertNil(client.health)
    XCTAssertEqual(client.port,0)
    XCTAssertEqual(client.state,"已停止")
  }

  /// A fresh clone has no `Engine/.venv`: the state names the command instead of the
  /// system's "file doesn't exist".
  @MainActor func testSourceCheckoutWithoutEnvironmentNamesTheCommand() async {
    let empty = FileManager.default.temporaryDirectory.appendingPathComponent("echo-no-environment-" + UUID().uuidString)
    let client = EngineClient()
    client.root = empty
    client.dataDirectory = empty
    await client.start()
    XCTAssertNil(client.process)
    XCTAssertNil(client.health)
    XCTAssertEqual(client.state, EngineClient.missingEnvironmentMessage)
    XCTAssertTrue(client.state.contains("uv sync"))
    XCTAssertFalse(client.isStarting)
  }

  /// An interpreter that exits before printing its handshake (packages not installed yet)
  /// used to surface as "the data isn't in the correct format".
  @MainActor func testEngineThatExitsBeforeItsHandshakeIsNotReportedAsAFormatError() async throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("echo-broken-environment-" + UUID().uuidString)
    let bin = root.appendingPathComponent("Engine/.venv/bin")
    try FileManager.default.createDirectory(at: bin, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: root) }
    let python = bin.appendingPathComponent("python")
    try Data("#!/bin/sh\nexit 1\n".utf8).write(to: python)
    try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: python.path)
    let client = EngineClient()
    client.root = root
    client.dataDirectory = root.appendingPathComponent("data")
    await client.start()
    XCTAssertNil(client.process)
    XCTAssertEqual(client.state, EngineClient.missingEnvironmentMessage)
    XCTAssertFalse(client.isStarting)
  }
}
