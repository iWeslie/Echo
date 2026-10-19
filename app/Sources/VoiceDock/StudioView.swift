import AVKit
import SwiftUI

struct StudioView: View {
  let compact: Bool
  @EnvironmentObject private var store: AppState
  @AppStorage("lastStudioProject") private var lastProject = ""
  @State private var selection: String?
  @State private var name = ""
  @State private var columnVisibility: NavigationSplitViewVisibility = .all

  @State private var query = ""
  private var projects: [Project] {
    store.projects.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
  }
  var body: some View {
    NavigationSplitView(columnVisibility: $columnVisibility) {
      AppSidebar()
    } content: {
      List(selection: $selection) {
        Section("项目") {
          ForEach(projects) { project in
            Label {
              VStack(alignment: .leading, spacing: 4) {
                Text(project.name)
                Text(localTimestamp(project.created_at)).font(.caption).foregroundStyle(.secondary)
              }
            } icon: {
              Image(systemName: "folder")
            }
            .padding(.vertical, 4).tag(project.id)
          }
        }
      }.listStyle(.inset).searchable(text: $query, prompt: "搜索项目")
        .overlay {
          if !query.isEmpty && projects.isEmpty {
            Text("没有匹配的项目").font(.callout).foregroundStyle(.secondary)
          }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
          BottomBar {
            Button("新建项目", systemImage: "plus") { store.newProjectRequested = true }.buttonStyle(
              .borderless)
            Spacer()
          }
        }
        .navigationSplitViewColumnWidth(min: 170, ideal: 210, max: 290)
        .navigationTitle("音色工作室")
    } detail: {
      Group {
        if let selection {
          StudioProjectView(projectID: selection).id(selection)
        } else {
          ContentUnavailableView {
            Label("音色工作室", systemImage: "waveform.path")
          } description: {
            Text("新建项目，导入素材，选取并审听目标人物的声音。")
          } actions: {
            Button("新建项目…") { store.newProjectRequested = true }
          }
        }
      }.frame(minWidth: 380, maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle("音色工作室")
        .toolbar { ToolbarItem { EngineActivityButton() } }
    }
    .navigationSplitViewStyle(.balanced)
    .onChange(of: compact, initial: true) { _, compact in
      columnVisibility = compact ? .doubleColumn : .all
      store.compactNavigationExpanded = false
    }
    .onChange(of: columnVisibility) { _, visibility in
      store.compactNavigationExpanded = compact && visibility == .all
    }
    .onChange(of: store.inspectorSpaceRequested) { _, _ in
      if compact { columnVisibility = .doubleColumn }
    }
    .onAppear {
      if selection == nil {
        selection = store.projects.first { $0.id == lastProject }?.id ?? store.projects.first?.id
      }
    }
    .onChange(of: selection) { _, value in lastProject = value ?? "" }
    .onChange(of: query) { _, _ in
      if !projects.contains(where: { $0.id == selection }) { selection = projects.first?.id }
    }
    .onChange(of: store.projects.map(\.id)) { _, ids in
      if selection == nil { selection = ids.first }
    }
    .alert("新建工作室项目", isPresented: $store.newProjectRequested) {
      TextField("项目名称", text: $name)
      Button("取消", role: .cancel) { name = "" }
      Button("创建") {
        Task {
          await store.perform {
            let project: Project = try await store.engine.call(
              "/v1/projects", method: "POST",
              body: ["name": name.trimmingCharacters(in: .whitespacesAndNewlines)])
            await store.refresh()
            selection = project.id
            name = ""
          }
        }
      }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
    } message: {
      Text("一个项目对应一个目标音色，可包含多集素材。")
    }
  }
}

struct StudioProjectView: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.undoManager) private var undoManager
  let projectID: String
  @State private var mode = "media"
  @State private var videoStatuses: [String: VideoStudioStatus] = [:]
  @State private var subtitleRegion = SubtitleRegion()
  @State private var editingSubtitleRegion = false
  @State private var recognizeFrames = true
  @State private var reviewDraft = ""
  @State private var reviewOriginal = ""
  @State private var previewURL: URL?
  @State private var visibleVideoStart = 0.0
  @State private var visibleVideoEnd: Double?
  private var videoStatus: VideoStudioStatus? { selectedMedia.flatMap { videoStatuses[$0] } }
  private var studioBusy: Bool { job?.state == "running" }
  private func hasVideo(_ item: Media) -> Bool {
    item.data.streams?.contains { $0.codec_type == "video" }
      ?? ["mp4","mkv","mov","m4v","avi","webm","mpg","mpeg","m2ts","ts"].contains(URL(fileURLWithPath:item.path).pathExtension.lowercased())
  }
  @State private var media: [Media] = []
  @State private var clips: [Clip] = []
  @State private var selectedMedia: String?
  @State private var selectedClip: String?
  @State private var job: Job?
  @State private var clean = false
  @State private var single = false
  @State private var threshold = 0.65
  @State private var minDuration = 3.0
  @State private var maxDuration = 15.0
  @State private var penalty = 0.5
  @State private var excludeOverlap = true
  @State private var minSNR = 10.0
  @State private var maxAccomp = 0.2
  @State private var maxClipping = 0.01
  @State private var matchScope = "project"
  @State private var filter = "all"
  @State private var matchedIDs: Set<String>?
  @State private var storageSummary: ProjectStorage?
  @State private var storageMessage = ""
  @State private var inspecting = false
  @State private var inspectorTab = "clip"
  @State private var creating = false
  @State private var recordingSheet = false
  @State private var player: AVAudioPlayer?
  @State private var playing = false
  @State private var preview: AVPlayer?
  @State private var editing: Clip?
  @State private var importing: MediaImportBatch?
  @State private var calibrating = false
  @State private var loadedPreferences = false
  private let steps = [
    "探测素材", "抽取音轨", "代理视频", "多级波形", "人声分离", "语音活动检测", "说话人分离", "语音转写", "候选片段", "音频质量",
  ]
  private var current: Clip? { clips.first { $0.id == selectedClip } }
  private var currentMedia: Media? { media.first { $0.id == selectedMedia } }
  private var displayed: [Clip] {
    clips.filter {
      (mode != "review"
        || ((filter == "all" || $0.status == filter) && (matchedIDs?.contains($0.id) ?? true)))
        && (mode != "timeline" || $0.media_id == selectedMedia) && $0.dur_s >= minDuration
    }
  }
  private var accepted: [Clip] { clips.filter { $0.status == "accepted" } }
  private var acceptedSeconds: Double { accepted.reduce(0) { $0 + $1.dur_s } }
  private var recommended: Clip? {
    let eligible = accepted.filter { (3...12.1).contains($0.dur_s) && ($0.overlap ?? 0) == 0 }
    func rank(_ clip: Clip) -> Double {
      (clip.dur_s >= 5 ? 2.0 : 0) + (clip.parsedTags.contains("reference") ? 3 : 0)
        + min(40, clip.snr_db ?? 0) / 40 - clip.clip_ratio * 100 - (clip.accomp_ratio ?? 0)
    }
    return eligible.max { rank($0) < rank($1) }
  }
  private var project: Project? { store.projects.first { $0.id == projectID } }
  var body: some View {
    VStack(spacing: 0) {
      switch mode {
      case "media": mediaView
      case "pipeline": pipelineView
      case "timeline": timelineView
      case "review": reviewView
      default: outputView
      }
    }
    .disabled(store.studioEditing)
    .onChange(of: store.studioRevision) { _, _ in Task { await reload() } }
    .navigationSubtitle(project?.name ?? "")
    .toolbar {
      ToolbarItem {
        Picker("工作室视图", selection: $mode) {
          Text("系列视频").tag("media")
          Text("工作流").tag("pipeline")
          Text("时间线").tag("timeline")
          Text("核对").tag("review")
          Text("输出").tag("output")
        }.pickerStyle(.segmented).frame(width: 350)
      }
      ToolbarItemGroup {
        Menu {
          Button("导入音视频…") { pickMedia() }
          Button("录制声音…") { recordingSheet = true }
        } label: {
          Label("添加素材", systemImage: "square.and.arrow.down")
        }.help("导入素材或录制声音")
        Button("检查器", systemImage: "sidebar.right") {
          if !inspecting { store.inspectorSpaceRequested = UUID() }
          inspecting.toggle()
        }.help("显示工作室检查器")
      }
    }
    .onChange(of: store.compactNavigationExpanded, initial: true) { _, expanded in
      if expanded { inspecting = false }
    }
    .inspector(isPresented: $inspecting) {
      inspector.inspectorColumnWidth(min: 250, ideal: 290, max: 360)
    }
    .task { await reload() }
    .task(id: job?.id) {
      guard let initial = job, initial.state == "running" else { return }
      do {
        try await store.engine.awaitJob(initial) {
          job = $0
          store.activeJob = $0
        }
        await reload()
        if job?.matched_count != nil {
          let queue=try await store.engine.raw("/v1/projects/\(projectID)/review-queue",method:"GET")
          matchedIDs=Set(queue["clip_ids"] as? [String] ?? [])
          filter="pending";mode="review";selectedClip=displayed.first?.id
        }
      } catch is CancellationError {} catch { store.error = error.localizedDescription }
    }
    .onChange(of: mode) { _, value in
      if value == "output",
        current?.status != "accepted" || !(3...12.1).contains(current?.dur_s ?? 0)
      {
        selectedClip = recommended?.id
      }
    }
    .onChange(of: minDuration) { _, value in maxDuration = max(maxDuration, value) }
    .onChange(of: selectedMedia) { _, _ in
      visibleVideoStart=0;visibleVideoEnd=nil
      if ["media","timeline"].contains(mode),current?.media_id != selectedMedia {
        selectedClip=clips.first { $0.media_id == selectedMedia }?.id
      }
      loadPreview()
      Task { await loadStorage();await loadVideoStatus() }
    }
    .onChange(of: selectedClip) { _, _ in
      if let current {
        if selectedMedia != current.media_id { selectedMedia = current.media_id; loadPreview() }
        reviewDraft = current.text;reviewOriginal=current.text
        preview?.seek(
          to: CMTime(seconds: Double(current.start_ms) / 1000, preferredTimescale: 16000),
          toleranceBefore:.zero,toleranceAfter:.zero)
      }
    }
    .sheet(isPresented: $creating) {
      CreateVoiceSheet(
        projectID: projectID, clip: current, thirdPartyDefault: referenceIsThirdParty)
    }
    .sheet(isPresented: $calibrating) {
      CalibrationSheet(projectID: projectID, clips: clips, penalty: penalty) { threshold = $0 }
    }
    .sheet(isPresented: $recordingSheet) {
      RecorderSheet { url, _ in
        Task {
          await store.perform {
            let item: Media = try await store.engine.call(
              "/v1/projects/\(projectID)/media", method: "POST",
              body: ["path": url.path, "audio_stream": 0])
            selectedMedia = item.id
            clean = true
            single = true
            mode = "pipeline"
            let initial: Job = try await store.engine.call(
              "/v1/projects/\(projectID)/pipeline/run", method: "POST",
              body: ["media_id": item.id, "clean_recording": true, "single_speaker": true])
            job = initial
            store.activeJob = initial
            await reload()
          }
        }
      }
    }
    .sheet(item: $editing) { clip in
      ClipEditorSheet(projectID: projectID, clip: clip) { saved in
        store.clipEdits.record(
          project: projectID, before: clip, after: saved, name: "编辑片段", manager: undoManager)
        await reload()
      }
    }
    .sheet(item: $importing) { batch in
      MediaImportSheet(batch: batch) { item in
        var body: [String: Any] = ["path": item.path, "audio_stream": item.stream]
        if item.subtitle != -2 { body["subtitle_stream"] = item.subtitle }
        let media: Media = try await store.engine.call(
          "/v1/projects/\(projectID)/media", method: "POST", body: body)
        selectedMedia = media.id
        await reload()
      }
    }
    .onDisappear {
      player?.stop()
      preview?.pause()
    }
    .onReceive(Timer.publish(every: 0.2, on: .main, in: .common).autoconnect()) { _ in
      if mode == "review", let current, let preview,
         preview.rate != 0, preview.currentTime().seconds >= Double(current.end_ms)/1000 {
        preview.pause()
      }
      playing = player?.isPlaying == true || (preview?.rate ?? 0) != 0
    }
  }

  private var mediaView: some View {
    Group {
      if media.isEmpty {
        ContentUnavailableView {
          Label("导入一个系列，找到同一段声音", systemImage: "film.stack")
        } description: {
          Text("一次选择多集视频或整个文件夹。查看画面、选取目标声音，再跨集收集片段。原始文件保留在原处。")
        } actions: {
          Button("导入系列视频…", systemImage: "plus") { pickMedia() }.buttonStyle(.borderedProminent)
        }
      } else {
        HSplitView {
          VStack(alignment:.leading,spacing:0) {
            HStack { Text("系列素材").font(.headline); Spacer(); Text("\(media.count)").foregroundStyle(.secondary) }
              .padding(12)
            List(selection:$selectedMedia) {
              ForEach(Array(media.enumerated()),id:\.element.id) { index,item in
                HStack(alignment:.top,spacing:8) {
                  Text(String(format:"%02d",index+1)).font(.caption.monospacedDigit()).foregroundStyle(.tertiary)
                  VStack(alignment:.leading,spacing:5) {
                    Text(item.data.name ?? URL(fileURLWithPath:item.path).lastPathComponent).lineLimit(2)
                    Text(mediaDuration(item)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    if let state=videoStatuses[item.id] {
                      Label(state.analyzed ? "已分析" : state.prepared ? "可选片" : "待准备",
                            systemImage:state.analyzed ? "checkmark.circle" : "film")
                        .font(.caption2).foregroundStyle(state.analyzed ? .green : .secondary)
                    }
                  }
                }.padding(.vertical,5).tag(item.id)
              }
            }.listStyle(.sidebar)
            Button("添加视频…",systemImage:"plus") { pickMedia() }.padding(12)
          }.frame(minWidth:150,idealWidth:200,maxWidth:260)
          ScrollView {
            VStack(alignment:.leading,spacing:16) {
              if let currentMedia {
                HStack {
                  VStack(alignment:.leading,spacing:4) {
                    Text(currentMedia.data.name ?? "素材").font(.title3.weight(.semibold)).lineLimit(1)
                    Text("先看画面，选择 3–15 秒清晰、独立的声音作为目标种子。")
                      .font(.caption).foregroundStyle(.secondary)
                  }
                  Spacer()
                  Menu {
                    Button("在访达中显示") { revealMedia() }
                    Button("重新定位原始文件…") { relocate(currentMedia) }
                  } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize()
                }
                videoPane
                HStack {
                  Button("准备本集",systemImage:"waveform") { runSeries("prepare",all:false) }.disabled(studioBusy)
                  Button("准备全部视频") { runSeries("prepare",all:true) }.disabled(studioBusy)
                  Spacer()
                  if hasVideo(currentMedia) {
                    Button("字幕区域",systemImage:"viewfinder") { toggleSubtitleRegion() }
                    Button("识别画面字幕") { runSeries("ocr",all:false) }.disabled(studioBusy)
                  }
                }.controlSize(.small)
                if videoStatus?.prepared == true {
                  timelineEditor
                } else {
                  Label("准备视频后，波形与种子选区会显示在这里；画面现在即可预览。",systemImage:"waveform.path")
                    .font(.callout).foregroundStyle(.secondary).padding(.vertical,16)
                }
                Divider()
                HStack(alignment:.top) {
                  VStack(alignment:.leading,spacing:5) {
                    Label("跨集收集目标声音",systemImage:"person.crop.rectangle.stack").font(.headline)
                    Text("已选 \(clips.filter { $0.seed == 1 }.count) 段种子 · 已核对 \(accepted.count) 段")
                      .font(.caption).foregroundStyle(.secondary)
                  }
                  Spacer()
                  Button("分析整个系列") { mode="pipeline" }.disabled(studioBusy)
                  Button("查找并核对",systemImage:"sparkle.magnifyingglass") { match() }
                    .disabled(studioBusy || !clips.contains { $0.seed == 1 })
                }
                if let job { workflowStatus(job) }
              }
            }.padding(16)
          }.frame(minWidth:320)
        }
      }
    }
    .dropDestination(for:URL.self) { urls,_ in
      if !urls.isEmpty { prepareImport(urls) };return !urls.isEmpty
    }
  }

  @ViewBuilder private var videoPane: some View {
    if let preview, let previewURL, let currentMedia, hasVideo(currentMedia) {
      StudioVideoPane(player:preview,source:previewURL,region:$subtitleRegion,
                      editingRegion:$editingSubtitleRegion,cues:videoStatus?.cues ?? [],
                      cueSource:videoStatus?.subtitle_source ?? "none",onRegionFinish:saveSubtitleRegion,
                      visibleStart:visibleVideoStart,visibleEnd:visibleVideoEnd)
    } else if let preview {
      VideoPlayer(player:preview).frame(height:100)
    } else {
      ContentUnavailableView("无法读取预览",systemImage:"film",
                             description:Text("重新定位原始文件，或准备视频以生成兼容代理。"))
        .frame(height:200)
    }
  }

  @ViewBuilder private var timelineEditor: some View {
    if let selectedMedia {
      TimelineEditor(projectID:projectID,mediaID:selectedMedia,
        clips:clips.filter { $0.media_id == selectedMedia },
        selection:Binding(get:{ selectedClip ?? "" },set:{ selectedClip=$0 }),
        onCreate:{ await reload() },sharedPlayer:preview,
        onVisibleWindow:{ start,end in visibleVideoStart=start;visibleVideoEnd=end },
        onEdit:{ before,after in
          store.clipEdits.record(project:projectID,before:before,after:after,name:"裁剪片段",manager:undoManager)
        },onNew:{ clip in
          store.clipEdits.created(project:projectID,clip:clip,manager:undoManager)
        },onBatchEdit:{ store.clipEdits.record($0,name:"选择目标说话人",manager:undoManager) }
      ).id(selectedMedia)
    }
  }

  private func workflowStatus(_ item:Job) -> some View {
    VStack(alignment:.leading,spacing:8) {
      HStack {
        if item.state == "running" { ProgressView().controlSize(.small) }
        Text(item.message).font(.callout).textSelection(.enabled)
        Spacer()
        if item.state == "running" { Button("暂停") { pausePipeline() } }
      }
      ProgressView(value:item.progress)
      if item.state == "error" || item.state == "paused" {
        Text("已完成的阶段和字幕批次会保存，再次执行相同操作即可继续。")
          .font(.caption).foregroundStyle(.secondary)
      }
    }.padding(12).background(.quaternary.opacity(0.5),in:RoundedRectangle(cornerRadius:10))
  }

  private var pipelineView: some View {
    VStack(spacing: 0) {
      Form {
        Section {
          mediaPicker
          Text("选好目标声音后，分析完成会自动收集匹配片段到核对队列。")
            .font(.callout).foregroundStyle(.secondary)
          Toggle("识别画面内字幕（本地 OCR）",isOn:$recognizeFrames)
          Text("使用当前字幕框处理整个系列；不同集的字幕位置不同时，可回到系列视频逐集调整并识别。每 0.5 秒取一帧，短于此间隔的字幕可能漏检，需在核对中补充。")
            .font(.caption).foregroundStyle(.secondary)
          Toggle("干净人声录音，跳过音乐分离", isOn: $clean)
          Toggle("仅一位说话人，跳过多人分离", isOn: $single)
        }.disabled(job?.state == "running")
        Section("处理阶段") {
          ForEach(Array(steps.enumerated()), id: \.offset) { index, name in
            HStack {
              stageIcon(index + 1).frame(width: 20)
              Text(name)
              Spacer()
              if job?.stage == index + 1 {
                Text(job?.state == "paused" ? "已暂停" : job?.state == "error" ? "失败" : "处理中").font(
                  .caption
                ).foregroundStyle(.secondary)
              }
            }
          }
        }
        if let job {
          Section("处理状态") {
            Text(job.message).textSelection(.enabled)
            ProgressView(value: job.progress)
            if let log = job.log, !log.isEmpty {
              DisclosureGroup("阶段日志") {
                Text(log.joined(separator: "\n")).font(.system(.caption, design: .monospaced))
                  .textSelection(.enabled)
              }
            }
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        if let job { Text("\(Int(job.progress * 100))%").monospacedDigit() }
        Spacer()
        if job?.state == "running" {
          Button("暂停", systemImage: "pause.fill") { pausePipeline() }
        } else {
          Button("分析当前素材") { runSeries("analyze",all:false) }.disabled(selectedMedia == nil)
          Button("分析整个系列", systemImage: "play.fill") {
            runSeries("analyze",all:true)
          }.disabled(media.isEmpty).keyboardShortcut(.return, modifiers: .command)
        }
      }
    }
  }

  @ViewBuilder private func stageIcon(_ stage: Int) -> some View {
    if job?.state == "done" || (job?.stage ?? 0) > stage {
      Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
    } else if job?.stage == stage && job?.state == "running" {
      ProgressView().controlSize(.small)
    } else if job?.stage == stage && job?.state == "error" {
      Image(systemName: "exclamationmark.circle.fill").foregroundStyle(.orange)
    } else {
      Text("\(stage)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
    }
  }

  private var timelineView: some View {
    VStack(spacing:0) {
      HStack { mediaPicker;Spacer();Button("字幕区域",systemImage:"viewfinder") { toggleSubtitleRegion() } }
        .padding(.horizontal,16).padding(.vertical,10)
      Divider()
      VSplitView {
        ScrollView {
          VStack(spacing:16) { videoPane;timelineEditor }.padding(16)
        }.frame(minHeight:200,idealHeight:420)
        clipTable.frame(minHeight:130)
      }
      reviewBar
    }
  }

  private var reviewView: some View {
    VStack(spacing: 0) {
      HStack {
        Picker("片段状态", selection: $filter) {
          Text("全部").tag("all")
          Text("待审听").tag("pending")
          Text("已接受").tag("accepted")
          Text("已拒绝").tag("rejected")
        }.frame(width: 190)
        Spacer()
        if let matchedIDs { Text("匹配队列 \(matchedIDs.count) 段").font(.caption).foregroundStyle(.secondary) }
        if matchedIDs != nil {
          Button("显示全部片段") {
            matchedIDs = nil
            filter = "all"
          }
        }
        Button("匹配条件…", systemImage: "line.3.horizontal.decrease") {
          inspectorTab = "filter"
          inspecting = true
        }
        Button("匹配更多", systemImage: "sparkle.magnifyingglass") { match() }.disabled(
          !clips.contains { $0.seed == 1 })
      }.padding(.horizontal, 16).padding(.vertical, 10)
      Divider()
      HSplitView {
        clipTable.frame(minWidth:230,idealWidth:300)
        ScrollView {
          VStack(alignment:.leading,spacing:16) {
            videoPane
            if let current {
              HStack {
                Text("\(timecode(Double(current.start_ms)/1000)) – \(timecode(Double(current.end_ms)/1000))")
                  .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                Spacer()
                Button("播放这一段",systemImage:"play.fill") { Task { await play(current) } }
              }
              GroupBox("语音转写 · 可直接校对") {
                TextEditor(text:$reviewDraft).font(.body).frame(minHeight:80,idealHeight:100)
                  .accessibilityLabel("核对片段文字")
              }
              GroupBox("参考字幕 · 请与原声核对") {
                VStack(alignment:.leading,spacing:8) {
                  Text(current.subtitle_text?.isEmpty == false ? current.subtitle_text! : "这段没有参考字幕，可回到系列视频识别画面字幕。")
                    .textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                  if let difference=current.subtitle_difference {
                    Label("与转写差异 \(Int(difference*100))%",systemImage:difference>0.2 ? "exclamationmark.triangle" : "checkmark.circle")
                      .font(.caption).foregroundStyle(difference>0.2 ? Color.orange : .secondary)
                  }
                  if videoStatus?.subtitle_source == "frame-ocr" {
                    Text("来源：画面识别 · 0.5 秒采样，边界为估计值")
                      .font(.caption).foregroundStyle(.secondary)
                  }
                }.padding(6)
              }
              HStack {
                Button("采用字幕文字") { reviewDraft=current.subtitle_text ?? reviewDraft }
                  .disabled(current.subtitle_text?.isEmpty != false)
                Spacer()
                Button("保存校对") { Task { await patch(current,["text":reviewDraft]) } }
                  .disabled(reviewDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                Button("保存并接受",systemImage:"checkmark") {
                  Task { await patch(current,["text":reviewDraft,"status":"accepted"]) }
                }.buttonStyle(.borderedProminent)
                  .disabled(reviewDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
              }.controlSize(.small)
              Button(current.seed == 1 ? "取消目标声音" : "将这一段设为目标声音",systemImage:"pin") {
                Task { await patch(current,["seed":current.seed == 1 ? 0 : 1]) }
              }.controlSize(.small)
            } else { Text("选择左侧片段，同时核对画面、声音和文字。").foregroundStyle(.secondary) }
          }.padding(16)
        }.frame(minWidth:320)
      }
      reviewBar
    }
  }

  private var clipTable: some View {
    Table(displayed, selection: $selectedClip) {
      TableColumn("转写") { clip in
        HStack(spacing: 6) {
          if clip.seed == 1 { Image(systemName: "pin.fill").foregroundStyle(.tint) }
          VStack(alignment:.leading,spacing:3) {
            Text(clip.text).lineLimit(2)
            if mode == "review" {
              Text(media.first { $0.id == clip.media_id }?.data.name ?? "素材")
                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
          }
        }
      }.width(min: 170, ideal: 320)
      TableColumn("入点") { clip in
        Text(timecode(Double(clip.start_ms) / 1000)).monospacedDigit().foregroundStyle(.secondary)
      }.width(80)
      TableColumn("时长") { clip in Text("\(clip.dur_s, specifier: "%.1f") s").monospacedDigit() }
        .width(55)
      TableColumn("相似度") { clip in
        Text(clip.score == 0 ? "—" : String(format: "%.3f", clip.score)).monospacedDigit()
          .foregroundStyle(.secondary)
      }.width(65)
      TableColumn("状态") { clip in
        Image(
          systemName: clip.status == "accepted"
            ? "checkmark.circle.fill" : clip.status == "rejected" ? "xmark.circle" : "circle"
        ).foregroundStyle(clip.status == "accepted" ? Color.green : .secondary).help(
          statusName(clip.status))
      }.width(45)
    }
    .tableStyle(.inset(alternatesRowBackgrounds: false))
    .overlay {
      if displayed.isEmpty {
        ContentUnavailableView(
          "没有候选片段", systemImage: "text.bubble",
          description: Text(clips.isEmpty ? "处理素材后，在时间线上选取目标人物的声音。" : "调整筛选条件以查看其他片段。"))
      }
    }
    .contextMenu {
      if let current {
        Button("试听") { Task { await play(current) } }
        Button("接受") { accept(current) }
        Button("拒绝") { Task { await patch(current, ["status": "rejected"]) } }
        Divider()
        Button(current.seed == 1 ? "取消目标种子" : "设为目标种子") {
          Task { await patch(current, ["seed": current.seed == 1 ? 0 : 1]) }
        }
        Button("编辑文字与裁剪…") { edit(current) }
        Button("显示片段信息") {
          inspectorTab = "clip"
          inspecting = true
        }
      }
    }
    .onKeyPress(.space) {
      if let current {
        Task { await play(current) }
        return .handled
      }
      return .ignored
    }
    .onKeyPress(.return) {
      if let current {
        edit(current)
        return .handled
      }
      return .ignored
    }
    .onKeyPress("a") {
      if let current {
        accept(current)
        return .handled
      }
      return .ignored
    }
    .onKeyPress("r") {
      if let current {
        Task { await patch(current, ["status": "rejected"]) }
        return .handled
      }
      return .ignored
    }
  }

  private var reviewBar: some View {
    BottomBar {
      Button(playing ? "暂停" : "试听", systemImage: playing ? "pause.fill" : "play.fill") {
        if let current { Task { await play(current) } }
      }.disabled(current == nil).help("空格：试听或暂停")
      Button("接受", systemImage: "checkmark") {
        if let current { accept(current) }
      }.disabled(current == nil).help("A：接受并前进")
      Button("拒绝", systemImage: "xmark") {
        if let current { Task { await patch(current, ["status": "rejected"]) } }
      }.disabled(current == nil).help("R：拒绝并前进")
      Spacer()
      Text("已接受 \(accepted.count) 条 · \(acceptedSeconds / 60, specifier: "%.1f") 分钟")
        .foregroundStyle(.secondary).lineLimit(1)
    }
  }

  private var outputView: some View {
    Form {
      Section("项目素材") {
        LabeledContent("已接受片段", value: "\(accepted.count) 条")
        LabeledContent("可用时长", value: String(format: "%.1f 分钟", acceptedSeconds / 60))
        LabeledContent("目标种子", value: "\(clips.filter { $0.seed == 1 }.count) 条")
      }
      Section {
        Picker("参考片段", selection: $selectedClip) {
          Text("选择已接受片段").tag(String?.none)
          ForEach(accepted.filter { (3...12.1).contains($0.dur_s) }) { clip in
            Text("\(clip.dur_s, specifier: "%.1f") 秒 · \(clip.text.prefix(24))").tag(
              Optional(clip.id))
          }
        }
        if let recommended {
          LabeledContent("推荐参考") {
            Text("\(recommended.dur_s, specifier: "%.1f") 秒").foregroundStyle(.secondary)
            Button("使用推荐") { selectedClip = recommended.id }
          }
        }
        if let current { Text(current.text).foregroundStyle(.secondary).textSelection(.enabled) }
        Button("创建零样本音色…", systemImage: "person.wave.2") { creating = true }.disabled(
          current?.status != "accepted" || !(3...12.1).contains(current?.dur_s ?? 0))
      } header: {
        Text("创建音色")
      } footer: {
        Text("选择一句已核对、清晰完整的 3–12 秒录音。这里使用本地零样本音色克隆，创建后即可合成；不会修改模型权重。")
      }
      Section {
        Button("导出本地数据集…", systemImage: "shippingbox") { exportDataset() }.disabled(
          accepted.count < 2)
      } header: {
        Text("数据集")
      } footer: {
        Text("导出响度归一化的 24 kHz 音频、JSONL 和固定参考录音，保存在本机。")
      }
    }.formStyle(.grouped)
  }

  private var inspector: some View {
    VStack(spacing: 0) {
      Picker("检查器", selection: $inspectorTab) {
        Text("片段").tag("clip")
        Text("筛选").tag("filter")
        Text("统计").tag("statistics")
      }.pickerStyle(.segmented).labelsHidden().padding(12)
      if inspectorTab == "statistics" {
        StudioStatisticsView(clips: clips, threshold: threshold)
      } else if inspectorTab == "filter" {
        filterInspector
      } else if let current, ["timeline", "review", "output"].contains(mode) {
        clipInspector(current)
      } else if let item = currentMedia {
        Form {
          Section("素材") {
            Text(item.data.name ?? "").font(.headline)
            LabeledContent("时长", value: mediaDuration(item))
            Text(item.path).font(.caption).textSelection(.enabled)
          }
          Section {
            if !FileManager.default.fileExists(atPath: item.path) {
              Label("原始文件无法访问", systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
            }
            Button("处理素材") { mode = "pipeline" }
            Button("在访达中显示") { revealMedia() }
            Button("重新定位原始文件…") { relocate(item) }
          }
          Section("项目存储") {
            if let storageSummary {
              LabeledContent(
                "占用",
                value: ByteCountFormatter.string(
                  fromByteCount: storageSummary.bytes, countStyle: .file))
              LabeledContent(
                "可清理",
                value: ByteCountFormatter.string(
                  fromByteCount: storageSummary.reclaimable_bytes, countStyle: .file))
              if storageSummary.preserved_media > 0 {
                Text("已被其他项目引用的素材缓存会保留。").font(.caption).foregroundStyle(.secondary)
              }
            }
            Button("清理中间文件", role: .destructive) { clearCache() }.disabled(
              job?.state == "running" || (storageSummary?.reclaimable_bytes ?? 0) == 0)
            if !storageMessage.isEmpty {
              Text(storageMessage).font(.caption).foregroundStyle(.secondary)
            }
          }
        }.formStyle(.grouped)
      } else {
        ContentUnavailableView("未选择项目内容", systemImage: "info.circle")
      }
    }
  }
  private var filterInspector: some View {
    Form {
      Section("匹配") {
        Picker("范围", selection: $matchScope) {
          Text("整个项目 · 跨集").tag("project")
          Text("当前素材").tag("current")
        }
        LabeledContent("相似度", value: String(format: "%.2f", threshold))
        Slider(value: $threshold, in: -2...1.05, step: 0.01).accessibilityLabel("相似度阈值")
        Button("声纹阈值标定…") { calibrating = true }
        Button("保存当前阈值") {
          Task {
            await store.perform {
              _ = try await store.engine.raw(
                "/v1/projects/\(projectID)/preferences", body: ["threshold": threshold])
            }
          }
        }
      }
      Section("片段质量") {
        LabeledContent("最短片段", value: String(format: "%.1f 秒", minDuration))
        Slider(value: $minDuration, in: 3...12, step: 0.5).accessibilityLabel("最短片段")
        LabeledContent("最低估计信噪比", value: "\(Int(minSNR)) dB")
        Slider(value: $minSNR, in: 0...40).accessibilityLabel("最低估计信噪比")
        LabeledContent("伴奏/人声上限", value: "\(Int(maxAccomp * 100))%")
        Slider(value: $maxAccomp, in: 0...1).accessibilityLabel("伴奏/人声上限")
        LabeledContent("削波上限", value: String(format: "%.1f%%", maxClipping * 100))
        Slider(value: $maxClipping, in: 0...0.1).accessibilityLabel("削波上限")
        LabeledContent("最长片段", value: String(format: "%.1f 秒", maxDuration))
        Slider(value: $maxDuration, in: minDuration...30, step: 0.5).accessibilityLabel("最长片段")
        LabeledContent("负样本影响", value: String(format: "%.2f", penalty))
        Slider(value: $penalty, in: 0...1, step: 0.05).accessibilityLabel("负样本影响")
        Toggle("排除重叠说话", isOn: $excludeOverlap)
      }
      Section { Button("匹配更多") { match() }.disabled(!clips.contains { $0.seed == 1 }) }
    }.formStyle(.grouped)
  }
  private func clipInspector(_ clip: Clip) -> some View {
    Form {
      Section("片段") {
        Text(clip.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        if let difference = clip.subtitle_difference, difference > 0.2 {
          Label("与参考字幕不一致，建议校对", systemImage: "exclamationmark.triangle").font(.caption)
            .foregroundStyle(.orange)
        }
        LabeledContent(
          "入点", value: timecode(Double(clip.start_sample ?? clip.start_ms * 16) / 16000))
        LabeledContent("出点", value: timecode(Double(clip.end_sample ?? clip.end_ms * 16) / 16000))
        LabeledContent("说话人", value: speakerTitle(clip.speaker_cluster))
        LabeledContent("状态", value: statusName(clip.status))
        Button("编辑文字与裁剪…") { edit(clip) }
        Button(
          clip.seed == 1 ? "取消目标种子" : "设为目标种子", systemImage: clip.seed == 1 ? "pin.slash" : "pin"
        ) { Task { await patch(clip, ["seed": clip.seed == 1 ? 0 : 1]) } }
      }
      Section("音频质量") {
        LabeledContent("响度", value: String(format: "%.1f LUFS", clip.lufs))
        LabeledContent("削波", value: String(format: "%.2f%%", clip.clip_ratio * 100))
        LabeledContent("估计信噪比", value: clip.snr_db.map { String(format: "%.1f dB", $0) } ?? "—")
        LabeledContent(
          "伴奏/人声能量比", value: clip.accomp_ratio.map { String(format: "%.1f%%", $0 * 100) } ?? "—")
        LabeledContent("重叠说话", value: clip.overlap.map { $0 == 0 ? "未检测到" : "有重叠" } ?? "未分析")
        LabeledContent("匹配分数", value: String(format: "%.3f", clip.score))
      }
    }.formStyle(.grouped)
  }

  private var mediaPicker: some View {
    Picker("素材", selection: $selectedMedia) {
      Text("选择素材").tag(String?.none)
      ForEach(media) { Text($0.data.name ?? $0.id).tag(Optional($0.id)) }
    }
  }
  private func edit(_ clip: Clip) { editing = clip }
  private func statusName(_ value: String) -> String {
    ["pending": "待审听", "accepted": "已接受", "rejected": "已拒绝"][value] ?? value
  }
  private func timecode(_ seconds: Double) -> String {
    String(
      format: "%02d:%02d.%03d", Int(seconds) / 60, Int(seconds) % 60, Int(seconds * 1000) % 1000)
  }
  private func mediaDuration(_ item: Media) -> String {
    timecode(Double(item.data.format.duration ?? "0") ?? 0)
  }
  private func revealMedia() {
    if let item = currentMedia {
      NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: item.path)])
    }
  }
  private func reload() async {
    await store.perform {
      if !loadedPreferences {
        let preferences = try await store.engine.raw(
          "/v1/projects/\(projectID)/preferences", method: "GET")
        threshold = preferences["threshold"] as? Double ?? 0.65
        let queue=try await store.engine.raw("/v1/projects/\(projectID)/review-queue",method:"GET")
        if queue["matched"] as? Bool == true,let ids=queue["clip_ids"] as? [String] { matchedIDs=Set(ids) }
        loadedPreferences = true
      }
      media = try await store.engine.get("/v1/projects/\(projectID)/media")
      for item in media {
        if let state:VideoStudioStatus = try? await store.engine.get("/v1/projects/\(projectID)/media/\(item.id)/video") {
          videoStatuses[item.id]=state
        }
      }
      if job == nil {
        let jobs: [Job] = try await store.engine.get("/v1/projects/\(projectID)/jobs")
        job = jobs.first
        if let previous = job {
          clean = previous.options?.clean_recording ?? false
          single = previous.options?.single_speaker ?? false
          if selectedMedia == nil, media.contains(where: { $0.id == previous.media_id }) {
            selectedMedia = previous.media_id
          }
        }
      }
      var all: [Clip] = []
      var offset = 0
      while true {
        let batch: [Clip] = try await store.engine.get(
          "/v1/projects/\(projectID)/candidates?limit=200&offset=\(offset)")
        all += batch
        if batch.count < 200 { break }
        offset += batch.count
      }
      clips = all
      if selectedMedia == nil { selectedMedia = media.first?.id }
      if !clips.contains(where: { $0.id == selectedClip }) {
        selectedClip = mode == "review" ? displayed.first?.id : clips.first { $0.media_id == selectedMedia }?.id
      }
      await loadVideoStatus()
      loadPreview()
      if reviewDraft == reviewOriginal || reviewDraft == current?.text || reviewDraft.isEmpty {
        reviewDraft=current?.text ?? "";reviewOriginal=reviewDraft
      }
      await loadStorage()
    }
  }
  private func loadVideoStatus() async {
    guard let id=selectedMedia else { return }
    if let state:VideoStudioStatus = try? await store.engine.get(
      "/v1/projects/\(projectID)/media/\(id)/video?include_cues=true"),selectedMedia == id {
      videoStatuses[id]=state
      if !editingSubtitleRegion { subtitleRegion=SubtitleRegion(state.roi) }
    }
  }
  private func loadStorage() async {
    storageSummary = try? await store.engine.get("/v1/projects/\(projectID)/storage")
  }
  private func clearCache() {
    Task {
      await store.perform {
        let result: ProjectStorage = try await store.engine.call(
          "/v1/projects/\(projectID)/cache/clear", method: "POST", body: [:])
        storageMessage =
          "已清理 "
          + ByteCountFormatter.string(fromByteCount: result.removed_bytes ?? 0, countStyle: .file)
        storageSummary = result
        await reload()
      }
    }
  }
  private func relocate(_ item: Media) {
    guard let url = store.pickFile() else { return }
    Task {
      await store.perform {
        let _: Media = try await store.engine.call(
          "/v1/projects/\(projectID)/media/\(item.id)/relocate", method: "POST",
          body: ["path": url.path])
        await reload()
      }
    }
  }
  private var referenceIsThirdParty: Bool {
    guard let current, let source = media.first(where: { $0.id == current.media_id }),
      let root = store.engine.health?.data_root
    else { return true }
    let recordings =
      URL(fileURLWithPath: root).appendingPathComponent("recordings").standardizedFileURL.path + "/"
    return !URL(fileURLWithPath: source.path).standardizedFileURL.path.hasPrefix(recordings)
  }
  private func pickMedia() {
    let panel = NSOpenPanel()
    panel.canChooseFiles = true
    panel.canChooseDirectories = true
    panel.allowsMultipleSelection = true
    panel.message = "选择音视频文件或包含素材的文件夹。"
    guard panel.runModal() == .OK else { return }
    prepareImport(panel.urls)
  }
  private func prepareImport(_ urls: [URL]) {
    let supported: Set<String> = [
      "mp4", "mkv", "mov", "m4v", "avi", "webm", "mp3", "m4a", "aac", "wav", "flac", "aiff", "aif",
      "ogg", "opus", "mpg", "mpeg", "m2ts", "ts",
    ]
    var files: Set<URL> = []
    for url in urls {
      if (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
        if let enumerator = FileManager.default.enumerator(
          at: url, includingPropertiesForKeys: [.isRegularFileKey],
          options: [.skipsHiddenFiles, .skipsPackageDescendants])
        {
          for case let file as URL in enumerator
          where supported.contains(file.pathExtension.lowercased()) {
            if (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true {
              files.insert(file.standardizedFileURL)
            }
          }
        }
      } else {
        files.insert(url.standardizedFileURL)
      }
    }
    guard !files.isEmpty else {
      store.error = "所选文件夹中没有支持的音视频文件。"
      return
    }
    importing = MediaImportBatch(
      urls: files.sorted { $0.path.localizedStandardCompare($1.path) == .orderedAscending })
  }
  private func pausePipeline() {
    if let job {
      Task { await store.perform { _ = try await store.engine.raw("/v1/jobs/\(job.id)/pause") } }
    }
  }
  private func toggleSubtitleRegion() {
    if editingSubtitleRegion { saveSubtitleRegion() }
    editingSubtitleRegion.toggle()
  }
  private func saveSubtitleRegion() {
    guard let id=selectedMedia else { return }
    let values=subtitleRegion.values
    Task {
      await store.perform {
        _=try await store.engine.raw("/v1/projects/\(projectID)/media/\(id)/subtitle-region",body:["roi":values])
      }
    }
  }
  private func runSeries(_ action:String,all:Bool) {
    let ids=all ? media.map(\.id) : selectedMedia.map { [$0] } ?? []
    guard !ids.isEmpty else { return }
    Task {
      await store.perform {
        let initial:Job = try await store.engine.call(
          "/v1/projects/\(projectID)/series/run",method:"POST",body:[
            "action":action,"media_ids":ids,"roi":subtitleRegion.values,
            "ocr":recognizeFrames,"clean_recording":clean,"single_speaker":single,
            "match":["threshold":threshold,"min_duration":minDuration,"max_duration":maxDuration,
                     "min_snr":minSNR,"max_accomp":maxAccomp,"max_clip":maxClipping,
                     "penalty":penalty,"exclude_overlap":excludeOverlap]
          ])
        job=initial;store.activeJob=initial
      }
    }
  }
  private func runPipeline() {
    guard let selectedMedia else { return }
    Task {
      await store.perform {
        let initial: Job = try await store.engine.call(
          "/v1/projects/\(projectID)/pipeline/run", method: "POST",
          body: ["media_id": selectedMedia, "clean_recording": clean, "single_speaker": single])
        job = initial
        store.activeJob = initial
      }
    }
  }
  private func match() {
    Task {
      await store.perform {
        let matches: [Clip] = try await store.engine.call(
          "/v1/projects/\(projectID)/match", method: "POST",
          body: [
            "threshold": threshold, "min_duration": minDuration, "max_duration": maxDuration,
            "penalty": penalty, "exclude_overlap": excludeOverlap,
            "min_snr": minSNR, "max_accomp": maxAccomp, "max_clip": maxClipping,
            "media_id": matchScope == "current" ? selectedMedia ?? "" : "",
          ])
        matchedIDs = Set(matches.map(\.id))
        filter = "pending"
        selectedClip = matches.first?.id
        mode = "review"
        await reload()
      }
    }
  }
  private func exportDataset() {
    Task {
      await store.perform {
        let result = try await store.engine.raw("/v1/projects/\(projectID)/dataset/export")
        if let path = result["path"] as? String {
          NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        }
      }
    }
  }
  private func accept(_ clip:Clip) {
    let text=mode == "review" ? reviewDraft : clip.text
    guard !text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {
      store.error="请先核对并填写片段文字。";return
    }
    Task { await patch(clip,["status":"accepted","text":text]) }
  }
  private func patch(_ clip: Clip, _ values: [String: Any]) async {
    let next = displayed.firstIndex(where: { $0.id == clip.id }).flatMap { index in
      displayed.indices.contains(index + 1) ? displayed[index + 1] : nil
    }
    await store.perform {
      var body = values
      body["project_id"] = projectID
      let saved: Clip = try await store.engine.call(
        "/v1/clips/\(clip.id)", method: "PATCH", body: body)
      store.clipEdits.record(
        project: projectID, before: clip, after: saved,
        name: values["status"] != nil ? "审听标记" : "编辑片段", manager: undoManager)
      await reload()
      if values["status"] != nil {
        selectedClip = next?.id
        if let next { await play(next, toggle:false) }
      }
    }
  }
  private func play(_ clip: Clip, toggle: Bool = true) async {
    if selectedMedia != clip.media_id { selectedMedia=clip.media_id;loadPreview() }
    if let preview, let source=media.first(where:{ $0.id == clip.media_id }),hasVideo(source) {
      if toggle, selectedClip == clip.id,preview.rate != 0 { preview.pause();playing=false;return }
      player?.stop();selectedClip=clip.id
      await preview.seek(to:CMTime(seconds:Double(clip.start_ms)/1000,preferredTimescale:16000),
                         toleranceBefore:.zero,toleranceAfter:.zero)
      preview.play();playing=true;return
    }
    if toggle, selectedClip == clip.id, player?.isPlaying == true {
      player?.pause()
      playing = false
      return
    }
    player?.stop()
    selectedClip = clip.id
    await store.perform {
      let (data, response) = try await URLSession.shared.data(
        for: store.engine.request("/v1/projects/\(projectID)/clips/\(clip.id)/audio"))
      guard (response as? HTTPURLResponse)?.statusCode == 200 else {
        throw NSError(domain: "Audio", code: 1, userInfo: [NSLocalizedDescriptionKey: "片段音频尚未生成"])
      }
      player = try AVAudioPlayer(data: data)
      player?.play()
      playing = true
    }
  }
  private func loadPreview() {
    guard let item=currentMedia else { preview?.pause();preview=nil;previewURL=nil;return }
    var url=URL(fileURLWithPath:item.path)
    if let root=store.engine.health?.data_root {
      let proxy=URL(fileURLWithPath:root).appendingPathComponent("projects/\(projectID)/media/\(item.id)/proxy.mp4")
      if FileManager.default.fileExists(atPath:proxy.path) { url=proxy }
    }
    guard previewURL != url else { return }
    preview?.pause()
    previewURL=url
    preview=FileManager.default.fileExists(atPath:url.path) ? AVPlayer(url:url) : nil
    subtitleRegion=SubtitleRegion(videoStatus?.roi ?? [0.08,0.72,0.84,0.23])
    if let current,current.media_id == item.id {
      preview?.seek(to:CMTime(seconds:Double(current.start_ms)/1000,preferredTimescale:16000),
                    toleranceBefore:.zero,toleranceAfter:.zero)
    }
  }
}
