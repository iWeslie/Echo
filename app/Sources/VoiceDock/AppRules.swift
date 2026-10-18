import AppKit
import Foundation

struct AppRule: Codable, Equatable, Identifiable {
  var id: String
  var name: String
  var method = "auto"
  var readContext = true
  var enabled = true
}

enum AppRules {
  static var all: [AppRule] {
    get {
      guard let data = UserDefaults.standard.data(forKey: "appRules"),
        let rules = try? JSONDecoder().decode([AppRule].self, from: data)
      else { return [] }
      return rules
    }
    set { UserDefaults.standard.set(try? JSONEncoder().encode(newValue), forKey: "appRules") }
  }
  static func rule(_ bundleID: String) -> AppRule {
    if let saved = all.first(where: { $0.id == bundleID }) { return saved }
    let terminal = [
      "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable",
      "com.mitchellh.ghostty",
    ].contains(bundleID)
    return AppRule(id: bundleID, name: bundleID, method: terminal ? "paste" : "auto")
  }
}
