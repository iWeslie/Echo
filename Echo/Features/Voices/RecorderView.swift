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
  @State private var transcript = ""
  @State private var comparison = ""
  @State private var failure: String?
  @State private var analyzing = false
  @State private var noise = 0.0
  @State private var began = Date()
  @State private var index = 0
  @State private var file: URL?
  @State private var player: AVAudioPlayer?
  private let prompts = [
    String(localized: "你好，欢迎来到我的声音工作室。今天我们一起，把新的想法变成现实。"),
    "Let's make something beautiful today. Every voice has a story worth listening to.",
    String(localized: "今天用 SwiftUI 写一个 macOS App，再用 Qwen 帮忙整理思路。"), String(localized: "现在是下午三点二十五分，温度二十三度，距离目的地还有十二公里。"),
    String(localized: "这件事真的太好了！我们终于完成了第一步，接下来会更有意思。"),
    String(localized: "你听清楚了吗？我们明天几点见面，在哪里碰头比较方便？"),
  ]
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "录制声音"), subtitle: String(localized: "在安静的环境里自然朗读，离麦克风约 20 厘米。"))
      Form {
        Section("朗读稿") {
          Text(prompts[index]).font(.title3).lineSpacing(7).frame(
            maxWidth: .infinity, alignment: .leading
          ).padding(.vertical, 8)
          HStack {
            Button("上一句", systemImage: "chevron.left") { index = max(0, index - 1) }.disabled(
              recording || analyzing || index == 0)
            Spacer()
            Text("\(index + 1) / \(prompts.count)").monospacedDigit().foregroundStyle(.secondary)
            Spacer()
            Button("下一句", systemImage: "chevron.right") {
              index = min(prompts.count - 1, index + 1)
            }.disabled(recording || analyzing || index == prompts.count - 1)
          }
        }
        Section("录音") {
          HStack {
            WaveBars(level: recording ? level : 0)
            Spacer()
            if recording {
              TimelineView(.periodic(from: .now, by: 0.1)) { context in
                Text("\(min(12, context.date.timeIntervalSince(began)), specifier: "%.1f") / 12 秒")
                  .monospacedDigit().foregroundStyle(.secondary)
              }
            } else {
              Text(file == nil ? "还没有录音" : "录音已保存").foregroundStyle(.secondary)
            }
            if let file {
              Button("试听", systemImage: "play.fill") {
                do {
                  player = try AVAudioPlayer(contentsOf: file)
                  player?.play()
                } catch { failure = error.localizedDescription }
              }.disabled(recording)
            }
          }
          if recording {
            Label(
              noise > 0.02
                ? "环境底噪偏高，建议换到更安静的位置。" : level > 0.8 ? "电平过高，请离麦克风稍远一些。" : "正在录音，12 秒后自动停止。",
              systemImage: noise > 0.02 || level > 0.8
                ? "exclamationmark.triangle" : "record.circle"
            )
            .font(.callout).foregroundStyle(.secondary)
          }
        }
        if analyzing || !transcript.isEmpty || !comparison.isEmpty {
          Section("朗读核对") {
            if analyzing { ProgressView("正在这台 Mac 上转写…").controlSize(.small) }
            if !transcript.isEmpty { Text(transcript).textSelection(.enabled) }
            if !comparison.isEmpty { Text(comparison).font(.callout).foregroundStyle(.secondary) }
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        Button(
          recording ? "停止录音" : file == nil ? "开始录音" : "重新录音",
          systemImage: recording ? "stop.fill" : "record.circle"
        ) {
          if recording {
            stop()
          } else {
            player?.stop()
            start()
          }
        }.disabled(analyzing)
        Spacer()
        Button("取消", role: .cancel) {
          store.capture.stop()
          dismiss()
        }.keyboardShortcut(.cancelAction)
        Button("使用录音") {
          guard let file else { return }
          completion?(file, transcript.isEmpty ? prompts[index] : transcript)
          store.prepareMicrophone()
          dismiss()
        }.keyboardShortcut(.defaultAction).disabled(file == nil || analyzing || recording)
      }
    }.frame(width: 620, height: 580).localFailure($failure)
      .onDisappear {
        player?.stop()
        if recording { store.capture.stop() }
        store.prepareMicrophone()
      }
  }
  func start() {
    guard store.permissions.microphone else {
      Task {
        await store.permissions.requestMic()
        if store.permissions.microphone { start() }
      }
      return
    }
    buffer = RecordingBuffer()
    file = nil
    transcript = ""
    comparison = ""
    began = Date()
    noise = 0
    let target = buffer
    do {
      try store.capture.start { chunk, rms in
        target.append(chunk)
        Task { @MainActor in
          level = rms
          if Date().timeIntervalSince(began) < 0.5 { noise = max(noise, rms) }
          if Date().timeIntervalSince(began) >= 12 && recording { stop() }
        }
      }
      recording = true
    } catch { failure = error.localizedDescription }
  }
  func stop() {
    store.capture.stop()
    recording = false
    let pcm = Data(buffer.take().prefix(384000))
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
      analyzing = true
      Task {
        await withLocalError($failure) {
          let result = try await store.engine.raw(
            "/v1/recordings/analyze", body: ["path": out.path, "expected": prompts[index]])
          transcript = result["text"] as? String ?? ""
          let difference = result["difference"] as? Double ?? 1
          comparison =
            difference > 0.2 ? String(localized: "转写与朗读稿差异较大，请试听并考虑重录。") : String(localized: "朗读核对通过，文字差异 \(Int(difference*100))%。")
        }
        analyzing = false
      }
    } catch { failure = error.localizedDescription }
  }
}
