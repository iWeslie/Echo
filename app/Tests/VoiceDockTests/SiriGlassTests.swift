import XCTest
import MetalKit
@testable import VoiceDock

@available(macOS 15.0, *)
final class SiriGlassTests: XCTestCase {
  func testWaveModelKeepsShaderInputsFiniteAcrossRespawns() {
    let model = WaveModel()
    for frame in 0..<600 {
      model.update(now: Double(frame) / 60, frames: 1, speed: 0.25)
      XCTAssertEqual(model.packed.count, 30)
      for curve in 0..<3 {
        XCTAssertTrue((2...5).contains(Int(model.counts[curve])))
      }
      XCTAssertTrue(model.packed.allSatisfy { p in (0..<4).allSatisfy { p[$0].isFinite } })
    }
    XCTAssertEqual(MemoryLayout<WaveUniforms>.stride, 48, "MSL and CPU uniform layout must agree")
  }
  @MainActor func testProvidedMetalPipelinesCompileOnThisMac() throws {
    try XCTSkipIf(MTLCreateSystemDefaultDevice() == nil, "Metal device unavailable")
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    renderer.isPaused = true
    XCTAssertEqual(view.colorPixelFormat, .rgba16Float)
    XCTAssertFalse(view.layer!.isOpaque)
    XCTAssertTrue(renderer.isPaused)
  }
}
