import XCTest
@testable import VoiceDock

final class BreezeSettingsTests: XCTestCase {
  func testBreezeControlsRoundTripWithoutLosingVoiceModeOrSampling() throws {
    var options = BreezeOptions()
    options.mode = "design"
    options.emotion = "happy"
    options.voice_description = "自然的中文声音"
    options.cfg_scale = 3.5
    options.chunk_ms = 320
    options.use_adapter = false
    let payload = try JSONSerialization.data(withJSONObject: options.dictionary)
    XCTAssertEqual(try JSONDecoder().decode(BreezeOptions.self, from: payload), options)
    XCTAssertEqual(options.dictionary["mode"] as? String, "design")
    XCTAssertEqual(options.dictionary["seed"] as? Int, 42)
    XCTAssertEqual(options.dictionary["use_adapter"] as? Bool, false)
  }

  /// The panel's filler chips and the generated grid review share Resources/BreezeFillers.json.
  func testFillerListShipsWithEveryEmotionGroupAndSoundActions() throws {
    let groups = BreezeExpression.allFillerGroups
    XCTAssertGreaterThanOrEqual(groups.count, 12)
    XCTAssertEqual(Set(groups.map(\.id)).count, groups.count)
    let presets = Set(BreezeExpression.emotions.map(\.id))
    for group in groups {
      XCTAssertTrue(presets.contains(group.emotion), group.id)
      XCTAssertFalse(group.chips.isEmpty, group.id)
      XCTAssertGreaterThanOrEqual(group.lines.count, 4, group.id)
      XCTAssertTrue(group.emotion != "custom" || !group.instruction.isEmpty, group.id)
      for line in group.lines { XCTAssertLessThanOrEqual(line.text.count, 14, line.text) }
    }
    XCTAssertTrue(BreezeExpression.events.contains("[笑]"))
    XCTAssertFalse(BreezeExpression.fillerGroups.contains { $0.id == "events" })
  }

