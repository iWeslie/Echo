import AVKit
import SwiftUI

struct StudioView: View {
  let compact: Bool
  var initialMode = "media"
  @EnvironmentObject private var store: AppState
  @AppStorage("lastStudioProject") private var lastProject = ""
  @State private var selection: String?
  @State private var name = ""
  @State private var columnVisibility: NavigationSplitViewVisibility = .all

  @State private var query = ""
  @State private var choosingProject = false
  private var projects: [Project] {
    store.projects.filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
  }
  var body: some View {
    NavigationSplitView(columnVisibility:$columnVisibility) {
      AppSidebar()
    } detail: {
      Group {
        if let selection {
          StudioProjectView(projectID:selection,initialMode:initialMode).id(selection)
        } else {
          ContentUnavailableView {
            Label(Page.studio.title,systemImage:"person.crop.rectangle.stack")
          } description: {
            Text("导入一个视频系列，选取目标声音，核对后制作音色。")
          } actions: {
            Button("新建项目…",systemImage:"plus") { store.newProjectRequested=true }
              .buttonStyle(.borderedProminent)
          }
        }
      }.frame(minWidth:0,maxWidth:.infinity,maxHeight:.infinity)
        .navigationTitle(Page.studio.title)
        .toolbar {
          ToolbarItem(placement:.navigation) {
            Button { query="";choosingProject.toggle() } label: {
              HStack(spacing:6) {
                Image(systemName:"folder")
                Text(store.projects.first { $0.id == selection }?.name ?? String(localized: "选择项目"))
                  .lineLimit(1).frame(maxWidth:160)
                Image(systemName:"chevron.down").font(.caption2)
              }
            }.help("切换或新建项目")
              .popover(isPresented:$choosingProject,arrowEdge:.bottom) {
                VStack(spacing:0) {
                  TextField("搜索项目",text:$query).textFieldStyle(.roundedBorder).padding(12)
                  List(projects,selection:$selection) { project in
                    Label {
                      VStack(alignment:.leading,spacing:4) {
                        Text(project.name).lineLimit(1)
                        Text(localTimestamp(project.created_at)).font(.caption).foregroundStyle(.secondary)
                      }
                    } icon: { Image(systemName:"folder") }.padding(.vertical,4).tag(project.id)
                  }.listStyle(.inset)
                    .safeAreaBar(edge:.bottom,spacing:0) {
                      BottomBar {
                        Button("新建项目…",systemImage:"plus") {
                          choosingProject=false;store.newProjectRequested=true
                        }
                        Spacer()
                      }
                    }
                }.frame(width:320,height:340)
              }
          }
        }
    }
    .navigationSplitViewStyle(.balanced)
    .onChange(of: compact, initial: true) { _, compact in
      columnVisibility = compact ? .detailOnly : .all
      store.compactNavigationExpanded = false
    }
    .onChange(of: columnVisibility) { _, visibility in
      store.compactNavigationExpanded = compact && visibility == .all
    }
    .onChange(of: store.inspectorSpaceRequested) { _, _ in
      if compact { columnVisibility = .detailOnly }
    }
    .onAppear {
      if selection == nil {
        selection = store.projects.first { $0.id == lastProject }?.id ?? store.projects.first?.id
      }
    }
    .onChange(of: selection) { _, value in lastProject=value ?? "";choosingProject=false }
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
      Text("一个项目对应一个目标声音，可以包含多集素材。")
    }
  }
}

