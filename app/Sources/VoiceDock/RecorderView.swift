import AVFoundation
import SwiftUI

final class RecordingBuffer: @unchecked Sendable {
  private let lock = NSLock()
  private var data = Data()
  func append(_ chunk: Data) {
    lock.lock()
    data.append(chunk)
    lock.unlock()
  }
  func take() -> Data {
    lock.lock()
    defer { lock.unlock() }
    return data
  }
}

struct RecorderSheet: View {
  @EnvironmentObject var store: AppState
  @Environment(\.dismiss) private var dismiss
  var completion: ((URL, String) -> Void)?
  @State private var recording = false
  @State private var buffer = RecordingBuffer()
  @State private var level = 0.0
  @State private var index = 0
  @State private var file: URL?
  @State private var player: AVAudioPlayer?
  private let prompts = [
    "你好，欢迎来到我的声音工作室。今天我们一起，把新的想法变成现实。",
    "Let's make something beautiful today. Every voice has a story worth listening to.",
    "今天用 SwiftUI 写一个 macOS App，再用 Claude 帮忙整理思路。", "现在是下午三点二十五分，温度二十三度，距离目的地还有十二公里。",
    "这件事真的太好了！我们终于完成了第一步，接下来会更有意思。",
  ]
  var body: some View {
    VStack(alignment: .leading, spacing: 23) {
      HStack {
        Text("录下自己的声音").font(.system(size: 24, weight: .semibold))
        Spacer()
        Button("完成") {
          store.capture.stop()
          dismiss()
        }
      }
      Text("选择安静的环境，距离麦克风约 20 厘米，自然地朗读。").font(.system(size: 12)).foregroundStyle(.secondary)
      Text(prompts[index]).font(.system(size: 23, weight: .regular)).lineSpacing(9).frame(
        height: 125, alignment: .topLeading)
      HStack {
        Button("上一句") { index = max(0, index - 1) }.disabled(recording || index == 0)
        Text("\(index+1) / \(prompts.count)").font(.system(size: 10, design: .monospaced))
          .foregroundStyle(.secondary)
        Button("下一句") { index = min(prompts.count - 1, index + 1) }.disabled(
          recording || index == prompts.count - 1)
        Spacer()
        WaveBars(level: level)
      }
      Divider()
      HStack {
        Button(recording ? "停止录音" : "开始录音", systemImage: recording ? "stop.fill" : "mic.fill") {
          if recording { stop() } else { start() }
        }.buttonStyle(.borderedProminent)
        if let file {
          Button("试听", systemImage: "play.fill") {
            do {
              player = try AVAudioPlayer(contentsOf: file)
              player?.play()
            } catch { store.error = error.localizedDescription }
          }
        }
        Spacer()
        if let file {
          Button("使用这段录音") {
            completion?(file, prompts[index])
            dismiss()
          }.buttonStyle(.borderedProminent)
        }
      }
      if recording {
        Text(level > 0.8 ? "电平过高，请离麦克风稍远一些。" : "正在录音 · 音频保存在本机").font(.system(size: 11))
          .foregroundStyle(.secondary)
      } else {
        Text("录音不会上传。零样本参考建议保持 5–12 秒。").font(.system(size: 11)).foregroundStyle(.secondary)
      }
    }.padding(32).frame(width: 650).onDisappear { if recording { store.capture.stop() } }
  }
  func start() {
    guard store.permissions.microphone else {
      store.error = "请先授权麦克风"
      return
    }
    buffer = RecordingBuffer()
    file = nil
    let target = buffer
    do {
      try store.capture.start { chunk, rms in
        target.append(chunk)
        Task { @MainActor in level = rms }
      }
      recording = true
    } catch { store.error = error.localizedDescription }
  }
  func stop() {
    store.capture.stop()
    recording = false
    let pcm = buffer.take()
    guard !pcm.isEmpty else { return }
    var wav = Data()
    func bytes(_ s: String) { wav.append(Data(s.utf8)) }
    func number<T: FixedWidthInteger>(_ v: T) {
      var little = v.littleEndian
      withUnsafeBytes(of: &little) { wav.append(contentsOf: $0) }
    }
    bytes("RIFF")
    number(UInt32(36 + pcm.count))
    bytes("WAVEfmt ")
    number(UInt32(16))
    number(UInt16(1))
    number(UInt16(1))
    number(UInt32(16000))
    number(UInt32(32000))
    number(UInt16(2))
    number(UInt16(16))
    bytes("data")
    number(UInt32(pcm.count))
    wav.append(pcm)
    let directory = URL(fileURLWithPath: store.engine.health?.data_root ?? NSTemporaryDirectory())
      .appendingPathComponent("recordings")
    do {
      try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
      let out = directory.appendingPathComponent("recording-\(UUID().uuidString).wav")
      try wav.write(to: out)
      file = out
    } catch { store.error = error.localizedDescription }
  }
}
