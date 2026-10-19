import XCTest
@testable import VoiceDock

final class EngineLifecycleTests:XCTestCase {
  @MainActor func testLateOldProcessExitCannotDisconnectReplacement() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("voicedock-engine-race-"+UUID().uuidString)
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
    XCTAssertEqual(client.state,"本地引擎已连接")
    client.stop()
    try await Task.sleep(for:.milliseconds(2300))
    if let process=client.process { owned.append(process) }
    XCTAssertNil(client.process,"Stop cannot be undone by an already sleeping recovery task")
  }

  @MainActor func testUnexpectedExitRecoversWithOneReplacement() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("voicedock-engine-recover-"+UUID().uuidString)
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
    XCTAssertEqual(client.state,"本地引擎已连接")
    try await Task.sleep(for:.milliseconds(250))
    XCTAssertTrue(client.process === replacement)
  }

  @MainActor func testExplicitStopCancelsAutomaticRecovery() async throws {
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("voicedock-engine-stop-"+UUID().uuidString)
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
      if client.state == "引擎意外退出" { break }
      try await Task.sleep(for:.milliseconds(20))
    }
    XCTAssertEqual(client.state,"引擎意外退出")
    client.stop()
    try await Task.sleep(for:.milliseconds(2300))
    if let process=client.process { owned.append(process) }
    XCTAssertNil(client.process)
    XCTAssertNil(client.health)
    XCTAssertEqual(client.port,0)
    XCTAssertEqual(client.state,"已停止")
  }
}
