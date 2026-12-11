import XCTest

@testable import Echo

/// The app was called VoiceDock until 2026-12-11. These tests cover the one-time
/// copy of what it stored under the former identifiers.
final class LegacyIdentityTests: XCTestCase {
  private var domains: [String] = []

  override func tearDown() {
    for name in domains { UserDefaults.standard.removePersistentDomain(forName: name) }
    domains = []
    super.tearDown()
  }

  private func domain(_ label: String) -> (name: String, store: UserDefaults) {
    let name = "Echo.legacy-test." + label + "." + UUID().uuidString
    domains.append(name)
    return (name, UserDefaults(suiteName: name)!)
  }

  func testFormerIdentifiersAreDerivedFromTheCurrentOnes() {
    XCTAssertEqual(LegacyIdentity.formerIdentifier(for: "com.weslie.echo"), "com.weslie.voicedock")
    XCTAssertEqual(LegacyIdentity.formerIdentifier(for: "com.weslie.echo.dev"), "com.weslie.voicedock.dev")
    XCTAssertEqual(
      LegacyIdentity.formerIdentifier(for: "com.weslie.echo.siriglass"), "com.weslie.voicedock.siriglass")
    XCTAssertNil(LegacyIdentity.formerIdentifier(for: "com.example.other"))
    XCTAssertNil(LegacyIdentity.formerIdentifier(for: "com.weslie.echoes"))
  }

  func testPreferencesAreCopiedOnceAndTheFormerDomainIsLeftAlone() throws {
    let former = domain("former"), current = domain("current")
    former.store.set("option", forKey: "shortcut")
    former.store.set(true, forKey: "hotkeyToggle")
    former.store.set(320, forKey: "holdThreshold")
    former.store.set("Qwen, MLX", forKey: "hotwords")
    former.store.set(["a": 1, "b": 2], forKey: "nested")
    former.store.set("800 400 1180 760 0 0 2560 1415 ", forKey: "NSWindow Frame main")

    let copied = LegacyIdentity.copyPreferences(from: former.name, to: current.name, store: current.store)

    XCTAssertEqual(copied, 6)
    XCTAssertEqual(current.store.string(forKey: "shortcut"), "option")
    XCTAssertTrue(current.store.bool(forKey: "hotkeyToggle"))
    XCTAssertEqual(current.store.integer(forKey: "holdThreshold"), 320)
    XCTAssertEqual(current.store.string(forKey: "hotwords"), "Qwen, MLX")
    XCTAssertEqual(current.store.dictionary(forKey: "nested") as? [String: Int], ["a": 1, "b": 2])
    XCTAssertEqual(current.store.string(forKey: "NSWindow Frame main"), "800 400 1180 760 0 0 2560 1415 ")
    XCTAssertTrue(current.store.bool(forKey: LegacyIdentity.preferencesMarker))

    let kept = try XCTUnwrap(UserDefaults.standard.persistentDomain(forName: former.name))
    XCTAssertEqual(kept.count, 6, "The former domain is copied from, never changed")
    XCTAssertNil(kept[LegacyIdentity.preferencesMarker])

    // A later launch must not bring old values back over what the user changed since.
    current.store.set("fn", forKey: "shortcut")
    former.store.set("command", forKey: "shortcut")
    XCTAssertNil(LegacyIdentity.copyPreferences(from: former.name, to: current.name, store: current.store))
    XCTAssertEqual(current.store.string(forKey: "shortcut"), "fn")
  }

  func testValuesAlreadyStoredUnderTheNewNameWin() {
    let former = domain("former"), current = domain("current")
    former.store.set("option", forKey: "shortcut")
    former.store.set("dark", forKey: "appearance")
    current.store.set("command", forKey: "shortcut")

    XCTAssertEqual(LegacyIdentity.copyPreferences(from: former.name, to: current.name, store: current.store), 1)
    XCTAssertEqual(current.store.string(forKey: "shortcut"), "command")
    XCTAssertEqual(current.store.string(forKey: "appearance"), "dark")
  }

  func testAMissingFormerDomainStillMarksTheCopyAsDone() {
    let former = domain("absent"), current = domain("current")

    XCTAssertEqual(LegacyIdentity.copyPreferences(from: former.name, to: current.name, store: current.store), 0)
    XCTAssertTrue(current.store.bool(forKey: LegacyIdentity.preferencesMarker))
    XCTAssertNil(UserDefaults.standard.persistentDomain(forName: former.name))
  }

  private final class FakeKeychain {
    var items: [String: String] = [:]
    var unreadable: Set<String> = []
    var promptsAllowedDuringRead: [Bool] = []
    var writes = 0
    private func key(_ service: String, _ account: String) -> String { service + "/" + account }
    var access: LegacyIdentity.KeychainAccess {
      .init(
        exists: { [self] service, account in items[key(service, account)] != nil },
        readWithoutPrompt: { [self] service, account in
          promptsAllowedDuringRead.append(false)
          return unreadable.contains(key(service, account)) ? nil : items[key(service, account)]
        },
        write: { [self] value, service, account in
          writes += 1
          items[key(service, account)] = value
          return true
        })
    }
  }

  func testRobotTokenMovesToTheNewServiceWhenItCanBeReadSilently() {
    let keychain = FakeKeychain()
    keychain.items["com.weslie.voicedock/robot"] = "token-value-that-is-long-enough"

    let outcome = LegacyIdentity.copyRobotToken(
      from: "com.weslie.voicedock", to: "com.weslie.echo", keychain: keychain.access)

    XCTAssertEqual(outcome, .copied)
    XCTAssertEqual(keychain.items["com.weslie.echo/robot"], "token-value-that-is-long-enough")
    XCTAssertEqual(keychain.items["com.weslie.voicedock/robot"], "token-value-that-is-long-enough")
  }

  func testRobotTokenIsSkippedWhenReadingWouldNeedThePersonToApprove() {
    let keychain = FakeKeychain()
    keychain.items["com.weslie.voicedock/robot"] = "token-value-that-is-long-enough"
    keychain.unreadable = ["com.weslie.voicedock/robot"]

    let outcome = LegacyIdentity.copyRobotToken(
      from: "com.weslie.voicedock", to: "com.weslie.echo", keychain: keychain.access)

    XCTAssertEqual(outcome, .unreadable)
    XCTAssertNil(keychain.items["com.weslie.echo/robot"])
    XCTAssertEqual(keychain.writes, 0)
  }

  func testRobotTokenCopyDoesNothingWithoutAFormerItemOrOverANewOne() {
    let empty = FakeKeychain()
    XCTAssertEqual(
      LegacyIdentity.copyRobotToken(from: "com.weslie.voicedock", to: "com.weslie.echo", keychain: empty.access),
      .nothingStored)
    XCTAssertTrue(empty.promptsAllowedDuringRead.isEmpty, "Nothing is read when no former item exists")

    let both = FakeKeychain()
    both.items["com.weslie.voicedock/robot"] = "former-token-value-long-enough"
    both.items["com.weslie.echo/robot"] = "current-token-value-long-enough"
    XCTAssertEqual(
      LegacyIdentity.copyRobotToken(from: "com.weslie.voicedock", to: "com.weslie.echo", keychain: both.access),
      .alreadyPresent)
    XCTAssertEqual(both.items["com.weslie.echo/robot"], "current-token-value-long-enough")
    XCTAssertEqual(both.writes, 0)
  }
}
