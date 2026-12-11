import Foundation

/// The first-run guide's steps, in order.
enum OnboardingStep: Int, CaseIterable, Identifiable {
  case welcome, models, permissions, tryIt

  var id: Int { rawValue }

  /// The step's short name, for the progress label.
  var title: String {
    switch self {
    case .welcome: String(localized: "欢迎")
    case .models: String(localized: "下载模型")
    case .permissions: String(localized: "权限")
    case .tryIt: String(localized: "试说一句")
    }
  }

  var heading: String {
    switch self {
    case .welcome: String(localized: "欢迎使用 Echo")
    case .models: String(localized: "下载模型")
    case .permissions: String(localized: "授予权限")
    case .tryIt: String(localized: "试说一句")
    }
  }

  var subtitle: String {
    switch self {
    case .welcome: String(localized: "开口说，文字就到。一切都在这台 Mac 上完成。")
    case .models: String(localized: "下载一次，之后听写、对话和朗读都可以离线使用。")
    case .permissions: String(localized: "听写需要下面三项权限，授权后这里会自动更新。")
    case .tryIt: String(localized: "对着 Mac 说一句话，文字会出现在下面的输入框里。")
    }
  }

  /// The SF Symbol shown where the welcome step shows the app icon.
  var symbol: String? {
    switch self {
    case .welcome: nil
    case .models: "arrow.down.circle"
    case .permissions: "hand.raised"
    case .tryIt: "mic"
    }
  }

  /// How to dictate with the shortcut the person has set.
  static func tryInstruction(shortcut: String, toggles: Bool) -> String {
    // A space only where the name meets the sentence with a Latin letter.
    let english = InterfaceLanguage.isEnglish
    let lead = english || shortcut.unicodeScalars.first?.isASCII == true ? " " : ""
    let trail = english || shortcut.unicodeScalars.last?.isASCII == true ? " " : ""
    return toggles
      ? String(localized: "按一下\(lead)\(shortcut)\(trail)开始说话，再按一下结束。") : String(localized: "按住\(lead)\(shortcut)\(trail)说话，松开结束。")
  }

  var next: OnboardingStep? { OnboardingStep(rawValue: rawValue + 1) }
  var previous: OnboardingStep? { OnboardingStep(rawValue: rawValue - 1) }
  var isLast: Bool { next == nil }

  /// The guide never holds anyone back: models and permissions can be finished later,
  /// so the primary button is enabled on every step.
  var isNextEnabled: Bool { true }

  var primaryTitle: String { isLast ? String(localized: "完成") : String(localized: "继续") }
}

/// The guide's measurements. They follow the panel macOS 27 uses for its own setup steps
/// (OnBoardingKit's template, measured on 27.2): an 88-point icon, a bold title and a
/// secondary sentence at 17 points, everything leading-aligned in one centred column, and
/// large buttons in a tray along the bottom.
enum OnboardingLayout {
  static let sheet = CGSize(width: 620, height: 620)
  /// The width of the column the icon, the text and the step's content share.
  static let column: CGFloat = 400
  static let icon: CGFloat = 88
  /// The height a step's symbol takes where the welcome step has the icon. The steps with
  /// lists need the difference.
  static let symbol: CGFloat = 72
  /// From the top of the sheet to the icon.
  static let top: CGFloat = 44
  /// Around the buttons in the tray.
  static let tray: CGFloat = 20
}

/// What the welcome step says Echo does: the three pages a person starts with.
enum OnboardingFeature: CaseIterable, Identifiable {
  case dictation, reading, conversation

  var id: Self { self }

  var page: Page {
    switch self {
    case .dictation: .dictation
    case .reading: .playground
    case .conversation: .converse
    }
  }

  var title: String { page.title }
  var symbol: String { page.icon }

  var detail: String {
    switch self {
    case .dictation: String(localized: "按住快捷键说话，文字输入到光标所在的位置。")
    case .reading: String(localized: "用你自己的音色把文字读出来。")
    case .conversation: String(localized: "开口和这台 Mac 上的模型对话。")
    }
  }
}

