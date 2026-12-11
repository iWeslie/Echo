import AppKit
import SwiftUI

struct AppRulePicker: View {
  struct Application: Identifiable {
    let id: String
    let name: String
    let icon: NSImage?
  }
  @Environment(\.dismiss) private var dismiss
  let existing: Set<String>
  let add: (AppRule) -> Void
  @State private var apps: [Application] = []
  @State private var selected: String?
  @State private var search = ""
  private var filtered: [Application] {
    apps.filter { search.isEmpty || $0.name.localizedCaseInsensitiveContains(search) }
  }
  var body: some View {
    VStack(spacing: 0) {
      SheetHeader(title: String(localized: "添加应用规则"), subtitle: String(localized: "选择一个正在运行的应用，为它单独设置听写行为。"))
      List(filtered, selection: $selected) { item in
        HStack(spacing: 10) {
          if let icon = item.icon { Image(nsImage: icon).resizable().frame(width: 26, height: 26) }
          Text(item.name)
        }.padding(.vertical, 4).tag(item.id)
      }.listStyle(.inset).searchable(text: $search, prompt: "搜索应用")
        .overlay {
          if filtered.isEmpty {
            ContentUnavailableView(
              "没有可添加的应用", systemImage: "app.dashed", description: Text("请先打开目标应用，或修改搜索词。"))
          }
        }
      BottomBar {
        Spacer()
        Button("取消", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        Button("添加") {
          guard let item = apps.first(where: { $0.id == selected }) else { return }
          var rule = AppRules.rule(item.id)
          rule.name = item.name
          add(rule)
          dismiss()
        }.keyboardShortcut(.defaultAction).disabled(selected == nil)
      }
    }.frame(width: 480, height: 460)
      .onAppear {
        var seen = existing
        apps = NSWorkspace.shared.runningApplications.compactMap { app in
          guard app.activationPolicy == .regular, let id = app.bundleIdentifier, !seen.contains(id)
          else { return nil }
          seen.insert(id)
          return Application(id: id, name: app.localizedName ?? id, icon: app.icon)
        }.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
      }
  }
}
