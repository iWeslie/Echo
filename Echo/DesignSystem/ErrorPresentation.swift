import SwiftUI

/// What an error alert says: what happened, what the person can do about it, and
/// the one action that does it. The raw text stays behind 详细信息.
struct ErrorPresentation: Equatable {
  enum Recovery: Equatable { case none, reconnectEngine, openMicrophoneSettings }
  var title: String
  var message: String
  var detail: String?
  var recovery: Recovery = .none

  var recoveryTitle: String? {
    switch recovery {
    case .none: nil
    case .reconnectEngine: String(localized: "重新连接语音引擎")
    case .openMicrophoneSettings: String(localized: "打开系统设置…")
    }
  }

  private static let connectionMarkers = [
    "could not connect", "connection was lost", "connection refused", "cannot connect",
    String(localized: "未能连接"), String(localized: "无法连接"), String(localized: "连接已断开"), String(localized: "网络连接已中断"), "timed out", String(localized: "请求超时"),
  ]

  /// Text from a system framework or a library rather than a sentence written for people.
  private static let technicalMarkers = [
    "error domain", "traceback", "exception", "errno", "nserror", "optional(", "status code", "0x", "::", "{", "}", "_",
    "\n", "http",
  ]

  /// A plain English sentence, short enough to stand as an alert message.
  static func readsAsEnglishSentence(_ text: String) -> Bool {
    let lowered = text.lowercased()
    return text.count <= 240 && text.contains(" ") && text.first?.isLetter == true
      && !technicalMarkers.contains(where: lowered.contains)
  }

  static func describe(_ raw: String, engineReady: Bool, english: Bool = InterfaceLanguage.isEnglish) -> ErrorPresentation {
    let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    let lowered = text.lowercased()
    let microphone =
      text.contains("麦克风") && (text.contains("授权") || text.contains("权限"))
      || lowered.contains("microphone") && ["access", "permission", "allow"].contains(where: lowered.contains)
    if microphone {
      return .init(
        title: String(localized: "需要麦克风权限"), message: String(localized: "请在系统设置里允许 Echo 使用麦克风，然后再试一次。"),
        recovery: .openMicrophoneSettings)
    }
    if !engineReady || connectionMarkers.contains(where: lowered.contains) {
      return .init(
        title: String(localized: "无法连接语音引擎"), message: String(localized: "请稍后再试，或选择“重新连接语音引擎”。"),
        detail: text.isEmpty ? nil : text, recovery: .reconnectEngine)
    }
    // Sentences written for people (by the app or the engine) are shown as they are;
    // system and library text goes behind 详细信息. In Chinese such a sentence has Chinese
    // characters; in English it is told apart by not looking like program output.
    if text.unicodeScalars.contains(where: { (0x4E00...0x9FFF).contains($0.value) })
      || english && readsAsEnglishSentence(text)
    {
      return .init(title: String(localized: "无法继续"), message: text)
    }
    return .init(
      title: String(localized: "操作没有完成"), message: String(localized: "请再试一次。原因可以在“详细信息”里查看。"),
      detail: text.isEmpty ? nil : text)
  }
}

extension View {
  /// The app-wide error alert: a plain title, one sentence, the matching action, and the
  /// original text one step away.
  func errorAlert(
    _ raw: Binding<String?>, engineReady: Bool = true, recover: ((ErrorPresentation.Recovery) -> Void)? = nil
  ) -> some View {
    modifier(ErrorAlert(raw: raw, engineReady: engineReady, recover: recover))
  }
}

private struct ErrorAlert: ViewModifier {
  @Binding var raw: String?
  let engineReady: Bool
  /// Without a handler (inside a sheet) the alert offers no action of its own.
  let recover: ((ErrorPresentation.Recovery) -> Void)?
  @State private var detail: String?

  func body(content: Content) -> some View {
    let shown = ErrorPresentation.describe(raw ?? "", engineReady: engineReady)
    content
      .alert(shown.title, isPresented: Binding(get: { raw != nil }, set: { if !$0 { raw = nil } })) {
        if let title = shown.recoveryTitle, let recover {
          Button(title) {
            raw = nil
            recover(shown.recovery)
          }.keyboardShortcut(.defaultAction)
        }
        if let text = shown.detail {
          Button("详细信息…") {
            raw = nil
            detail = text
          }
        }
        Button("好", role: .cancel) { raw = nil }
      } message: {
        Text(shown.message)
      }
      .sheet(isPresented: Binding(get: { detail != nil }, set: { if !$0 { detail = nil } })) {
        VStack(alignment: .leading, spacing: 14) {
          Text("详细信息").font(.headline)
          ScrollView {
            Text(detail ?? "").font(.callout.monospaced()).textSelection(.enabled)
              .frame(maxWidth: .infinity, alignment: .leading)
          }.frame(minHeight: 80, maxHeight: 220)
          HStack {
            Spacer()
            Button("好") { detail = nil }.keyboardShortcut(.defaultAction)
          }
        }.padding(20).frame(width: 440)
      }
  }
}
