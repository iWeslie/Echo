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
        Text(span < 1 ? String(format: "%.0f ms", span * 1000) : String(format: String(localized: "%.1f 秒"), span))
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
            "· \((window.end - window.start) * Double(window.sample_rate) / Double(max(1, window.peaks.count)) <= 1.01 ? String(localized: "逐采样") : String(localized: "分层波形"))"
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
          .help("播放或暂停（空格）；J、K、L 控制回放，I、O 标记入点和出点")
        if !compactControls {
          Text("拖动圈选").font(.caption).foregroundStyle(.secondary)
        } else if outPoint <= inPoint {
          Text("拖动选择对白，可多选短句").font(.caption).foregroundStyle(.secondary)
        }
        Spacer()
        if outPoint > inPoint {
          Text("\(outPoint-inPoint,specifier:"%.3f") 秒").font(
            .system(size: 10, design: .monospaced))
          if selected != nil && !compactControls {
            Button("应用裁剪") { applyTrim() }.disabled(
              busy || outPoint - inPoint < 0.1 || outPoint - inPoint > 30)
          }
          Button("设为目标声音") { createClip() }.disabled(
            busy || outPoint - inPoint < 0.1 || outPoint - inPoint > 30)
          Button {
            inPoint = 0
            outPoint = 0
          } label: {
            Image(systemName: "xmark.circle")
          }.buttonStyle(.plain).accessibilityLabel("清除选区").help("清除选区")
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
      $0.speaker_cluster == speaker && $0.dur_s > 0 && ($0.overlap ?? 0) == 0
    }.sorted { ($0.snr_db ?? 0) > ($1.snr_db ?? 0) }.prefix(3)
    guard !candidates.isEmpty else {
      failure = String(localized: "这个说话人没有可用的无重叠片段。")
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
      error = String(localized: "这条轨道还没有生成")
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

/// Source-time edits are independent of recognition. Selecting a reference never loads a model.
struct StudioRange: Codable, Identifiable, Equatable, Sendable {
  var id = UUID().uuidString
  var start: Double
  var end: Double
  var selected = true
  var duration: Double { end-start }
}
struct StudioTimelineState: Codable, Equatable, Sendable {
  var ranges: [StudioRange] = []
  var selected: [StudioRange] { ranges.filter(\.selected) }
  func adding(start: Double, end: Double) -> Self {
    guard end-start >= 0.001 else { return self }
    var next: [StudioRange] = []
    for r in ranges {
      if r.end <= start || r.start >= end { next.append(r);continue }
      if start-r.start >= 0.001 { next.append(StudioRange(start:r.start,end:start,selected:r.selected)) }
      if r.end-end >= 0.001 { next.append(StudioRange(start:end,end:r.end,selected:r.selected)) }
    }
    next.append(StudioRange(start:start,end:end))
    return Self(ranges:next.sorted { $0.start < $1.start })
  }
  func removing(id:String) -> Self { removing(ids:[id]) }
  func removing(ids:Set<String>) -> Self { Self(ranges:ranges.filter { !ids.contains($0.id) }) }
  func cutting(at time: Double, duration: Double) -> Self {
    let containing=ranges.first { $0.start < time && $0.end > time }
    let a=containing?.start ?? ranges.filter { $0.end <= time }.map(\.end).max() ?? 0
    let b=containing?.end ?? ranges.filter { $0.start >= time }.map(\.start).min() ?? duration
    guard time-a >= 0.001, b-time >= 0.001 else { return self }
    var next=ranges.filter { $0.id != containing?.id }
    next += [StudioRange(start:a,end:time,selected:containing?.selected ?? false),
             StudioRange(start:time,end:b,selected:containing?.selected ?? false)]
    return Self(ranges:next.sorted { $0.start < $1.start })
  }
}

struct StudioSourceTimeline: View {
  @EnvironmentObject private var store: AppState
  let projectID: String
  let mediaID: String
  let source: URL
  let duration: Double
  let player: AVPlayer
  let clips: [Clip]
  @Binding var state: StudioTimelineState
  @Binding var selection: String?
  var busy = false
  var review = false
  var followPlayback = false
  var matched: Set<String> = []
  var waveRevision = 0
  var onInteract: () -> Void = {}
  var onPlay: (Clip) -> Void
  var onTogglePlayback: () -> Void = {}
  @State private var tool = "range"
  @State private var zoom = 1.0
  @State private var start = 0.0
  @State private var cursor = 0.0
  @State private var dragStart: Double?
  @State private var dragEnd: Double?
  @State private var trimID: String?
  @State private var trimEdge = ""
  @State private var original: StudioTimelineState?
  @State private var wave: WaveWindow?
  @State private var error: String?
  @State private var inputStart = 0.0
  @State private var inputEnd = 5.0
  @State private var precision = false
  @State private var focusedRanges:Set<String> = []
  @State private var selectionOrigin:Set<String> = []
  @State private var marquee: CGRect?
  @State private var additiveSelection=false
  @State private var dragUpdates=0
  @State private var dragPreviewChanges=0
  @State private var dragSeekStart=0
  @State private var dragPreviewTime=0.0
  @State private var markIn:Double?
  @State private var frameClock=StudioFrameClock()
  @State private var scrubber=StudioScrubber()
  @State private var inputController=StudioTimelineInputController()
  private var viewport: StudioTimelineViewport { StudioTimelineViewport(duration:duration,start:start,zoom:zoom) }
  private var span: Double { viewport.span }
  private var finish: Double { min(duration,start+span) }
  private var windowID: String { "\(mediaID)-\(start)-\(finish)-\(waveRevision)" }
  var body: some View {
    VStack(spacing:0) {
      HStack(spacing:12) {
        Picker("时间线工具",selection:$tool) {
          Label("选择",systemImage:"cursorarrow").tag("select")
          Label("范围",systemImage:"selection.pin.in.out").tag("range")
          Label("切分",systemImage:"scissors").tag("blade")
        }.pickerStyle(.segmented).labelsHidden().frame(width:210).disabled(busy || review)
          .help("选择：点选或框选选区；范围：拖动圈出目标声音；切分：点击切开选区")
        Button("精确入点与出点",systemImage:"clock") { precision.toggle() }.labelStyle(.iconOnly)
          .disabled(busy || review).help("输入精确入点和出点").popover(isPresented:$precision) {
            VStack(alignment:.leading,spacing:14) {
              VStack(alignment:.leading,spacing:4) {
                Text("新建选区").font(.headline)
                Text("输入入点和出点，把这一段设为目标声音。").font(.callout).foregroundStyle(.secondary)
                  .fixedSize(horizontal:false,vertical:true)
              }
              TextField("入点（秒）",value:$inputStart,format:.number).accessibilityLabel("选区入点秒")
              TextField("出点（秒）",value:$inputEnd,format:.number).accessibilityLabel("选区出点秒")
              Button("添加选区") {
                state=state.adding(start:inputStart,end:inputEnd);precision=false
                focusedRanges=Set(state.ranges.filter { abs($0.start-inputStart)<0.000001 }.map(\.id));inputController.focus()
                seek(inputStart)
              }.disabled(busy || inputStart < 0 || inputEnd > duration || inputEnd-inputStart < 0.001)
            }.textFieldStyle(.roundedBorder).padding(20).frame(width:250)
          }
        Button("删除选区",systemImage:"trash") {
          deleteFocusedRanges()
        }.labelStyle(.iconOnly).disabled(busy || review || focusedRanges.isEmpty).help(StudioShortcut.deleteRange.hint)
        Button("标记入点",systemImage:"i.square") { markInput() }.labelStyle(.iconOnly).disabled(busy || review).help(StudioShortcut.markIn.hint)
        Button("标记出点",systemImage:"o.square") { markOutput() }.labelStyle(.iconOnly).disabled(busy || review).help(StudioShortcut.markOut.hint)
        Spacer(minLength:4)
        Text(timecode(cursor)).font(.system(.caption,design:.monospaced)).monospacedDigit()
          .lineLimit(1).fixedSize()
          .help("当前帧时间码（时:分:秒:帧）；按 \(StudioShortcut.previousFrame.key) 或 \(StudioShortcut.nextFrame.key) 逐帧移动")
        Image(systemName:"minus.magnifyingglass").foregroundStyle(.secondary).accessibilityHidden(true)
        Slider(value:Binding(get:{ log2(zoom) },set:{ setZoom(pow(2,$0),anchor:0.5) }),in:0...log2(viewport.maximumZoom)).frame(width:100)
          .accessibilityLabel("时间线缩放")
        Button("全片") { zoom=1;start=0 }.controlSize(.small)
      }.controlSize(.small).padding(.horizontal,16).padding(.vertical,10)
      Divider()
      GeometryReader { geo in
        ZStack(alignment:.topLeading) {
          AppSurface.content
          StudioFilmstrip(source:source,player:player,start:start,end:finish)
            .frame(height:44).padding(.top,28).allowsHitTesting(false).accessibilityHidden(true)
          timelineCanvas(size:geo.size)
        }.clipped().contentShape(Rectangle())
          .gesture(DragGesture(minimumDistance:0).onChanged { updateGesture($0,size:geo.size) }
            .onEnded { finishGesture($0,size:geo.size) })
          .accessibilityLabel("视频与声音时间线，上方画面条只移动播放线，下方声音区域拖动圈选")
        .background(StudioTimelineInput(onSpace:onTogglePlayback,onDelete:{
          guard !busy,!review,!focusedRanges.isEmpty else { return false }
          deleteFocusedRanges();return true
        },onMagnify:{ delta,anchor in
          guard original == nil else { return }
          let next=viewport.magnifying(delta:delta,anchor:anchor);zoom=next.zoom;start=next.start
        },onScroll:{ delta,width in
          guard original == nil else { return }
          start=viewport.scrolling(delta:delta,width:width).start
        },onInputTrace:{ values in store.debug.record("studio_timeline_input",values:values) },controller:inputController,onCommand:handleCommand))
      }.frame(minHeight:205,idealHeight:220,maxHeight:240)
      if zoom > 1 {
        Slider(value:$start,in:0...max(0.001,duration-span)).accessibilityLabel("时间线可见起点")
          .controlSize(.mini).padding(.horizontal,16)
      }
      HStack(spacing:14) {
        Text(review ? "只显示匹配声音 · 点选片段核对原声与字幕" : tool == "blade" ? "下方点击切分 · 上方拖动移动播放线" : tool == "select" ? "下方框选多段 · 拖动边缘裁剪" : "上方拖动移动播放线 · 下方圈选同一角色的清晰对白")
          .font(.caption).foregroundStyle(.secondary).lineLimit(1)
        Spacer(minLength:0)
        if !focusedRanges.isEmpty { Text("已选 \(focusedRanges.count) 段").font(.caption2).foregroundStyle(.yellow) }
        legend(String(localized: "目标声音"),.accentColor);legend(String(localized: "匹配"),.blue);legend(String(localized: "已接受"),.green)
      }.padding(.horizontal,16).padding(.vertical,8)
      if let error { Text(error).font(.caption).foregroundStyle(.orange).padding(.horizontal,16) }
      ScrollView(.horizontal) {
        HStack(spacing:6) {
          ForEach(Array(state.ranges.enumerated()).filter { !review || $0.element.selected },id:\.element.id) { index,range in
            Button {
              guard !busy,let i=state.ranges.firstIndex(where: { $0.id == range.id }) else { return }
              inputController.focus()
              if review { seek(range.start);return }
              chooseRange(at:i,additive:inputController.isAdditiveSelection)
              if range.start < start || range.end > finish { start=min(max(0,duration-span),max(0,range.start-1)) }
              seek(range.start)
            } label: {
              Label("\(index+1) · \(timecode(range.start))–\(timecode(range.end))",systemImage:range.selected ? "checkmark.circle.fill" : "circle")
                .font(.system(.caption2,design:.monospaced))
            }.tint(range.selected ? .accentColor : .secondary)
              .help("点击选中；按住 ⌘ 或 ⇧ 点击可多选；按 Delete 删除所选选区")
              .contextMenu {
                Button(range.selected ? "取消目标声音" : "设为目标声音") {
                  if let i=state.ranges.firstIndex(where:{ $0.id == range.id }) { state.ranges[i].selected.toggle() }
                }.disabled(busy || review)
                Button("删除选区",role:.destructive) { state=state.removing(id:range.id) }
                  .disabled(busy || review)
              }
          }
        }.padding(.horizontal,16).padding(.bottom,9)
      }.frame(height:state.ranges.isEmpty ? 0 : 30)
    }.background(AppSurface.content)
      .onChange(of:state.ranges.map(\.id)) { _,ids in focusedRanges.formIntersection(Set(ids)) }
      .task(id:source) { frameClock=await StudioFrameClock.load(source:source) }
      .onDisappear { scrubber.cancel() }
      .onAppear { if review { tool="select";revealSelectedClip() } }
      .onChange(of:review) { _,value in tool=value ? "select" : "range";if value { revealSelectedClip() } }
      .onChange(of:selection) { _,_ in revealSelectedClip() }
      .onChange(of:followPlayback) { _,_ in revealSelectedClip() }
      .task(id:windowID) {
        do {
          try await Task.sleep(for:.milliseconds(150))
          let next:WaveWindow=try await store.engine.get("/v1/projects/\(projectID)/media/\(mediaID)/waveform?start=\(start)&end=\(finish)&width=1400")
          guard !Task.isCancelled else { return };wave=next;error=nil
        } catch is CancellationError {} catch { self.error=String(localized: "正在准备波形，完成后可在下方声音区域圈选。") }
      }
      .onChange(of:zoom) { _,_ in start=min(start,max(0,duration-span)) }
      .onReceive(Timer.publish(every:0.1,on:.main,in:.common).autoconnect()) { _ in
        let time=player.currentTime().seconds
        if original == nil,!scrubber.isSeeking,time.isFinite { cursor=time }
        if followPlayback,original == nil { revealSelectedClip() }
      }
  }
  private func revealSelectedClip() {
    guard review,let clip=clips.first(where:{ $0.id == selection }) else { return }
    let a=Double(clip.start_sample ?? clip.start_ms*16)/16000
    let b=Double(clip.end_sample ?? clip.end_ms*16)/16000
    let next=viewport.revealing(start:a,end:b)
    guard next != viewport else { return }
    zoom=next.zoom;start=next.start
    store.debug.record("studio_timeline_reveal",values:["start_ms":Int(a*1000),"end_ms":Int(b*1000),
      "visible_start_ms":Int(next.start*1000),"visible_end_ms":Int((next.start+next.span)*1000)])
  }
  private func deleteFocusedRanges() {
    guard !busy,!review,!focusedRanges.isEmpty else { return }
    state=state.removing(ids:focusedRanges);focusedRanges=[]
  }
  private func chooseRange(at index:Int,additive:Bool) {
    let id=state.ranges[index].id
    if additive {
      if focusedRanges.contains(id) { focusedRanges.remove(id) } else { focusedRanges.insert(id);state.ranges[index].selected=true }
    } else { focusedRanges=[id];state.ranges[index].selected=true }
  }
  private func handleCommand(_ command:String)->Bool {
    if command == "left" || command == "right" { stepFrame(command == "left" ? -1 : 1);return true }
    guard !busy else { return false }
    guard !review else { return false }
    if command == "in" { markInput();return true }
    if command == "out" { markOutput();return true }
    return false
  }
  private func markInput() {
    guard !busy,!review else { return };inputController.focus();markIn=frameClock.position(cursor,duration:duration)
  }
  private func markOutput() {
    guard !busy,!review else { return };inputController.focus()
    guard let range=frameClock.markedRange(inPoint:markIn ?? 0,outPoint:cursor,duration:duration) else {
      error=String(localized: "请将出点移到入点之后。");return
    }
    let a=range.lowerBound,b=range.upperBound
    state=state.adding(start:a,end:b);focusedRanges=Set(state.ranges.filter { abs($0.start-a)<0.000001 }.map(\.id))
    markIn=nil;error=nil
  }
  private func stepFrame(_ direction:Int) {
    inputController.focus();onInteract();player.pause()
    let target=frameClock.stepping(cursor,by:direction,duration:duration)
    cursor=target;scrubber.seek(player,to:frameClock.time(target),exact:true)
    revealCursor()
  }
  private func revealCursor() {
    if cursor<start { start=cursor }
    else if cursor>finish { start=max(0,min(duration-span,cursor-span*0.8)) }
  }
  private func updateGesture(_ value:DragGesture.Value,size:CGSize) {
    let eventType=NSApp.currentEvent?.type
    let pointerEvent=eventType == .leftMouseDown || eventType == .leftMouseDragged || eventType == .leftMouseUp
    guard StudioTimelineSelection.canStartGesture(startY:value.startLocation.y,editingBusy:busy),
      original != nil || pointerEvent || NSEvent.pressedMouseButtons & 1 != 0 else { return }
    let a=frameClock.position(seconds(value.startLocation.x,width:size.width),duration:duration)
    let b=frameClock.position(seconds(value.location.x,width:size.width),duration:duration)
    if original == nil {
      inputController.focus();onInteract();player.pause();original=state
      dragUpdates=0;dragPreviewChanges=0;dragSeekStart=scrubber.issuedSeeks;dragPreviewTime=player.currentTime().seconds
      selectionOrigin=focusedRanges;additiveSelection=inputController.isAdditiveSelection
      if !review,tool == "select",value.startLocation.y >= 99,value.startLocation.y<135,
         let r=state.ranges.first(where:{ a >= $0.start-8/size.width*span && a <= $0.end+8/size.width*span }) {
        if abs(a-r.start)/span*size.width<8 { trimID=r.id;trimEdge="start" }
        else if abs(a-r.end)/span*size.width<8 { trimID=r.id;trimEdge="end" }
      }
    }
    dragUpdates+=1
    let previewTime=player.currentTime().seconds
    if previewTime.isFinite,abs(previewTime-dragPreviewTime)>0.000001 { dragPreviewChanges+=1;dragPreviewTime=previewTime }
    cursor=b;scrubber.seek(player,to:frameClock.time(b),exact:false)
    if review || StudioTimelineSelection.scrubOnly(startY:value.startLocation.y) { return }
    if let id=trimID,let index=state.ranges.firstIndex(where:{ $0.id == id }) {
      let r=state.ranges[index]
      let before=state.ranges.filter { $0.end<=r.start && $0.id != id }.map(\.end).max() ?? 0
      let after=state.ranges.filter { $0.start>=r.end && $0.id != id }.map(\.start).min() ?? duration
      if trimEdge == "start" { state.ranges[index].start=max(before,min(r.end-frameClock.seconds,b)) }
      else { state.ranges[index].end=min(after,max(r.start+frameClock.seconds,b)) }
      focusedRanges=[id]
    } else if tool == "range" { dragStart=min(a,b);dragEnd=max(a,b) }
    else if tool == "select",abs(value.translation.width)+abs(value.translation.height)>3 {
      let rect=CGRect(x:min(value.startLocation.x,value.location.x),y:min(value.startLocation.y,value.location.y),
        width:abs(value.translation.width),height:max(1,abs(value.translation.height)))
      marquee=rect
      let ids=StudioTimelineSelection.intersecting(state.ranges,rect:rect,start:start,span:finish-start,width:size.width)
      focusedRanges=additiveSelection ? selectionOrigin.union(ids) : ids
    }
  }
  private func finishGesture(_ value:DragGesture.Value,size:CGSize) {
    guard original != nil else { return }
    if abs(value.translation.width)+abs(value.translation.height)>3 {
      store.debug.record("studio_drag_complete",values:["updates":dragUpdates,"preview_changes_during_drag":dragPreviewChanges,
        "seeks_started":scrubber.issuedSeeks-dragSeekStart,"additive":additiveSelection ? 1 : 0])
    }
    defer { original=nil;trimID=nil;trimEdge="";dragStart=nil;dragEnd=nil;marquee=nil }
    let time=frameClock.position(seconds(value.location.x,width:size.width),duration:duration)
    if StudioTimelineSelection.scrubOnly(startY:value.startLocation.y) { seek(time);return }
    guard !busy else { return }
    if review {
      if value.location.y>=147,let clip=clips.first(where:{ Double($0.start_ms)/1000<=time && Double($0.end_ms)/1000>=time }) { selection=clip.id }
    } else if trimID != nil { /* The edge edit has already been applied. */ }
    else if tool == "blade" { state=state.cutting(at:time,duration:duration);focusedRanges=[] }
    else if tool == "range",let a=dragStart,let b=dragEnd,b-a>=0.001 {
      state=state.adding(start:a,end:b);focusedRanges=Set(state.ranges.filter { abs($0.start-a)<0.000001 }.map(\.id))
    } else if marquee != nil {
      for i in state.ranges.indices where focusedRanges.contains(state.ranges[i].id) { state.ranges[i].selected=true }
    } else if value.location.y>=147,let clip=clips.first(where:{ Double($0.start_ms)/1000<=time && Double($0.end_ms)/1000>=time }) {
      selection=clip.id;focusedRanges=[]
    } else if let index=state.ranges.firstIndex(where:{ $0.start<=time && $0.end>=time }) { chooseRange(at:index,additive:additiveSelection) }
    else { focusedRanges=[] }
    seek(time)
  }
  private func setZoom(_ value:Double,anchor:Double) {
    let next=viewport.settingZoom(value,anchor:anchor);zoom=next.zoom;start=next.start
  }
  private func legend(_ title:String,_ color:Color) -> some View {
    HStack(spacing:4) { Circle().fill(color).frame(width:5,height:5);Text(title) }.font(.caption2).foregroundStyle(.secondary)
  }
  private func seconds(_ x:Double,width:Double) -> Double { max(0,min(duration,start+max(0,min(1,x/width))*(finish-start))) }
  private func seek(_ time:Double) {
    store.debug.record("studio_manual_seek",values:["ms":Int(time*1000),"buttons":Int(NSEvent.pressedMouseButtons),"source_pid":Int(NSApp.currentEvent?.cgEvent?.getIntegerValueField(.eventSourceUnixProcessID) ?? -1)])
    onInteract();player.pause();cursor=time;scrubber.seek(player,to:frameClock.time(time),exact:true) }
  private func timecode(_ t:Double) -> String { frameClock.timecode(t) }
  private func timelineCanvas(size:CGSize) -> some View {
    Canvas { context,size in
      func x(_ t:Double) -> Double { (t-start)/max(0.001,finish-start)*size.width }
      func box(_ a:Double,_ b:Double,_ y:Double,_ h:Double) -> CGRect {
        CGRect(x:max(0,x(a)),y:y,width:max(1,min(size.width,x(b))-max(0,x(a))),height:h)
      }
      // Pick the smallest "nice" interval whose labels cannot collide at this zoom.
      let pointsPerSecond=size.width/max(0.001,finish-start)
      let step=StudioRuler.step(pointsPerSecond:pointsPerSecond,frameSeconds:frameClock.seconds)
      for t in stride(from:ceil(start/step)*step,through:finish,by:step) {
        let px=x(t);var p=Path();p.move(to:CGPoint(x:px,y:19));p.addLine(to:CGPoint(x:px,y:size.height))
        context.stroke(p,with:.color(.secondary.opacity(0.12)),lineWidth:1)
        context.draw(Text(StudioRuler.label(t,step:step,duration:duration,frameClock:frameClock)).font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary),at:CGPoint(x:px+3,y:10),anchor:.leading)
      }
      if let wave, abs(wave.start-start)<0.01,abs(wave.end-finish)<0.05 {
        var p=Path()
        for (i,pair) in wave.peaks.enumerated() where pair.count == 2 {
          let px=Double(i)/Double(max(1,wave.peaks.count-1))*size.width
          p.move(to:CGPoint(x:px,y:83-pair[0]*10));p.addLine(to:CGPoint(x:px,y:83-pair[1]*10))
        };context.stroke(p,with:.color(.secondary.opacity(0.7)),lineWidth:1)
      }
      for (index,r) in state.ranges.enumerated() where r.end>=start && r.start<=finish && (!review || r.selected) {
        let rect=box(r.start,r.end,99,36)
        context.fill(Path(roundedRect:rect,cornerRadius:4),with:.color(r.selected ? .accentColor.opacity(0.3) : .secondary.opacity(0.12)))
        context.stroke(Path(roundedRect:rect,cornerRadius:4),with:.color(focusedRanges.contains(r.id) ? .yellow : r.selected ? .accentColor : .secondary.opacity(0.4)),lineWidth:focusedRanges.contains(r.id) ? 2.5 : r.selected ? 2 : 1)
        context.draw(Text("\(r.selected ? "✓ " : "")\(index+1)").font(.system(size:10,weight:.semibold)),at:CGPoint(x:rect.minX+5,y:rect.midY),anchor:.leading)
        if focusedRanges.contains(r.id) {
          context.fill(Path(CGRect(x:rect.minX+2,y:rect.minY+10,width:2,height:16)),with:.color(.accentColor))
          context.fill(Path(CGRect(x:rect.maxX-4,y:rect.minY+10,width:2,height:16)),with:.color(.accentColor))
        }
      }
      for c in clips where Double(c.end_ms)/1000>=start && Double(c.start_ms)/1000<=finish {
        let excluded = !(c.quality_issues ?? []).isEmpty || c.status == "rejected"
        let color:Color=excluded ? .gray : c.status == "accepted" ? .green : matched.contains(c.id) ? .blue : .secondary
        let rect=box(Double(c.start_ms)/1000,Double(c.end_ms)/1000,151,40)
        context.fill(Path(roundedRect:rect,cornerRadius:4),with:.color(color.opacity(c.id == selection ? 0.55 : 0.25)))
        context.stroke(Path(roundedRect:rect,cornerRadius:4),with:.color(c.id == selection ? .primary : color.opacity(0.6)),lineWidth:c.id == selection ? 2 : 1)
        if rect.width>30 {
          context.draw(Text(excluded ? "× \((c.quality_issues ?? []).first ?? String(localized: "已拒绝"))" : String(c.text.prefix(max(1,Int(rect.width/11))))).font(.system(size:10)),at:CGPoint(x:rect.minX+5,y:rect.midY),anchor:.leading)
        }
      }
      if let a=dragStart,let b=dragEnd {
        let rect=box(a,b,73,66)
        context.fill(Path(rect),with:.color(.accentColor.opacity(0.2)));context.stroke(Path(rect),with:.color(.accentColor),lineWidth:1)
      }
      if let marquee { context.fill(Path(marquee),with:.color(.yellow.opacity(0.12)));context.stroke(Path(marquee),with:.color(.yellow),style:StrokeStyle(lineWidth:1,dash:[4,3])) }
      if let markIn {
        var marker=Path();marker.move(to:CGPoint(x:x(markIn),y:24));marker.addLine(to:CGPoint(x:x(markIn),y:194))
        context.stroke(marker,with:.color(.yellow),lineWidth:2)
      }
      var p=Path();p.move(to:CGPoint(x:x(cursor),y:22));p.addLine(to:CGPoint(x:x(cursor),y:194))
      context.stroke(p,with:.color(.red),lineWidth:1)
    }.allowsHitTesting(false)
  }
}

