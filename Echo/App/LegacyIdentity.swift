import Foundation
import LocalAuthentication
import Security
import os

/// The app was called VoiceDock until 2026-12-11 and stored its settings under
/// `com.weslie.voicedock…`. On the first launch under the new identifiers this
/// copies what was stored there. It only ever copies: the former preference
/// domains and keychain items are left exactly as they were.
enum LegacyIdentity {
  static let preferencesMarker = "legacyPreferencesCopied"
  static let robotTokenOutcomeKey = "legacyRobotTokenCopy"
  private static let currentPrefix = "com.weslie.echo"
  private static let formerPrefix = "com.weslie.voicedock"
  private static let log = Logger(subsystem: currentPrefix, category: "legacy-identity")

  enum RobotTokenOutcome: String { case nothingStored, alreadyPresent, copied, unreadable, writeFailed }

  struct KeychainAccess {
    var exists: (_ service: String, _ account: String) -> Bool
    var readWithoutPrompt: (_ service: String, _ account: String) -> String?
    var write: (_ value: String, _ service: String, _ account: String) -> Bool
  }

  /// `com.weslie.echo.dev` → `com.weslie.voicedock.dev`; nil for anything that is not ours.
  static func formerIdentifier(for identifier: String) -> String? {
    guard identifier == currentPrefix || identifier.hasPrefix(currentPrefix + ".") else { return nil }
    return formerPrefix + identifier.dropFirst(currentPrefix.count)
  }

  /// Copies every key of the former domain that the current one does not hold yet,
  /// then marks the current domain so later launches leave it alone.
  /// Returns the number of keys copied, or nil when the copy already happened.
  @discardableResult
  static func copyPreferences(from former: String, to current: String, store: UserDefaults) -> Int? {
    guard !store.bool(forKey: preferencesMarker) else { return nil }
    let present = store.persistentDomain(forName: current) ?? [:]
    var copied = 0
    for (key, value) in store.persistentDomain(forName: former) ?? [:] where present[key] == nil {
      store.set(value, forKey: key)
      copied += 1
    }
    store.set(true, forKey: preferencesMarker)
    return copied
  }

  /// Copies the robot token to the new keychain service when the former item can
  /// be read without the system asking the person for anything.
  static func copyRobotToken(
    from former: String, to current: String, account: String = "robot", keychain: KeychainAccess
  ) -> RobotTokenOutcome {
    guard keychain.exists(former, account) else { return .nothingStored }
    guard !keychain.exists(current, account) else { return .alreadyPresent }
    guard let token = keychain.readWithoutPrompt(former, account), !token.isEmpty else { return .unreadable }
    return keychain.write(token, current, account) ? .copied : .writeFailed
  }

  /// Runs once per identifier at launch. Preferences are copied before anything
  /// reads them; the keychain is looked at off the main thread.
  static func adoptFormerSettings(bundleIdentifier: String? = Bundle.main.bundleIdentifier) {
    guard let current = bundleIdentifier, let former = formerIdentifier(for: current) else { return }
    if let copied = copyPreferences(from: former, to: current, store: .standard) {
      log.notice("Copied \(copied) preferences from \(former, privacy: .public)")
    }
    let shared = SiriGlassTuningStore.suiteName
    if let formerShared = formerIdentifier(for: shared), let store = UserDefaults(suiteName: shared),
      let copied = copyPreferences(from: formerShared, to: shared, store: store)
    {
      log.notice("Copied \(copied) shared light settings from \(formerShared, privacy: .public)")
    }
    guard UserDefaults.standard.string(forKey: robotTokenOutcomeKey) == nil else { return }
    DispatchQueue.global(qos: .utility).async {
      let outcome = copyRobotToken(from: former, to: current, keychain: .system)
      UserDefaults.standard.set(outcome.rawValue, forKey: robotTokenOutcomeKey)
      log.notice("Robot token: \(outcome.rawValue, privacy: .public)")
    }
  }
}

extension LegacyIdentity.KeychainAccess {
  private static func query(_ service: String, _ account: String) -> [String: Any] {
    [
      kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
      kSecAttrAccount as String: account, kSecMatchLimit as String: kSecMatchLimitOne,
    ]
  }

  static var system: Self {
    Self(
      exists: { service, account in
        // Attributes only: finding out whether an item exists never asks for approval.
        var lookup = query(service, account)
        lookup[kSecReturnAttributes as String] = true
        return SecItemCopyMatching(lookup as CFDictionary, nil) == errSecSuccess
      },
      readWithoutPrompt: { service, account in
        // The former item trusts only the former app. If macOS would have to ask the
        // person before releasing it, fail instead of showing that request.
        let context = LAContext()
        context.interactionNotAllowed = true
        var lookup = query(service, account)
        lookup[kSecReturnData as String] = true
        lookup[kSecUseAuthenticationContext as String] = context
        var allowed: DarwinBoolean = true
        SecKeychainGetUserInteractionAllowed(&allowed)
        SecKeychainSetUserInteractionAllowed(false)
        defer { SecKeychainSetUserInteractionAllowed(allowed.boolValue) }
        var result: CFTypeRef?
        guard SecItemCopyMatching(lookup as CFDictionary, &result) == errSecSuccess,
          let data = result as? Data
        else { return nil }
        return String(data: data, encoding: .utf8)
      },
      write: { value, service, account in
        var insert = query(service, account)
        insert[kSecMatchLimit as String] = nil
        insert[kSecValueData as String] = Data(value.utf8)
        insert[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(insert as CFDictionary, nil) == errSecSuccess
      })
  }
}
