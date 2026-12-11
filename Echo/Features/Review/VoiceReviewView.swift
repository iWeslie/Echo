import AppKit
import SwiftUI

struct VoiceReviewView: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @ObservedObject var review: VoiceReviewStore
  @State private var creating = false

  var body: some View {
    HSplitView {
      runList.frame(minWidth: 220, idealWidth: 250, maxWidth: 320)
      Group {
        if let run = review.selected {
          if run.isGrid {
            VoiceReviewGridDetail(review: review, run: run).id(run.id)
          } else {
            VoiceReviewDetail(review: review, run: run)
          }
        } else {
          ContentUnavailableView {
            Label("选择一次复核", systemImage: "ear")
          } description: {
            Text("每次复核是一段连续生成的音频。播放时会高亮正在读的句子，听到不像本人的地方就标记出来。")
          } actions: {
            Button("新建复核…") { creating = true }.disabled(review.generating != nil)
          }
        }
      }.frame(minWidth: 460, maxWidth: .infinity, maxHeight: .infinity)
    }
    .onAppear {
      review.reload()
      if review.selected == nil, let first = review.runs.first { review.select(first.id) }
    }
    .onDisappear { review.pause() }
    .sheet(isPresented: $creating) { NewVoiceReviewSheet(review: review) }
  }

  private var runList: some View {
    VStack(spacing: 0) {
      HStack {
        Text("复核记录").font(.headline)
        Spacer()
        Button { creating = true } label: { Image(systemName: "plus") }
          .buttonStyle(.borderless).help("新建复核…").accessibilityLabel("新建复核")
          .disabled(review.generating != nil)
      }.padding(.horizontal, 14).padding(.vertical, 12)
      if let status = review.generating {
        VStack(alignment: .leading, spacing: 6) {
          HStack {
            Text("正在生成 · \(status)").font(.caption).lineLimit(1)
            Spacer()
            Button("停止") { review.cancelGeneration() }.controlSize(.small)
          }
          ProgressView(value: review.progress)
        }.padding(.horizontal, 14).padding(.bottom, 10)
      }
      Divider()
      List(
        selection: Binding(
          get: { review.selected?.id }, set: { review.select($0) })
      ) {
        // Clips mined from episodes for training (source "material", written by Him's
        // tools/station-tts) get their own section; a flag there means "drop this clip".
        let material = review.runs.filter(\.isMaterial)
        if !material.isEmpty {
          Section("原声素材核对") { ForEach(material) { runRow($0) } }
        }
        Section("听感复核") { ForEach(review.runs.filter { !$0.isMaterial }) { runRow($0) } }
      }
      .listStyle(.sidebar)
      .overlay {
        if review.runs.isEmpty && review.generating == nil {
          Text("还没有复核记录").font(.callout).foregroundStyle(.secondary)
        }
      }
    }
  }

  private func runRow(_ run: VoiceReviewRun) -> some View {
    let counts = review.counts(run)
    let unit = run.isMaterial ? String(localized: "段") : run.isGrid ? String(localized: "条") : String(localized: "句")
    return VStack(alignment: .leading, spacing: 3) {
      HStack(spacing: 6) {
        if run.isGrid {
          Image(systemName: "square.grid.3x3.fill").font(.caption).foregroundStyle(.secondary)
            .help("网格试听").accessibilityLabel("网格试听")
        }
        Text(run.title).fontWeight(.medium).lineLimit(1)
        Spacer()
        if counts.problems > 0 { total(.flag, counts.problems, unit: unit).foregroundStyle(.red) }
        if counts.likes > 0 { total(.like, counts.likes, unit: unit).foregroundStyle(.pink) }
        if counts.rejects > 0 { total(.reject, counts.rejects, unit: unit).foregroundStyle(.secondary) }
      }
      Text("\(run.voice_name) · \(run.sentences.count) \(unit) · \(localTimestamp(run.created_at))")
        .font(.caption).foregroundStyle(.secondary).lineLimit(1)
    }.padding(.vertical, 3).tag(run.id)
  }

  /// How many sentences or clips of a run carry one of the three actions.
  private func total(_ action: VoiceReviewAction, _ count: Int, unit: String) -> some View {
    Label("\(count)", systemImage: action.symbol(active: true)).labelStyle(.titleAndIcon)
      .font(.caption)
      .help(action.summary(count, unit: unit))
      .accessibilityLabel(action.summary(count, unit: unit))
  }
}

