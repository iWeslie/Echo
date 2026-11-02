import AppKit
import SwiftUI

/// Dense grid for runs of many short clips (source "grid"): one capsule per clip,
/// sectioned by group. Click to hear a clip; like or reject it from hover buttons or
/// the context menu. Rejected clips leave the grid unless 显示已剔除 is on.
struct VoiceReviewGridDetail: View {
  @ObservedObject var review: VoiceReviewStore
  let run: VoiceReviewRun
  @State private var showRejected = false
  @FocusState private var focused: Bool

  private var counts: VoiceReviewCounts { VoiceReviewCounts(review.marks) }

  var body: some View {
    let sections = review.gridSections(showRejected: showRejected)
    VStack(alignment: .leading, spacing: 0) {
      header.padding(.horizontal, 24).padding(.top, 20).padding(.bottom, 12)
      toolbar.padding(.horizontal, 24).padding(.bottom, 12)
      Divider()
      if sections.isEmpty {
        ContentUnavailableView {
          Label(run.sentences.isEmpty ? "没有片段" : "片段都已剔除", systemImage: "square.grid.3x3")
        } description: {
          Text(run.sentences.isEmpty ? "这次复核里没有可试听的片段。" : "打开“显示已剔除”可以查看并恢复。")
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
  }

  private var header: some View {
    HStack(alignment: .firstTextBaseline) {
      VStack(alignment: .leading, spacing: 4) {
        Text(run.title).font(.title3.weight(.semibold))
        Text("\(run.voice_name) · 网格试听 · \(localTimestamp(run.created_at)) · 点一下试听，悬停或右键标记")
          .font(.caption).foregroundStyle(.secondary).lineLimit(1)
      }
      Spacer()
      Text("共 \(run.sentences.count) 条 · 喜欢 \(counts.likes) · 剔除 \(counts.rejects)")
        .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
      Button {
        NSWorkspace.shared.activateFileViewerSelecting([
          review.root.appendingPathComponent(run.id).appendingPathComponent(run.audio)
        ])
      } label: { Image(systemName: "folder") }
        .buttonStyle(.borderless).help("在访达中显示")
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
        .help("按顺序播放所有未剔除的片段，每条之间停顿片刻")
      }
      if let index = review.clipIndex, review.playing || review.autoplaying,
        let sentence = run.sentences.first(where: { $0.index == index })
      {
        Label(sentence.label ?? sentence.text, systemImage: "speaker.wave.2.fill")
          .font(.callout).foregroundStyle(Color.accentColor).lineLimit(1)
      }
      Spacer()
      Toggle("显示已剔除 (\(counts.rejects))", isOn: $showRejected)
        .toggleStyle(.checkbox)
        .disabled(counts.rejects == 0 && !showRejected)
        .help("把剔除的片段淡显出来，可以恢复")
      Text("空格 播放/暂停").font(.caption).foregroundStyle(.tertiary)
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
        Text("已剔除 \(section.rejected)").font(.caption).foregroundStyle(.tertiary)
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
    return VoiceReviewGridCell(
      sentence: sentence,
      playing: review.clipIndex == index && (review.playing || review.autoplaying),
      last: review.clipIndex == index,
      liked: verdict == VoiceReviewMark.like,
      rejected: verdict == VoiceReviewMark.reject,
      play: { review.playClip(index) },
      like: { review.setVerdict(index, verdict == VoiceReviewMark.like ? nil : VoiceReviewMark.like) },
      reject: { review.setVerdict(index, verdict == VoiceReviewMark.reject ? nil : VoiceReviewMark.reject) })
  }
}

private struct VoiceReviewGridCell: View {
  let sentence: VoiceReviewRun.Sentence
  let playing: Bool
  let last: Bool
  let liked: Bool
  let rejected: Bool
  let play: () -> Void
  let like: () -> Void
  let reject: () -> Void
  @State private var hovering = false

  private var title: String { sentence.label ?? sentence.text }

  var body: some View {
    Text(title)
      .font(.system(size: 13, weight: playing ? .semibold : .regular))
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
      .overlay(alignment: .topTrailing) {
        if liked && !hovering {
          Image(systemName: "heart.fill")
            .font(.system(size: 8, weight: .bold)).foregroundStyle(.pink)
            .padding(3)
            .background(Circle().fill(AppSurface.canvas))
            .overlay(Circle().strokeBorder(AppSurface.separator.opacity(0.6), lineWidth: 0.5))
            .offset(x: 2, y: -5)
            .accessibilityHidden(true)
        }
      }
      .overlay(alignment: .trailing) {
        if hovering { actions.padding(.trailing, 4) }
      }
      .opacity(rejected ? 0.45 : 1)
      .contentShape(Capsule())
      .onTapGesture(perform: play)
      .onHover { hovering = $0 }
      .help(sentence.text)
      .contextMenu {
        Button("试听") { play() }
        Divider()
        Button(liked ? "取消喜欢" : "喜欢", systemImage: liked ? "heart.slash" : "heart") { like() }
        Button(rejected ? "恢复" : "剔除", systemImage: rejected ? "arrow.uturn.backward" : "xmark") {
          reject()
        }
      }
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(sentence.text + (liked ? "，喜欢" : "") + (rejected ? "，已剔除" : ""))
      .accessibilityAddTraits(.isButton)
      .accessibilityAction { play() }
      .accessibilityAction(named: liked ? "取消喜欢" : "喜欢") { like() }
      .accessibilityAction(named: rejected ? "恢复" : "剔除") { reject() }
  }

  private var fill: Color {
    if playing { return .accentColor }
    if liked { return Color.pink.opacity(0.12) }
    return AppSurface.content
  }

  private var actions: some View {
    HStack(spacing: 0) {
      Button(action: like) {
        Image(systemName: liked ? "heart.fill" : "heart")
          .foregroundStyle(liked ? Color.pink : Color.secondary)
          .frame(width: 20, height: 20)
      }
      .help(liked ? "取消喜欢" : "喜欢")
      Button(action: reject) {
        Image(systemName: rejected ? "arrow.uturn.backward" : "xmark")
          .foregroundStyle(.secondary)
          .frame(width: 20, height: 20)
      }
      .help(rejected ? "恢复" : "剔除")
    }
    .buttonStyle(.plain)
    .font(.system(size: 10, weight: .semibold))
    .background(Capsule().fill(.regularMaterial))
  }
}
