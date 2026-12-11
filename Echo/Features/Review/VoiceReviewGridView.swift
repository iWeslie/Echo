import AppKit
import SwiftUI

/// Dense grid for runs of many short clips (source "grid"): one capsule per clip,
/// sectioned by group. Click to hear a clip; like or reject it from hover buttons or
/// the context menu, named and drawn as VoiceReviewAction says. Rejecting opens the
/// reason sheet (VoiceReviewReasons.json: what went wrong where, a 1–5 severity and
/// 其他原因). Rejected clips leave the grid unless 显示已剔除 is on.
struct VoiceReviewGridDetail: View {
  @ObservedObject var review: VoiceReviewStore
  let run: VoiceReviewRun
  @State private var showRejected = false
  @State private var explaining: ExplainedClip?
  @FocusState private var focused: Bool

  private struct ExplainedClip: Identifiable {
    let index: Int
    var id: Int { index }
  }

  private var counts: VoiceReviewCounts { VoiceReviewCounts(review.marks) }

  var body: some View {
    let sections = review.gridSections(showRejected: showRejected)
    VStack(alignment: .leading, spacing: 0) {
      header.padding(.horizontal, 24).padding(.top, 20).padding(.bottom, 12)
      toolbar.padding(.horizontal, 24).padding(.bottom, 12)
      Divider()
      if sections.isEmpty {
        ContentUnavailableView {
          Label(
            run.sentences.isEmpty ? "没有片段" : "片段都\(VoiceReviewAction.reject.appliedTitle)",
            systemImage: "square.grid.3x3")
        } description: {
          Text(
            run.sentences.isEmpty
              ? "这次复核里没有可试听的片段。"
              : "打开“显示\(VoiceReviewAction.reject.appliedTitle)”可以查看，也可以\(VoiceReviewAction.reject.title(active: true))。")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
      } else {
        grid(sections)
      }
    }
    .focusable()
    .focused($focused)
    .focusEffectDisabled()
    .onAppear { focused = true }
    .onKeyPress(.space) { review.toggleGrid(); return .handled }
    .sheet(item: $explaining) { clip in
      if let sentence = run.sentences.first(where: { $0.index == clip.index }) {
        VoiceReviewRejectSheet(review: review, sentence: sentence,
          groupName: run.groups?.first(where: { $0.id == sentence.group })?.name)
      }
    }
  }

  /// Rejects the clip and asks why; continuous play pauses meanwhile.
  private func explain(_ index: Int) {
    if review.verdict(index) != VoiceReviewMark.reject {
      review.setVerdict(index, VoiceReviewMark.reject)
    }
    if review.autoplaying { review.pause() }
    explaining = ExplainedClip(index: index)
  }

  private var header: some View {
    HStack(alignment: .firstTextBaseline) {
      VStack(alignment: .leading, spacing: 4) {
        Text(run.title).font(.title3.weight(.semibold))
        Text(
          "\(run.voice_name) · 网格试听 · \(localTimestamp(run.created_at)) · 点一下试听，悬停或右键选择\(VoiceReviewAction.like.title)或\(VoiceReviewAction.reject.title)"
        )
          .font(.caption).foregroundStyle(.secondary).lineLimit(1)
      }
      Spacer()
      Text(
        "共 \(run.sentences.count) 条 · \(VoiceReviewAction.like.title) \(counts.likes) · \(VoiceReviewAction.reject.title) \(counts.rejects)（已写原因 \(counts.explained)）"
      )
        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
      Button {
        NSWorkspace.shared.activateFileViewerSelecting([
          review.root.appendingPathComponent(run.id).appendingPathComponent(run.audio)
        ])
      } label: { Image(systemName: "folder") }
        .buttonStyle(.borderless).help("在访达中显示").accessibilityLabel("在访达中显示")
    }
  }

  private var toolbar: some View {
    HStack(spacing: 12) {
      if review.autoplaying {
        Button { review.pause() } label: {
          Label("停止", systemImage: "stop.fill")
        }
        .help("停止连续播放（空格）")
      } else {
        Button { review.startAutoplay() } label: {
          Label("连续播放", systemImage: "play.fill")
        }
        .buttonStyle(.borderedProminent)
        .disabled(review.autoplayQueue.isEmpty)
        .help("按顺序播放所有没有\(VoiceReviewAction.reject.title)的片段，每条之间停顿片刻（空格）")
      }
      if let index = review.clipIndex, review.playing || review.autoplaying,
        let sentence = run.sentences.first(where: { $0.index == index })
      {
        Label(sentence.label ?? sentence.text, systemImage: "speaker.wave.2.fill")
          .font(.callout).foregroundStyle(Color.accentColor).lineLimit(1)
      }
      Spacer()
      Toggle("显示\(VoiceReviewAction.reject.appliedTitle)（\(counts.rejects)）", isOn: $showRejected)
        .toggleStyle(.checkbox)
        .disabled(counts.rejects == 0 && !showRejected)
        .help("淡显\(VoiceReviewAction.reject.appliedTitle)的片段，可以\(VoiceReviewAction.reject.title(active: true))")
      Text("空格 播放或暂停").font(.caption).foregroundStyle(.tertiary)
    }
    .controlSize(.regular)
  }

  private func grid(_ sections: [VoiceReviewGrid.Section]) -> some View {
    ScrollViewReader { proxy in
      ScrollView {
        LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
          ForEach(sections) { section in
            Section {
              LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 76, maximum: 140), spacing: 8)],
                alignment: .leading, spacing: 8
              ) {
                ForEach(section.items) { sentence in
                  cell(sentence).id(sentence.index)
                }
              }
              .padding(.top, 4).padding(.bottom, 14)
            } header: {
              sectionHeader(section)
            }
          }
        }
        .padding(.horizontal, 24).padding(.bottom, 20)
      }
      .onChange(of: review.clipIndex) { _, index in
        guard review.autoplaying, let index else { return }
        withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(index) }
      }
    }
  }

  private func sectionHeader(_ section: VoiceReviewGrid.Section) -> some View {
    HStack(spacing: 8) {
      Text(section.name).font(.headline)
      Text("\(section.kept)")
        .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        .padding(.horizontal, 7).padding(.vertical, 1)
        .background(Capsule().fill(.quaternary))
      if showRejected && section.rejected > 0 {
        Text("\(VoiceReviewAction.reject.appliedTitle) \(section.rejected)").font(.caption).foregroundStyle(.tertiary)
      }
      Spacer()
    }
    .padding(.top, 10).padding(.bottom, 6)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(AppSurface.canvas)
  }

  private func cell(_ sentence: VoiceReviewRun.Sentence) -> some View {
    let index = sentence.index
    let verdict = review.verdict(index)
    let mark = review.mark(index)
    return VoiceReviewGridCell(
      sentence: sentence,
      playing: review.clipIndex == index && (review.playing || review.autoplaying),
      last: review.clipIndex == index,
      liked: verdict == VoiceReviewMark.like,
      rejected: verdict == VoiceReviewMark.reject,
      details: verdict == VoiceReviewMark.reject ? mark : nil,
      play: { review.playClip(index) },
      like: { review.setVerdict(index, verdict == VoiceReviewMark.like ? nil : VoiceReviewMark.like) },
      reject: {
        if verdict == VoiceReviewMark.reject { review.setVerdict(index, nil) } else { explain(index) }
      },
      explain: { explain(index) })
  }
}

