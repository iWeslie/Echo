import AVKit
import Charts
import SwiftUI

struct StudioView: View {
  @EnvironmentObject var store: AppState
  @State private var selected: String = ""
  @State private var name = ""
  @State private var adding = false
  var body: some View {
    VStack(alignment: .leading, spacing: 22) {
      HStack {
        Picker("项目", selection: $selected) {
          Text("选择项目").tag("")
          ForEach(store.projects) { Text($0.name).tag($0.id) }
        }.frame(maxWidth: 330)
        Spacer()
        Button("新建项目", systemImage: "plus") { adding = true }.buttonStyle(.borderedProminent)
      }
      if selected.isEmpty {
        Panel {
          VStack {
            EmptyState(
              icon: "slider.horizontal.3", title: "从声音的海洋里，找到一个人。",
              detail: "导入长音视频、选择种子、匹配与审听，再生成你的音色。原始文件保留在原处。 ")
            HStack(spacing: 30) {
              ForEach(["01  导入素材", "02  选取与审听", "03  生成音色"], id: \.self) {
                Text($0).font(.system(size: 11, weight: .medium, design: .rounded)).foregroundStyle(
                  .secondary)
              }
            }.padding(.bottom, 25)
          }
        }
      } else {
        StudioProjectView(projectID: selected).id(selected)
      }
    }.onAppear { if selected.isEmpty { selected = store.projects.first?.id ?? "" } }.alert(
      "新建工作室项目", isPresented: $adding
    ) {
      TextField("项目名称", text: $name)
      Button("取消", role: .cancel) {}
      Button("创建") {
        Task {
          await store.perform {
            let p: Project = try await store.engine.call(
              "/v1/projects", method: "POST", body: ["name": name])
            await store.refresh()
            selected = p.id
            name = ""
          }
        }
      }
    } message: {
      Text("一个项目对应一个目标音色，可以包含多集素材。")
    }
  }
}

