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
  @MainActor func testBlurStartsClearAndCannotReceiveLateFramesAfterRelease() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    let container = WaveContainerView(waveView: view)
    container.renderer = renderer
    container.frame = CGRect(x: 0, y: 0, width: 640, height: 168)
    container.layoutSubtreeIfNeeded()
    let backdrop = try XCTUnwrap(container.layer?.sublayers?.first {
      String(describing: type(of: $0)).contains("Backdrop")
    }, "This Mac must exercise the actual variable-blur layer")
    func mask() throws -> CGImage {
      let value = try XCTUnwrap(backdrop.value(forKeyPath: "filters.variableBlur.inputMaskImage"))
      XCTAssertEqual(CFGetTypeID(value as CFTypeRef), CGImage.typeID)
      return value as! CGImage
    }
    func bytes(_ image: CGImage) throws -> [UInt8] {
      let data = try XCTUnwrap(image.dataProvider?.data)
      return [UInt8](data as Data)
    }
    XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    let envelope = [Float](repeating: 28, count: WaveRenderer.envelopeColumns)
    for _ in 0..<20 {
      container.setSiriGlassPresented(true)
      container.updateBlur(envelope: envelope)
      XCTAssertFalse(backdrop.isHidden)
      XCTAssertTrue(try bytes(mask()).contains { $0 > 0 })
      container.setSiriGlassPresented(false)
      XCTAssertTrue(renderer.isPaused)
      XCTAssertTrue(backdrop.isHidden)
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
      container.updateBlur(envelope: envelope)
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    }
    XCTAssertEqual(backdrop.shadowOpacity, 0)
    XCTAssertFalse(backdrop.isOpaque)
  }
}
