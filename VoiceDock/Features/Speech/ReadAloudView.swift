import SwiftUI

/// 朗读: one page for both speech models. 千问 streams while it generates; Breeze adds emotion
/// and filler controls and plays sentence by sentence. Each keeps its own workbench, and
/// entering one loads its model family exactly as the two separate pages did.
struct ReadAloudView: View {
  @AppStorage(ReadAloudModel.preferenceKey) private var model = ReadAloudModel.qwen
  var body: some View {
    VStack(spacing: 0) {
      HStack(spacing: 12) {
        Picker("语音模型", selection: $model) {
          ForEach(ReadAloudModel.allCases) { Text("\($0.title) · \($0.tier)").tag($0) }
        }
        .pickerStyle(.segmented).fixedSize()
        .accessibilityIdentifier("readAloudModelPicker")
        Text(model.detail).font(.callout).foregroundStyle(.secondary).lineLimit(1)
        Spacer(minLength: 0)
      }
      .padding(.horizontal, 24).padding(.top, 14)
      Group {
        switch model {
        case .qwen: PlaygroundView()
        case .breeze: AdvancedPlaygroundView()
        }
      }
      .frame(minWidth: 0, maxWidth: .infinity, maxHeight: .infinity)
    }
  }
}
