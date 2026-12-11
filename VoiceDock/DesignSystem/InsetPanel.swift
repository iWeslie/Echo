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
      // No outline: the fill alone separates the panel, as in a grouped form. Corners are
      // concentric with the enclosing container and never tighter than the form radius.
      .background(.quinary, in: ConcentricRectangle(corners: .concentric(minimum: .fixed(10)), isUniform: true))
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
