import SwiftUI

/// Why a grid clip was rejected: a 1–5 severity, any number of reasons from
/// VoiceReviewReasons.json (grouped by where and what went wrong) and free text
/// for 其他原因. Saved into marks.json as `reasons`, `severity` and `note`.
struct VoiceReviewRejectSheet: View {
  @ObservedObject var review: VoiceReviewStore
  let sentence: VoiceReviewRun.Sentence
  let groupName: String?
  @Environment(\.dismiss) private var dismiss
  @State private var selected: Set<String> = []
  @State private var severity: Int?
  @State private var other = ""
  @State private var loaded = false
  private let catalog = VoiceReviewReasons.shared

  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      header.padding(20)
      Divider()
      ScrollView {
        VStack(alignment: .leading, spacing: 18) {
          severityPicker
          ForEach(catalog.categories) { category in
            VStack(alignment: .leading, spacing: 8) {
              Text(category.name).font(.subheadline.weight(.semibold))
              FlowLayout(spacing: 6) {
                ForEach(category.reasons) { reason in chip(reason) }
              }
            }
          }
          VStack(alignment: .leading, spacing: 6) {
            Text("其他原因").font(.subheadline.weight(.semibold))
            TextField("上面没有的，写在这里（可选）", text: $other, axis: .vertical)
              .lineLimit(2...4).textFieldStyle(.roundedBorder)
              .accessibilityLabel("其他原因")
          }
        }
        .padding(20)
      }
      Divider()
      footer.padding(16)
    }
    .frame(width: 600, height: 660)
    .onAppear(perform: load)
  }

  private var header: some View {
    HStack(alignment: .top, spacing: 12) {
      VStack(alignment: .leading, spacing: 4) {
        Text("为什么\(VoiceReviewAction.reject.title)这一条？").font(.title3.weight(.semibold))
        Text(sentence.text).font(.body)
        Text([groupName, String(localized: "第 \(sentence.index + 1) 条")].compactMap { $0 }.joined(separator: " · "))
          .font(.caption).foregroundStyle(.secondary)
      }
      Spacer()
      Button { review.playClip(sentence.index) } label: {
        Label("再听一遍", systemImage: "play.fill")
      }
      .help("试听这一条")
    }
  }

  private var severityPicker: some View {
    VStack(alignment: .leading, spacing: 6) {
      Text("严重程度").font(.subheadline.weight(.semibold))
      Picker("严重程度", selection: $severity) {
        ForEach(catalog.severity) { level in
          Text("\(level.value) \(level.name)").tag(Optional(level.value))
        }
      }
      .pickerStyle(.segmented).labelsHidden()
      Text(catalog.severity.first { $0.value == severity }?.hint ?? String(localized: "主观打分，5 最重要。可以不选。"))
        .font(.caption).foregroundStyle(.secondary)
    }
  }

  private func chip(_ reason: VoiceReviewReasons.Reason) -> some View {
    let on = selected.contains(reason.id)
    return Button {
      if on { selected.remove(reason.id) } else { selected.insert(reason.id) }
    } label: {
      Label(reason.name, systemImage: on ? "checkmark.circle.fill" : "circle")
    }
    .buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
    .tint(on ? .accentColor : nil)
    .accessibilityAddTraits(on ? .isSelected : [])
  }

  private var footer: some View {
    HStack {
      Button(VoiceReviewAction.reject.title(active: true)) {
        review.setVerdict(sentence.index, nil)
        dismiss()
      }
      .help("把这一条放回网格")
      Spacer()
      Text("已选 \(selected.count) 项").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
      Button("稍后再写") { dismiss() }
        .keyboardShortcut(.cancelAction)
        .help("先\(VoiceReviewAction.reject.title)，原因以后从右键菜单补")
      Button("完成") {
        review.setRejectDetails(sentence.index, reasons: ordered, severity: severity, note: other)
        dismiss()
      }
      .keyboardShortcut(.defaultAction)
      .buttonStyle(.borderedProminent)
    }
  }

  /// Selected ids in catalog order, plus any unknown ids kept from older lists.
  private var ordered: [String] {
    let known = catalog.categories.flatMap(\.reasons).map(\.id)
    return known.filter(selected.contains) + selected.subtracting(known).sorted()
  }

  private func load() {
    guard !loaded else { return }
    loaded = true
    let mark = review.mark(sentence.index)
    selected = Set(mark?.reasons ?? [])
    severity = mark?.severity
    other = mark?.note ?? ""
  }
}
