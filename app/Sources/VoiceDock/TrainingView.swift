import SwiftUI

struct ABComparisonView: View {
  @EnvironmentObject private var store: AppState
  @Environment(\.dismiss) private var dismiss
  let text: String
  @State private var first = ""
  @State private var second = ""
  @State private var swapped = Bool.random()
  @State private var voted = false
  @State private var preferred = ""
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: "A/B 盲听", subtitle: "音色随机映射为 A 和 B，选择偏好后揭示。")
      Form {
        Section("对比音色") {
          Picker("音色一", selection: $first) { ForEach(store.voices) { Text($0.name).tag($0.id) } }
          Picker("音色二", selection: $second) { ForEach(store.voices) { Text($0.name).tag($0.id) } }
        }.disabled(store.synthesizing)
        Section("合成文本") { Text(text).lineLimit(5).textSelection(.enabled) }
        Section("盲听") {
          HStack(spacing: 24) {
            ForEach(["A", "B"], id: \.self) { label in
              VStack(spacing: 12) {
                Button("播放 \(label)", systemImage: "play.fill") {
                  store.cancelSpeech()
                  store.selectedVoice = voice(label)
                  Task { await store.synthesize(text) }
                }
                Button("更喜欢 \(label)") { vote(label) }.disabled(voted || first == second)
              }.frame(maxWidth: .infinity).padding(.vertical, 10)
            }
          }
        }
        if voted {
          Section("结果已保存在本机") {
            LabeledContent("A", value: store.voices.first { $0.id == voice("A") }?.name ?? "")
            LabeledContent("B", value: store.voices.first { $0.id == voice("B") }?.name ?? "")
            LabeledContent("你的偏好", value: preferred)
          }
        }
      }.formStyle(.grouped)
      BottomBar {
        if store.synthesizing { Button("停止播放", systemImage: "stop.fill") { store.cancelSpeech() } }
        Spacer()
        Button("完成") {
          store.cancelSpeech()
          dismiss()
        }.keyboardShortcut(.defaultAction)
      }
    }.frame(width: 580, height: 550)
      .onAppear {
        first = store.voices.first?.id ?? ""
        second = store.voices.dropFirst().first?.id ?? first
      }
      .onChange(of: first) { _, _ in
        voted = false
        swapped = Bool.random()
      }
      .onChange(of: second) { _, _ in
        voted = false
        swapped = Bool.random()
      }
      .onDisappear { store.cancelSpeech() }
  }
  private func voice(_ label: String) -> String { (label == "A") != swapped ? first : second }
  private func vote(_ label: String) {
    var records = UserDefaults.standard.array(forKey: "abPreferences") as? [[String: String]] ?? []
    records.append([
      "preferred": voice(label), "other": voice(label == "A" ? "B" : "A"),
      "date": ISO8601DateFormatter().string(from: Date()),
    ])
    UserDefaults.standard.set(records, forKey: "abPreferences")
    preferred = label
    voted = true
  }
}
