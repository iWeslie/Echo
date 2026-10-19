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
  var sharedPlayer: AVPlayer? = nil
  var compactControls = false
  var onVisibleWindow: ((Double,Double) -> Void)? = nil
  var onEdit: ((Clip, Clip) -> Void)? = nil
  var onNew: ((Clip) -> Void)? = nil
  var onBatchEdit: (([ClipEditHistory.Change]) -> Void)? = nil
  @State private var window: WaveWindow?
  @State private var zoom = 0.0
  @State private var start = 0.0
  @State private var cursor = 0.0
  @State private var inPoint = 0.0
  @State private var outPoint = 0.0
  @State private var snap = true
  @State private var route = "mix"
  @State private var localPlayer = AVPlayer()
  private var player: AVPlayer { sharedPlayer ?? localPlayer }
  @State private var error: String?
  @State private var busy = false
  @State private var isPlaying = false
  @State private var failure: String?
  @State private var draggingEdge: String?
  @State private var dragStarted = false
  private var selected: Clip? { clips.first { $0.id == selection } }
  private var visibleClips: [Clip] {
    guard let window else { return [] }
    return clips.filter {
      Double($0.end_sample ?? $0.end_ms * 16) / 16000 >= window.start
        && Double($0.start_sample ?? $0.start_ms * 16) / 16000 <= window.end
    }
  }
  private let laneColors: [Color] = [.blue, .green, .purple, .orange, .pink, .indigo]

  @FocusState private var focused: Bool
  private var duration: Double { window?.duration ?? 1 }
  private var span: Double { max(0.02, duration / pow(2, zoom)) }
  private var speakers: [String] { Array(Set(clips.map(\.speaker_cluster))).sorted() }
  var body: some View {
    VStack(alignment:.leading,spacing:compactControls ? 10 : 12) {
      HStack(spacing: 10) {
        Label("缩放", systemImage: "plus.magnifyingglass").font(.caption)
        Slider(value: $zoom, in: 0...max(1, log2(duration / 0.02))).frame(
          minWidth: 60, idealWidth: 160, maxWidth: 220
        )
        .accessibilityLabel("时间线缩放")
        Text(span < 1 ? String(format: "%.0f ms", span * 1000) : String(format: "%.1f 秒", span))
          .font(.system(.caption, design: .monospaced)).frame(width: 65, alignment: .trailing)
        if compactControls {
          Spacer(minLength:4)
          Toggle("词边界吸附",isOn:$snap).font(.caption).fixedSize()
        }
      }
      if !compactControls { HStack {
        Toggle("吸附词边界", isOn: $snap)
        Spacer()
        if sharedPlayer == nil { Picker("试听轨道", selection: $route) {
          Text("原始混音").tag("mix")
          Text("分离人声").tag("vocals")
        }
        .labelsHidden().frame(width: 140) }
      }.controlSize(.small) }
      if let window {
        ScrollView(.vertical) {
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
            for (index, speaker) in speakers.enumerated() {
              let y = 98.0 + Double(index) * 22
              for clip in visibleClips
              where clip.speaker_cluster == speaker && Double(clip.end_ms) / 1000 >= a
                && Double(clip.start_ms) / 1000 <= b
              {
                let left = max(0, x(Double(clip.start_ms) / 1000))
                let right = min(size.width, x(Double(clip.end_ms) / 1000))
                let rect = CGRect(x: left, y: y, width: max(1, right - left), height: 17)
                context.fill(
                  Path(roundedRect: rect, cornerRadius: 3),
                  with: .color(
                    laneColors[index % laneColors.count].opacity(clip.id == selection ? 0.7 : 0.3)))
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
                if !dragStarted {
                  player.pause()
                  dragStarted = true
                  if let selected, value.startLocation.y >= 90 {
                    let left =
                      (Double(selected.start_sample ?? selected.start_ms * 16) / 16000
                        - window.start) / (window.end - window.start) * geo.size.width
                    let right =
                      (Double(selected.end_sample ?? selected.end_ms * 16) / 16000 - window.start)
                      / (window.end - window.start) * geo.size.width
                    if abs(value.startLocation.x - left) < 8 {
                      draggingEdge = "in"
                    } else if abs(value.startLocation.x - right) < 8 {
                      draggingEdge = "out"
                    }
                  }
                }
                cursor = b
                if draggingEdge == "in" {
                  inPoint = min(outPoint - 0.1, max(0, snapped(b)))
                } else if draggingEdge == "out" {
                  outPoint = max(inPoint + 0.1, min(duration, snapped(b)))
                } else if abs(value.translation.width) > 3 {
                  inPoint = snapped(min(a, b))
                  outPoint = snapped(max(a, b))
                }
              }.onEnded { value in
                dragStarted = false
                draggingEdge = nil
                player.seek(to:CMTime(seconds:cursor,preferredTimescale:16000),
                            toleranceBefore:.zero,toleranceAfter:.zero)
                if abs(value.translation.width) <= 3 {
                  selection =
                    clips.first(where: {
                      Double($0.start_ms) / 1000 <= cursor && Double($0.end_ms) / 1000 >= cursor
                    })?.id ?? selection
                }
              }
            )
            .overlay(alignment: .topLeading) {
              VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(speakers.enumerated()), id: \.element) { index, speaker in
                  Menu {
                    Button("选为目标说话人") { seedSpeaker(speaker) }
                  } label: {
                    Text("说话人 \(index + 1)").font(.caption2).lineLimit(1)
                  }.menuStyle(.borderlessButton).frame(width: 78, height: 22)
                    .padding(.horizontal, 4).background(
                      .regularMaterial, in: RoundedRectangle(cornerRadius: 3))
                }
              }.padding(.top, 95)
            }
        }.frame(height:110+Double(speakers.count)*22)
        }.frame(height:compactControls ? min(178,110+Double(speakers.count)*22) : 110+Double(speakers.count)*22)
        if !compactControls { HStack {
          Text(timestamp(window.start))
          Spacer()
          Text(timestamp(window.end))
          Text(
            "· \((window.end - window.start) * Double(window.sample_rate) / Double(max(1, window.peaks.count)) <= 1.01 ? "逐采样" : "分层波形")"
          )
        }.font(.system(.caption, design: .monospaced)).foregroundStyle(.secondary) }
        if span < duration {
          Slider(value: $start, in: 0...max(0.001, duration - span)).accessibilityLabel("时间线可见起点")
        }
        if !compactControls && !window.words.isEmpty && span < 60 {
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
        if !compactControls {
          Text("J/K/L 回放 · I/O 入出点 · 拖动圈选").font(.caption).foregroundStyle(.secondary)
        } else if outPoint <= inPoint {
          Text("拖动选择 3–15 秒").font(.caption).foregroundStyle(.secondary)
        }
        Spacer()
        if outPoint > inPoint {
          Text("\(outPoint-inPoint,specifier:"%.3f") 秒").font(
            .system(size: 10, design: .monospaced))
          if selected != nil && !compactControls {
            Button("应用裁剪") { applyTrim() }.disabled(
              busy || outPoint - inPoint < 0.1 || outPoint - inPoint > 30)
          }
          Button(compactControls ? "设为目标声音" : "建立种子片段") { createClip() }.disabled(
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
          if player.currentItem?.canPlayReverse == true {
            player.rate = player.rate < 0 ? max(-4, player.rate * 2) : -1
          } else {
            player.pause()
            cursor = max(0, cursor - 2)
            player.seek(to: CMTime(seconds: cursor, preferredTimescale: 16000))
          }
        case "l": player.rate = player.rate > 0 ? min(4, player.rate * 2) : 1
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
      .onChange(of: selection) { _, _ in seekSelection() }
      .onAppear { seekSelection() }
      .localFailure($failure)
      .onReceive(Timer.publish(every: 1 / 60, on: .main, in: .common).autoconnect()) { _ in
        isPlaying = player.rate != 0
        if !dragStarted {
          let time = player.currentTime().seconds
          if time.isFinite { cursor = time }
        }
      }
      .onDisappear { player.pause() }
  }
  private func seekSelection() {
    guard let selected else { return }
    inPoint = Double(selected.start_sample ?? selected.start_ms * 16) / 16000
    outPoint = Double(selected.end_sample ?? selected.end_ms * 16) / 16000
    cursor = inPoint
    player.seek(
      to: CMTime(seconds: cursor, preferredTimescale: 16000), toleranceBefore: .zero,
      toleranceAfter: .zero)
  }
  private func applyTrim() {
    guard let selected else { return }
    busy = true
    Task {
      await withLocalError($failure) {
        let saved: Clip = try await store.engine.call(
          "/v1/clips/\(selected.id)", method: "PATCH",
          body: [
            "project_id": projectID, "start_sample": Int((inPoint * 16000).rounded()),
            "end_sample": Int((outPoint * 16000).rounded()),
          ])
        onEdit?(selected, saved)
        await onCreate()
      }
      busy = false
    }
  }
  private func seedSpeaker(_ speaker: String) {
    let candidates = clips.filter {
      $0.speaker_cluster == speaker && (3...15).contains($0.dur_s) && ($0.overlap ?? 0) == 0
    }.sorted { ($0.snr_db ?? 0) > ($1.snr_db ?? 0) }.prefix(3)
    guard !candidates.isEmpty else {
      failure = "这个说话人没有 3–15 秒的无重叠片段。"
      return
    }
    busy = true
    Task {
      await withLocalError($failure) {
        let saved: [Clip] = try await store.engine.call(
          "/v1/projects/\(projectID)/seeds", method: "POST",
          body: ["clip_ids": candidates.map(\.id), "seed": 1])
        let changes = candidates.compactMap { before -> ClipEditHistory.Change? in
          guard let after = saved.first(where: { $0.id == before.id }) else { return nil }
          return ClipEditHistory.Change(
            project: projectID, clip: before.id, value: before.editValues, inverse: after.editValues
          )
        }
        onBatchEdit?(changes)
        selection = candidates.first?.id ?? selection
        await onCreate()
      }
      busy = false
    }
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
      onVisibleWindow?(result.start,result.end)
      if player.currentItem == nil { preparePlayer() }
    } catch { self.error = error.localizedDescription }
  }
  private func preparePlayer() {
    guard sharedPlayer == nil else { return }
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
      await withLocalError($failure) {
        let clip: Clip = try await store.engine.call(
          "/v1/projects/\(projectID)/media/\(mediaID)/clips", method: "POST",
          body: ["start": inPoint, "end": outPoint, "seed": true])
        onNew?(clip)
        selection = clip.id
        await onCreate()
      }
      busy = false
    }
  }
}
