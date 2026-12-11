import AppKit
import Foundation
import Security

@MainActor final class EngineClient: ObservableObject {
  static let startingState = String(localized: "正在启动")
  @Published var state = EngineClient.startingState
  var isStarting: Bool { state == Self.startingState }
  /// Shown when the app runs from source and `Engine/.venv` is missing or incomplete.
  static let missingEnvironmentMessage = String(localized: "语音引擎没有启动：它的运行环境还没有装好。请在仓库的 Engine 文件夹里运行 uv sync --python 3.12 --extra studio --frozen，然后重新连接语音引擎。")
  @Published var health: Health?
  var onDebugEvent: ((String, [String: Int]) -> Void)?
  var onConnected: (() async -> Void)?
  var port = 0
  var token = ""
  private(set) var process: Process?
  private var intentionalStop = false
  private var restarts = 0
  private var generation:UInt64 = 0
  private var recovery:Task<Void,Never>?
  /// The process whose first line `start` is still waiting for. If it exits before that
  /// line, `start` reports why; the exit handler must not call it an unexpected exit and retry.
  private var awaitingHandshake: Process?
  var dataDirectory: URL?
  var root: URL
  init() {
    root = AppPaths.developmentRoot ?? URL(fileURLWithPath: Bundle.main.resourcePath ?? ".")
  }
  func start(recovering:Bool=false) async {
    if process?.isRunning == true { return }
    recovery?.cancel();recovery=nil
    generation &+= 1
    let attempt=generation
    if !recovering { restarts=0 }
    intentionalStop = false
    // A retry is "starting" again, not still the last failure's message.
    state = Self.startingState
    onDebugEvent?(recovering ? "engine_restarting" : "engine_starting", ["restart_attempt": restarts])
    let p = Process()
    // Phrase/hold scopes boost actual live speech; background work retains a
    // lower service class than the Siri drawing and audio delivery threads.
    p.qualityOfService = .userInitiated
    let stdout = Pipe()
    let stderr = Pipe()
    let bundled = Bundle.main.url(forResource: "Runtime", withExtension: nil)
    if let bundled {
      p.executableURL = bundled.appendingPathComponent("bin/python3.12")
      p.currentDirectoryURL = Bundle.main.resourceURL?.appendingPathComponent("Engine")
    } else {
      p.executableURL = root.appendingPathComponent("Engine/.venv/bin/python")
      p.currentDirectoryURL = root.appendingPathComponent("Engine")
    }
    var env = ProcessInfo.processInfo.environment
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["ECHO_PARENT_PID"] = String(ProcessInfo.processInfo.processIdentifier)
    // The engine words its own messages in the language of the interface.
    env["ECHO_LANGUAGE"] = InterfaceLanguage.current
    if let dataDirectory { env["ECHO_DATA"] = dataDirectory.path }
    env["PATH"] = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    if let resources = Bundle.main.resourceURL, bundled != nil {
      env["PYTHONPATH"] =
        resources.appendingPathComponent("PythonPackages").path + ":"
        + resources.appendingPathComponent("Engine").path
      env["PATH"] = resources.appendingPathComponent("Bin").path + ":" + (env["PATH"] ?? "")
      env["ECHO_OPUS"] = resources.appendingPathComponent("Libraries/libopus.0.dylib").path
    }
    // The app and the engine must agree on one data root, packaged or not.
    if env["ECHO_DATA"] == nil {
      env["ECHO_DATA"] = AppPaths.dataDirectory.path
    }
    if let resources = Bundle.main.resourceURL,
      FileManager.default.fileExists(atPath: resources.appendingPathComponent("Bin/ffmpeg").path)
    {
      env["ECHO_FFMPEG"] = resources.appendingPathComponent("Bin/ffmpeg").path
      env["ECHO_FFPROBE"] = resources.appendingPathComponent("Bin/ffprobe").path
    }
    // From source, the FFmpeg that Scripts/build_ffmpeg.py built in this checkout comes
    // before whatever happens to be on the PATH; a new Mac has none there.
    let built = root.appendingPathComponent("Build/ffmpeg-runtime/bin")
    if bundled == nil, env["ECHO_FFMPEG"] == nil,
      FileManager.default.isExecutableFile(atPath: built.appendingPathComponent("ffmpeg").path)
    {
      env["ECHO_FFMPEG"] = built.appendingPathComponent("ffmpeg").path
      env["ECHO_FFPROBE"] = built.appendingPathComponent("ffprobe").path
    }
    let ocr = bundled != nil
      ? Bundle.main.resourceURL?.appendingPathComponent("Bin/SubtitleOCR")
      : root.appendingPathComponent("Build/SubtitleOCR")
    if let ocr, FileManager.default.isExecutableFile(atPath: ocr.path) {
      env["ECHO_OCR"] = ocr.path
    }
    p.environment = env
    p.arguments = ["-m", "echo"]
    p.standardOutput = stdout
    p.standardError = stderr
    p.terminationHandler = { [weak self] finished in
      Task { @MainActor in
        guard let self, self.generation == attempt, self.process === finished,
              !self.intentionalStop, self.awaitingHandshake !== finished else { return }
        self.onDebugEvent?("engine_unexpected_exit", ["exit_status": Int(finished.terminationStatus), "termination_reason": Int(finished.terminationReason.rawValue)])
        self.health=nil;self.port=0;self.token="";self.process=nil
        self.state = String(localized: "语音引擎意外退出")
        if self.restarts < 3 {
          self.restarts += 1
          self.recovery=Task { @MainActor [weak self] in
            do { try await Task.sleep(for:.seconds(2)) } catch { return }
            guard let self, !Task.isCancelled, self.generation == attempt,
                  !self.intentionalStop, self.process == nil else { return }
            self.recovery=nil
            await self.start(recovering:true)
          }
        }
      }
    }
    // Consume stderr without exposing credentials or blocking a full pipe.
    stderr.fileHandleForReading.readabilityHandler = { handle in _ = handle.availableData }
    do {
      process = p
      // A source checkout that never created the engine's environment would otherwise
      // show the system's "file doesn't exist" message, which names no next step.
      if bundled == nil, let python = p.executableURL,
        !FileManager.default.isExecutableFile(atPath: python.path)
      {
        throw NSError(domain: "Engine", code: 3, userInfo: [NSLocalizedDescriptionKey: Self.missingEnvironmentMessage])
      }
      awaitingHandshake = p
      try p.run()
      let data = await Task.detached { stdout.fileHandleForReading.availableData }.value
      if awaitingHandshake === p { awaitingHandshake = nil }
      guard generation == attempt, process === p, !intentionalStop else { return }
      guard let line = String(data: data, encoding: .utf8)?.components(separatedBy: "\n").first,
        let bytes = line.data(using: .utf8),
        // An engine that died before its handshake prints nothing; that is the message
        // below, not the system's "isn't in the correct format".
        let hello = (try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any],
        let port = hello["port"] as? Int, let token = hello["token"] as? String
      else {
        // From source this is nearly always an environment that was never installed or is incomplete.
        throw NSError(domain: "Engine", code: 1, userInfo: [NSLocalizedDescriptionKey: bundled == nil ? Self.missingEnvironmentMessage : String(localized: "语音引擎没有正常启动")])
      }
      self.port = port
      self.token = token
      stdout.fileHandleForReading.readabilityHandler = { handle in _ = handle.availableData }
      for _ in 0..<40 {
        do {
          let result:Health = try await get("/v1/health")
          guard generation == attempt, process === p, !intentionalStop else { return }
          health=result
          state = String(localized: "语音引擎已连接")
          onDebugEvent?("engine_connected", [:])
          await onConnected?()
          return
        } catch {
          guard generation == attempt, process === p, !intentionalStop else { return }
          try? await Task.sleep(for: .milliseconds(200))
        }
      }
      throw NSError(domain: "Engine", code: 2, userInfo: [NSLocalizedDescriptionKey: String(localized: "语音引擎启动超时")])
    } catch {
      if awaitingHandshake === p { awaitingHandshake = nil }
      guard generation == attempt, process === p, !intentionalStop else { return }
      p.terminationHandler=nil
      if p.isRunning { p.terminate() }
      process=nil;health=nil;port=0;token=""
      state = error.localizedDescription
      onDebugEvent?("engine_start_failed", ["error_code": (error as NSError).code])
    }
  }
  func stop() {
    onDebugEvent?("engine_stopped", [:])
    intentionalStop = true
    generation &+= 1
    recovery?.cancel();recovery=nil
    let previous=process
    process=nil;health=nil;port=0;token="";restarts=0
    if previous?.isRunning == true { previous?.terminate() }
    state = String(localized: "已停止")
  }
  func request(_ path: String, method: String = "GET", body: [String: Any]? = nil) throws
    -> URLRequest
  {
    guard port > 0, let url = URL(string: "http://127.0.0.1:\(port)\(path)") else {
      throw URLError(.cannotConnectToHost)
    }
    var request = URLRequest(url: url)
    request.httpMethod = method
    request.timeoutInterval = 180
    request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    if let body, !["GET", "HEAD"].contains(method.uppercased()) {
      request.httpBody = try JSONSerialization.data(withJSONObject: body)
      request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    }
    return request
  }
  func get<T: Decodable>(_ path: String) async throws -> T { try await call(path) }
  func call<T: Decodable>(_ path: String, method: String = "GET", body: [String: Any]? = nil)
    async throws -> T
  {
    let (data, response) = try await URLSession.shared.data(
      for: request(path, method: method, body: body))
    guard (response as? HTTPURLResponse)?.statusCode ?? 500 < 300 else {
      let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
      throw NSError(
        domain: "Echo", code: (response as? HTTPURLResponse)?.statusCode ?? 500,
        userInfo: [
          NSLocalizedDescriptionKey: obj?["message"] as? String ?? obj?["detail"] as? String
            ?? String(localized: "语音引擎没有完成这个请求")
        ])
    }
    return try JSONDecoder().decode(T.self, from: data)
  }
  func raw(_ path: String, method: String = "POST", body: [String: Any] = [:]) async throws
    -> [String: Any]
  {
    let (data, response) = try await URLSession.shared.data(
      for: request(path, method: method, body: body))
    let obj = (try JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    guard (response as? HTTPURLResponse)?.statusCode ?? 500 < 300 else {
      throw NSError(
        domain: "Echo", code: 1,
        userInfo: [
          NSLocalizedDescriptionKey: obj["message"] as? String ?? obj["detail"] as? String ?? String(localized: "语音引擎没有完成这个请求")
        ])
    }
    return obj
  }
  func socket(_ path: String) throws -> URLSessionWebSocketTask {
    var r = try request(path)
    r.url = URL(string: "ws://127.0.0.1:\(port)\(path)")
    let ws = URLSession.shared.webSocketTask(with: r)
    ws.resume()
    return ws
  }
  func send(_ ws: URLSessionWebSocketTask, _ obj: [String: Any]) async throws {
    let data = try JSONSerialization.data(withJSONObject: obj)
    try await ws.send(.string(String(decoding: data, as: UTF8.self)))
  }
  func awaitJob(_ initial: Job, update: @MainActor (Job) -> Void) async throws {
    var job = initial
    while job.state == "running" {
      update(job)
      try await Task.sleep(for: .milliseconds(600))
      job = try await get("/v1/jobs/\(job.id)")
    }
    update(job)
    if job.state == "error" {
      throw NSError(domain: "Job", code: 1, userInfo: [NSLocalizedDescriptionKey: job.message])
    }
  }
}

enum Keychain {
  // Development builds get their own bundle identifier and therefore their own items.
  static let service = Bundle.main.bundleIdentifier ?? "com.weslie.echo"
  static func read(account: String) -> String {
    let query: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
      kSecAttrAccount as String: account, kSecReturnData as String: true,
      kSecMatchLimit as String: kSecMatchLimitOne,
    ]
    var result: CFTypeRef?
    guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
      let data = result as? Data
    else { return "" }
    return String(data: data, encoding: .utf8) ?? ""
  }
  static func save(_ value: String, account: String) throws {
    let query: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
      kSecAttrAccount as String: account,
    ]
    SecItemDelete(query as CFDictionary)
    if value.isEmpty { return }
    var insert = query
    insert[kSecValueData as String] = Data(value.utf8)
    insert[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
    let status = SecItemAdd(insert as CFDictionary, nil)
    guard status == errSecSuccess else {
      throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
    }
  }
}