struct StudioProjectView: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.undoManager) private var undoManager
  let projectID: String
  init(projectID:String,initialMode:String="media") {
    self.projectID=projectID
    _mode=State(initialValue:initialMode)
  }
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
  private var preparingVideos: Bool { studioBusy && job?.options?.action == "prepare" }
  private var preparationRefreshID: String? { preparingVideos ? job?.id : nil }
  private var reviewRefreshID: String? {
    guard let job,let revision=job.review_revision,revision>0 else { return nil }
    return job.id+"-\(revision)"
  }
  @State private var presentedMatchJob: String?
  private func hasVideo(_ item: Media) -> Bool {
    item.data.streams?.contains { $0.codec_type == "video" }
      ?? ["mp4","mkv","mov","m4v","avi","webm","mpg","mpeg","m2ts","ts"].contains(URL(fileURLWithPath:item.path).pathExtension.lowercased())
  }
  @State private var media: [Media] = []
  @State private var removedMedia: [Media] = []
  @State private var changingMedia = false
  @State private var clips: [Clip] = []
  @State private var selectedMedia: String?
  @State private var selectedClip: String?
  @State private var job: Job?
  @State private var clean = false
  @State private var single = false
  @State private var threshold = 0.65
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
  @State private var showingShortcuts = false
  @State private var loadedPreferences = false
  @State private var mediaQuery = ""
  @State private var pipelineDetails = false
  @State private var workspaceHeight:CGFloat = 760
  @State private var timelines: [String:StudioTimelineState] = [:]
  @State private var savingTimeline = false
  @AppStorage("studioPreviewHeight") private var previewHeight = 380.0
  @State private var previewResizeOrigin:Double?
  private var effectivePreviewHeight:Double { max(210,min(max(210,workspaceHeight-440),previewHeight)) }
  @State private var autoReview = false
  @State private var advancingReview = false
  private var referenceCount: Int { timelines.values.reduce(0) { $0+$1.selected.count } }
  private var orderedReview: [Clip] {
    clips.filter { !$0.id.hasPrefix("reference_") && (matchedIDs?.contains($0.id) ?? true) && $0.status != "rejected" && ($0.quality_issues ?? []).isEmpty }
      .sorted { lhs,rhs in
        if lhs.media_id == rhs.media_id { return lhs.start_ms < rhs.start_ms }
        return (media.firstIndex { $0.id == lhs.media_id } ?? 0) < (media.firstIndex { $0.id == rhs.media_id } ?? 0)
      }
  }
  private var visibleMatchingClips: [Clip] {
    clips.filter { !$0.id.hasPrefix("reference_") && $0.status != "rejected"
      && ($0.quality_issues ?? []).isEmpty && ((matchedIDs?.contains($0.id) ?? false) || $0.status == "accepted") }
  }
  private let steps = [
    String(localized: "探测素材"), String(localized: "抽取音轨"), String(localized: "视频画面"), String(localized: "多级波形"), String(localized: "人声分离"), String(localized: "语音活动检测"), String(localized: "说话人分离"), String(localized: "语音转写"), String(localized: "候选片段"), String(localized: "音频质量"),
  ]
  private var current: Clip? { clips.first { $0.id == selectedClip } }
  private var currentMedia: Media? { media.first { $0.id == selectedMedia } }
  private var displayed: [Clip] {
    clips.filter {
      (mode != "review"
        || ((filter == "all" || $0.status == filter) && (matchedIDs?.contains($0.id) ?? true)))
        && (mode != "timeline" || $0.media_id == selectedMedia)
    }
  }
  private var accepted: [Clip] { clips.filter { $0.status == "accepted" && !$0.id.hasPrefix("reference_") && ($0.quality_issues ?? []).isEmpty } }
  private var acceptedSeconds: Double { accepted.reduce(0) { $0 + $1.dur_s } }
  private var recommended: Clip? {
    let eligible = accepted.filter { $0.dur_s > 0 && ($0.overlap ?? 0) == 0 }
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
      case "timeline": mediaView
      case "review": mediaView
      default: outputView
      }
    }
    .background(GeometryReader { geometry in
      Color.clear.onAppear { workspaceHeight=geometry.size.height }
        .onChange(of:geometry.size.height) { _,height in workspaceHeight=height }
    })
    .disabled(store.studioEditing)
    .onChange(of: store.studioRevision) { _, _ in Task { await reload() } }
    .navigationSubtitle(project?.name ?? "")
    .toolbar {
      ToolbarItem {
        Picker("工作室视图",selection:Binding(
          get:{ ["pipeline","timeline"].contains(mode) ? "media" : mode },set:{ mode=$0 })) {
          Text("选片").tag("media")
          Text("核对").tag("review")
          Text("制作音色").tag("output")
        }.pickerStyle(.segmented).frame(width:245)
      }
      ToolbarItemGroup {
        Button("处理选项",systemImage:"slider.horizontal.3") { mode="pipeline" }
          .help("处理选项与进度")
        Menu {
          Button("导入音视频…") { pickMedia() }
          Button("录制声音…") { recordingSheet = true }
          if !removedMedia.isEmpty { Divider();restoreMediaMenu }
        } label: {
          Label("添加素材", systemImage: "square.and.arrow.down")
        }.help("导入素材或录制声音")
        Button("键盘快捷键", systemImage: "questionmark.circle") { showingShortcuts.toggle() }
          .help("键盘快捷键").accessibilityLabel("键盘快捷键")
          .popover(isPresented: $showingShortcuts, arrowEdge: .bottom) { StudioShortcutsPanel() }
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
    .task(id: preparationRefreshID) {
      guard preparationRefreshID != nil else { return }
      while !Task.isCancelled {
        await loadVideoStatus()
        loadPreview()
        do { try await Task.sleep(for: .milliseconds(600)) }
        catch { return }
      }
    }
    .task(id: reviewRefreshID) {
      guard reviewRefreshID != nil,let currentJob=job else { return }
      await reload()
      if let queue=try? await store.engine.raw("/v1/projects/\(projectID)/review-queue",method:"GET") {
        matchedIDs=Set(queue["clip_ids"] as? [String] ?? [])
        if (currentJob.matched_count ?? 0)>0,presentedMatchJob != currentJob.id {
          presentedMatchJob=currentJob.id
          filter="pending";mode="review";selectedClip=orderedReview.first?.id
        }
      }
    }
    .task(id: timelineSaveKey) {
      guard !changingMedia,let mid=selectedMedia,let value=timelines[mid] else { return }
      do {
        try await Task.sleep(for:.milliseconds(350))
        guard !Task.isCancelled else { return }
        savingTimeline=true
        let _:StudioTimelineState=try await store.engine.call(
          "/v1/projects/\(projectID)/media/\(mid)/timeline",method:"POST",body:timelineBody(value))
        savingTimeline=false
      } catch is CancellationError { savingTimeline=false }
      catch {
        savingTimeline=false
        if !Task.isCancelled,(error as? URLError)?.code != .cancelled { store.error=error.localizedDescription }
      }
    }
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
          filter="pending";mode="review";selectedClip=orderedReview.first?.id
        }
      } catch is CancellationError {} catch { store.error = error.localizedDescription }
    }
    .onChange(of: mode) { _, value in
      store.debug.record("studio_mode_change")
      autoReview=false;preview?.pause();player?.stop()
      preview?.currentItem?.forwardPlaybackEndTime = .invalid
      if value == "review",current == nil || current?.id.hasPrefix("reference_") == true {
        selectedClip=Clip.firstCandidate(in:orderedReview,mediaID:selectedMedia)?.id ?? orderedReview.first?.id
      }
      if value == "output",
        current?.status != "accepted" || (current?.dur_s ?? 0) <= 0
      {
        selectedClip = recommended?.id
      }
    }
    .onChange(of: selectedMedia) { previous,value in
      if value == nil,!media.isEmpty { selectedMedia=previous ?? media.first?.id;return }
      visibleVideoStart=0;visibleVideoEnd=nil
      if current?.media_id != selectedMedia {
        selectedClip=Clip.firstCandidate(in:clips,mediaID:selectedMedia)?.id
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
          project: projectID, before: clip, after: saved, name: String(localized: "编辑片段"), manager: undoManager)
        await reload()
      }
    }
    .sheet(item: $importing,onDismiss:{
      if !studioBusy,media.contains(where: { videoStatuses[$0.id]?.prepared != true }) { runSeries("prepare",all:true) }
    }) { batch in
      MediaImportSheet(batch: batch) { item in
        var body: [String: Any] = ["path": item.path, "audio_stream": item.stream,"subtitle_stream":-1]
          let media: Media = try await store.engine.call(
          "/v1/projects/\(projectID)/media", method: "POST", body: body)
        selectedMedia = media.id
        await reload()
      }
    }
    .onDisappear {
      store.debug.record("studio_disappeared")
      player?.stop()
      preview?.pause()
    }
    .onReceive(NotificationCenter.default.publisher(for:.AVPlayerItemDidPlayToEndTime).receive(on:RunLoop.main)) { note in
      guard mode == "review",autoReview,let item=note.object as? AVPlayerItem,
            item === preview?.currentItem,!advancingReview else { return }
      store.debug.record("studio_media_ended")
      advanceReview()
    }
    .onReceive(Timer.publish(every: 0.2, on: .main, in: .common).autoconnect()) { _ in
      if mode == "review", let current, let preview,
         (preview.rate != 0 || autoReview), preview.currentTime().seconds >= Double(current.end_ms)/1000 - 0.005 {
        store.debug.record("studio_timer_boundary",values:["ms":Int(preview.currentTime().seconds*1000)])
        preview.pause()
        if autoReview && !advancingReview { advanceReview() }
      }
      if mode == "review",autoReview,let player,player.currentTime >= player.duration-0.02,!advancingReview { advanceReview() }
      playing = player?.isPlaying == true || (preview?.rate ?? 0) != 0
    }
  }

  private var mediaView: some View {
    GeometryReader { _ in
    Group {
      if media.isEmpty {
        ContentUnavailableView {
          Label("导入系列视频",systemImage:"film.stack")
        } description: {
          Text("圈选目标声音，匹配整个系列，再核对训练素材。")
        } actions: {
          Button("导入视频…",systemImage:"plus") { pickMedia() }.buttonStyle(.borderedProminent)
          if !removedMedia.isEmpty { Menu("恢复已移除素材") { restoreMediaMenu } }
        }
      } else {
        HSplitView {
          mediaBrowser
          VStack(spacing:0) {
            HStack(spacing:14) {
              Label(mode == "review" ? "核对训练素材" : "选择目标声音",systemImage:mode == "review" ? "checkmark.rectangle.stack" : "selection.pin.in.out")
                .font(.headline)
              Spacer()
              if let item=currentMedia {
                Text(item.data.name ?? String(localized: "视频")).font(.callout).foregroundStyle(.secondary).lineLimit(1)
                if videoStatus?.prepared != true {
                  Button("生成波形",systemImage:"waveform.path") { runSeries("prepare",all:false) }
                    .controlSize(.small).disabled(studioBusy)
                }
                Menu {
                  Button("调整内嵌字幕识别区域…",systemImage:"viewfinder") { toggleSubtitleRegion() }
                  Button("在访达中显示") { revealMedia() }
                  Button("重新定位原始文件…") { relocate(item) }
                } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize()
                  .accessibilityLabel("更多操作").help("更多操作")
              }
            }.padding(.horizontal,18).padding(.vertical,12)
            Divider()
            VStack(spacing:0) {
              HStack(spacing:0) {
                VStack(spacing:0) { videoPane }
                  .padding(12).frame(minWidth:180,maxWidth:.infinity,minHeight:180,idealHeight:390,maxHeight:.infinity)
                if mode == "review",let clip=current {
                  Divider()
                  timelineReview(clip).frame(width:280)
                }
              }.frame(height:effectivePreviewHeight)
              previewDivider
              VStack(spacing:0) {
                if let mid=selectedMedia,let preview,let url=previewURL,let item=currentMedia {
                  StudioSourceTimeline(projectID:projectID,mediaID:mid,source:url,
                    duration:max(0.1,Double(item.data.format.duration ?? "0") ?? 0),player:preview,
                    clips:visibleMatchingClips.filter { $0.media_id == mid },state:Binding(
                      get:{ timelines[mid] ?? StudioTimelineState() },set:{ timelines[mid]=$0 }),
                    selection:$selectedClip,busy:(studioBusy && !preparingVideos && mode != "review") || videoStatus?.prepared != true || autoReview || changingMedia,review:mode == "review",followPlayback:autoReview,matched:matchedIDs ?? [],waveRevision:(videoStatus?.prepared == true ? 1 : 0)+clips.count,
                    onInteract:{ autoReview=false },onPlay:{ clip in Task { await play(clip) } },
                    onTogglePlayback:{ Task { await toggleWorkspacePlayback() } })
                    .id(mid).disabled(autoReview)
                }
                if mode == "review" { candidateStrip }
              }.frame(minHeight:275,maxHeight:.infinity,alignment:.top)
            }
            studioFooter
          }.frame(minWidth:0,maxWidth:.infinity)
        }
      }
    }.dropDestination(for:URL.self) { urls,_ in
      if !urls.isEmpty { prepareImport(urls) };return !urls.isEmpty
    }
    }.coordinateSpace(name:"studioWorkspace")
  }

  private var previewDivider:some View {
    Rectangle().fill(.quaternary.opacity(0.6)).frame(height:9)
      .overlay { Capsule().fill(.secondary.opacity(0.6)).frame(width:36,height:3) }
      .contentShape(Rectangle()).help("上下拖动，调整视频画面大小")
      .onHover { hovering in if hovering { NSCursor.resizeUpDown.push() } else { NSCursor.pop() } }
      .gesture(DragGesture(minimumDistance:0,coordinateSpace:.named("studioWorkspace")).onChanged { value in
        if previewResizeOrigin == nil { previewResizeOrigin=effectivePreviewHeight }
        previewHeight=max(210,min(max(210,workspaceHeight-440),(previewResizeOrigin ?? effectivePreviewHeight)+value.translation.height))
      }.onEnded { _ in previewResizeOrigin=nil })
      .accessibilityLabel("调整视频预览高度")
      .accessibilityAdjustableAction { direction in
        previewHeight=max(210,min(max(210,workspaceHeight-440),effectivePreviewHeight+(direction == .increment ? 40 : -40)))
      }
  }

  private func timelineReview(_ clip:Clip) -> some View {
    VStack(spacing:0) {
      ScrollView {
        VStack(alignment:.leading,spacing:16) {
          HStack {
            Text("片段核对").font(.headline);Spacer()
            Text("\(clip.dur_s,specifier:"%.1f") 秒").font(.caption).foregroundStyle(.secondary)
          }
          if !(clip.quality_issues ?? []).isEmpty {
            Label((clip.quality_issues ?? []).joined(separator:" · "),systemImage:"nosign")
              .font(.callout).foregroundStyle(.orange)
            Text("此片段已排除，不会进入训练集。").font(.caption).foregroundStyle(.secondary)
          }
          if clip.awaitingVerification {
            Label("已定位目标声音 · 正在核对音频与字幕",systemImage:"waveform.badge.magnifyingglass")
              .font(.callout).foregroundStyle(.secondary)
            Text("可先试听原声；核对完成后可加入训练集。").font(.caption).foregroundStyle(.secondary)
          }
          Text("语音转写").font(.subheadline.weight(.semibold))
          TextEditor(text:$reviewDraft).font(.body).scrollContentBackground(.hidden)
            .frame(minHeight:75,idealHeight:95).padding(6)
            .fieldSurface(cornerRadius:8)
            .accessibilityLabel("核对片段文字")
          Divider()
          Text("画面内嵌字幕").font(.subheadline.weight(.semibold))
          Text(clip.subtitle_text?.isEmpty == false ? clip.subtitle_text! : String(localized: "未识别到画面字幕，请听原声核对。"))
            .font(.callout).textSelection(.enabled).foregroundStyle(.secondary)
          if let difference=clip.subtitle_difference {
            Label(String(localized: "转写差异 \(Int(difference*100))%"),systemImage:difference>0.2 ? "exclamationmark.triangle" : "checkmark.circle")
              .font(.caption).foregroundStyle(difference>0.2 ? Color.orange : .green)
            Button("采用画面文字") { reviewDraft=clip.subtitle_text ?? reviewDraft }.controlSize(.small)
          }
          Text("\(timecode(Double(clip.start_ms)/1000)) – \(timecode(Double(clip.end_ms)/1000))")
            .font(.system(.caption,design:.monospaced)).foregroundStyle(.secondary)
        }.padding(16)
      }
      // The action bar gets the system scroll-edge treatment instead of hard-clipping text.
      .safeAreaBar(edge:.bottom) {
        HStack {
          Button("拒绝",systemImage:"xmark") { Task { await patch(clip,["status":"rejected"]) } }
          Spacer(minLength:4)
          Button("保存并接受",systemImage:"checkmark") { accept(clip) }
            .buttonStyle(.borderedProminent)
            .disabled(clip.awaitingVerification || !(clip.quality_issues ?? []).isEmpty || reviewDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
        }.controlSize(.small).padding(12)
      }
    }.background(AppSurface.content)
  }

  private var candidateStrip: some View {
    ScrollViewReader { reader in
    ScrollView(.horizontal) {
      HStack(spacing:7) {
        ForEach(visibleMatchingClips.filter { $0.media_id == selectedMedia }.sorted { $0.start_ms < $1.start_ms }) { clip in
          Button {
            autoReview=false;preview?.pause();player?.stop();selectedClip=clip.id
          } label: {
            let transcript = clip.text.isEmpty ? String(localized: "无转写") : String(clip.text.prefix(18))
            let title = clip.awaitingVerification
              ? String(localized: "待核对 · \(timecode(Double(clip.start_ms)/1000))") : transcript
            let symbol = !(clip.quality_issues ?? []).isEmpty ? "nosign" : clip.status == "accepted" ? "checkmark.circle.fill" : "waveform"
            Label(title, systemImage: symbol)
              .font(.caption).lineLimit(1)
          }.tint(clip.id == selectedClip ? Color.accentColor : !(clip.quality_issues ?? []).isEmpty ? .gray : .secondary)
            .id(clip.id)
            .help("\(timecode(Double(clip.start_ms)/1000)) · \(InterfaceLanguage.series(clip.quality_issues ?? []))")
        }
      }.padding(.horizontal,16).padding(.vertical,8)
    }.frame(height:44)
      .onChange(of:selectedClip,initial:true) { _,_ in scrollToReviewClip(reader) }
      .onChange(of:autoReview) { _,_ in scrollToReviewClip(reader) }
    }
  }
  private func scrollToReviewClip(_ reader:ScrollViewProxy) {
    guard let selectedClip else { return }
    Task { @MainActor in
      await Task.yield()
      withAnimation(.easeInOut(duration:0.2)) { reader.scrollTo(selectedClip,anchor:.center) }
    }
  }

  private var mediaBrowser: some View {
    VStack(spacing:0) {
      HStack {
        Text("素材").font(.headline)
        Spacer()
        Text("\(media.count)").font(.caption).foregroundStyle(.secondary)
      }.padding(.horizontal,16).padding(.top,18).padding(.bottom,12)
      TextField("搜索素材",text:$mediaQuery).textFieldStyle(.roundedBorder)
        .padding(.horizontal,12).padding(.bottom,8)
      List(selection:$selectedMedia) {
        ForEach(media.filter { mediaQuery.isEmpty || ($0.data.name ?? $0.path).localizedCaseInsensitiveContains(mediaQuery) }) { item in
          HStack(spacing:10) {
            StudioThumbnail(url:mediaPreviewURL(item),width:50,fallbackIcon:hasVideo(item) ? "film" : "waveform")
            VStack(alignment:.leading,spacing:5) {
              Text(item.data.name ?? URL(fileURLWithPath:item.path).lastPathComponent)
                .font(.callout).lineLimit(2)
              HStack(spacing:5) {
                Text(mediaDuration(item)).monospacedDigit()
                if videoStatuses[item.id]?.analyzed == true {
                  Image(systemName:"checkmark.circle.fill").foregroundStyle(.green)
                }
              }.font(.caption2).foregroundStyle(.secondary)
            }
          }.padding(.vertical,6).tag(item.id)
            .contextMenu {
              Button("移出项目",systemImage:"trash",role:.destructive) { changeMedia(item,removed:true) }
                .disabled(studioBusy || changingMedia)
            }
        }
      }.listStyle(.inset(alternatesRowBackgrounds:false))
        .onDeleteCommand { if let item=currentMedia { changeMedia(item,removed:true) } }
        .safeAreaBar(edge:.bottom,spacing:0) {
          BottomBar {
            Button("添加素材…",systemImage:"plus") { pickMedia() }.buttonStyle(.borderless)
            Spacer(minLength:0)
            if !removedMedia.isEmpty {
              Menu { restoreMediaMenu } label: { Image(systemName:"arrow.uturn.backward") }
                .accessibilityLabel("恢复已移除素材").help("恢复已移除素材")
            }
            Button("移出项目",systemImage:"trash") { if let item=currentMedia { changeMedia(item,removed:true) } }
              .labelStyle(.iconOnly).disabled(currentMedia == nil || studioBusy || changingMedia)
              .accessibilityLabel("移出项目")
              .help("\(StudioShortcut.removeMedia.hint)；原视频和选片会保留，可以从恢复菜单放回")
          }
        }
    }.frame(minWidth:190,idealWidth:225,maxWidth:290).background(AppSurface.content)
  }

  private var studioFooter: some View {
    BottomBar {
      if let job,job.state == "running" {
        ProgressView().controlSize(.small)
        VStack(alignment:.leading,spacing:3) {
          Text(job.message).lineLimit(1).help(job.message)
          ProgressView(value:job.progress).frame(maxWidth:280)
        }
        Button("暂停处理",systemImage:"pause.fill") { pausePipeline() }.labelStyle(.iconOnly)
          .accessibilityLabel("暂停处理").help("暂停处理")
      }
      if mode == "review" {
        Button(playing ? "暂停" : "播放片段",systemImage:playing ? "pause.fill" : "play.fill") {
          Task { await toggleWorkspacePlayback() }
        }.disabled(current == nil).help(StudioShortcut.playPause.hint)
        Button(autoReview ? "停止连播" : "自动连播",systemImage:autoReview ? "stop.fill" : "play.rectangle.on.rectangle") {
          if autoReview { autoReview=false;preview?.pause();player?.stop() }
          else { autoReview=true;if let first=orderedReview.first(where: { $0.id == selectedClip }) ?? orderedReview.first { Task { await play(first,toggle:false) } } }
        }.disabled(orderedReview.isEmpty)
        Button("下一段",systemImage:"forward.end") { advanceReview() }.labelStyle(.iconOnly).disabled(orderedReview.isEmpty)
          .accessibilityLabel("下一段").help("跳到下一段")
      } else if !studioBusy {
        Button(playing ? "暂停" : "播放",systemImage:playing ? "pause.fill" : "play.fill") {
          Task { await toggleWorkspacePlayback() }
        }.help(StudioShortcut.playPause.hint)
        Label("\(referenceCount) 段目标声音",systemImage:"pin")
        if savingTimeline { Text("正在保存…").foregroundStyle(.secondary) }
      }
      Spacer(minLength:8)
      if studioBusy,(job?.matched_count ?? 0)>0,mode != "review" {
        Button("核对已找到的 \(job?.matched_count ?? 0) 段",systemImage:"checkmark.rectangle.stack") { mode="review" }
      }
      if !studioBusy {
        if mode == "review" {
          Text("已接受 \(accepted.count) 段").foregroundStyle(.secondary)
          Button("制作音色",systemImage:"arrow.right") { mode="output" }.disabled(accepted.isEmpty)
            .buttonStyle(.borderedProminent)
        } else {
          Button("开始匹配",systemImage:"waveform.badge.magnifyingglass") { startTimelineMatching() }
            .buttonStyle(.borderedProminent).disabled(referenceCount == 0)
            .help("分析全部视频，匹配高亮片段的声音，识别画面字幕并检查素材质量")
        }
      }
    }
  }

  @ViewBuilder private var videoPane: some View {
    if let preview, let previewURL, let currentMedia, hasVideo(currentMedia) {
      StudioVideoPane(player:preview,source:previewURL,region:$subtitleRegion,
                      editingRegion:$editingSubtitleRegion,cues:videoStatus?.cues ?? [],
                      cueSource:videoStatus?.subtitle_source ?? "none",onRegionFinish:saveSubtitleRegion,
                      visibleStart:visibleVideoStart,visibleEnd:visibleVideoEnd,
                      preferredHeight:mode == "review" ? (workspaceHeight < 660 ? 170 : 220) : 260,
                      showsFilmstrip:false,fillsAvailableHeight:["media","review"].contains(mode),showsControls:false)
    } else if let preview {
      NativeVideoPlayer(player:preview).frame(height:100)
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
        onCreate:{ await reload() },sharedPlayer:preview,compactControls:mode == "media",
        onVisibleWindow:{ start,end in visibleVideoStart=start;visibleVideoEnd=end },
        onEdit:{ before,after in
          store.clipEdits.record(project:projectID,before:before,after:after,name:String(localized: "裁剪片段"),manager:undoManager)
        },onNew:{ clip in
          store.clipEdits.created(project:projectID,clip:clip,manager:undoManager)
        },onBatchEdit:{ store.clipEdits.record($0,name:String(localized: "选择目标说话人"),manager:undoManager) }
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
    VStack(spacing:0) {
      VStack(spacing:0) {
        HStack {
          Button("返回选片",systemImage:"chevron.left") { mode="media" }.buttonStyle(.borderless)
          Spacer()
        }.padding(.horizontal,28).padding(.top,18)
        SettingsPaneHeading(title:String(localized: "处理系列"),subtitle:String(localized: "\(media.count) 个素材 · 已完成的候选片段会分批进入核对队列。"),
                            icon:"waveform.path",color:.purple)
        Form {
          Section("处理方式") {
            mediaPicker
            Toggle(isOn:$recognizeFrames) {
              Text("识别画面字幕")
              Text("从视频画面里读出字幕，用来核对语音转写。")
            }
            Toggle(isOn:$clean) {
              Text("素材是干净人声")
              Text("跳过人声与音乐的分离。")
            }
            Toggle(isOn:$single) {
              Text("素材只有一位说话人")
              Text("所有语音都算作同一个人，不再区分说话人。")
            }
          }.disabled(studioBusy)
          if recognizeFrames {
            Section {
              LabeledContent("识别范围",value:String(localized: "使用视频中设置的字幕区域"))
              Button("返回视频调整字幕框…",systemImage:"viewfinder") {
                mode="media";editingSubtitleRegion=true
              }
            } footer: {
              Text("画面字幕在这台 Mac 上识别；各集的字幕位置可以逐集调整，识别出的文字仍需与原声核对。")
            }
          }
          if let job {
            Section("处理进度") {
              HStack(alignment:.top) {
                if job.state == "running" { ProgressView().controlSize(.small) }
                Text(job.message).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                Spacer()
                Text("\(Int(job.progress*100))%").monospacedDigit().foregroundStyle(.secondary)
              }
              ProgressView(value:job.progress)
              if job.state == "paused" || job.state == "error" {
                Text("已完成的阶段会保留，重新执行即可继续。")
                  .font(.caption).foregroundStyle(.secondary)
              }
              DisclosureGroup("处理详情",isExpanded:$pipelineDetails) {
                ForEach(Array(steps.enumerated()),id:\.offset) { index,name in
                  HStack(spacing:10) { stageIcon(index+1).frame(width:18);Text(name);Spacer() }
                    .padding(.vertical,3)
                }
                if let log=job.log,!log.isEmpty {
                  DisclosureGroup("查看日志") {
                    Text(log.joined(separator:"\n")).font(.system(.caption,design:.monospaced)).textSelection(.enabled)
                  }
                }
              }
            }
          }
          Section {
            Label("音视频和处理结果都保存在这台 Mac 上。",systemImage:"internaldrive")
              .font(.caption).foregroundStyle(.secondary)
          }
        }.formStyle(.grouped).scrollContentBackground(.hidden)
      }.frame(maxWidth:760).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.top)
      BottomBar {
        Text("\(clips.filter { $0.seed == 1 }.count) 段目标声音").foregroundStyle(.secondary)
        Spacer()
        if studioBusy {
          Button("暂停处理",systemImage:"pause.fill") { pausePipeline() }
        } else {
          Button("处理当前素材") { runSeries("analyze",all:false) }.disabled(selectedMedia == nil)
          Button("处理整个系列",systemImage:"play.fill") { runSeries("analyze",all:true) }
            .buttonStyle(.borderedProminent).disabled(media.isEmpty)
            .keyboardShortcut(.return,modifiers:.command)
            .help(StudioShortcut.processSeries.hint)
        }
      }
    }.background(AppSurface.canvas)
  }

  @ViewBuilder private func stageIcon(_ stage: Int) -> some View {
    if (job?.state == "done" && job?.stage == 10) || (job?.stage ?? 0) > stage {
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
      HStack {
        Button("返回选片",systemImage:"chevron.left") { mode="media" }.buttonStyle(.borderless)
        mediaPicker;Spacer()
        Button("字幕区域",systemImage:"viewfinder") { toggleSubtitleRegion() }
      }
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
    HSplitView {
      VStack(spacing:0) {
        HStack {
          Text("候选片段").font(.headline)
          Spacer()
          Text("\(displayed.count)").font(.caption).foregroundStyle(.secondary)
        }.padding(.horizontal,16).padding(.top,18).padding(.bottom,10)
        HStack(spacing:8) {
          Picker("片段状态",selection:$filter) {
            Text("全部").tag("all")
            Text("待核对").tag("pending")
            Text("已接受").tag("accepted")
            Text("已拒绝").tag("rejected")
          }.labelsHidden().frame(maxWidth:.infinity)
          Button("匹配条件",systemImage:"line.3.horizontal.decrease") {
            inspectorTab="filter";inspecting=true
          }.labelStyle(.iconOnly).buttonStyle(.borderless).help("匹配条件")
          Menu {
            Button("重新匹配") { match() }.disabled(!clips.contains { $0.seed == 1 })
            if matchedIDs != nil { Button("显示所有片段") { matchedIDs=nil;filter="all" } }
          } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize()
            .accessibilityLabel("更多操作").help("更多操作")
        }.controlSize(.small).padding(.horizontal,12).padding(.bottom,9)
        StudioClipBrowser(clips:displayed,mediaNames:Dictionary(uniqueKeysWithValues:media.map { ($0.id,$0.data.name ?? String(localized: "素材")) }),
          selection:$selectedClip,play:{ clip in Task { await play(clip) } },accept:accept,
          reject:{ clip in Task { await patch(clip,["status":"rejected"]) } },edit:edit,
          seed:{ clip in Task { await patch(clip,["seed":clip.seed == 1 ? 0 : 1]) } })
          .safeAreaBar(edge:.bottom,spacing:0) {
            BottomBar {
              Label("已接受 \(accepted.count) 段",systemImage:"checkmark.circle").foregroundStyle(.secondary)
              Spacer(minLength:0)
            }
          }
      }.frame(minWidth:225,idealWidth:280,maxWidth:350).background(AppSurface.content)
      VStack(spacing:0) {
        if let clip=current {
          ScrollView {
            VStack(alignment:.leading,spacing:20) {
              PaneSectionHeading(title:currentMedia?.data.name ?? String(localized: "片段核对"),
                subtitle:"\(timecode(Double(clip.start_ms)/1000)) – \(timecode(Double(clip.end_ms)/1000))") {
                Menu {
                  Button(clip.seed == 1 ? "取消目标声音" : "设为目标声音",systemImage:"pin") {
                    Task { await patch(clip,["seed":clip.seed == 1 ? 0 : 1]) }
                  }
                  Button("编辑文字与裁剪…") { edit(clip) }
                } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize()
                  .accessibilityLabel("更多操作").help("更多操作")
              }
              videoPane
              ViewThatFits(in:.horizontal) {
                HStack(alignment:.top,spacing:16) {
                  reviewTranscription.frame(minWidth:245)
                  reviewSubtitle(clip).frame(minWidth:245)
                }
                VStack(spacing:16) { reviewTranscription;reviewSubtitle(clip) }
              }
            }.padding(24).frame(maxWidth:1180).frame(maxWidth:.infinity)
          }
          .safeAreaBar(edge:.bottom,spacing:0) {
            BottomBar {
              Button(playing ? "暂停" : "播放片段",systemImage:playing ? "pause.fill" : "play.fill") {
                Task { await play(clip) }
              }
              Button("拒绝",systemImage:"xmark") { Task { await patch(clip,["status":"rejected"]) } }
              Spacer(minLength:8)
              Button("保存并接受",systemImage:"checkmark") { accept(clip) }
                .buttonStyle(.borderedProminent)
                .disabled(reviewDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
          }
        } else {
          ContentUnavailableView("选择一个片段",systemImage:"play.rectangle",
            description:Text("查看画面，核对声音和文字，再决定是否接受。"))
            .frame(maxWidth:.infinity,maxHeight:.infinity)
        }
      }.frame(minWidth:0,maxWidth:.infinity).background(AppSurface.canvas)
    }
  }

  private var reviewTranscription: some View {
    InsetPanel {
      TextEditor(text:$reviewDraft).font(.body).lineSpacing(4)
        .scrollContentBackground(.hidden).frame(minHeight:110,idealHeight:130)
        .accessibilityLabel("核对片段文字")
      HStack {
        Text("与听到的内容保持一致。").font(.caption).foregroundStyle(.secondary)
        Spacer()
        Button("保存") { if let current { Task { await patch(current,["text":reviewDraft]) } } }
          .buttonStyle(.borderless).disabled(reviewDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
      }
    } label: { Text("语音转写") }
  }

  private func reviewSubtitle(_ clip:Clip) -> some View {
    InsetPanel {
      Text(clip.subtitle_text?.isEmpty == false ? clip.subtitle_text! : String(localized: "这段没有参考字幕。可在选片页识别画面字幕。"))
        .font(.body).lineSpacing(4).textSelection(.enabled)
        .frame(maxWidth:.infinity,minHeight:85,alignment:.topLeading)
      if let difference=clip.subtitle_difference {
        Label(String(localized: "与转写差异 \(Int(difference*100))%"),systemImage:difference>0.2 ? "exclamationmark.triangle" : "checkmark.circle")
          .font(.caption).foregroundStyle(difference>0.2 ? Color.orange : .secondary)
      }
      HStack {
        Text(videoStatus?.subtitle_source == "frame-ocr" ? "画面识别 · 请核对原声" : "文字字幕 · 请核对原声")
          .font(.caption).foregroundStyle(.secondary)
        Spacer()
        Button("采用文字") { reviewDraft=clip.subtitle_text ?? reviewDraft }.buttonStyle(.borderless)
          .disabled(clip.subtitle_text?.isEmpty != false)
      }
    } label: { Text("参考字幕") }
  }

  private var clipTable: some View {
    Table(displayed, selection: $selectedClip) {
      TableColumn("转写") { clip in
        HStack(spacing: 6) {
          if clip.seed == 1 { Image(systemName: "pin.fill").foregroundStyle(.tint) }
          VStack(alignment:.leading,spacing:3) {
            Text(clip.text).lineLimit(2)
            if mode == "review" {
              Text(media.first { $0.id == clip.media_id }?.data.name ?? String(localized: "素材"))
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
          description: Text(clips.isEmpty ? "处理素材后，在时间线上选取目标声音。" : "调整筛选条件以查看其他片段。"))
      }
    }
    .contextMenu {
      if let current {
        Button("试听") { Task { await play(current) } }
        Button("接受") { accept(current) }
        Button("拒绝") { Task { await patch(current, ["status": "rejected"]) } }
        Divider()
        Button(current.seed == 1 ? "取消目标声音" : "设为目标声音") {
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
    VStack(spacing:0) {
      SettingsPaneHeading(title:String(localized: "制作音色"),subtitle:String(localized: "把核对过的声音保存为这台 Mac 上可用的音色。"),icon:"person.wave.2.fill",color:.blue)
      Form {
      Section("项目素材") {
        LabeledContent("已接受片段", value: String(localized: "\(accepted.count) 条"))
        LabeledContent("可用时长", value: String(format: String(localized: "%.1f 分钟"), acceptedSeconds / 60))
        LabeledContent("目标声音", value: String(localized: "\(clips.filter { $0.seed == 1 }.count) 条"))
      }
      Section {
        Picker("参考录音", selection: $selectedClip) {
          Text("选择已接受片段").tag(String?.none)
          ForEach(accepted.filter { $0.dur_s > 0 }) { clip in
            Text("\(clip.dur_s, specifier: "%.1f") 秒 · \(clip.text.prefix(24))").tag(
              Optional(clip.id))
          }
        }
        if let recommended {
          LabeledContent("推荐的参考录音") {
            Text("\(recommended.dur_s, specifier: "%.1f") 秒").foregroundStyle(.secondary)
            Button("使用推荐") { selectedClip = recommended.id }
          }
        }
        if let current { Text(current.text).foregroundStyle(.secondary).textSelection(.enabled) }
        Button("创建音色…", systemImage: "person.wave.2") { creating = true }.disabled(
          current?.status != "accepted" || (current?.dur_s ?? 0) <= 0)
      } header: {
        Text("创建音色")
      } footer: {
        Text("选一段已核对的清晰对白作为参考录音，一两秒的短句也可以；创建后马上就能用来朗读。")
      }
      Section {
        Button("导出数据集…", systemImage: "shippingbox") { exportDataset() }.disabled(
          accepted.count < 2)
      } header: {
        Text("数据集")
      } footer: {
        Text("把已接受片段的音频、文字和参考录音导出到这台 Mac 上。")
      }
      }.formStyle(.grouped).scrollContentBackground(.hidden)
    }.frame(maxWidth:760,maxHeight:.infinity).frame(maxWidth:.infinity,alignment:.top)
      .background(AppSurface.canvas)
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
        Text("不按时长排除片段；可多选同一角色的一两秒短对白。").font(.caption).foregroundStyle(.secondary)
        LabeledContent("最低估计信噪比", value: "\(Int(minSNR)) dB")
        Slider(value: $minSNR, in: 0...40).accessibilityLabel("最低估计信噪比")
        LabeledContent("伴奏/人声上限", value: "\(Int(maxAccomp * 100))%")
        Slider(value: $maxAccomp, in: 0...1).accessibilityLabel("伴奏/人声上限")
        LabeledContent("削波上限", value: String(format: "%.1f%%", maxClipping * 100))
        Slider(value: $maxClipping, in: 0...0.1).accessibilityLabel("削波上限")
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
          clip.seed == 1 ? "取消目标声音" : "设为目标声音", systemImage: clip.seed == 1 ? "pin.slash" : "pin"
        ) { Task { await patch(clip, ["seed": clip.seed == 1 ? 0 : 1]) } }
      }
      Section("音频质量") {
        LabeledContent("响度", value: String(format: "%.1f LUFS", clip.lufs))
        LabeledContent("削波", value: String(format: "%.2f%%", clip.clip_ratio * 100))
        LabeledContent("估计信噪比", value: clip.snr_db.map { String(format: "%.1f dB", $0) } ?? "—")
        LabeledContent(
          "伴奏/人声能量比", value: clip.accomp_ratio.map { String(format: "%.1f%%", $0 * 100) } ?? "—")
        LabeledContent("重叠说话", value: clip.overlap.map { $0 == 0 ? String(localized: "未检测到") : String(localized: "有重叠") } ?? String(localized: "未分析"))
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
    ["pending": String(localized: "待核对"), "accepted": String(localized: "已接受"), "rejected": String(localized: "已拒绝")][value] ?? value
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
      removedMedia = try await store.engine.get("/v1/projects/\(projectID)/media?removed=true")
      let activeIDs=Set(media.map(\.id))
      timelines=timelines.filter { activeIDs.contains($0.key) }
      if !media.contains(where:{ $0.id == selectedMedia }) { selectedMedia=media.first?.id }
      for item in media {
        if timelines[item.id] == nil {
          timelines[item.id] = try await store.engine.get("/v1/projects/\(projectID)/media/\(item.id)/timeline")
        }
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
      if let queue=try? await store.engine.raw("/v1/projects/\(projectID)/review-queue",method:"GET"),queue["matched"] as? Bool == true {
        matchedIDs=Set(queue["clip_ids"] as? [String] ?? [])
      }
      if selectedMedia == nil { selectedMedia = media.first?.id }
      if !clips.contains(where: { $0.id == selectedClip }) || (mode == "review" && !orderedReview.contains(where: { $0.id == selectedClip })) {
        selectedClip = mode == "review" ? orderedReview.first?.id : Clip.firstCandidate(in:clips,mediaID:selectedMedia)?.id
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
          String(localized: "已清理 ")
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
    panel.message = String(localized: "选择音视频文件或包含素材的文件夹。")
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
      store.error = String(localized: "所选文件夹中没有支持的音视频文件。")
      return
    }
    importing = MediaImportBatch(
      urls: files.sorted { $0.path.localizedStandardCompare($1.path) == .orderedAscending })
  }
  @ViewBuilder private var restoreMediaMenu:some View {
    ForEach(removedMedia) { item in
      Button("恢复 \(item.data.name ?? URL(fileURLWithPath:item.path).lastPathComponent)") { changeMedia(item,removed:false) }
        .disabled(studioBusy || changingMedia)
    }
  }
  private func changeMedia(_ item:Media,removed:Bool) {
    guard !studioBusy,!changingMedia else { return }
    changingMedia=true;autoReview=false;preview?.pause();player?.stop()
    let snapshot=timelines[item.id]
    Task {
      await store.perform {
        if removed,let snapshot {
          let _:StudioTimelineState=try await store.engine.call("/v1/projects/\(projectID)/media/\(item.id)/timeline",method:"POST",body:timelineBody(snapshot))
        }
        let _:Media=try await store.engine.call("/v1/projects/\(projectID)/media/\(item.id)"+(removed ? "" : "/restore"),method:removed ? "DELETE" : "POST",body:[:])
        if selectedMedia == item.id { preview?.pause();preview=nil;previewURL=nil }
        await reload()
        if !removed { selectedMedia=item.id }
      }
      changingMedia=false
    }
  }
  private var timelineSaveKey:String {
    guard !changingMedia,let mid=selectedMedia,let value=timelines[mid] else { return "" }
    let encoder=JSONEncoder();encoder.outputFormatting = .sortedKeys
    return mid+((try? encoder.encode(value).base64EncodedString()) ?? "")
  }
  private func timelineBody(_ value:StudioTimelineState) -> [String:Any] {
    ["ranges":value.ranges.map { ["id":$0.id,"start":$0.start,"end":$0.end,"selected":$0.selected] as [String:Any] }]
  }
  private func startTimelineMatching() {
    guard referenceCount > 0 else { return }
    autoReview=false;preview?.pause();player?.stop()
    let snapshot=timelines
    let priorityMedia=selectedMedia
    Task {
      await store.perform {
        for item in media {
          if let value=snapshot[item.id] {
            let _:StudioTimelineState=try await store.engine.call("/v1/projects/\(projectID)/media/\(item.id)/timeline",method:"POST",body:timelineBody(value))
          }
        }
        let initial:Job=try await store.engine.call("/v1/projects/\(projectID)/series/run",method:"POST",body:[
          "action":"analyze","media_ids":media.map(\.id),"timeline_references":true,
          "fast_matching":true,"priority_media_id":priorityMedia ?? "",
          "ocr":true,"frame_subtitles_only":true,"word_alignment":false,"clean_recording":clean,"single_speaker":single,
          "match":["threshold":threshold,
                   "min_snr":minSNR,"max_accomp":maxAccomp,"max_clip":maxClipping,"penalty":penalty,
                   "exclude_overlap":excludeOverlap,"reference_only":true]
        ])
        job=initial;store.activeJob=initial
      }
    }
  }
  private func advanceReview() {
    guard !advancingReview else { return }
    let queue=orderedReview
    let next:Clip?
    if let id=selectedClip,let index=queue.firstIndex(where: { $0.id == id }) {
      next=index+1 < queue.count ? queue[index+1] : nil
    } else { next=queue.first }
    guard let next else { store.debug.record("studio_sequence_finished");autoReview=false;preview?.pause();player?.stop();return }
    store.debug.record("studio_advance",values:["start_ms":next.start_ms,"end_ms":next.end_ms])
    advancingReview=true
    Task { await play(next,toggle:false);advancingReview=false }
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
            "match":["threshold":threshold,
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
            "threshold": threshold,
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
    guard !clip.awaitingVerification else { store.error=String(localized: "音频与字幕仍在核对，完成后才能加入训练集。");return }
    let text=mode == "review" && selectedClip == clip.id ? reviewDraft : clip.text
    guard (clip.quality_issues ?? []).isEmpty else { store.error=String(localized: "此片段已被质量检查排除，请重新处理后再接受。");return }
    guard !text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {
      store.error=String(localized: "请先核对并填写片段文字。");return
    }
    Task { await patch(clip,["status":"accepted","text":text]) }
  }
  private func patch(_ clip: Clip, _ values: [String: Any]) async {
    let queue=orderedReview
    let next = queue.firstIndex(where: { $0.id == clip.id }).flatMap { index in
      queue.indices.contains(index + 1) ? queue[index + 1] : nil
    }
    await store.perform {
      var body = values
      body["project_id"] = projectID
      let saved: Clip = try await store.engine.call(
        "/v1/clips/\(clip.id)", method: "PATCH", body: body)
      store.clipEdits.record(
        project: projectID, before: clip, after: saved,
        name: values["status"] != nil ? String(localized: "核对标记") : String(localized: "编辑片段"), manager: undoManager)
      await reload()
      if values["status"] != nil {
        selectedClip = next?.id
        if autoReview,let next { await play(next, toggle:false) }
      }
    }
  }
  private func toggleWorkspacePlayback() async {
    if let preview {
      autoReview=false
      if preview.rate != 0 { preview.pause();playing=false;return }
      player?.stop()
      let time=preview.currentTime().seconds
      if mode == "review",let current {
        let a=Double(current.start_ms)/1000,b=Double(current.end_ms)/1000
        preview.currentItem?.forwardPlaybackEndTime=CMTime(seconds:b,preferredTimescale:16000)
        if !time.isFinite || time < a || time >= b-0.01 {
          await preview.seek(to:CMTime(seconds:a,preferredTimescale:16000),toleranceBefore:.zero,toleranceAfter:.zero)
        }
      } else {
        preview.currentItem?.forwardPlaybackEndTime = .invalid
        let end=preview.currentItem?.duration.seconds ?? .infinity
        if time.isFinite,end.isFinite,time >= end-0.01 {
          await preview.seek(to:.zero,toleranceBefore:.zero,toleranceAfter:.zero)
        }
      }
      preview.play();playing=true
      store.debug.record("studio_space_play",values:["ms":Int(max(0,preview.currentTime().seconds.isFinite ? preview.currentTime().seconds : 0)*1000)])
    } else if let current { await play(current) }
  }
  private func play(_ clip: Clip, toggle: Bool = true) async {
    if selectedMedia != clip.media_id { selectedMedia=clip.media_id;loadPreview() }
    if let preview, let source=media.first(where:{ $0.id == clip.media_id }),hasVideo(source) {
      if toggle, selectedClip == clip.id,preview.rate != 0 { preview.pause();playing=false;return }
      player?.stop();selectedClip=clip.id
      preview.currentItem?.forwardPlaybackEndTime=CMTime(seconds:Double(clip.end_ms)/1000,preferredTimescale:16000)
      await preview.seek(to:CMTime(seconds:Double(clip.start_ms)/1000,preferredTimescale:16000),
                         toleranceBefore:.zero,toleranceAfter:.zero)
      preview.play();playing=true
      store.debug.record("studio_play_started",values:["start_ms":clip.start_ms,"end_ms":clip.end_ms])
      return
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
        throw NSError(domain: "Audio", code: 1, userInfo: [NSLocalizedDescriptionKey: String(localized: "片段音频还没有生成")])
      }
      player = try AVAudioPlayer(data: data)
      player?.play()
      playing = true
    }
  }
  private func mediaPreviewURL(_ item:Media) -> URL {
    if let path=videoStatuses[item.id]?.preview_path,FileManager.default.fileExists(atPath:path) {
      return URL(fileURLWithPath:path)
    }
    if let root=store.engine.health?.data_root {
      let proxy=URL(fileURLWithPath:root).appendingPathComponent("projects/\(projectID)/media/\(item.id)/proxy.mp4")
      if FileManager.default.fileExists(atPath:proxy.path) { return proxy }
    }
    return URL(fileURLWithPath:item.path)
  }
  private func loadPreview() {
    guard let item=currentMedia else { preview?.pause();preview=nil;previewURL=nil;return }
    let url=mediaPreviewURL(item)
    guard previewURL != url else { return }
    preview?.pause()
    previewURL=url
    preview=FileManager.default.fileExists(atPath:url.path) ? AVPlayer(url:url) : nil
    preview?.automaticallyWaitsToMinimizeStalling=false
    subtitleRegion=SubtitleRegion(videoStatus?.roi ?? [0.08,0.72,0.84,0.23])
    if let current,current.media_id == item.id {
      preview?.seek(to:CMTime(seconds:Double(current.start_ms)/1000,preferredTimescale:16000),
                    toleranceBefore:.zero,toleranceAfter:.zero)
    }
  }
}