/// Viewport calculations preserve source time below the pointer while zooming.
struct StudioTimelineViewport: Equatable {
  let duration:Double
  var start:Double
  var zoom:Double
  var maximumZoom:Double { max(2,min(32768,max(0.1,duration)/0.1)) }
  var span:Double { max(0.1,duration/max(1,zoom)) }
  func settingZoom(_ value:Double,anchor:Double) -> Self {
    guard value.isFinite,anchor.isFinite else { return self }
    let fraction=max(0,min(1,anchor)),time=start+span*fraction
    var next=self;next.zoom=max(1,min(maximumZoom,value))
    next.start=max(0,min(max(0,duration-next.span),time-next.span*fraction))
    return next
  }
  func magnifying(delta:Double,anchor:Double) -> Self {
    guard delta.isFinite else { return self }
    return settingZoom(zoom*exp(max(-2,min(2,delta))*2),anchor:anchor)
  }
  func scrolling(delta:Double,width:Double) -> Self {
    guard delta.isFinite,width.isFinite,width>0 else { return self }
    var next=self;next.start=max(0,min(max(0,duration-span),start-delta/width*span));return next
  }
  func revealing(start a:Double,end b:Double) -> Self {
    guard duration.isFinite,duration>0,a.isFinite,b.isFinite,b>a else { return self }
    let low=max(0,min(duration,a)),high=max(low,min(duration,b))
    guard high>low else { return self }
    var next=self
    // Keep the user's scale unless the whole clip cannot fit. Leave breathing
    // room at each edge and page once, rather than scrolling every video frame.
    let required=min(duration,max(0.1,(high-low)*1.25))
    if required>span { next.zoom=max(1,duration/required) }
    let margin=next.span*0.08
    if low<next.start+margin || high>next.start+next.span-margin {
      next.start=max(0,min(max(0,duration-next.span),(low+high-next.span)/2))
    }
    return next
  }
}