private struct VoiceReviewGridCell: View {
  let sentence: VoiceReviewRun.Sentence
  let playing: Bool
  let last: Bool
  let liked: Bool
  let rejected: Bool
  /// The reject mark (reasons/severity/note) when rejected.
  let details: VoiceReviewMark?
  let play: () -> Void
  let like: () -> Void
  let reject: () -> Void
  let explain: () -> Void
  @State private var hovering = false

  private var title: String { sentence.label ?? sentence.text }
  private var reasonSummary: String {
    guard let details else { return "" }
    var parts = (details.reasons ?? []).map { VoiceReviewReasons.shared.name($0) }
    if !details.note.isEmpty { parts.append(details.note) }
    if let severity = details.severity { parts.insert(String(localized: "严重程度 \(severity)"), at: 0) }
    return parts.joined(separator: "、")
  }

  var body: some View {
    interactive(capsule)
  }

  private var capsule: some View {
    Text(title)
      .font(.body.weight(playing ? .semibold : .regular))
      .lineLimit(1).truncationMode(.tail)
      .foregroundStyle(playing ? Color.white : rejected ? Color.secondary : Color.primary)
      .padding(.horizontal, 12)
      .frame(maxWidth: .infinity, minHeight: 30)
      .background(Capsule().fill(fill))
      .overlay {
        Capsule().strokeBorder(
          last && !playing ? Color.accentColor : AppSurface.separator.opacity(0.7),
          lineWidth: last && !playing ? 1.5 : 0.5)
      }
      .overlay(alignment: .topTrailing) { badge }
      .overlay(alignment: .trailing) {
        if hovering { actions.padding(.trailing, 4) }
      }
      .opacity(rejected ? 0.45 : 1)
  }

