import AVKit
import SwiftUI

struct WaveWindow: Decodable, Sendable {
  struct Word: Decodable, Sendable {
    let text: String
    let start: Double
    let end: Double
  }
  let start: Double
  let end: Double
  let duration: Double
  let sample_rate: Int
  let source_step: Int
  let peaks: [[Double]]
  let words: [Word]
}

struct TimelineEditor: View {
  @EnvironmentObject var store: AppState
  let projectID: String
  let mediaID: String
  let clips: [Clip]
  @Binding var selection: String
  var onCreate: () async -> Void
  @State private var window: WaveWindow?
  @State private var zoom = 0.0
  @State private var start = 0.0
  @State private var cursor = 0.0
  @State private var inPoint = 0.0
  @State private var outPoint = 0.0
  @State private var snap = true
  @State private var route = "mix"
  @State private var player = AVPlayer()
  @State private var error: String?
  @State private var busy = false
  @State private var isPlaying = false
  @FocusState private var focused: Bool
  private var duration: Double { window?.duration ?? 1 }
  private var span: Double { max(0.02, duration / pow(2, zoom)) }
  private var speakers: [String] { Array(Set(clips.map(\.speaker_cluster))).sorted() }
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack(spacing: 10) {
        Label("缩放", systemImage: "plus.magnifyingglass").font(.caption)
        Slider(value: $zoom, in: 0...max(1, log2(duration / 0.02))).frame(
          minWidth: 60, idealWidth: 160, maxWidth: 220
        )
        .accessibilityLabel("时间线缩放")
        Text(span < 1 ? String(format: "%.0f ms", span * 1000) : String(format: "%.1f 秒", span))
          .font(.system(.caption, design: .monospaced)).frame(width: 65, alignment: .trailing)
      }
      HStack {
        Toggle("吸附词边界", isOn: $snap)
        Spacer()
        Picker("试听轨道", selection: $route) {
          Text("原始混音").tag("mix")
          Text("分离人声").tag("vocals")
        }
        .labelsHidden().frame(width: 140)
      }.controlSize(.small)
      if let window {
        GeometryReader { geo in
          Canvas { context, size in
            let a = window.start
            let b = max(a + 0.00001, window.end)
            func x(_ time: Double) -> Double { (time - a) / (b - a) * size.width }
            var wave = Path()
            for (i, pair) in window.peaks.enumerated() where pair.count == 2 {
              let px = Double(i) / Double(max(1, window.peaks.count - 1)) * size.width
              wave.move(to: CGPoint(x: px, y: 46 - pair[0] * 36))
              wave.addLine(to: CGPoint(x: px, y: 46 - pair[1] * 36))
            }
            context.stroke(wave, with: .color(.dockAccent.opacity(0.7)), lineWidth: 1)
            for (index, speaker) in speakers.prefix(6).enumerated() {
              let y = 98.0 + Double(index) * 22
              for clip in clips
              where clip.speaker_cluster == speaker && Double(clip.end_ms) / 1000 >= a
                && Double(clip.start_ms) / 1000 <= b
              {
                let left = max(0, x(Double(clip.start_ms) / 1000))
                let right = min(size.width, x(Double(clip.end_ms) / 1000))
                let rect = CGRect(x: left, y: y, width: max(1, right - left), height: 17)
                context.fill(
                  Path(roundedRect: rect, cornerRadius: 3),
                  with: .color(
                    clip.id == selection ? .dockAccent.opacity(0.65) : .secondary.opacity(0.16)))
              }
            }
            if outPoint > inPoint {
              let rect = CGRect(
                x: x(inPoint), y: 0, width: x(outPoint) - x(inPoint), height: size.height)
              context.fill(Path(rect), with: .color(.dockAccent.opacity(0.12)))
              context.stroke(Path(rect), with: .color(.dockAccent), lineWidth: 1)
            }
            var playhead = Path()
            playhead.move(to: CGPoint(x: x(cursor), y: 0))
            playhead.addLine(to: CGPoint(x: x(cursor), y: size.height))
            context.stroke(playhead, with: .color(.primary.opacity(0.7)), lineWidth: 1)
          }.clipped().accessibilityLabel("音频波形与片段时间线").accessibilityValue(timestamp(cursor))
            .contentShape(Rectangle()).gesture(
              DragGesture(minimumDistance: 0).onChanged { value in
                focused = true
                let a =
                  window.start + max(0, min(1, value.startLocation.x / geo.size.width))
                  * (window.end - window.start)
                let b =
                  window.start + max(0, min(1, value.location.x / geo.size.width))
                  * (window.end - window.start)
                cursor = b
                if abs(value.translation.width) > 3 {
                  inPoint = snapped(min(a, b))
                  outPoint = snapped(max(a, b))
                }
              }.onEnded { value in
                if abs(value.translation.width) <= 3 {
                  player.seek(
                    to: CMTime(seconds: cursor, preferredTimescale: 16000), toleranceBefore: .zero,
                    toleranceAfter: .zero)
                  selection =
                    clips.first(where: {
                      Double($0.start_ms) / 1000 <= cursor && Double($0.end_ms) / 1000 >= cursor
                    })?.id ?? selection
                }
              }
            )
        }.frame(height: 110 + Double(min(6, speakers.count)) * 22)
        HStack {
          Text(timestamp(window.start))
          Spacer()
          Text(timestamp(window.end))
          Text("· \(window.source_step == 1 ? "逐采样" : "分层波形")")
        }.font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary)
        if span < duration {
          Slider(value: $start, in: 0...max(0.001, duration - span)).accessibilityLabel("时间线可见起点")
        }
        if !window.words.isEmpty && span < 60 {
          Text(window.words.map(\.text).joined(separator: " ")).font(.callout)
            .foregroundStyle(.secondary).lineLimit(3)
        }
      } else if let error {
        Text(error).font(.callout).foregroundStyle(.secondary)
      } else {
        ProgressView("读取波形…").controlSize(.small)
      }
      HStack {
        Button(
          player.rate == 0 ? "播放" : "暂停", systemImage: player.rate == 0 ? "play.fill" : "pause.fill"
        ) { togglePlayback() }
        Text("J/K/L 回放 · I/O 入出点 · 拖动圈选").font(.caption).foregroundStyle(.secondary)
        Spacer()
        if outPoint > inPoint {
          Text("\(outPoint-inPoint,specifier:"%.3f") 秒").font(
            .system(size: 10, design: .monospaced))
          Button("建立种子片段") { createClip() }.disabled(
            busy || outPoint - inPoint < 3 || outPoint - inPoint > 15)
          Button {
            inPoint = 0
            outPoint = 0
          } label: {
            Image(systemName: "xmark.circle")
          }.buttonStyle(.plain)
        }
      }.controlSize(.small)
      if let error, window != nil {
        Label(error, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
      }
    }.focusable().focused($focused)
      .onKeyPress(.space) {
        togglePlayback()
        return .handled
      }
      .onKeyPress(characters: CharacterSet(charactersIn: "jJkKlLiIoO")) { key in
        switch key.characters.lowercased() {
        case "i": inPoint = snapped(cursor)
        case "o": outPoint = snapped(cursor)
        case "k": player.pause()
        case "j":
          cursor = max(0, cursor - 2)
          player.seek(to: CMTime(seconds: cursor, preferredTimescale: 16000))
        case "l": player.rate = player.rate == 1 ? 2 : 1
        default: break
        }
        return .handled
      }
      .task(id: "\(mediaID)-\(zoom)-\(start)") {
        try? await Task.sleep(for: .milliseconds(50))
        guard !Task.isCancelled else { return }
        await load()
      }
      .onChange(of: route) { _, _ in preparePlayer() }
      .onReceive(Timer.publish(every: 1 / 30, on: .main, in: .common).autoconnect()) { _ in
        isPlaying = player.rate != 0
        if isPlaying { cursor = player.currentTime().seconds }
      }
      .onDisappear { player.pause() }
  }
  private func timestamp(_ seconds: Double) -> String {
    String(
      format: "%02d:%02d.%03d", Int(seconds) / 60, Int(seconds) % 60, Int(seconds * 1000) % 1000)
  }
  private func snapped(_ time: Double) -> Double {
    guard snap, let window else { return time }
    let boundaries = window.words.flatMap { [$0.start, $0.end] }
    guard let closest = boundaries.min(by: { abs($0 - time) < abs($1 - time) }),
      abs(closest - time) < 0.15
    else { return time }
    return closest
  }
  private func load() async {
    do {
      var path = "/v1/projects/\(projectID)/media/\(mediaID)/waveform?width=1400"
      if window != nil { path += "&start=\(start)&end=\(min(duration,start+span))" }
      let result: WaveWindow = try await store.engine.get(path)
      guard !Task.isCancelled else { return }
      window = result
      if player.currentItem == nil { preparePlayer() }
    } catch { self.error = error.localizedDescription }
  }
  private func preparePlayer() {
    guard let root = store.engine.health?.data_root else { return }
    let folder = URL(fileURLWithPath: root).appendingPathComponent(
      "projects/\(projectID)/media/\(mediaID)")
    let file = folder.appendingPathComponent(route == "vocals" ? "vocals.wav" : "master.wav")
    if FileManager.default.fileExists(atPath: file.path) {
      error = nil
      player.replaceCurrentItem(with: AVPlayerItem(url: file))
      player.seek(to: CMTime(seconds: cursor, preferredTimescale: 16000))
    } else {
      error = "该轨道尚未生成"
    }
  }
  private func togglePlayback() {
    if player.rate == 0 {
      player.play()
      isPlaying = true
    } else {
      player.pause()
      isPlaying = false
    }
  }
  private func createClip() {
    busy = true
    Task {
      await store.perform {
        let clip: Clip = try await store.engine.call(
          "/v1/projects/\(projectID)/media/\(mediaID)/clips", method: "POST",
          body: ["start": inPoint, "end": outPoint, "seed": true])
        selection = clip.id
        await onCreate()
      }
      busy = false
    }
  }
}