struct StudioTimelineInput:NSViewRepresentable {
  var onSpace:()->Void
  var onDelete:()->Bool
  var onMagnify:(Double,Double)->Void
  var onScroll:(Double,Double)->Void
  var onInputTrace:([String:Int])->Void = { _ in }
  var controller:StudioTimelineInputController? = nil
  var onCommand:(String)->Bool = { _ in false }
  func makeNSView(context:Context)->StudioTimelineInputView {
    let view=StudioTimelineInputView();controller?.view=view;return view
  }
  func updateNSView(_ view:StudioTimelineInputView,context:Context) {
    view.onSpace=onSpace;view.onDelete=onDelete;view.onMagnify=onMagnify;view.onScroll=onScroll;view.onInputTrace=onInputTrace;view.onCommand=onCommand;controller?.view=view
  }
  static func dismantleNSView(_ view:StudioTimelineInputView,coordinator:()) { view.stopMonitoring() }
}

/// A window-local monitor leaves SwiftUI's range drags and text editors in their responder chains.
/// Only gestures above the timeline are consumed; no global input hooks are installed.
final class StudioTimelineInputView:NSView {
  var onSpace:()->Void = {}
  var onDelete:()->Bool = { false }
  var onMagnify:(Double,Double)->Void = { _,_ in }
  var onScroll:(Double,Double)->Void = { _,_ in }
  var onInputTrace:([String:Int])->Void = { _ in }
  var onCommand:(String)->Bool = { _ in false }
  var keyboardActive=true
  var selectionModifiers:NSEvent.ModifierFlags=[]
  override var acceptsFirstResponder:Bool { true }
  private var lastInputTrace=0.0
  private var monitor:Any?
  override func hitTest(_ point:NSPoint)->NSView? { nil }
  override func viewDidMoveToWindow() {
    super.viewDidMoveToWindow();stopMonitoring()
    guard window != nil else { return }
    monitor=NSEvent.addLocalMonitorForEvents(matching:[.keyDown,.magnify,.scrollWheel,.leftMouseDown]) { [weak self] event in
      let consumed=MainActor.assumeIsolated {
        guard let self else { return false };return self.handle(event) == nil
      }
      return consumed ? nil : event
    }
  }
  func stopMonitoring() { if let monitor { NSEvent.removeMonitor(monitor) };monitor=nil }
  static func keyCommand(_ event:NSEvent,editingText:Bool)->String? {
    guard event.type == .keyDown,!editingText,
          event.modifierFlags.intersection([.command,.control,.option,.shift]).isEmpty else { return nil }
    if event.keyCode == 49 { return "play" }
    if event.keyCode == 51 || event.keyCode == 117 { return "delete" }
    if event.keyCode == 123 { return "left" }
    if event.keyCode == 124 { return "right" }
    if event.keyCode == 34 { return "in" }
    if event.keyCode == 31 { return "out" }
    return nil
  }
  func handle(_ event:NSEvent)->NSEvent? {
    guard let window,!isHiddenOrHasHiddenAncestor,window.attachedSheet == nil else { return event }
    let matchesWindow=event.window === window
    guard matchesWindow || (event.window == nil && NSApp.keyWindow === window && event.type != .keyDown) else { return event }
    if event.type == .leftMouseDown {
      selectionModifiers=event.modifierFlags
      keyboardActive=bounds.contains(convert(event.locationInWindow,from:nil))
      if keyboardActive { window.makeFirstResponder(self) };return event
    }
    if event.type == .keyDown {
      selectionModifiers=event.modifierFlags
      let editing=window.firstResponder is NSTextView || window.firstResponder is NSTextField
      guard let command=Self.keyCommand(event,editingText:editing) else { return event }
      if command != "play",(!keyboardActive || window.firstResponder is NSTableView) { return event }
      if event.isARepeat,command != "left",command != "right" { return nil }
      if command == "play" { onSpace();return nil }
      if command == "delete" { return onDelete() ? nil : event }
      return onCommand(command) ? nil : event
    }
    let point=convert(matchesWindow ? event.locationInWindow : window.mouseLocationOutsideOfEventStream,from:nil)
    if Date.timeIntervalSinceReferenceDate-lastInputTrace > 0.3 {
      lastInputTrace=Date.timeIntervalSinceReferenceDate
      onInputTrace(["event":Int(event.type.rawValue),"window":matchesWindow ? 1 : 0,"inside":bounds.contains(point) ? 1 : 0,
        "dx":event.type == .scrollWheel ? Int(event.scrollingDeltaX*100) : 0,"dy":event.type == .scrollWheel ? Int(event.scrollingDeltaY*100) : 0,
        "legacy_dx":event.type == .scrollWheel ? Int(event.deltaX*100) : 0,"legacy_dy":event.type == .scrollWheel ? Int(event.deltaY*100) : 0])
    }
    guard bounds.contains(point),bounds.width>0 else { return event }
    if event.type == .magnify { onMagnify(Double(event.magnification),Double(point.x/bounds.width));return nil }
    if event.type == .scrollWheel {
      // Precise trackpad deltas already use points; legacy wheels use small line increments.
      let dx=abs(event.scrollingDeltaX)>0.001 ? event.scrollingDeltaX : event.deltaX
      let dy=abs(event.scrollingDeltaY)>0.001 ? event.scrollingDeltaY : event.deltaY
      let delta=abs(dx)>0.001 ? dx : event.modifierFlags.contains(.shift) ? dy : 0
      guard abs(delta)>0.001 else { return event }
      onScroll(Double(delta*(event.hasPreciseScrollingDeltas ? 1 : 12)),Double(bounds.width));return nil
    }
    return event
  }
}