private struct VoiceReviewDetail: View {
  @ObservedObject var review: VoiceReviewStore
  let run: VoiceReviewRun
  @FocusState private var focused: Bool

  private var problems: Int { review.marks.values.filter(\.problem).count }

  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      header.padding(.horizontal, 24).padding(.top, 20).padding(.bottom, 12)
      VoiceReviewWaveform(review: review, run: run)
        .frame(height: 96).padding(.horizontal, 24)
      transport.padding(.horizontal, 24).padding(.vertical, 12)
      Divider()
      sentenceList
    }
    .focusable()
    .focused($focused)
    .focusEffectDisabled()
    .onAppear { focused = true }
    .onKeyPress(.space) { review.toggle(); return .handled }
    .onKeyPress(.leftArrow) { review.step(-1); return .handled }
    .onKeyPress(.rightArrow) { review.step(1); return .handled }
    .onKeyPress("f") {
      guard let index = review.currentIndex else { return .ignored }
      review.setProblem(index, !(review.mark(index)?.problem ?? false))
      return .handled
    }
  }

  private var header: some View {
    HStack(alignment: .firstTextBaseline) {
      VStack(alignment: .leading, spacing: 4) {
        Text(run.title).font(.title3.weight(.semibold))
        Text(
          run.isMaterial
            ? String(localized: "\(run.voice_name) · 原声素材 · \(localTimestamp(run.created_at)) · \(VoiceReviewAction.flag.title)表示不要这一段")
            : "\(run.voice_name) · \(run.model == "tts-breeze" ? "Breeze" : run.model)"
              + (run.seed.map { String(localized: " · 种子 \($0)") } ?? "")
              + " · \(localTimestamp(run.created_at))"
              + (run.source == "tool" ? String(localized: " · 预生成") : "")
        ).font(.caption).foregroundStyle(.secondary)
      }
      Spacer()
      Text(
        problems > 0
          ? String(
            localized:
              "\(VoiceReviewAction.flag.appliedTitle) \(problems) \(InterfaceLanguage.unit(run.isMaterial ? String(localized: "段") : String(localized: "句"), count: problems))"
          )
          : String(localized: "未标记"))
        .font(.callout).foregroundStyle(problems > 0 ? .red : .secondary)
      Button {
        NSWorkspace.shared.activateFileViewerSelecting([
          review.root.appendingPathComponent(run.id).appendingPathComponent(run.audio)
        ])
      } label: { Image(systemName: "folder") }
        .buttonStyle(.borderless).help("在访达中显示").accessibilityLabel("在访达中显示")
    }
  }

  private var transport: some View {
    HStack(spacing: 14) {
      Button { review.step(-1) } label: { Image(systemName: "backward.end.fill") }
        .help("上一句（←）").accessibilityLabel("上一句")
      Button { review.toggle() } label: {
        Image(systemName: review.playing ? "pause.fill" : "play.fill").frame(width: 18)
      }.help(review.playing ? "暂停（空格）" : "播放（空格）")
        .accessibilityLabel(review.playing ? "暂停" : "播放")
      Button { review.step(1) } label: { Image(systemName: "forward.end.fill") }
        .help("下一句（→）").accessibilityLabel("下一句")
      Text("\(Self.clock(review.position)) / \(Self.clock(review.duration))")
        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
      Spacer()
      Toggle("只播当前句", isOn: $review.singleSentence).toggleStyle(.checkbox)
        .help("点句子或按上一句、下一句时，播完这一句就停")
      Text("F \(VoiceReviewAction.flag.title)当前句").font(.caption).foregroundStyle(.tertiary)
    }
    .buttonStyle(.borderless)
    .controlSize(.large)
  }

  private var sentenceList: some View {
    ScrollViewReader { proxy in
      List {
        ForEach(run.sentences) { sentence in
          VoiceReviewSentenceRow(
            review: review, sentence: sentence, current: review.currentIndex == sentence.index)
            .id(sentence.index)
        }
      }
      .listStyle(.inset)
      .onChange(of: review.currentIndex) { _, index in
        guard review.playing, let index else { return }
        withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(index, anchor: .center) }
      }
    }
  }

  static func clock(_ seconds: Double) -> String {
    let total = max(0, seconds)
    return String(format: "%d:%04.1f", Int(total) / 60, total.truncatingRemainder(dividingBy: 60))
  }
}

