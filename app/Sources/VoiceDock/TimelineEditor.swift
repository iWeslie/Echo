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
    guard end-start >= 0.1 else { return self }
    var next: [StudioRange] = []
    for r in ranges {
      if r.end <= start || r.start >= end { next.append(r);continue }
      if start-r.start >= 0.1 { next.append(StudioRange(start:r.start,end:start,selected:r.selected)) }
      if r.end-end >= 0.1 { next.append(StudioRange(start:end,end:r.end,selected:r.selected)) }
    }
    next.append(StudioRange(start:start,end:end))
    return Self(ranges:next.sorted { $0.start < $1.start })
  }
  func removing(id:String) -> Self { Self(ranges:ranges.filter { $0.id != id }) }
  func cutting(at time: Double, duration: Double) -> Self {
    let containing=ranges.first { $0.start < time && $0.end > time }
    let a=containing?.start ?? ranges.filter { $0.end <= time }.map(\.end).max() ?? 0
    let b=containing?.end ?? ranges.filter { $0.start >= time }.map(\.start).min() ?? duration
    guard time-a >= 0.1, b-time >= 0.1 else { return self }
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
  @State private var focusedRange: String?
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
        Button { precision.toggle() } label: { Image(systemName:"clock") }
          .disabled(busy || review).help("输入精确入点和出点").popover(isPresented:$precision) {
            VStack(alignment:.leading,spacing:14) {
              Text("新建参考选区").font(.headline)
              TextField("入点（秒）",value:$inputStart,format:.number).accessibilityLabel("选区入点秒")
              TextField("出点（秒）",value:$inputEnd,format:.number).accessibilityLabel("选区出点秒")
              Button("添加选区") {
                state=state.adding(start:inputStart,end:inputEnd);precision=false
                seek(inputStart)
              }.disabled(busy || inputStart < 0 || inputEnd > duration || inputEnd-inputStart < 0.1)
            }.textFieldStyle(.roundedBorder).padding(20).frame(width:250)
          }
        Button("删除选区",systemImage:"trash") {
          deleteFocusedRange()
        }.labelStyle(.iconOnly).disabled(busy || review || focusedRange == nil).help("删除当前选区（Delete）")
        Spacer(minLength:4)
        Text(timecode(cursor)).font(.system(.caption,design:.monospaced)).monospacedDigit()
        Image(systemName:"minus.magnifyingglass").foregroundStyle(.secondary)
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
          .gesture(DragGesture(minimumDistance:0).onChanged { value in
            let eventType=NSApp.currentEvent?.type
            let pointerEvent=eventType == .leftMouseDown || eventType == .leftMouseDragged || eventType == .leftMouseUp
            guard !busy,original != nil || pointerEvent || NSEvent.pressedMouseButtons & 1 != 0 else { return }
            let a=seconds(value.startLocation.x,width:geo.size.width)
            let b=seconds(value.location.x,width:geo.size.width)
            if original == nil {
              store.debug.record("studio_gesture_begin",values:["ms":Int(b*1000),"buttons":Int(NSEvent.pressedMouseButtons),"source_pid":Int(NSApp.currentEvent?.cgEvent?.getIntegerValueField(.eventSourceUnixProcessID) ?? -1)])
              NSApp.keyWindow?.makeFirstResponder(nil)
              original=state;player.pause()
              if review { cursor=b;return }
              if tool == "select",value.startLocation.y >= 94,value.startLocation.y < 141,
                 let range=state.ranges.first(where: { a >= $0.start-8/geo.size.width*span && a <= $0.end+8/geo.size.width*span }) {
                if abs(a-range.start)/span*geo.size.width < 8 { trimID=range.id;trimEdge="start" }
                else if abs(a-range.end)/span*geo.size.width < 8 { trimID=range.id;trimEdge="end" }
              }
            }
            if review { cursor=b;return }
            if let id=trimID,let index=state.ranges.firstIndex(where: { $0.id == id }) {
              let sorted=state.ranges.sorted { $0.start < $1.start }
              let before=sorted.filter { $0.end <= state.ranges[index].start && $0.id != id }.map(\.end).max() ?? 0
              let after=sorted.filter { $0.start >= state.ranges[index].end && $0.id != id }.map(\.start).min() ?? duration
              if trimEdge == "start" { state.ranges[index].start=max(before,min(state.ranges[index].end-0.1,b)) }
              else { state.ranges[index].end=min(after,max(state.ranges[index].start+0.1,b)) }
            } else if tool == "range" { dragStart=min(a,b);dragEnd=max(a,b) }
            cursor=b
          }.onEnded { value in
            guard original != nil else { return }
            defer { original=nil;trimID=nil;trimEdge="";dragStart=nil;dragEnd=nil }
            guard !busy else { return }
            store.debug.record("studio_gesture_end",values:["buttons":Int(NSEvent.pressedMouseButtons)])
            let time=seconds(value.location.x,width:geo.size.width)
            if review {
              if value.location.y >= 147,let clip=clips.first(where: { Double($0.start_ms)/1000 <= time && Double($0.end_ms)/1000 >= time }) { selection=clip.id }
              seek(time);return
            }
            if let id=trimID { focusedRange=id;return }
            if tool == "blade" {
              state=state.cutting(at:time,duration:duration)
            } else if tool == "range",let a=dragStart,let b=dragEnd,b-a>=0.1 {
              state=state.adding(start:a,end:b);focusedRange=state.ranges.first { abs($0.start-a)<0.001 }?.id
            } else if value.location.y >= 147,
                      let clip=clips.first(where: { Double($0.start_ms)/1000 <= time && Double($0.end_ms)/1000 >= time }) {
              selection=clip.id;focusedRange=nil
            } else if let index=state.ranges.firstIndex(where: { $0.start<=time && $0.end>=time }) {
              if NSEvent.modifierFlags.contains(.command) { state.ranges[index].selected.toggle() }
              else { state.ranges[index].selected=true }
              focusedRange=state.ranges[index].id
            } else { focusedRange=nil }
            seek(time)
          })
          .accessibilityLabel("视频与声音时间线，范围工具拖动圈选，切分工具点击分割，选择工具点击高亮参考片段")
        .background(StudioTimelineInput(onSpace:onTogglePlayback,onDelete:{
          guard !busy,!review,focusedRange != nil else { return false }
          deleteFocusedRange();return true
        },onMagnify:{ delta,anchor in
          guard original == nil else { return }
          let next=viewport.magnifying(delta:delta,anchor:anchor);zoom=next.zoom;start=next.start
        },onScroll:{ delta,width in
          guard original == nil else { return }
          start=viewport.scrolling(delta:delta,width:width).start
        },onInputTrace:{ values in store.debug.record("studio_timeline_input",values:values) }))
      }.frame(minHeight:205,idealHeight:220,maxHeight:240)
      if zoom > 1 {
        Slider(value:$start,in:0...max(0.001,duration-span)).accessibilityLabel("时间线可见起点")
          .controlSize(.mini).padding(.horizontal,16)
      }
      HStack(spacing:14) {
        Text(review ? "点选候选片段，在上方核对原声与字幕" : tool == "blade" ? "点击切分；切换选择工具高亮目标声音" : tool == "select" ? "点击选择 · 拖动边缘裁剪 · ⌘点击切换参考" : "在画面或波形上拖动，圈选多段目标声音（每段 3–15 秒）")
          .font(.caption).foregroundStyle(.secondary).lineLimit(1)
        Spacer(minLength:0)
        Text("空格 播放/暂停 · Delete 删除 · 双指缩放/横移").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        legend("参考",.accentColor);legend("候选",.blue);legend("已接受",.green);legend("排除",.gray)
      }.padding(.horizontal,16).padding(.vertical,8)
      if let error { Text(error).font(.caption).foregroundStyle(.orange).padding(.horizontal,16) }
      ScrollView(.horizontal) {
        HStack(spacing:6) {
          ForEach(Array(state.ranges.enumerated()),id:\.element.id) { index,range in
            Button {
              guard !busy,let i=state.ranges.firstIndex(where: { $0.id == range.id }) else { return }
              NSApp.keyWindow?.makeFirstResponder(nil)
              if review { seek(range.start);return }
              if NSEvent.modifierFlags.contains(.command) { state.ranges[i].selected.toggle() }
              else { state.ranges[i].selected=true }
              focusedRange=range.id
              if range.start < start || range.end > finish { start=min(max(0,duration-span),max(0,range.start-1)) }
              seek(range.start)
            } label: {
              Label("\(index+1) · \(timecode(range.start))–\(timecode(range.end))",systemImage:range.selected ? "checkmark.circle.fill" : "circle")
                .font(.system(.caption2,design:.monospaced))
            }.tint(range.selected ? .accentColor : .secondary)
              .help(range.duration < 3 || range.duration > 15 ? "需要裁剪到 3–15 秒后匹配" : "点击选中，Delete 删除；⌘点击切换是否作为目标声音")
              .contextMenu {
                Button("删除选区",role:.destructive) { state.ranges.removeAll { $0.id == range.id } }
                  .disabled(busy || review)
              }
          }
        }.padding(.horizontal,16).padding(.bottom,9)
      }.frame(height:state.ranges.isEmpty ? 0 : 30)
    }.background(AppSurface.content)
      .onChange(of:state.ranges.map(\.id)) { _,ids in if let focusedRange,!ids.contains(focusedRange) { self.focusedRange=nil } }
      .onAppear { if review { tool="select" } }
      .onChange(of:review) { _,value in tool=value ? "select" : "range" }
      .task(id:windowID) {
        do {
          try await Task.sleep(for:.milliseconds(150))
          let next:WaveWindow=try await store.engine.get("/v1/projects/\(projectID)/media/\(mediaID)/waveform?start=\(start)&end=\(finish)&width=1400")
          guard !Task.isCancelled else { return };wave=next;error=nil
        } catch is CancellationError {} catch { self.error="正在准备波形；现在也可在画面轨上圈选。" }
      }
      .onChange(of:zoom) { _,_ in start=min(start,max(0,duration-span)) }
      .onReceive(Timer.publish(every:0.1,on:.main,in:.common).autoconnect()) { _ in
        let time=player.currentTime().seconds
        if original == nil,time.isFinite { cursor=time }
      }
  }
  private func deleteFocusedRange() {
    guard !busy,!review,let focusedRange else { return }
    state=state.removing(id:focusedRange);self.focusedRange=nil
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
    onInteract();player.pause();player.seek(to:CMTime(seconds:time,preferredTimescale:16000),toleranceBefore:.zero,toleranceAfter:.zero) }
  private func timecode(_ t:Double) -> String { String(format:"%02d:%02d.%01d",Int(max(0,t))/60,Int(max(0,t))%60,Int(max(0,t)*10)%10) }
  private func timelineCanvas(size:CGSize) -> some View {
    Canvas { context,size in
      func x(_ t:Double) -> Double { (t-start)/max(0.001,finish-start)*size.width }
      func box(_ a:Double,_ b:Double,_ y:Double,_ h:Double) -> CGRect {
        CGRect(x:max(0,x(a)),y:y,width:max(1,min(size.width,x(b))-max(0,x(a))),height:h)
      }
      let interval=max(0.1,pow(10,floor(log10(max(1,span/8)))))
      let step=span/interval>18 ? interval*5 : interval
      for t in stride(from:ceil(start/step)*step,through:finish,by:step) {
        let px=x(t);var p=Path();p.move(to:CGPoint(x:px,y:19));p.addLine(to:CGPoint(x:px,y:size.height))
        context.stroke(p,with:.color(.secondary.opacity(0.12)),lineWidth:1)
        context.draw(Text(timecode(t)).font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary),at:CGPoint(x:px+3,y:10),anchor:.leading)
      }
      if let wave, abs(wave.start-start)<0.01,abs(wave.end-finish)<0.05 {
        var p=Path()
        for (i,pair) in wave.peaks.enumerated() where pair.count == 2 {
          let px=Double(i)/Double(max(1,wave.peaks.count-1))*size.width
          p.move(to:CGPoint(x:px,y:83-pair[0]*10));p.addLine(to:CGPoint(x:px,y:83-pair[1]*10))
        };context.stroke(p,with:.color(.secondary.opacity(0.7)),lineWidth:1)
      }
      for (index,r) in state.ranges.enumerated() where r.end>=start && r.start<=finish {
        let rect=box(r.start,r.end,99,36)
        context.fill(Path(roundedRect:rect,cornerRadius:4),with:.color(r.selected ? .accentColor.opacity(0.3) : .secondary.opacity(0.12)))
        context.stroke(Path(roundedRect:rect,cornerRadius:4),with:.color(r.id == focusedRange ? .yellow : r.selected ? .accentColor : .secondary.opacity(0.4)),lineWidth:r.id == focusedRange ? 2.5 : r.selected ? 2 : 1)
        context.draw(Text("\(r.selected ? "✓ " : "")\(index+1)").font(.system(size:10,weight:.semibold)),at:CGPoint(x:rect.minX+5,y:rect.midY),anchor:.leading)
        if r.id == focusedRange {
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
          context.draw(Text(excluded ? "× \((c.quality_issues ?? []).first ?? "已拒绝")" : String(c.text.prefix(max(1,Int(rect.width/11))))).font(.system(size:10)),at:CGPoint(x:rect.minX+5,y:rect.midY),anchor:.leading)
        }
      }
      if let a=dragStart,let b=dragEnd {
        let rect=box(a,b,28,111)
        context.fill(Path(rect),with:.color(.accentColor.opacity(0.2)));context.stroke(Path(rect),with:.color(.accentColor),lineWidth:1)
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
}

struct StudioTimelineInput:NSViewRepresentable {
  var onSpace:()->Void
  var onDelete:()->Bool
  var onMagnify:(Double,Double)->Void
  var onScroll:(Double,Double)->Void
  var onInputTrace:([String:Int])->Void = { _ in }
  func makeNSView(context:Context)->StudioTimelineInputView { StudioTimelineInputView() }
  func updateNSView(_ view:StudioTimelineInputView,context:Context) {
    view.onSpace=onSpace;view.onDelete=onDelete;view.onMagnify=onMagnify;view.onScroll=onScroll;view.onInputTrace=onInputTrace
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
  private var lastInputTrace=0.0
  private var monitor:Any?
  override func hitTest(_ point:NSPoint)->NSView? { nil }
  override func viewDidMoveToWindow() {
    super.viewDidMoveToWindow();stopMonitoring()
    guard window != nil else { return }
    monitor=NSEvent.addLocalMonitorForEvents(matching:[.keyDown,.magnify,.scrollWheel]) { [weak self] event in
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
    return nil
  }
  func handle(_ event:NSEvent)->NSEvent? {
    guard let window,!isHiddenOrHasHiddenAncestor,window.attachedSheet == nil else { return event }
    let matchesWindow=event.window === window
    guard matchesWindow || (event.window == nil && NSApp.keyWindow === window && event.type != .keyDown) else { return event }
    if event.type == .keyDown {
      let editing=window.firstResponder is NSTextView || window.firstResponder is NSTextField
      guard let command=Self.keyCommand(event,editingText:editing) else { return event }
      if event.isARepeat { return nil }
      if command == "play" { onSpace();return nil }
      if onDelete() { return nil };return event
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
