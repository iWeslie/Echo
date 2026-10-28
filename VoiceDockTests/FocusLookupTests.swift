import XCTest
import AppKit
import ApplicationServices
@testable import VoiceDock

final class FocusLookupTests: XCTestCase {
  func testApplicationRoleActivatesFocusWithoutDelayedManualModeOrGlobalQueries() {
    let editor = AXUIElementCreateApplication(getpid())
    var focusReads = 0, roleReads = 0
    let lookup = DictationFocusLookup.probe(pid: 42, enableBridge: true,
      applicationFocus: {
        focusReads += 1
        return focusReads == 1 ? (.noValue, nil) : (.success, editor)
      }, applicationRole: { roleReads += 1; return .success },
      manualBridge: { XCTFail("Role activation already produced focus"); return .success },
      focusedApplication: { XCTFail("Do not query the system when app focus is ready"); return (.failure, 0) },
      focusedElement: { XCTFail(); return (.failure, nil) })
    XCTAssertEqual(roleReads, 1)
    XCTAssertEqual(focusReads, 2)
    XCTAssertEqual(lookup.result, .success)
    XCTAssertEqual(lookup.observation["first_application_query_result"], Int(AXError.noValue.rawValue))
    XCTAssertEqual(lookup.observation["role_retry_query_result"], 0)
    XCTAssertNil(lookup.bridgeResult)
  }
  func testUnsupportedManualActivationDoesNotMaskRecoveredApplicationFocus() {
    let editor = AXUIElementCreateApplication(getpid())
    var focusReads = 0
    let lookup = DictationFocusLookup.probe(pid: 42, enableBridge: true,
      applicationFocus: {
        focusReads += 1
        return focusReads < 3 ? (.noValue, nil) : (.success, editor)
      }, applicationRole: { .success }, manualBridge: { .attributeUnsupported },
      focusedApplication: { XCTFail(); return (.failure, 0) },
      focusedElement: { XCTFail(); return (.failure, nil) })
    XCTAssertEqual(lookup.result, .success)
    XCTAssertEqual(lookup.bridgeResult, .attributeUnsupported)
    XCTAssertEqual(lookup.observation["manual_bridge_posted"], 1)
  }
  func testValidOrDisabledFocusDoesNotPrimeApplicationAccessibility() {
    let editor = AXUIElementCreateApplication(getpid())
    for status in [AXError.success, .apiDisabled, .invalidUIElement] {
      let lookup = DictationFocusLookup.probe(pid: 42, enableBridge: true,
        applicationFocus: { (status, status == .success ? editor : nil) },
        applicationRole: { XCTFail("Do not reconfigure an accessible or denied app"); return .success },
        manualBridge: { XCTFail(); return .success },
        focusedApplication: { XCTFail(); return (.failure, 0) },
        focusedElement: { XCTFail(); return (.failure, nil) })
      XCTAssertEqual(lookup.result, status)
    }
  }
  func testRolePrimingAndCooldownStillAllowSameHostsSystemFocus() {
    let editor = AXUIElementCreateApplication(getpid())
    var reads = 0
    let lookup = DictationFocusLookup.probe(pid: 42, enableBridge: true,
      applicationFocus: { reads += 1; return (.noValue, nil) },
      applicationRole: { .success }, manualBridge: { nil },
      focusedApplication: { (.success, 42) }, focusedElement: { (.success, editor) })
    XCTAssertEqual(reads, 2, "A cooldown does not post or pretend to post another activation")
    XCTAssertEqual(lookup.result, .success)
    XCTAssertEqual(lookup.observation["manual_bridge_posted"], 0)
    XCTAssertEqual(lookup.observation["system_focus_used"], 1)
  }
  func testQQRenamedElectronFrameworkAndManualActivationCooldown() {
    XCTAssertTrue(DictationAccessibilityBridge.shouldEnable(application: "com.tencent.qq",
      frameworkNames: ["QQNT.framework"], principalClass: "AtomApplication"))
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(application: "other.app",
      frameworkNames: ["QQNT.framework"], principalClass: "AtomApplication"))
    XCTAssertFalse(DictationAccessibilityBridge.shouldEnable(application: "com.tencent.qq",
      frameworkNames: ["QQNT.framework"], principalClass: "NSApplication"))
    var requests = DictationBridgeRequests()
    XCTAssertTrue(requests.reserve(pid: 42, now: 0))
    for press in [0.1, 0.5, 1, 1.5, 2.1, 4.9] {
      XCTAssertFalse(requests.reserve(pid: 42, now: press), "Repeated holds cannot reset the two-second native activation timer")
    }
    XCTAssertTrue(requests.reserve(pid: 43, now: 0.2), "Another app has an independent activation")
    XCTAssertTrue(requests.reserve(pid: 42, now: 5))
    XCTAssertFalse(requests.reserve(pid: 0, now: 6))
  }
  func testValidApplicationFocusDoesNotQuerySystemOrChangeItsIdentity() {
    let editor = AXUIElementCreateApplication(getpid())
    let primary = DictationFocusLookup(result: .success, element: editor, bridgeResult: .success)
    let lookup = DictationFocusLookup.resolve(pid: 42, primary: primary,
      focusedApplication: { XCTFail("No global lookup for a valid application focus"); return (.failure, 0) },
      focusedElement: { XCTFail("No fallback needed"); return (.failure, nil) })
    XCTAssertEqual(lookup.result, .success)
    XCTAssertTrue(CFEqual(lookup.element!, editor))
    XCTAssertEqual(lookup.bridgeResult, .success)
  }
  func testMissingApplicationFocusUsesOnlySameHostsGlobalFocus() {
    let editor = AXUIElementCreateApplication(getpid())
    for missing in [AXError.noValue, .cannotComplete, .success] {
      var hosts = 0, focus = 0
      let primary = DictationFocusLookup(result: missing, element: nil, bridgeResult: nil)
      let lookup = DictationFocusLookup.resolve(pid: 42, primary: primary,
        focusedApplication: { hosts += 1; return (.success, 42) },
        focusedElement: { focus += 1; return (.success, editor) })
      XCTAssertEqual(hosts, 2, "Validate host before and after obtaining a renderer-owned element")
      XCTAssertEqual(focus, 1)
      XCTAssertEqual(lookup.result, .success)
      XCTAssertTrue(CFEqual(lookup.element!, editor))
      XCTAssertEqual(lookup.observation["system_focus_used"], 1)
    }
  }
  func testGlobalFallbackCannotFollowAnotherHostOrAHostSwitchDuringRead() {
    let editor = AXUIElementCreateApplication(getpid())
    let primary = DictationFocusLookup(result: .noValue, element: nil, bridgeResult: nil)
    var focusQueries = 0
    let wrongHost = DictationFocusLookup.resolve(pid: 42, primary: primary,
      focusedApplication: { (.success, 43) },
      focusedElement: { focusQueries += 1; return (.success, editor) })
    XCTAssertNil(wrongHost.element)
    XCTAssertEqual(focusQueries, 0)
    var hosts = [pid_t(42), 43]
    let switched = DictationFocusLookup.resolve(pid: 42, primary: primary,
      focusedApplication: { (.success, hosts.removeFirst()) },
      focusedElement: { (.success, editor) })
    XCTAssertNil(switched.element)
    XCTAssertEqual(switched.observation["system_application_still_matches"], 0)
    XCTAssertNil(switched.observation["system_focus_used"])
  }
  func testGlobalFailuresDoNotTurnIntoSuccessfulOrNonRetryableTargets() {
    let primary = DictationFocusLookup(result: .noValue, element: nil, bridgeResult: nil)
    for error in [AXError.noValue, .cannotComplete, .attributeUnsupported, .success] {
      let lookup = DictationFocusLookup.resolve(pid: 42, primary: primary,
        focusedApplication: { (.success, 42) }, focusedElement: { (error, nil) })
      XCTAssertNil(lookup.element)
      XCTAssertEqual(lookup.result, .noValue)
      XCTAssertNil(lookup.observation["system_focus_used"])
    }
  }
  func testDisabledAccessibilityAndInvalidProcessesDoNotProbeOtherTargets() {
    for error in [AXError.apiDisabled, .invalidUIElement, .attributeUnsupported] {
      let primary = DictationFocusLookup(result: error, element: nil, bridgeResult: nil)
      let lookup = DictationFocusLookup.resolve(pid: 42, primary: primary,
        focusedApplication: { XCTFail("Do not bypass the original access failure"); return (.success, 42) },
        focusedElement: { XCTFail(); return (.success, nil) })
      XCTAssertEqual(lookup.result, error)
    }
  }
}