struct StudioFrameClock {
  var step=CMTime(value:1,timescale:30)
  var seconds:Double { max(0.000001,step.seconds.isFinite ? step.seconds : 1/30) }
  func position(_ value:Double,duration:Double)->Double {
    guard value.isFinite,duration.isFinite else { return 0 }
    let last=max(0,ceil(duration/seconds)-1)
    return max(0,min(last,(value/seconds).rounded()))*seconds
  }
  func stepping(_ value:Double,by frames:Int,duration:Double)->Double {
    position(position(value,duration:duration)+Double(frames)*seconds,duration:duration)
  }
  func time(_ value:Double)->CMTime {
    let index=max(0,min(Double(Int32.max),(value/seconds).rounded()))
    return CMTimeMultiply(step,multiplier:Int32(index))
  }
  func markedRange(inPoint:Double,outPoint:Double,duration:Double)->Range<Double>? {
    let a=position(inPoint,duration:duration)
    let b=min(duration,position(outPoint,duration:duration)+seconds)
    guard b-a>=0.001 else { return nil }
    return a..<b
  }
  func timecode(_ value:Double)->String {
    let fps=max(1,Int((1/seconds).rounded()))
    let frame=max(0,Int((max(0,value)/seconds).rounded()))
    return String(format:"%02d:%02d:%02d:%02d",frame/(fps*3600),frame/(fps*60)%60,frame/fps%60,frame%fps)
  }
  static func load(source:URL) async -> Self {
    let asset=AVURLAsset(url:source)
    guard let track=try? await asset.loadTracks(withMediaType:.video).first else { return Self() }
    if let step=try? await track.load(.minFrameDuration),step.isNumeric,step.seconds>0 {
      return Self(step:step)
    }
    if let rate=try? await track.load(.nominalFrameRate),rate>0 {
      return Self(step:CMTime(seconds:1/Double(rate),preferredTimescale:60000))
    }
    return Self()
  }
}

