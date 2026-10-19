import SwiftUI

struct InsetPanel<Label: View, Content: View>: View {
  let content: Content
  let label: Label
  init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
    self.content = content()
    self.label = label()
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      label.font(.headline)
      content
    }.padding(18).frame(maxWidth: .infinity, alignment: .leading)
      .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
      .overlay {
        RoundedRectangle(cornerRadius: 10).strokeBorder(.separator.opacity(0.35), lineWidth: 0.5)
      }
      .accessibilityElement(children: .contain)
  }
}
extension InsetPanel where Label == EmptyView {
  init(@ViewBuilder content: () -> Content) { self.init(content: content, label: { EmptyView() }) }
}
extension InsetPanel where Label == Text {
  init(_ title: String, @ViewBuilder content: () -> Content) {
    self.init(content: content, label: { Text(title) })
  }
}