/// Where the person is in the guide, and whether they are done with it.
struct OnboardingFlow: Equatable {
  /// The stored flag that keeps the guide from appearing again.
  static let seenKey = "welcomed"

  private(set) var step: OnboardingStep
  /// True once the guide was finished or skipped; the view then stores the flag and closes.
  private(set) var isSeen = false

  init(step: OnboardingStep = .welcome) { self.step = step }

  /// The primary button: the next step, or the end of the guide on the last one.
  mutating func advance() {
    guard step.isNextEnabled, !isSeen else { return }
    if let next = step.next { step = next } else { isSeen = true }
  }

  mutating func back() {
    guard !isSeen, let previous = step.previous else { return }
    step = previous
  }

  /// 跳过, available on every step.
  mutating func skip() { isSeen = true }

  var progressLabel: String { String(localized: "第 \(step.rawValue + 1) 步，共 \(OnboardingStep.allCases.count) 步") }
}

/// What a permission row's button does.
enum OnboardingPermissionAction: Equatable {
  /// Ask the system once; only possible while the person has never been asked.
  case ask
  case openSettings

  /// macOS lists an app under 麦克风 only after the app has asked once, so on a fresh install
  /// the microphone row asks. Once denied, and for the two permissions that are only granted
  /// in System Settings, the row opens the matching pane.
  static func decide(for permission: OnboardingPermission, microphoneNeverAsked: Bool) -> Self {
    permission == .microphone && microphoneNeverAsked ? .ask : .openSettings
  }

  var title: String {
    switch self {
    case .ask: String(localized: "允许…")
    case .openSettings: String(localized: "打开系统设置…")
    }
  }
}

/// The three permissions the guide shows. It reads their state and opens System Settings;
/// only the microphone row may ask the system, and only on the person's click.
enum OnboardingPermission: String, CaseIterable, Identifiable {
  case microphone, monitoring, accessibility

  var id: String { rawValue }

  var title: String {
    switch self {
    case .microphone: String(localized: "麦克风")
    case .monitoring: String(localized: "输入监控")
    case .accessibility: String(localized: "辅助功能")
    }
  }

  var detail: String {
    switch self {
    case .microphone: String(localized: "听你说话，声音只在这台 Mac 上识别。")
    case .monitoring: String(localized: "响应听写快捷键。")
    case .accessibility: String(localized: "把文字输入到光标所在的位置。")
    }
  }

  var icon: String {
    switch self {
    case .microphone: "mic"
    case .monitoring: "keyboard"
    case .accessibility: "cursorarrow.click"
    }
  }

  /// The privacy pane of System Settings, as `PermissionsCenter.open` takes it.
  var settingsPane: String {
    switch self {
    case .microphone: "Microphone"
    case .monitoring: "ListenEvent"
    case .accessibility: "Accessibility"
    }
  }

  @MainActor func isGranted(_ permissions: PermissionsCenter) -> Bool {
    switch self {
    case .microphone: permissions.microphone
    case .monitoring: permissions.monitoring
    case .accessibility: permissions.accessibility
    }
  }
}

enum OnboardingReadiness {
  /// What still stands between the person and a first dictation, as one sentence;
  /// nil when nothing does.
  static func missing(granted: Set<OnboardingPermission>, recognitionReady: Bool) -> String? {
    var parts = OnboardingPermission.allCases.filter { !granted.contains($0) }.map { String(localized: "\($0.title)权限") }
    if !recognitionReady { parts.append(String(localized: "语音识别模型")) }
    return parts.isEmpty ? nil : String(localized: "现在还不能听写，缺少：\(InterfaceLanguage.series(parts))。")
  }

  /// The models step waits with a spinner only while the engine can still answer:
  /// it is starting, or its process is up and the list has not arrived yet.
  static func engineIsConnecting(starting: Bool, running: Bool) -> Bool { starting || running }

  /// The recognition model in use is on disk.
  static func recognitionReady(_ health: Health?) -> Bool {
    ModelDownloads.essential(health).contains { $0.role == "asr" && ["installed", "loaded", "loading"].contains($0.state) }
  }
}