private struct VoiceReviewSentenceRow: View {
  @ObservedObject var review: VoiceReviewStore
  let sentence: VoiceReviewRun.Sentence
  let current: Bool
  @State private var note = ""

  private var problem: Bool { review.mark(sentence.index)?.problem ?? false }

  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      HStack(alignment: .firstTextBaseline, spacing: 10) {
        Text("\(sentence.index + 1)").font(.callout.monospacedDigit())
          .foregroundStyle(.secondary).frame(width: 24, alignment: .trailing)
        Button { review.playSentence(sentence.index) } label: {
          Image(systemName: current && review.playing ? "speaker.wave.2.fill" : "play.circle")
        }.buttonStyle(.borderless).help("从这一句播放").accessibilityLabel("从这一句播放")
        Text(sentence.text)
          .font(.title3.weight(current ? .semibold : .regular))
          .foregroundStyle(current ? Color.accentColor : .primary)
          .frame(maxWidth: .infinity, alignment: .leading)
          .contentShape(Rectangle())
          .onTapGesture { review.playSentence(sentence.index) }
        Text(String(format: "%.1f s", sentence.end - sentence.start))
          .font(.caption.monospacedDigit()).foregroundStyle(.tertiary)
        Toggle(isOn: Binding(get: { problem }, set: { review.setProblem(sentence.index, $0) })) {
          Label(VoiceReviewAction.flag.title, systemImage: VoiceReviewAction.flag.symbol(active: problem))
        }
        .toggleStyle(.button)
        .tint(problem ? .red : nil)
        .help(
          problem
            ? VoiceReviewAction.flag.title(active: true)
            : String(localized: "\(VoiceReviewAction.flag.title)这一句：听起来不像本人，或有其他问题"))
      }
      if problem {
        TextField("备注（可选）：比如“后半句换人”“语气不对”", text: $note)
          .textFieldStyle(.roundedBorder).font(.callout)
          .padding(.leading, 64)
          .onSubmit { review.setNote(sentence.index, note) }
          .onChange(of: note) { _, value in review.setNote(sentence.index, value) }
      }
    }
    .padding(.vertical, 4)
    .listRowBackground(
      RoundedRectangle(cornerRadius: 6)
        .fill(
          current
            ? Color.accentColor.opacity(0.14)
            : problem ? Color.red.opacity(0.08) : Color.clear
        ).padding(.horizontal, 4))
    .onAppear { note = review.mark(sentence.index)?.note ?? "" }
  }
}

private struct VoiceReviewWaveform: View {
  @ObservedObject var review: VoiceReviewStore
  let run: VoiceReviewRun