  /// weslie2's Qwen fine-tune only exists on tts-quality; 试听 must not land on another model.
  func testQwenFineTunePinsTheModelUnlessDisabled() throws {
    func voice(_ tune: String) throws -> Voice {
      let json = """
        {"id":"v","name":"v","mode":"m","references":[],"source":{"type":"import","project_id":null,"third_party_media":true},
         "usage_ack":true,"eval":null\(tune)}
        """
      return try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    }
    XCTAssertEqual(try voice(#","fine_tune":{"enabled":true,"base_model":"tts-quality","sha256":"x"}"#).requiredQwenModel, "tts-quality")
    XCTAssertNil(try voice(#","fine_tune":{"enabled":false,"base_model":"tts-quality"}"#).requiredQwenModel)
    XCTAssertNil(try voice("").requiredQwenModel)
  }

  /// A cleaned copy of a reference shows its label; old records without one keep the tone name.
  func testReferenceLabelsNameCleanedCopies() throws {
    let json = """
      {"id":"v","name":"v","mode":"m","source":{"type":"import","project_id":null,"third_party_media":true},
       "usage_ack":true,"eval":null,"references":[
        {"audio":"ref/calm.wav","text":"t","emotion":"calm","duration_s":7.2},
        {"audio":"ref/new.wav","text":"t","emotion":"calm","duration_s":7.2,"label":"新版 · 去噪（2026-11-03）",
         "derived_from":{"audio":"ref/calm.wav","sha256":"x","method":"m","span_s":[1.25,2.55]}},
        {"audio":"ref/blank.wav","text":"t","emotion":"happy","duration_s":3,"label":"  "}]}
      """
    let voice = try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    XCTAssertEqual(voice.references.map(referenceName), ["平静", "新版 · 去噪（2026-11-03）", "开心"])
    XCTAssertNil(referenceProvenance(voice.references[0]))
    let joined = try JSONDecoder().decode(Voice.Reference.self, from: Data("""
      {"audio":"ref/r.wav","text":"t","emotion":"calm","duration_s":7.5,"label":"新参考 · 两句（2026-11-03）",
       "sources":{"clips":[{"file":"s0003.wav","text":"a"},{"file":"s0004.wav","text":"b"}],"method":"m","sha256":"x",
                  "created_at":"2026-11-03T13:05:00+00:00"}}
      """.utf8))
    XCTAssertEqual(referenceProvenance(joined), "由 2 段确认原声合成：s0003、s0004 · 2026-11-03")
  }

  /// A Breeze fine-tune switched off after the reference changed is not offered.
  func testDisabledBreezeFineTuneIsNotActive() throws {
    func voice(_ tune: String) throws -> Voice {
      let json = """
        {"id":"v","name":"v","mode":"m","references":[],"source":{"type":"import","project_id":null,"third_party_media":true},
         "usage_ack":true,"eval":null\(tune)}
        """
      return try JSONDecoder().decode(Voice.self, from: Data(json.utf8))
    }
    let tune = #""status":"preview","training_clips":43,"validation_clips":3,"reviewed_seconds":120"#
    XCTAssertNotNil(try voice(#","breeze_fine_tune":{"# + tune + "}").activeBreezeFineTune)
    let off = try voice(#","breeze_fine_tune":{"# + tune + #","enabled":false},"fine_tune":{"enabled":false,"base_model":"tts-quality"}"#)
    XCTAssertNil(off.activeBreezeFineTune)
    XCTAssertTrue(off.fineTunesNeedRetraining)
    XCTAssertFalse(try voice("").fineTunesNeedRetraining)
  }

  /// Switching into 高级试听 (or cancelling a view .task mid-load) must never pop up
  /// Swift.CancellationError and must finish loading Breeze.
  @MainActor func testCancelledSpeechFamilySwitchDoesNotSurfaceCancellationErrorAndLandsOnBreeze() async throws {
    XCTAssertTrue(AppState.isCancellation(CancellationError()))
    XCTAssertTrue(AppState.isCancellation(URLError(.cancelled)))
    XCTAssertTrue(AppState.isCancellation(NSError(domain: "Swift.CancellationError", code: 1)))
    XCTAssertFalse(AppState.isCancellation(URLError(.cannotConnectToHost)))

    let server = Process()
    let stdout = Pipe()
    server.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    server.standardOutput = stdout
    server.arguments = [
      "-u", "-c",
      """
      import json, sys
      from http.server import BaseHTTPRequestHandler, HTTPServer
      state = {"active_tts": "tts-quality", "jobs": {}}
      class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def _send(self, obj):
          raw = json.dumps(obj).encode()
          self.send_response(200)
          self.send_header("Content-Type", "application/json")
          self.send_header("Content-Length", str(len(raw)))
          self.end_headers()
          self.wfile.write(raw)
        def do_GET(self):
          if self.path == "/v1/health":
            models = [
              {"id": mid, "name": mid, "role": "tts", "repo": "r", "size_gb": 1.0,
               "state": "loaded" if state["active_tts"] == mid else "installed"}
              for mid in ("tts-standard", "tts-quality", "tts-breeze")
            ]
            self._send({"status": "ok", "version": "0.1.0", "models": models,
                        "active_tts": state["active_tts"], "memory_mb": 512, "data_root": "/tmp"})
          elif self.path == "/v1/config":
            self._send({"tts_model": state["active_tts"], "breeze": {}})
          elif self.path.startswith("/v1/jobs/"):
            jid = self.path.rsplit("/", 1)[-1]
            polls = state["jobs"].get(jid, 0) + 1
            state["jobs"][jid] = polls
            self._send({"id": jid, "state": "done" if polls >= 1 else "running",
                        "progress": 1.0, "message": "已完成"})
          else:
            self._send([])
        def do_POST(self):
          length = int(self.headers.get("Content-Length", "0"))
          body = json.loads(self.rfile.read(length) or b"{}")
          if self.path == "/v1/config":
            if "tts_model" in body: state["active_tts"] = body["tts_model"]
            self._send({"tts_model": state["active_tts"]})
          elif self.path.startswith("/v1/models/") and self.path.endswith("/load"):
            mid = self.path.split("/")[3]
            state["active_tts"] = mid
            jid = f"job-{mid}-{len(state['jobs'])}"
            state["jobs"][jid] = 0
            self._send({"id": jid, "state": "running", "progress": 0.2, "message": "正在加载"})
          else:
            self._send({})
      httpd = HTTPServer(("127.0.0.1", 0), Handler)
      print(httpd.server_port, flush=True)
      httpd.serve_forever()
      """,
    ]
    try server.run()
    defer { server.terminate() }
    let portLine = try XCTUnwrap(
      String(data: stdout.fileHandleForReading.availableData, encoding: .utf8)?
        .components(separatedBy: .newlines).first)
    let port = try XCTUnwrap(Int(portLine))

    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: directory))
    store.engine.port = port
    store.engine.token = "test"
    store.selectedTTSModel = AppState.breezeTTSModel
    await store.refresh()
    XCTAssertEqual(store.selectedTTSModel, "tts-quality")

    store.selectedTTSModel = AppState.breezeTTSModel
    let playgroundTask = Task { await store.ensureSpeechFamily(breeze: false) }
    try await Task.sleep(for: .milliseconds(80))
    playgroundTask.cancel()

    let firstBreezeTask = Task { await store.ensureSpeechFamily(breeze: true) }
    try await Task.sleep(for: .milliseconds(80))
    firstBreezeTask.cancel()

    await store.ensureSpeechFamily(breeze: true)
    XCTAssertNil(store.error)
    XCTAssertFalse(store.switchingSpeechModel)
    XCTAssertEqual(store.selectedTTSModel, AppState.breezeTTSModel)
  }
}