  /// Heart for liked clips; the severity (or a dot) for rejected clips with reasons.
  @ViewBuilder private var badge: some View {
    if !hovering {
      if let details, details.hasRejectDetails {
        Text(details.severity.map(String.init) ?? "·")
          .font(.system(size: 8, weight: .bold).monospacedDigit()).foregroundStyle(.secondary)
          .frame(minWidth: 13, minHeight: 13)
          .background(Circle().fill(AppSurface.canvas))
          .overlay(Circle().strokeBorder(AppSurface.separator.opacity(0.6), lineWidth: 0.5))
          .offset(x: 2, y: -5)
          .accessibilityHidden(true)
      } else if liked {
        Image(systemName: VoiceReviewAction.like.symbol(active: true))
          .font(.system(size: 8, weight: .bold)).foregroundStyle(.pink)
          .padding(3)
          .background(Circle().fill(AppSurface.canvas))
          .overlay(Circle().strokeBorder(AppSurface.separator.opacity(0.6), lineWidth: 0.5))
          .offset(x: 2, y: -5)
          .accessibilityHidden(true)
      }
    }
  }

  private var accessibilityText: String {
    var text = sentence.text
    if liked { text += "，" + VoiceReviewAction.like.appliedTitle }
    if rejected { text += "，" + VoiceReviewAction.reject.appliedTitle }
    if !reasonSummary.isEmpty { text += String(localized: "，\(VoiceReviewAction.reject.title)原因：") + reasonSummary }
    return text
  }

  private func interactive(_ content: some View) -> some View {
    content
      .contentShape(Capsule())
      .onTapGesture(perform: play)
      .onHover { hovering = $0 }
      .help(
        reasonSummary.isEmpty
          ? sentence.text : sentence.text + String(localized: "\n\(VoiceReviewAction.reject.title)原因：") + reasonSummary)
      .contextMenu { menu }
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(accessibilityText)
      .accessibilityAddTraits(.isButton)
      .accessibilityAction { play() }
      .accessibilityAction(named: VoiceReviewAction.like.title(active: liked)) { like() }
      .accessibilityAction(named: VoiceReviewAction.reject.title(active: rejected)) { reject() }
      .accessibilityAction(named: "修改\(VoiceReviewAction.reject.title)原因") { explain() }
  }

  @ViewBuilder private var menu: some View {
    Button("试听") { play() }
    Divider()
    let like = VoiceReviewAction.like
    let reject = VoiceReviewAction.reject
    Button(like.title(active: liked), systemImage: like.symbol(active: liked)) { self.like() }
    // Rejecting opens the reason sheet, hence the ellipsis.
    Button(rejected ? reject.title(active: true) : reject.title + "…", systemImage: reject.symbol(active: rejected)) {
      self.reject()
    }
    if rejected {
      Button("修改\(reject.title)原因…", systemImage: "list.bullet.clipboard") { explain() }
    }
  }

  private var fill: Color {
    if playing { return .accentColor }
    if liked { return Color.pink.opacity(0.12) }
    return AppSurface.content
  }

  private var actions: some View {
    HStack(spacing: 0) {
      Button(action: like) {
        Image(systemName: VoiceReviewAction.like.symbol(active: liked))
          .foregroundStyle(liked ? Color.pink : Color.secondary)
          .frame(width: 20, height: 20)
      }
      .help(VoiceReviewAction.like.title(active: liked))
      .accessibilityLabel(VoiceReviewAction.like.title(active: liked))
      Button(action: reject) {
        Image(systemName: VoiceReviewAction.reject.symbol(active: rejected))
          .foregroundStyle(.secondary)
          .frame(width: 20, height: 20)
      }
      .help(rejected ? VoiceReviewAction.reject.title(active: true) : VoiceReviewAction.reject.title + String(localized: "，并写下原因"))
      .accessibilityLabel(VoiceReviewAction.reject.title(active: rejected))
    }
    .buttonStyle(.plain)
    .font(.caption.weight(.semibold))
    .background(Capsule().fill(.regularMaterial))
  }
}