struct StudioProjectView: View {
  @EnvironmentObject var store: AppState
  let projectID: String
  @State private var tab = "素材"
  @State private var media: [Media] = []
  @State private var clips: [Clip] = []
  @State private var selectedMedia = ""
  @State private var selectedClip = ""
  @State private var job: Job?
  @State private var clean = false
  @State private var single = false
  @State private var threshold = 0.65
  @State private var minDuration = 3.0
  @State private var filter = "all"
  @State private var peaks: [[Double]] = []
  @State private var creating = false
  @State private var trainingSheet = false
  @State private var player: AVAudioPlayer?
  @State private var preview: AVPlayer?
  @State private var editing: Clip?
  @State private var editText = ""
  @State private var trimStart = 0.0
  @State private var trimEnd = 0.0
  @State private var importPath = ""
  @State private var audioTracks: [String] = []
  @State private var audioStream = 0
  @State private var importing = false
  var current: Clip? { clips.first { $0.id == selectedClip } }
  var displayed: [Clip] {
    clips.filter { (filter == "all" || $0.status == filter) && $0.dur_s >= minDuration }
  }
  var accepted: [Clip] { clips.filter { $0.status == "accepted" } }
  var acceptedSeconds: Double { accepted.reduce(0) { $0 + $1.dur_s } }
  var body: some View {
    VStack(spacing: 22) {
      Picker("工作室页面", selection: $tab) {
        ForEach(["素材", "流水线", "时间线", "审听", "生成音色"], id: \.self) { Text($0) }
      }.pickerStyle(.segmented)
      switch tab {
      case "素材": mediaView
      case "流水线": pipelineView
      case "时间线": timelineView
      case "审听": reviewView
      default: generateView
      }
    }.task { await reload() }.onChange(of: selectedMedia) { _, _ in Task { await loadPeaks() } }
      .sheet(isPresented: $creating) { CreateVoiceSheet(projectID: projectID, clip: current) }
      .sheet(isPresented: $trainingSheet) { TrainingView(projectID: projectID) }
      .sheet(item: $editing) { clip in
        VStack(alignment: .leading, spacing: 18) {
          Text("精修片段").font(.system(size: 22, weight: .semibold))
          TextEditor(text: $editText).frame(height: 130)
          HStack {
            TextField("入点（秒）", value: $trimStart, format: .number)
            TextField("出点（秒）", value: $trimEnd, format: .number)
          }
          Text("裁剪区间会重新导出音频；当前以毫秒精度保存。").font(.system(size: 11)).foregroundStyle(.secondary)
          HStack {
            Button("取消") { editing = nil }
            Spacer()
            Button("保存") {
              Task {
                await store.perform {
                  let _: Clip = try await store.engine.call(
                    "/v1/clips/\(clip.id)", method: "PATCH",
                    body: [
                      "project_id": projectID, "text": editText, "start_ms": Int(trimStart * 1000),
                      "end_ms": Int(trimEnd * 1000),
                    ])
                  editing = nil
                  await reload()
                }
              }
            }.buttonStyle(.borderedProminent)
          }
        }.padding(30).frame(width: 560)
      }
      .sheet(isPresented: $importing) {
        VStack(alignment: .leading, spacing: 22) {
          Text("导入素材").font(.system(size: 24, weight: .semibold))
          Text(URL(fileURLWithPath: importPath).lastPathComponent).font(.system(size: 12))
            .foregroundStyle(.secondary)
          Picker("音轨", selection: $audioStream) {
            ForEach(Array(audioTracks.enumerated()), id: \.offset) { i, track in Text(track).tag(i)
            }
          }
          Text("只记录原文件位置。派生音频和预览缓存在项目目录。").font(.system(size: 11)).foregroundStyle(.secondary)
          HStack {
            Button("取消") { importing = false }
            Spacer()
            Button("导入") {
              Task {
                await store.perform {
                  let m: Media = try await store.engine.call(
                    "/v1/projects/\(projectID)/media", method: "POST",
                    body: ["path": importPath, "audio_stream": audioStream])
                  selectedMedia = m.id
                  importing = false
                  await reload()
                }
              }
            }.buttonStyle(.borderedProminent)
          }
        }.padding(30).frame(width: 530)
      }
  }
  var mediaView: some View {
    VStack(spacing: 20) {
      Panel {
        VStack(spacing: 18) {
          Image(systemName: "arrow.down.document").font(.system(size: 37, weight: .ultraLight))
            .foregroundStyle(Color.dockAccent)
          Text("把素材带进工作室").font(.system(size: 20, weight: .medium))
          Text("视频、音频或现场录音 · 原始文件不复制").font(.system(size: 11)).foregroundStyle(.secondary)
          Button("选择音视频…") { pickMedia() }.buttonStyle(.borderedProminent)
        }.frame(maxWidth: .infinity).padding(.vertical, 27)
      }.dropDestination(for: URL.self) { urls, _ in
        if let url = urls.first { inspectMedia(url) }
        return !urls.isEmpty
      }
      ForEach(media) { m in
        Panel {
          HStack(spacing: 16) {
            Image(systemName: "film.stack").font(.system(size: 23, weight: .light)).foregroundStyle(
              Color.dockAccent)
            VStack(alignment: .leading, spacing: 7) {
              Text(m.data.name ?? URL(fileURLWithPath: m.path).lastPathComponent).font(
                .system(size: 14, weight: .medium))
              Text(
                "\((Double(m.data.format.duration ?? "0") ?? 0)/60,specifier:"%.1f") 分钟 · \(Double(m.data.size ?? 0)/1e9,specifier:"%.2f") GB"
              ).font(.system(size: 10)).foregroundStyle(.secondary)
            }
            Spacer()
            Button("预处理") {
              selectedMedia = m.id
              tab = "流水线"
            }.controlSize(.small)
          }
        }
      }
      if media.isEmpty {
        Text("支持 ffmpeg 可读取的常见格式，包括 MKV、MP4、MOV、WAV、FLAC 和 M4A。").font(.system(size: 10))
          .foregroundStyle(.tertiary)
      }
    }
  }
  var pipelineView: some View {
    Panel {
      VStack(alignment: .leading, spacing: 20) {
        HStack {
          Picker("素材", selection: $selectedMedia) {
            ForEach(media) { Text($0.data.name ?? $0.id).tag($0.id) }
          }
          Spacer()
          if job?.state == "running" {
            Button("暂停") { Task { _ = try? await store.engine.raw("/v1/jobs/\(job!.id)/pause") } }
          } else {
            Button(job?.state == "paused" ? "继续处理" : "开始处理") { runPipeline() }.buttonStyle(
              .borderedProminent
            ).disabled(selectedMedia.isEmpty)
          }
        }
        Toggle("素材为干净人声录音（跳过音乐分离）", isOn: $clean).font(.system(size: 12))
        Toggle("素材仅有一位说话人（跳过多人分离）", isOn: $single).font(.system(size: 12))
        Divider()
        ForEach(
          Array(
            ["探测素材", "抽取音轨", "代理视频", "多级波形", "人声分离", "语音活动检测", "说话人分离", "转写", "候选片段", "音频质量"]
              .enumerated()), id: \.offset
        ) { i, name in
          HStack(spacing: 13) {
            ZStack {
              Circle().fill(
                (job?.stage ?? 0) > i + 1 || job?.state == "done"
                  ? Color.dockAccent.opacity(0.1) : .primary.opacity(0.035)
              ).frame(width: 27, height: 27)
              if (job?.stage ?? 0) > i + 1 || job?.state == "done" {
                Image(systemName: "checkmark").font(.system(size: 10, weight: .medium))
                  .foregroundStyle(Color.dockAccent)
              } else {
                Text("\(i+1)").font(.system(size: 10, design: .monospaced)).foregroundStyle(
                  .secondary)
              }
            }
            Text(name).font(.system(size: 12))
            Spacer()
            if job?.stage == i + 1 {
              if job?.state == "running" {
                ProgressView().controlSize(.small)
              } else if job?.state == "error" {
                Image(systemName: "exclamationmark.circle").foregroundStyle(.orange)
              }
            }
          }
        }
        if let job {
          Divider()
          Text(job.message).font(.system(size: 11)).foregroundStyle(
            job.state == "error" ? Color.orange : .secondary
          ).textSelection(.enabled)
          ProgressView(value: job.progress)
          if let log = job.log {
            DisclosureGroup("阶段日志") {
              ForEach(Array(log.enumerated()), id: \.offset) { _, line in
                Text(line).font(.system(size: 10, design: .monospaced)).frame(
                  maxWidth: .infinity, alignment: .leading)
              }
            }
          }
        }
      }
    }
  }
  var timelineView: some View {
    VStack(spacing: 20) {
      Panel {
        VStack(alignment: .leading, spacing: 16) {
          HStack {
            SectionLabel(title: "素材时间线")
            Picker("素材", selection: $selectedMedia) {
              ForEach(media) { Text($0.data.name ?? $0.id).tag($0.id) }
            }.labelsHidden().frame(width: 230)
          }
          if let preview {
            VideoPlayer(player: preview).frame(height: 230).clipShape(
              RoundedRectangle(cornerRadius: 9))
          }
          if peaks.isEmpty {
            EmptyState(
              icon: "waveform.path", title: "波形正在等待素材", detail: "完成流水线的波形阶段后，可在此浏览真实音轨并选择候选片段。")
          } else {
            WaveformTimeline(
              peaks: peaks, clips: clips.filter { $0.media_id == selectedMedia },
              selection: $selectedClip
            ).frame(height: 125)
          }
          HStack {
            Text("点击片段跳转 · 空格试听 · I/O 精修入出点").font(.system(size: 10)).foregroundStyle(.secondary)
            Spacer()
            if let current {
              Button(current.seed == 1 ? "取消种子" : "标记为目标种子", systemImage: "pin") {
                Task { await patch(current, ["seed": current.seed == 1 ? 0 : 1]) }
              }.controlSize(.small)
            }
          }
        }
      }
      clipList(showReview: false)
    }
  }
  var reviewView: some View {
    VStack(spacing: 20) {
      Panel {
        VStack(spacing: 19) {
          HStack {
            MetricTile(label: "已接受", value: "\(accepted.count)", suffix: "条")
            MetricTile(
              label: "可用时长", value: String(format: "%.1f", acceptedSeconds / 60), suffix: "分钟")
            MetricTile(label: "种子片段", value: "\(clips.filter{$0.seed==1}.count)", suffix: "条")
          }
          ProgressView(value: min(1, acceptedSeconds / 600)).tint(.dockAccent)
          HStack {
            Text("零样本参考 3–12 秒")
            Spacer()
            Text("深度微调建议 10–30 分钟")
          }.font(.system(size: 10)).foregroundStyle(.secondary)
          if !accepted.isEmpty {
            Chart(accepted) { clip in
              BarMark(x: .value("时长", Double(Int(clip.dur_s / 2) * 2)), y: .value("数量", 1))
                .foregroundStyle(Color.dockAccent)
            }.frame(height: 100)
          }
        }
      }
      Panel {
        VStack(spacing: 15) {
          HStack {
            Text("相似度阈值").font(.system(size: 11))
            Slider(value: $threshold, in: 0.3...0.95).frame(maxWidth: 230)
            Text("\(threshold,specifier:"%.2f")").font(.system(size: 11, design: .monospaced))
            Spacer()
            Button("匹配更多", systemImage: "sparkle.magnifyingglass") {
              Task {
                await store.perform {
                  clips = try await store.engine.call(
                    "/v1/projects/\(projectID)/match", method: "POST",
                    body: ["threshold": threshold, "min_duration": minDuration, "max_duration": 15])
                }
              }
            }.buttonStyle(.borderedProminent)
          }
          HStack {
            Text("最短片段").font(.system(size: 11))
            Slider(value: $minDuration, in: 3...12, step: 0.5).frame(maxWidth: 230)
            Text("\(minDuration,specifier:"%.1f") 秒").font(.system(size: 11, design: .monospaced))
            Spacer()
            Picker("状态", selection: $filter) {
              Text("全部").tag("all")
              Text("待审听").tag("pending")
              Text("已接受").tag("accepted")
              Text("已拒绝").tag("rejected")
            }.labelsHidden().frame(width: 140)
          }
        }
      }
      clipList(showReview: true)
    }
  }
  var generateView: some View {
    VStack(spacing: 20) {
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          HStack {
            Text("L1").font(.system(size: 10, weight: .bold, design: .monospaced)).padding(7)
              .background(Color.dockAccent.opacity(0.1), in: RoundedRectangle(cornerRadius: 5))
            Text("快速复刻").font(.system(size: 20, weight: .medium))
            Spacer()
            Text("MAC 本地").font(.system(size: 9)).foregroundStyle(Color.dockAccent)
          }
          Text("选择一条清晰、完整、文字准确的已接受片段，作为音色参考。无需训练，即可在试听页合成。").font(.system(size: 12))
            .foregroundStyle(.secondary).lineSpacing(4)
          Picker("参考片段", selection: $selectedClip) {
            Text("选择片段").tag("")
            ForEach(accepted) {
              Text("\($0.dur_s,specifier:"%.1f")s · \($0.text.prefix(40))").tag($0.id)
            }
          }
          Button("创建零样本音色", systemImage: "person.wave.2") { creating = true }.buttonStyle(
            .borderedProminent
          ).disabled(current == nil)
        }
      }
      Panel {
        VStack(alignment: .leading, spacing: 18) {
          HStack {
            Text("L2").font(.system(size: 10, weight: .bold, design: .monospaced)).padding(7)
              .background(.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 5))
            Text("深度微调").font(.system(size: 20, weight: .medium))
            Spacer()
            Text("远程 CUDA").font(.system(size: 9)).foregroundStyle(.secondary)
          }
          Text("导出经过响度归一化的 24kHz 数据集，包含官方 JSONL 格式和固定参考录音。远程训练及权重转换仍需独立验收。").font(.system(size: 12))
            .foregroundStyle(.secondary).lineSpacing(4)
          HStack {
            Button("导出训练数据集", systemImage: "shippingbox") {
              Task {
                await store.perform {
                  let obj = try await store.engine.raw("/v1/projects/\(projectID)/dataset/export")
                  if let path = obj["path"] as? String {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                  }
                }
              }
            }.disabled(accepted.count < 2)
            Button("远程 SFT…") { trainingSheet = true }.buttonStyle(.link)
          }
        }
      }
    }
  }
  func clipList(showReview: Bool) -> some View {
    Panel {
      VStack(alignment: .leading, spacing: 10) {
        SectionLabel(title: showReview ? "候选审听" : "片段与转写", detail: "\(displayed.count) 条")
        if displayed.isEmpty {
          EmptyState(
            icon: "text.bubble", title: "还没有候选片段", detail: "先导入并处理素材。缺少可选模型时，流水线会在对应阶段说明原因。")
        } else {
          ForEach(displayed) { clip in
            HStack(spacing: 12) {
              Button {
                Task { await play(clip) }
              } label: {
                Image(
                  systemName: selectedClip == clip.id && player?.isPlaying == true
                    ? "pause.circle" : "play.circle"
                ).font(.system(size: 23, weight: .ultraLight))
              }.buttonStyle(.plain).foregroundStyle(Color.dockAccent)
              VStack(alignment: .leading, spacing: 7) {
                Text(clip.text).font(.system(size: 12)).lineLimit(2)
                HStack(spacing: 10) {
                  Text("\(clip.start_ms/60000):\(String(format:"%02d",clip.start_ms/1000%60))")
                  Text("\(clip.dur_s,specifier:"%.1f") 秒")
                  Text(clip.speaker_cluster)
                  if clip.seed == 1 { Label("种子", systemImage: "pin.fill") }
                  if clip.status == "accepted" { Text("已接受").foregroundStyle(Color.dockAccent) }
                  if clip.status == "rejected" { Text("已拒绝").foregroundStyle(.orange) }
                }.font(.system(size: 9)).foregroundStyle(.secondary)
              }
              Spacer()
              if showReview {
                Button {
                  Task { await patch(clip, ["status": "accepted"]) }
                } label: {
                  Image(systemName: "checkmark")
                }.help("接受 A")
                Button {
                  Task { await patch(clip, ["status": "rejected"]) }
                } label: {
                  Image(systemName: "xmark")
                }.help("拒绝 R")
              }
              Menu {
                Button("设为目标种子") { Task { await patch(clip, ["seed": 1]) } }
                Button("编辑文字与裁剪") {
                  editText = clip.text
                  trimStart = Double(clip.start_ms) / 1000
                  trimEnd = Double(clip.end_ms) / 1000
                  editing = clip
                }
              } label: {
                Image(systemName: "ellipsis")
              }.menuStyle(.borderlessButton).frame(width: 20)
            }.padding(12).background(
              selectedClip == clip.id ? Color.dockAccent.opacity(0.06) : .clear,
              in: RoundedRectangle(cornerRadius: 8)
            ).contentShape(Rectangle()).onTapGesture {
              selectedClip = clip.id
              preview?.seek(
                to: CMTime(seconds: Double(clip.start_ms) / 1000, preferredTimescale: 1000))
            }
          }
        }
      }.focusable().onKeyPress(.space) {
        if let current { Task { await play(current) } }
        return .handled
      }.onKeyPress("a") {
        if let current { Task { await patch(current, ["status": "accepted"]) } }
        return .handled
      }.onKeyPress("r") {
        if let current { Task { await patch(current, ["status": "rejected"]) } }
        return .handled
      }
    }
  }
  func reload() async {
    await store.perform {
      media = try await store.engine.get("/v1/projects/\(projectID)/media")
      clips = try await store.engine.get("/v1/projects/\(projectID)/candidates")
      if selectedMedia.isEmpty { selectedMedia = media.first?.id ?? "" }
      if selectedClip.isEmpty { selectedClip = clips.first?.id ?? "" }
      await loadPeaks()
    }
  }
  func pickMedia() { if let url = store.pickFile() { inspectMedia(url) } }
  func inspectMedia(_ url: URL) {
    Task {
      await store.perform {
        let obj = try await store.engine.raw("/v1/media/probe", body: ["path": url.path])
        let streams = (obj["streams"] as? [[String: Any]] ?? []).filter {
          $0["codec_type"] as? String == "audio"
        }
        guard !streams.isEmpty else {
          throw NSError(domain: "Media", code: 1, userInfo: [NSLocalizedDescriptionKey: "素材没有可用音轨"])
        }
        audioTracks = streams.enumerated().map { i, s in
          let tags = s["tags"] as? [String: Any]
          return
            "音轨 \(i+1) · \(tags?["language"] as? String ?? "未知语言") · \(s["codec_name"] as? String ?? "")"
        }
        audioStream = 0
        importPath = url.path
        importing = true
      }
    }
  }
  func runPipeline() {
    Task {
      await store.perform {
        let initial: Job = try await store.engine.call(
          "/v1/projects/\(projectID)/pipeline/run", method: "POST",
          body: ["media_id": selectedMedia, "clean_recording": clean, "single_speaker": single])
        try await store.engine.awaitJob(initial) { job = $0 }
        await reload()
      }
    }
  }
  func patch(_ clip: Clip, _ values: [String: Any]) async {
    await store.perform {
      var body = values
      body["project_id"] = projectID
      let _: Clip = try await store.engine.call("/v1/clips/\(clip.id)", method: "PATCH", body: body)
      await reload()
      if values["status"] != nil, let i = clips.firstIndex(where: { $0.id == clip.id }),
        i + 1 < clips.count
      {
        selectedClip = clips[i + 1].id
        await play(clips[i + 1])
      }
    }
  }
  func play(_ clip: Clip) async {
    selectedClip = clip.id
    await store.perform {
      let request = try store.engine.request("/v1/projects/\(projectID)/clips/\(clip.id)/audio")
      let (data, response) = try await URLSession.shared.data(for: request)
      guard (response as? HTTPURLResponse)?.statusCode == 200 else {
        throw NSError(domain: "Audio", code: 1, userInfo: [NSLocalizedDescriptionKey: "片段音频尚未生成"])
      }
      player = try AVAudioPlayer(data: data)
      player?.play()
    }
  }
  func loadPeaks() async {
    guard !selectedMedia.isEmpty else { return }
    do {
      let request = try store.engine.request(
        "/v1/projects/\(projectID)/media/\(selectedMedia)/peaks")
      let (data, _) = try await URLSession.shared.data(for: request)
      let obj = try JSONDecoder().decode([String: [[Double]]].self, from: data)
      peaks = obj["2048"] ?? []
      if let root = store.engine.health?.data_root {
        let path = URL(fileURLWithPath: root).appendingPathComponent(
          "projects/\(projectID)/media/\(selectedMedia)/proxy.mp4")
        if FileManager.default.fileExists(atPath: path.path) { preview = AVPlayer(url: path) }
      }
    } catch { peaks = [] }
  }
}

