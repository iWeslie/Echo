import AppKit
import SwiftUI
import Vision
import XCTest
@testable import Echo

/// Production views rendered with isolated test data. These are content-layout images,
/// not desktop screenshots, physical interaction tests, or proof of unlocked display timing.
final class SystemInterfaceLayoutTests: XCTestCase {
  /// Chinese that an English page may still show: what a voice says (filler chips and
  /// lines, listening scripts) and fixture content named by a test.
  @MainActor private var spokenContent: [String] = []
  @MainActor private var bundledSpokenContent: [String] {
    BreezeExpression.allFillerGroups.flatMap { $0.chips + $0.lines.flatMap { [$0.filler, $0.text] } }
      + VoiceReviewScript.all.flatMap(\.sentences)
  }

  @MainActor func testRenderDebugSettingsInBothAppearances() async throws {
    let root = TestPaths.repositoryRoot
    let evidence = root.appendingPathComponent("Artifacts/qa/" + TestLanguage.folder("debug-mode-ui"))
    try FileManager.default.createDirectory(at: evidence, withIntermediateDirectories: true)
    let suite = "Echo.debug-layout." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    defaults.set("debug", forKey: "settingsTab")
    DebugModePreferences.configure(defaults)
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let debug = DebugModeController(defaults: defaults, directory: temporary)
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: temporary), debug: debug)
    for dark in [false, true] {
      try await render(SettingsView(loadsSettings: false), store: store, defaults: defaults,
        size: CGSize(width: 880, height: 680), dark: dark,
        path: evidence.appendingPathComponent(dark ? "debug-dark.png" : "debug-light.png"), expected: TestLanguage.text("调试模式"))
    }
    defaults.set(false, forKey: DebugModePreferences.mode)
    try await render(SettingsView(loadsSettings: false), store: store, defaults: defaults,
      size: CGSize(width: 800, height: 570), dark: false,
      path: evidence.appendingPathComponent("debug-disabled-minimum.png"), expected: TestLanguage.text("调试记录已暂停"))
    await debug.flush()
    XCTAssertFalse(FileManager.default.fileExists(atPath: temporary.path), "Offscreen settings must not start debug writers")
  }
  /// The first-run guide, one image per step. Rendering only reads permission state; nothing
  /// here asks the system for a permission or starts a download.
  @MainActor func testRenderFirstRunGuideInBothAppearances() async throws {
    let evidence = TestPaths.repositoryRoot.appendingPathComponent("Artifacts/qa/" + TestLanguage.folder("system-ui"))
    try FileManager.default.createDirectory(at: evidence, withIntermediateDirectories: true)
    let suite = "Echo.guide-layout." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("echo-guide-" + UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let store = AppState(
      dictationDiagnostics: DictationDiagnostics(directory: temporary.appendingPathComponent("diagnostics")),
      debug: DebugModeController(defaults: defaults, directory: temporary.appendingPathComponent("debug")))
    let names: [OnboardingStep: String] = [.welcome: "welcome", .models: "models", .permissions: "permissions", .tryIt: "try"]
    for step in OnboardingStep.allCases {
      for dark in [false, true] {
        let name = try XCTUnwrap(names[step])
        try await render(
          WelcomeView(step: step), store: store, defaults: defaults, size: OnboardingLayout.sheet,
          dark: dark, path: evidence.appendingPathComponent("guide-\(name)-\(dark ? "dark" : "light").png"),
          expected: step.heading, active: false)
      }
    }
    XCTAssertFalse(defaults.bool(forKey: OnboardingFlow.seenKey), "Rendering the guide must not mark it as seen")
  }
  @MainActor func testRenderProductionPagesInBothAppearances() async throws {
    let root=TestPaths.repositoryRoot
    let evidence=root.appendingPathComponent("Artifacts/qa/"+TestLanguage.folder("system-ui"))
    try FileManager.default.createDirectory(at:evidence,withIntermediateDirectories:true)
    let source=root.appendingPathComponent("Artifacts/qa/video-studio-bundled-acceptance.json")
    guard FileManager.default.fileExists(atPath:source.path) else { throw XCTSkip("Generate the labelled video studio fixtures first") }
    let report=try XCTUnwrap(JSONSerialization.jsonObject(with:Data(contentsOf:source)) as? [String:Any])
    let project=try XCTUnwrap(report["project"] as? [String:Any])
    let pid=try XCTUnwrap(project["id"] as? String)
    let temporary=FileManager.default.temporaryDirectory.appendingPathComponent("echo-design-"+UUID().uuidString)
    let data=temporary.appendingPathComponent("data")
    try FileManager.default.createDirectory(at:data.appendingPathComponent("projects"),withIntermediateDirectories:true)
    let original=root.appendingPathComponent("Artifacts/qa/video-studio-bundled-data")
    try FileManager.default.copyItem(at:original.appendingPathComponent("projects/"+pid),to:data.appendingPathComponent("projects/"+pid))
    try FileManager.default.copyItem(at:original.appendingPathComponent("history.sqlite"),to:data.appendingPathComponent("history.sqlite"))
    // The copied resume fixture also contains a third, OCR-only file. Use the two prepared
    // videos for the editor layout; no production databases or recordings are changed.
    let prepare=Process()
    prepare.executableURL=root.appendingPathComponent("Engine/.venv/bin/python")
    let mids=try XCTUnwrap(report["media"] as? [[String:Any]]).compactMap { $0["id"] as? String }
    prepare.arguments=["-c","import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('DELETE FROM jobs'); db.execute('DELETE FROM media WHERE id NOT IN (?,?)',sys.argv[2:]); db.commit()",
      data.appendingPathComponent("projects/"+pid+"/project.sqlite").path]+mids
    try prepare.run();prepare.waitUntilExit();XCTAssertEqual(prepare.terminationStatus,0)
    let suite="com.weslie.echo.layout."+UUID().uuidString
    let defaults=try XCTUnwrap(UserDefaults(suiteName:suite))
    defer{TestDefaults.remove(defaults,suite:suite)}
    defaults.set(true,forKey:"welcomed");defaults.set(pid,forKey:"lastStudioProject")
    let store=AppState(dictationDiagnostics:DictationDiagnostics(directory:temporary.appendingPathComponent("diagnostics")),
      debug:DebugModeController(defaults:defaults,directory:temporary.appendingPathComponent("debug")))
    store.engine.dataDirectory=data
    await store.engine.start()
    defer {
      store.engine.stop();defaults.removePersistentDomain(forName:suite)
      try? FileManager.default.removeItem(at:temporary)
    }
    XCTAssertGreaterThan(store.engine.port,0)
    store.projects=try await store.engine.get("/v1/projects")
    let actualVoice=try XCTUnwrap(report["voice"] as? [String:Any])
    var fixtureVoice=actualVoice
    if !store.selectedVoice.isEmpty { fixtureVoice["id"]=store.selectedVoice }
    if TestLanguage.english { fixtureVoice["name"]="Video Acceptance · Local Zero-Shot Voice" }
    store.voices=[try JSONDecoder().decode(Voice.self,from:JSONSerialization.data(withJSONObject:fixtureVoice))]
    store.history=[
      .init(id:"layout-1",text:TestLanguage.pick("把想法自然地说出来，再把时间留给创作。这是一条用于检查文字排版的测试记录。","Say what you think the way you would say it, and keep the time for making things. This record is here to check how text is laid out."),app:TestLanguage.pick("备忘录","Notes"),created_at:"2026-10-19T09:40:00Z",latency:420,raw_text:nil),
      .init(id:"layout-2",text:TestLanguage.pick("整理今天的视频素材，选取一段清晰的声音作为参考。","Sort today’s video media and pick a clear stretch of speech as the reference."),app:"TextEdit",created_at:"2026-10-19T09:20:00Z",latency:510,raw_text:nil),
    ]
    var images:[String]=[]
    for dark in [false,true] {
      let theme=dark ? "dark" : "light"
      for category in SettingsCategory.all {
        defaults.set(category.id,forKey:"settingsTab")
        let name="settings-\(category.id)-\(theme)"
        try await render(SettingsView(loadsSettings:false),store:store,defaults:defaults,
          size:CGSize(width:880,height:680),dark:dark,path:evidence.appendingPathComponent(name+".png"),expected:category.title)
        images.append(name)
      }
      for mode in ["media","pipeline","review","output"] {
        store.page = .studio
        let name="studio-\(mode)-\(theme)"
        try await render(StudioView(compact:false,initialMode:mode),store:store,defaults:defaults,
          size:CGSize(width:1180,height:760),dark:dark,path:evidence.appendingPathComponent(name+".png"),expected:mode == "review" ? "Hello" : nil)
        images.append(name)
      }
      // 朗读 is rendered once per speech model. Image names keep the ids the two separate
      // pages had, so evidence from before the merge lines up file by file.
      let pages:[(Page,ReadAloudModel?,String)]=[(.dictation,nil,Page.dictation.id),(.playground,.qwen,Page.playground.id),
        (.playground,.breeze,"readAloud-breeze"),(.converse,nil,Page.converse.id),(.voices,nil,Page.voices.id),
        (.review,nil,Page.review.id),(.dashboard,nil,Page.dashboard.id)]
      for (page,model,id) in pages {
        store.page=page
        // Each speech model loads its own family on entry; start it in that state so the
        // isolated engine (which has no models) is never asked to switch.
        if let model {
          defaults.set(model.rawValue,forKey:ReadAloudModel.preferenceKey)
          store.selectedTTSModel = model == .breeze ? AppState.breezeTTSModel : AppState.recommendedQwenTTSModel
        }
        let name="main-\(id)-\(theme)"
        try await render(RootView(),store:store,defaults:defaults,
          size:CGSize(width:1180,height:760),dark:dark,path:evidence.appendingPathComponent(name+".png"),
          // Text only that model's page shows, so a switch that did not take cannot pass.
          expected:model.map { $0 == .breeze ? TestLanguage.pick("逐句播放","sentence by sentence") : TestLanguage.text("千问版本") })
        images.append(name)
      }
      // The Breeze panel is taller than the window; render it whole so every section is checked.
      store.selectedTTSModel=AppState.breezeTTSModel
      let panelName="advanced-panel-\(theme)"
      try await render(BreezeStudioPanel(text:.constant("嗯……"),volume:.constant(0.8)),store:store,defaults:defaults,
        size:CGSize(width:380,height:1900),dark:dark,path:evidence.appendingPathComponent(panelName+".png"),expected:TestLanguage.text("变化程度"))
      images.append(panelName)
      store.page = .dictation
      store.unwrittenDictation = TestLanguage.pick("第一段完整结果。\n\n第二段完整结果，包含 VoiceDock 和中文。","The first full result.\n\nThe second full result, with VoiceDock in it.")
      let recoveryName = "dictation-unwritten-\(theme)"
      try await render(RootView(),store:store,defaults:defaults,
        size:CGSize(width:1180,height:760),dark:dark,
        path:evidence.appendingPathComponent(recoveryName+".png"),expected:String(DictationPage.unwrittenMessage.prefix(8)))
      images.append(recoveryName)
      store.unwrittenDictation = ""
      store.page = .studio
      let name="studio-compact-\(theme)"
      try await render(StudioView(compact:true,initialMode:"review"),store:store,defaults:defaults,
        size:CGSize(width:980,height:640),dark:dark,path:evidence.appendingPathComponent(name+".png"),expected:"Hello")
      images.append(name)
    }
    // The layout matrix: every main page at the minimum window size and just below and above
    // the compact threshold, in light, dark, reduced transparency and increased contrast.
    // The last two are SwiftUI's own environment values and the high-contrast appearance;
    // the system setting is not changed, so AppKit-drawn materials do not follow them here.
    let matrix=root.appendingPathComponent("Artifacts/qa/"+TestLanguage.folder("layout-matrix"))
    try FileManager.default.createDirectory(at:matrix,withIntermediateDirectories:true)
    let matrixPages:[(Page,ReadAloudModel?,String)]=[(.dictation,nil,Page.dictation.id),(.playground,.qwen,Page.playground.id),
      (.playground,.breeze,"readAloud-breeze"),(.converse,nil,Page.converse.id),(.voices,nil,Page.voices.id),
      (.studio,nil,Page.studio.id),(.review,nil,Page.review.id),(.dashboard,nil,Page.dashboard.id)]
    var matrixImages:[String]=[]
    for (variant,dark,reduce,contrast) in [("light",false,false,false),("dark",true,false,false),
      ("reduce-transparency",false,true,false),("increase-contrast",false,false,true)] {
      for size in [CGSize(width:980,height:640),CGSize(width:1149,height:760),CGSize(width:1151,height:760)] {
        for (page,model,id) in matrixPages {
          store.page=page
          if let model {
            defaults.set(model.rawValue,forKey:ReadAloudModel.preferenceKey)
            store.selectedTTSModel = model == .breeze ? AppState.breezeTTSModel : AppState.recommendedQwenTTSModel
          }
          let name="\(id)-\(Int(size.width))x\(Int(size.height))-\(variant)"
          try await render(RootView(),store:store,defaults:defaults,size:size,dark:dark,
            path:matrix.appendingPathComponent(name+".png"),expected:nil,
            reduceTransparency:reduce,increaseContrast:contrast,
            // The studio loads its project and media after it appears.
            settle:.seconds(page == .studio ? 3 : 1))
          matrixImages.append(name)
        }
      }
    }
    try JSONSerialization.data(withJSONObject:["images":matrixImages,"sizes":[[980,640],[1149,760],[1151,760]],
      "variants":["light","dark","reduce-transparency","increase-contrast"],
      "reduce_transparency_and_contrast_are_simulated_in_swiftui_only":true] as [String:Any],
      options:[.prettyPrinted,.sortedKeys]).write(to:matrix.appendingPathComponent("matrix-report.json"))
    let results:[String:Any]=["images":images,"production_views":true,"isolated_fixture_data":true,
      "desktop_screenshots":false,"physical_mouse_keyboard_acceptance":false,"native_window_chrome_included":false,
      "offscreen_vibrancy_colors_are_not_live_compositor_evidence":true,
      "settings_size":[880,680],"main_size":[1180,760],"compact_size":[980,640]]
    try JSONSerialization.data(withJSONObject:results,options:[.prettyPrinted,.sortedKeys])
      .write(to:evidence.appendingPathComponent("layout-report.json"))
  }

  /// The grid listening page (网格试听) with a silent grid run in a temporary review root.
  @MainActor func testRenderReviewGridInBothAppearances() async throws {
    let evidence = TestPaths.repositoryRoot.appendingPathComponent("Artifacts/qa/" + TestLanguage.folder("system-ui"))
    try FileManager.default.createDirectory(at: evidence, withIntermediateDirectories: true)
    let temporary = FileManager.default.temporaryDirectory.appendingPathComponent("echo-grid-" + UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: temporary) }
    let reviews = temporary.appendingPathComponent("voice-reviews")
    let folder = reviews.appendingPathComponent("grid_layout")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let groups: [(String, String, [String])] = [
      ("happy", TestLanguage.pick("开心", "Happy"), ["嗯！", "哈哈", "好呀", "太好了", "耶", "嘿嘿", "真的吗", "好耶"]),
      ("gentle", TestLanguage.pick("温柔", "Gentle"), ["嗯……", "好的呀", "没事的", "乖", "慢慢来", "我在呢"]),
      ("thinking", TestLanguage.pick("思考犹豫", "Thinking"), ["呃……", "这个嘛", "让我想想", "嗯……怎么说呢", "也许吧"]),
      ("sigh", TestLanguage.pick("叹气无奈", "Sighing"), ["唉", "好吧", "算了", "行吧"]),
      ("mystery", "", ["喔？", "嗯哼"]),
    ]
    // The labels are what the voice says, so they stay Chinese in an English run.
    spokenContent = groups.flatMap { $0.2 }
    var sentences: [VoiceReviewRun.Sentence] = []
    for (group, _, labels) in groups {
      for label in labels {
        let start = Double(sentences.count)
        sentences.append(.init(index: sentences.count, text: label + "，这是完整文本。", start: start, end: start + 1,
          group: group, label: label))
      }
    }
    let run = VoiceReviewRun(
      id: "grid_layout", title: TestLanguage.pick("语气词 · 多情绪", "Fillers · Many Emotions"), preset: "fillers", voice_id: "voice_x", voice_name: TestLanguage.pick("测试音色", "Test Voice"),
      model: "tts-breeze", seed: nil, created_at: "2026-11-01T09:00:00Z", sample_rate: 24000, audio: "audio.wav",
      source: "grid", sentences: sentences,
      groups: groups.dropLast().map { .init(id: $0.0, name: $0.1) })
    try JSONEncoder().encode(run).write(to: folder.appendingPathComponent("run.json"))
    try VoiceReviewStore.wav(Data(count: 2400 * 2 * sentences.count), rate: 2400)
      .write(to: folder.appendingPathComponent("audio.wav"))
    let marks: [String: VoiceReviewMark] = [
      "1": .init(problem: false, note: "", updated_at: "2026-11-01T09:10:00Z", verdict: "like"),
      "9": .init(problem: false, note: "", updated_at: "2026-11-01T09:10:00Z", verdict: "like"),
      "4": .init(problem: false, note: "", updated_at: "2026-11-01T09:10:00Z", verdict: "reject"),
    ]
    try JSONEncoder().encode(marks).write(to: folder.appendingPathComponent("marks.json"))
    let suite = "Echo.grid-layout." + UUID().uuidString
    let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    defer { TestDefaults.remove(defaults, suite: suite) }
    let store = AppState(dictationDiagnostics: DictationDiagnostics(directory: temporary.appendingPathComponent("diagnostics")),
      debug: DebugModeController(defaults: defaults, directory: temporary.appendingPathComponent("debug")))
    let review = VoiceReviewStore(root: reviews)
    for dark in [false, true] {
      try await render(VoiceReviewView(review: review), store: store, defaults: defaults,
        size: CGSize(width: 1000, height: 680), dark: dark,
        path: evidence.appendingPathComponent(dark ? "review-grid-dark.png" : "review-grid-light.png"), expected: TestLanguage.text("连续播放"))
    }
    XCTAssertFalse(review.playing, "Rendering the grid must not start playback")
    XCTAssertEqual(review.selected?.id, "grid_layout")
  }

  @MainActor private func render<V:View>(_ content:V,store:AppState,defaults:UserDefaults,size:CGSize,
      dark:Bool,path:URL,expected:String?,reduceTransparency:Bool=false,increaseContrast:Bool=false,
      settle:Duration = .seconds(2),active:Bool=true) async throws {
    // Pages no longer paint their own canvas; the window does. Only the hosting view is
    // captured here, so stand in for the window background behind it.
    // `active`: a window that is not on screen draws no Liquid Glass, so glass buttons show
    // as their labels alone. A prominent glass button told it is in an active window goes
    // further and leaves the whole capture blank (macOS 27.2), so a view that has one is
    // captured as an inactive window.
    let view=NSHostingView(rootView:AnyView(content.environmentObject(store)
      .environmentObject(store.engine).environmentObject(store.permissions).defaultAppStorage(defaults)
      .preferredColorScheme(dark ? .dark : .light)
      .environment(\.controlActiveState,active ? .active : .inactive).environment(\.appearsActive,active)
      .environment(\._accessibilityReduceTransparency,reduceTransparency)
      .environment(\._colorSchemeContrast,increaseContrast ? .increased : .standard)
      .frame(width:size.width,height:size.height)
      .background(Color(nsColor:.windowBackgroundColor))))
    let window=NSWindow(contentRect:CGRect(origin:.zero,size:size),styleMask:[.borderless],backing:.buffered,defer:false)
    window.isReleasedWhenClosed=false
    window.appearance=NSAppearance(named:increaseContrast
      ? (dark ? .accessibilityHighContrastDarkAqua : .accessibilityHighContrastAqua) : (dark ? .darkAqua : .aqua))
    window.contentView=view;window.setContentSize(size)
    defer { window.close() }
    view.frame=CGRect(origin:.zero,size:size)
    view.layoutSubtreeIfNeeded()
    try await Task.sleep(for:settle)
    XCTAssertEqual(view.bounds.width,size.width,accuracy:1)
    XCTAssertEqual(view.bounds.height,size.height,accuracy:1)
    // A page whose minimum height exceeds the window is laid out taller than the window and
    // drawn with its top and bottom cut off.
    let tallest=view.subviews.map(\.frame.height).max() ?? 0
    XCTAssertLessThanOrEqual(tallest,size.height+1,"Content needs \(Int(tallest)) pt in a \(Int(size.height)) pt window at \(path.lastPathComponent)")
    let visible=view.bounds
    var found = expected == nil
    var leftovers: [String] = []
    let allowed = TestLanguage.english ? bundledSpokenContent + spokenContent : []
    // Data-backed pages may still be loading under memory pressure. Wait for
    // the required content, rather than treating a fixed 2 s delay as readiness.
    for attempt in 0..<12 {
      if attempt > 0 { try await Task.sleep(for:.milliseconds(500)) }
      view.layoutSubtreeIfNeeded();view.displayIfNeeded()
      let bitmap=try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in:visible))
      view.cacheDisplay(in:visible,to:bitmap)
      try XCTUnwrap(bitmap.representation(using:.png,properties:[:])).write(to:path)
      if expected != nil || TestLanguage.english,let image=bitmap.cgImage {
        func read(_ languages:[String]) throws -> [String] {
          let request=VNRecognizeTextRequest();request.recognitionLevel = .accurate
          request.recognitionLanguages=languages
          try VNImageRequestHandler(cgImage:image).perform([request])
          return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        }
        let lines=try read(["zh-Hans","en-US"])
        if let expected {
          // English is read most reliably on its own; the Chinese reader garbles some of it.
          let english=TestLanguage.english ? try read(["en-US"]) : []
          found=[lines.joined(),english.joined(),english.joined(separator:" ")].contains { $0.contains(expected) }
        }
        // An English page shows no Chinese interface text.
        leftovers=TestLanguage.english ? TestLanguage.chineseLeftovers(lines,allowed:allowed) : []
      }
      if found { break }
    }
    XCTAssertEqual(leftovers,[],"Chinese text on an English page at \(path.lastPathComponent)")
    XCTAssertTrue(found,"Content render must contain its visible heading: \(expected ?? "") at \(path.lastPathComponent)")
  }
}
