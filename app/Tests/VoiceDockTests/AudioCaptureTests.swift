import AVFoundation
import XCTest

@testable import VoiceDock

final class AudioCaptureTests: XCTestCase {
  @MainActor func testAudioCallbackRunsOffMainActorAndProducesPCMFrames() async throws {
    let received = RecordingBuffer()
    let format = AVAudioFormat(
      commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false)!
    let box = try AudioConverterBox(input: format) { frame, _ in received.append(frame) }
    let callback: @Sendable () -> Void = {
      let buffer = AVAudioPCMBuffer(
        pcmFormat: AVAudioFormat(
          commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false)!,
        frameCapacity: 4800)!
      buffer.frameLength = 4800
      buffer.floatChannelData![0].initialize(repeating: 0.1, count: 4800)
      box.process(buffer)
    }
    await Task.detached(operation: callback).value
    XCTAssertGreaterThanOrEqual(received.take().count, 640)
    XCTAssertEqual(received.take().count % 640, 0)
  }
}
