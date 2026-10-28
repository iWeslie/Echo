import AVFoundation
import XCTest

@testable import VoiceDock

final class AudioGraphSafetyTests: XCTestCase {
  @MainActor func testFrameworkPrepareExceptionNeverUnwindsThroughSwiftTask() async throws {
    let error = try XCTUnwrap(VDAudioSafetyTestDriver.prepareException()) as NSError
    XCTAssertEqual(error.domain, "VoiceDock.AudioGraph")
    XCTAssertEqual(error.code, 31)
    XCTAssertEqual(error.userInfo["exceptionName"] as? String, "InjectedAudioRouteChange")
    await Task.yield()
    verifyMainExecutor()
  }
  @MainActor func testFrameworkStartExceptionBecomesRecoverableError() async throws {
    let error = try XCTUnwrap(VDAudioSafetyTestDriver.startException()) as NSError
    XCTAssertEqual(error.domain, "VoiceDock.AudioGraph")
    XCTAssertEqual(error.code, 31)
    await Task.yield()
    verifyMainExecutor()
  }
  @MainActor private func verifyMainExecutor() {
    MainActor.assumeIsolated { XCTAssertTrue(Thread.isMainThread) }
  }
  @MainActor func testTapInstallationExceptionDoesNotEscapeIntoSwift() async throws {
    let error = try XCTUnwrap(VDAudioSafetyTestDriver.tapException()) as NSError
    XCTAssertEqual(error.domain, "VoiceDock.AudioGraph")
    XCTAssertEqual(error.code, 31)
    await Task.yield()
    verifyMainExecutor()
  }
  func testStale24kTapIsRejectedAgainst48kHardwareBeforeCallingAVFAudio() throws {
    let error = try XCTUnwrap(VDAudioSafetyTestDriver.staleTapFormat()) as NSError
    XCTAssertEqual(error.domain, "VoiceDock.AudioGraph")
    XCTAssertEqual(error.code, 32)
    XCTAssertNil(error.userInfo["exceptionName"], "Reject before the tap can raise an exception")
  }
  func testSameDeviceWithChangedRateInvalidatesPreparedCaptureRoute() throws {
    let old = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32,
      sampleRate: 24000, channels: 1, interleaved: false))
    let current = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32,
      sampleRate: 48000, channels: 1, interleaved: false))
    XCTAssertNotEqual(AudioInputRoute(device: 146, format: old), AudioInputRoute(device: 146, format: current))
    XCTAssertEqual(AudioInputRoute(device: 146, format: current), AudioInputRoute(device: 146, format: current))
  }
  func testConverterAdoptsChangedHardwareFormatWithoutCrashingOrStoppingPCM() throws {
    let received = RecordingBuffer()
    let old = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32,
      sampleRate: 24000, channels: 1, interleaved: false))
    let current = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32,
      sampleRate: 48000, channels: 1, interleaved: false))
    let box = try AudioConverterBox(input: old) { data, _ in received.append(data) }
    for format in [old, current] {
      let count = AVAudioFrameCount(format.sampleRate / 5)
      let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: count))
      buffer.frameLength = count
      buffer.floatChannelData![0].initialize(repeating: 0.1, count: Int(count))
      box.process(buffer)
    }
    XCTAssertEqual(box.converter.inputFormat.sampleRate, 48000)
    box.finish()
    XCTAssertGreaterThanOrEqual(received.take().count, 640 * 10)
    XCTAssertEqual(received.take().count % 640, 0)
  }
}
