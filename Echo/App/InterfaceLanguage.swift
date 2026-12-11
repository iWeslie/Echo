import Foundation

/// The language of the interface: the system's choice, or one the person picked in
/// 设置 > 通用. macOS reads the choice when the app starts, so a change applies the next
/// time Echo opens, the same as a per-app language set in System Settings.
enum InterfaceLanguage: String, CaseIterable, Identifiable {
  case system
  case simplifiedChinese = "zh-Hans"
  case english = "en"

  var id: String { rawValue }

  /// Where macOS keeps an app's own language order.
  static let preferenceKey = "AppleLanguages"

  /// Each language is named in itself, as in System Settings.
  var title: String {
    switch self {
    case .system: String(localized: "跟随系统")
    case .simplifiedChinese: "简体中文"
    case .english: "English"
    }
  }

  /// The language the interface is in right now: `en` or `zh-Hans`.
  static var current: String { current(of: .main) }

  static func current(of bundle: Bundle) -> String {
    bundle.preferredLocalizations.first.map(code) ?? "en"
  }

  static var isEnglish: Bool { current == InterfaceLanguage.english.rawValue }

  /// English unless the language is a form of Chinese. Engine text and bundled data files
  /// come in these two.
  static func code(_ localization: String) -> String {
    localization.lowercased().hasPrefix("zh") ? simplifiedChinese.rawValue : english.rawValue
  }

  /// One of two versions of a piece of text from a data file. A missing English version
  /// falls back to the Chinese one.
  static func pick(_ chinese: String, _ english: String?, language: String = current) -> String {
    guard language == InterfaceLanguage.english.rawValue, let english, !english.isEmpty else { return chinese }
    return english
  }

  /// Names in a row: "A、B" in Chinese, "A, B" in English.
  static func series(_ items: [String], language: String = current) -> String {
    items.joined(separator: language == english.rawValue ? ", " : "、")
  }

  /// Names inside a sentence: "A、B和C" in Chinese, "A, B, and C" in English.
  static func sentenceList(_ items: [String], language: String = current) -> String {
    guard let last = items.last, let first = items.first, items.count > 1 else { return items.first ?? "" }
    let head = items.dropLast()
    guard language == english.rawValue else { return head.joined(separator: "、") + "和" + last }
    return head.count == 1 ? "\(first) and \(last)" : head.joined(separator: ", ") + ", and " + last
  }

  /// The comma between clauses that code strings together.
  static func comma(language: String = current) -> String { language == english.rawValue ? ", " : "，" }

  /// A unit word shown after a count, such as 轮 or "turns": English takes the singular for one.
  static func unit(_ word: String, count: Int, language: String = current) -> String {
    language == english.rawValue && count == 1 && word.hasSuffix("s") ? String(word.dropLast()) : word
  }

  /// The space English puts between a sentence and a name set into it; Chinese sets a
  /// name off only where it meets the sentence with a Latin letter or a digit.
  static func gap(beside character: Character?, language: String = current) -> String {
    if language == english.rawValue { return " " }
    return character.map { $0.isASCII && ($0.isLetter || $0.isNumber) } == true ? " " : ""
  }

  /// The choice stored for this app alone; the system-wide language list is not a choice.
  static func stored(in defaults: UserDefaults = .standard, domain: String? = Bundle.main.bundleIdentifier) -> InterfaceLanguage {
    guard let domain, let own = defaults.persistentDomain(forName: domain)?[preferenceKey] as? [String],
      let first = own.first
    else { return .system }
    return first.lowercased().hasPrefix("zh") ? .simplifiedChinese : first.lowercased().hasPrefix("en") ? .english : .system
  }

  /// A choice that differs from the language Echo is showing takes effect when it reopens.
  static func changesOnReopen(_ choice: InterfaceLanguage, shown: String = current, system: [String] = Locale.preferredLanguages) -> Bool {
    switch choice {
    case .system: code(system.first ?? "en") != shown
    case .simplifiedChinese, .english: choice.rawValue != shown
    }
  }

  func store(in defaults: UserDefaults = .standard) {
    switch self {
    case .system: defaults.removeObject(forKey: Self.preferenceKey)
    case .simplifiedChinese, .english: defaults.set([rawValue], forKey: Self.preferenceKey)
    }
  }
}

/// A field name in a bundled data file. Text that people see comes in two fields there,
/// such as `name` and `name_en`.
struct DataFileKey: CodingKey {
  let stringValue: String
  var intValue: Int? { nil }
  init(_ name: String) { stringValue = name }
  init?(stringValue: String) { self.stringValue = stringValue }
  init?(intValue: Int) { nil }
}

extension CodingUserInfoKey {
  /// Overrides the interface language while decoding a data file (`en` or `zh-Hans`).
  static let interfaceLanguage = CodingUserInfoKey(rawValue: "interfaceLanguage")!
}

extension Decoder {
  func dataFile() throws -> KeyedDecodingContainer<DataFileKey> { try container(keyedBy: DataFileKey.self) }

  /// The text under `name`, or under `name_en` when the interface is in English and the file has it.
  func localizedText(_ name: String) throws -> String {
    let fields = try dataFile()
    let language = userInfo[.interfaceLanguage] as? String ?? InterfaceLanguage.current
    return InterfaceLanguage.pick(
      try fields.decode(String.self, forKey: DataFileKey(name)),
      try fields.decodeIfPresent(String.self, forKey: DataFileKey(name + "_en")), language: language)
  }
}