struct WaveformTimeline: View {
  let peaks: [[Double]]
  let clips: [Clip]
  @Binding var selection: String
  @State private var zoom = 1.0
  var body: some View {
    VStack(spacing: 10) {
      GeometryReader { geo in
        Canvas { context, size in
          var path = Path()
          let count = max(1, Int(size.width / 2))
          let stride = max(1, peaks.count / count)
          for i in Swift.stride(from: 0, to: peaks.count, by: stride) {
            let x = Double(i) / Double(max(1, peaks.count)) * size.width
            let pair = peaks[i]
            guard pair.count == 2 else { continue }
            path.move(to: CGPoint(x: x, y: size.height / 2 - pair[0] * size.height * 0.42))
            path.addLine(to: CGPoint(x: x, y: size.height / 2 - pair[1] * size.height * 0.42))
          }
          context.stroke(path, with: .color(Color.dockAccent.opacity(0.65)), lineWidth: 1)
          let duration = Double(peaks.count * 2048) / 16000
          for clip in clips where clip.id == selection {
            let x = Double(clip.start_ms) / 1000 / duration * size.width
            let width = clip.dur_s / duration * size.width
            context.fill(
              Path(CGRect(x: x, y: 0, width: width, height: size.height)),
              with: .color(Color.dockAccent.opacity(0.15)))
          }
        }.contentShape(Rectangle()).onTapGesture { point in
          let duration = Double(peaks.count * 2048) / 16000
          let second = point.x / geo.size.width * duration
          selection =
            clips.min(by: {
              abs(Double($0.start_ms) / 1000 - second) < abs(Double($1.start_ms) / 1000 - second)
            })?.id ?? selection
        }
      }
      HStack {
        Text("0:00")
        Spacer()
        Text("\(Int(Double(peaks.count*2048)/16000)/60) 分钟")
      }.font(.system(size: 9, design: .monospaced)).foregroundStyle(.tertiary)
    }
  }
}
