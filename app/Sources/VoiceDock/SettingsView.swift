import ServiceManagement
import SwiftUI

struct SettingsView: View {
  @EnvironmentObject var store: AppState
  @EnvironmentObject var engine: EngineClient
  @EnvironmentObject var permissions: PermissionsCenter
  @State private var key = ""
  @State private var model = "claude-haiku-5-5"
  @State private var prompt = "你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。"
  @State private var saved = false
  @AppStorage("shortcut") private var shortcut = "fn"
  @AppStorage("hotkeyToggle") private var toggle = false
  @AppStorage("holdThreshold") private var hold = 250.0
  @AppStorage("sshHost") private var host = ""
  @AppStorage("sshUser") private var username = ""
  @State private var gpuResult = ""
  @State private var checking = false
  @State private var launchAtLogin = false
  @State private var robotEnabled = false
  @State private var robotPort = 8765
  @State private var robotToken = ""
  var body: some View {
    VStack(spacing: 22) {
      Panel {
        VStack(alignment: .leading, spacing: 20) {
          SectionLabel(title: "系统权限", detail: "授权后自动刷新")
          permissionRow("麦克风", detail: "采集语音，在本机识别", icon: "mic", granted: permissions.microphone) {
            Task { await permissions.requestMic() }
          }
          Divider()
          permissionRow(
            "输入监控", detail: "监听 Fn 等全局热键", icon: "keyboard", granted: permissions.monitoring
          ) { permissions.requestMonitoring() }
          Divider()
          permissionRow(
            "辅助功能", detail: "读取可编辑焦点，并将文字写入输入区", icon: "cursorarrow.click",
            granted: permissions.accessibility
          ) { permissions.requestAX() }
          Divider()
          HStack {
            Text("地球键行为").font(.system(size: 12))
            Spacer()
            Text("请设置为“不执行任何操作”").font(.system(size: 10)).foregroundStyle(.secondary)
            Button("键盘设置") {
              NSWorkspace.shared.open(
                URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension")!)
            }.controlSize(.small)
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(
            title: "本地模型", detail: String(format: "%.0f MB 引擎内存", engine.health?.memory_mb ?? 0))
          Text("模型下载后可离线使用。模型加载与真实推理通过 Apple Silicon 的 MLX 执行。").font(.system(size: 11))
            .foregroundStyle(.secondary)
          ForEach(engine.health?.models ?? []) { m in
            HStack(spacing: 12) {
              Image(systemName: m.role == "asr" ? "waveform" : "speaker.wave.2").foregroundStyle(
                Color.dockAccent
              ).frame(width: 23)
              VStack(alignment: .leading, spacing: 5) {
                Text(m.name).font(.system(size: 12, weight: .medium))
                Text("约 \(m.size_gb,specifier:"%.1f") GB · \(modelState(m.state))").font(
                  .system(size: 10)
                ).foregroundStyle(.secondary)
              }
              Spacer()
              if m.state == "loaded" {
                Button("卸载") { Task { await store.runModel(m, action: "unload") } }.controlSize(
                  .small)
              } else if m.state == "installed" {
                Button("加载") { Task { await store.runModel(m, action: "load") } }.controlSize(
                  .small)
              } else if ["downloading", "loading"].contains(m.state) {
                ProgressView().controlSize(.small)
              } else {
                Button(m.state == "error" ? "重试下载" : "下载") {
                  Task { await store.runModel(m, action: "download") }
                }.controlSize(.small)
              }
            }.padding(.vertical, 8)
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "听写偏好")
          HStack {
            Picker("热键", selection: $shortcut) {
              Text("Fn / 🌐").tag("fn")
              Text("右 Option").tag("option")
              Text("右 Command").tag("command")
            }
            Toggle("单击切换", isOn: $toggle)
          }
          HStack {
            Text("长按阈值").font(.system(size: 12))
            Slider(value: $hold, in: 100...600, step: 50)
            Text("\(Int(hold)) ms").font(.system(size: 10, design: .monospaced)).frame(width: 55)
          }
          Picker("上屏方式", selection: $store.insertionMode) {
            Text("边说边上屏").tag("stream")
            Text("松开后一次上屏").tag("final")
          }
          Toggle("读取输入区光标前的上下文", isOn: $store.readContext)
          Toggle("结束时进行第二遍识别", isOn: $store.twoPass)
          Toggle("保留本地听写历史", isOn: $store.saveHistory)
          TextField("热词，用逗号分隔", text: $store.hotwords).textFieldStyle(.roundedBorder)
          HStack {
            Button("清空听写历史", role: .destructive) {
              Task {
                await store.perform {
                  let _ = try await store.engine.raw("/v1/history", method: "DELETE")
                  await store.refresh()
                }
              }
            }
            Spacer()
            Button("应用偏好") {
              store.hotkey.keyCode = shortcut == "fn" ? 63 : shortcut == "option" ? 61 : 54
              store.hotkey.toggle = toggle
              store.hotkey.holdMs = Int(hold)
              store.hotkey.start()
              Task {
                _ = try? await engine.raw(
                  "/v1/config", body: ["history_enabled": store.saveHistory])
              }
            }
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "Claude", detail: "只有对话内容会发送到云端")
          SecureField("API Key · 保存在 macOS 钥匙串", text: $key).textFieldStyle(.roundedBorder)
          TextField("模型名称", text: $model).textFieldStyle(.roundedBorder)
          Text("面向语音的系统提示词").font(.system(size: 11)).foregroundStyle(.secondary)
          TextEditor(text: $prompt).font(.system(size: 12)).frame(height: 90)
            .scrollContentBackground(.hidden)
          HStack {
            if saved {
              Label("已保存到钥匙串", systemImage: "checkmark").font(.system(size: 10)).foregroundStyle(
                Color.dockAccent)
            }
            Spacer()
            Button("保存 Claude 设置") {
              Task {
                await store.perform {
                  try Keychain.save(key)
                  _ = try await engine.raw(
                    "/v1/config",
                    body: ["claude_key": key, "claude_model": model, "system_prompt": prompt])
                  saved = true
                }
              }
            }.buttonStyle(.borderedProminent)
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "远程 CUDA 主机", detail: "L2 深度微调")
          HStack {
            TextField("SSH 主机", text: $host)
            TextField("用户名", text: $username)
          }.textFieldStyle(.roundedBorder)
          Text("使用系统 ssh-agent 中的密钥。首次连接请先在终端确认主机指纹。").font(.system(size: 11)).foregroundStyle(
            .secondary)
          HStack {
            if checking { ProgressView().controlSize(.small) }
            Text(gpuResult).font(.system(size: 11)).foregroundStyle(.secondary).textSelection(
              .enabled)
            Spacer()
            Button("检查 GPU") {
              checking = true
              Task {
                await store.perform {
                  let obj = try await engine.raw(
                    "/v1/training/preflight", body: ["host": host, "user": username])
                  gpuResult = obj["gpu"] as? String ?? ""
                  if gpuResult.isEmpty { gpuResult = obj["error"] as? String ?? "未检测到 GPU" }
                }
                checking = false
              }
            }.disabled(host.isEmpty || username.isEmpty || checking)
          }
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          SectionLabel(title: "机器人与诊断")
          Text("Python SDK 使用当前引擎的本地接口。局域网桥接默认关闭；独立端口与 token 可由启动参数开启。").font(.system(size: 11))
            .foregroundStyle(.secondary)
          Toggle("开启局域网机器人桥接", isOn: $robotEnabled)
          if robotEnabled {
            HStack {
              TextField("端口", value: $robotPort, format: .number).frame(width: 100)
              SecureField("独立 token（至少 24 字符）", text: $robotToken)
            }.textFieldStyle(.roundedBorder)
          }
          Button("应用桥接设置") {
            Task {
              await store.perform {
                try Keychain.save(robotToken, account: "robot")
                _ = try await engine.raw(
                  "/v1/robot/config",
                  body: ["enabled": robotEnabled, "port": robotPort, "token": robotToken])
              }
            }
          }
          HStack {
            Label(engine.state, systemImage: "server.rack").font(.system(size: 11))
            Spacer()
            Button("刷新健康状态") { Task { await store.refresh() } }
            Button("打开数据目录") {
              if let path = engine.health?.data_root {
                NSWorkspace.shared.open(URL(fileURLWithPath: path))
              }
            }
          }
          Toggle("登录时启动 VoiceDock", isOn: $launchAtLogin).onChange(of: launchAtLogin) { _, value in
            do {
              if value {
                try SMAppService.mainApp.register()
              } else {
                try SMAppService.mainApp.unregister()
              }
            } catch { store.error = error.localizedDescription }
          }
        }
      }
    }.task {
      key = Keychain.read()
      robotToken = Keychain.read(account: "robot")
      if robotToken.isEmpty { robotToken = UUID().uuidString + UUID().uuidString }
      if let config = try? await engine.raw("/v1/robot/config", method: "GET") {
        robotEnabled = config["enabled"] as? Bool ?? false
        robotPort = config["port"] as? Int ?? 8765
        if robotPort == 0 { robotPort = 8765 }
      }
      launchAtLogin = SMAppService.mainApp.status == .enabled
      do {
        let obj = try await engine.raw("/v1/config", method: "GET")
        model = obj["claude_model"] as? String ?? model
        prompt = obj["system_prompt"] as? String ?? prompt
      } catch {}
    }
  }
  func permissionRow(
    _ title: String, detail: String, icon: String, granted: Bool, action: @escaping () -> Void
  ) -> some View {
    HStack(spacing: 13) {
      Image(systemName: icon).foregroundStyle(Color.dockAccent).frame(width: 25)
      VStack(alignment: .leading, spacing: 6) {
        Text(title).font(.system(size: 12, weight: .medium))
        Text(detail).font(.system(size: 10)).foregroundStyle(.secondary)
      }
      Spacer()
      if granted {
        Label("已授权", systemImage: "checkmark.circle.fill").font(.system(size: 11)).foregroundStyle(
          Color.dockAccent)
      } else {
        Button("去授权", action: action).controlSize(.small)
      }
    }
  }
  func modelState(_ state: String) -> String {
    switch state {
    case "missing": "未下载"
    case "installed": "已安装"
    case "loaded": "已加载"
    case "downloading": "下载中"
    case "loading": "加载中"
    default: "需要重试"
    }
  }
}