enum StudioTimelineSelection {
  // Ruler + filmstrip are transport-only. The gesture's origin locks its role
  // until release, even if the pointer later crosses into another lane.
  static func scrubOnly(startY:CGFloat)->Bool { startY<73 }
  static func canStartGesture(startY:CGFloat,editingBusy:Bool)->Bool { !editingBusy || scrubOnly(startY:startY) }
  static func intersecting(_ ranges:[StudioRange],rect:CGRect,start:Double,span:Double,width:Double)->Set<String> {
    guard width>0,span>0 else { return [] }
    return Set(ranges.filter { range in
      let left=(range.start-start)/span*width,right=(range.end-start)/span*width
      let box=CGRect(x:max(0,left),y:99,width:max(0,min(width,right)-max(0,left)),height:36)
      return box.width>0 && box.intersects(rect)
    }.map(\.id))
  }
}

/// A slow decoder receives at most one current seek and one newest target.
/// The exact release target always replaces obsolete in-flight scrub requests.
@MainActor final class StudioScrubber {
  private struct Request { let player:AVPlayer;let time:CMTime;let exact:Bool }
  private var pending:Request?
  private var currentPlayer:AVPlayer?
  private var generation=0
  private(set) var isSeeking=false
  private(set) var issuedSeeks=0
  func seek(_ player:AVPlayer,to time:CMTime,exact:Bool) {
    let request=Request(player:player,time:time,exact:exact)
    if isSeeking { pending=request;return }
    perform(request)
  }
  private func perform(_ request:Request) {
    isSeeking=true;currentPlayer=request.player;issuedSeeks+=1
    let token=generation
    let tolerance=request.exact ? CMTime.zero : CMTime(seconds:1/60,preferredTimescale:60000)
    request.player.seek(to:request.time,toleranceBefore:tolerance,toleranceAfter:tolerance) { [weak self] _ in
      Task { @MainActor [weak self] in
        guard let self,self.generation == token else { return }
        self.isSeeking=false;self.currentPlayer=nil
        if let next=self.pending { self.pending=nil;self.perform(next) }
      }
    }
  }
  func cancel() {
    generation+=1;pending=nil;currentPlayer?.currentItem?.cancelPendingSeeks();currentPlayer=nil;isSeeking=false
  }
}