  var body: some View {
    GeometryReader { geometry in
      let width = geometry.size.width
      let height = geometry.size.height
      let duration = max(review.duration, 0.001)
      Canvas { context, size in
        let current = review.currentIndex
        for sentence in run.sentences {
          let x0 = sentence.start / duration * size.width
          let x1 = sentence.end / duration * size.width
          let rect = CGRect(x: x0, y: 0, width: max(1, x1 - x0), height: size.height)
          let problem = review.mark(sentence.index)?.problem ?? false
          let fill: Color =
            sentence.index == current
            ? Color.accentColor.opacity(0.18)
            : problem
              ? Color.red.opacity(0.14)
              : sentence.index.isMultiple(of: 2) ? Color.primary.opacity(0.04) : Color.clear
          context.fill(Path(rect), with: .color(fill))
          context.fill(
            Path(CGRect(x: x0, y: 0, width: 1, height: size.height)),
            with: .color(Color.primary.opacity(0.12)))
          context.draw(
            Text("\(sentence.index + 1)").font(.caption2.monospacedDigit())
              .foregroundStyle(problem ? Color.red : Color.secondary),
            at: CGPoint(x: x0 + 4, y: 8), anchor: .leading)
        }
        let peaks = review.peaks
        if !peaks.isEmpty {
          let middle = size.height / 2 + 6
          let scale = (size.height - 20) / 2
          let step = size.width / CGFloat(peaks.count)
          var bars = Path()
          for (index, peak) in peaks.enumerated() {
            let h = max(0.5, CGFloat(min(1, peak * 1.6)) * scale)
            bars.addRect(CGRect(x: CGFloat(index) * step, y: middle - h, width: max(0.6, step * 0.8), height: h * 2))
          }
          context.fill(bars, with: .color(Color.primary.opacity(0.45)))
          if let current, let sentence = run.sentences.first(where: { $0.index == current }) {
            var clipped = context
            clipped.clip(
              to: Path(
                CGRect(
                  x: sentence.start / duration * size.width, y: 0,
                  width: (sentence.end - sentence.start) / duration * size.width,
                  height: size.height)))
            clipped.fill(bars, with: .color(Color.accentColor))
          }
        }
        let x = review.position / duration * size.width
        context.fill(
          Path(CGRect(x: x - 0.75, y: 0, width: 1.5, height: size.height)),
          with: .color(Color.accentColor))
      }
      .contentShape(Rectangle())
      .gesture(
        SpatialTapGesture().onEnded { value in
          let time = value.location.x / max(width, 1) * duration
          if let sentence = run.sentences.last(where: { $0.start <= time }) {
            review.playSentence(sentence.index)
          }
        }
      )
      .gesture(
        DragGesture(minimumDistance: 4).onChanged { value in
          review.seek(to: value.location.x / max(width, 1) * duration)
        }
      )
      .frame(width: width, height: height)
    }
    .fieldSurface(cornerRadius: 8)
    .clipShape(RoundedRectangle(cornerRadius: 8))
    .help("点击某一段，从那一句开始播放；拖动可以定位")
  }
}

private struct NewVoiceReviewSheet: View {
  @EnvironmentObject private var store: AppState
  @EnvironmentObject private var engine: EngineClient
  @Environment(\.dismiss) private var dismiss
  @ObservedObject var review: VoiceReviewStore
  @State private var voice = ""
  @State private var chosen = Set(VoiceReviewScript.all.map(\.id))

  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      SheetHeader(
        title: String(localized: "新建听感复核"),
        subtitle: String(localized: "每组预设连续生成一段音频，使用朗读页当前的模型和 Breeze 设置。"))
      Form {
        Picker("音色", selection: $voice) {
          ForEach(store.voices) { Text($0.name).tag($0.id) }
        }
        LabeledContent(String(localized: "模型（单个）", defaultValue: "模型"), value: store.selectedTTSModel == "tts-breeze" ? "Breeze" : store.selectedTTSModel)
        Section("预设") {
          ForEach(VoiceReviewScript.all) { script in
            Toggle(isOn: Binding(
              get: { chosen.contains(script.id) },
              set: { if $0 { chosen.insert(script.id) } else { chosen.remove(script.id) } })
            ) {
              VStack(alignment: .leading, spacing: 2) {
                Text("\(script.title) · \(script.sentences.count) 句")
                Text(script.summary).font(.caption).foregroundStyle(.secondary)
              }
            }
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        if engine.health == nil { Text("语音引擎还没准备好。").foregroundStyle(.secondary) }
        else if store.synthesizing { Text("朗读正在播放，请先停止。").foregroundStyle(.secondary) }
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        Button("开始生成") {
          guard let selected = store.voices.first(where: { $0.id == voice }) else { return }
          review.generate(
            VoiceReviewScript.all.filter { chosen.contains($0.id) }, voice: selected,
            model: store.selectedTTSModel, breeze: store.breezeOptions, engine: engine
          ) { message in store.error = message }
          dismiss()
        }
        .keyboardShortcut(.defaultAction)
        .disabled(voice.isEmpty || chosen.isEmpty || engine.health == nil || store.synthesizing)
      }
    }
    .frame(width: 480, height: 520)
    .onAppear {
      voice = store.voices.first(where: { $0.name == "weslie" })?.id
        ?? (store.selectedVoice.isEmpty ? store.voices.first?.id ?? "" : store.selectedVoice)
    }
  }
}