@MainActor final class StudioTimelineInputController {
  weak var view:StudioTimelineInputView?
  var isAdditiveSelection:Bool {
    let flags=view?.selectionModifiers ?? []
    return flags.contains(.command) || flags.contains(.shift)
  }
  func focus() { view?.keyboardActive=true;if let view { view.window?.makeFirstResponder(view) } }
}

/// Ruler ticks for the studio timeline: spacing adapts to zoom so labels never overlap,
/// and labels only show frames once a tick is shorter than a second.
enum StudioRuler {
  static let minimumLabelSpacing = 76.0
  static func step(pointsPerSecond: Double, frameSeconds: Double) -> Double {
    let frame = max(1.0 / 120, frameSeconds)
    let candidates = [frame, frame * 2, frame * 5, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
    return candidates.first { $0 * pointsPerSecond >= minimumLabelSpacing } ?? 7200
  }
  static func label(_ t: Double, step: Double, duration: Double, frameClock: StudioFrameClock) -> String {
    let whole = Int((t + 0.0005).rounded(.down))
    let hours = whole / 3600, minutes = (whole / 60) % 60, seconds = whole % 60
    let base = hours > 0 || duration >= 3600
      ? String(format: "%d:%02d:%02d", hours, minutes, seconds)
      : String(format: "%d:%02d", minutes, seconds)
    guard step < 1 else { return base }
    // Sub-second ticks append the frame number from the source's real frame clock.
    return base + ":" + (frameClock.timecode(t).split(separator: ":").last.map(String.init) ?? "00")
  }
}
