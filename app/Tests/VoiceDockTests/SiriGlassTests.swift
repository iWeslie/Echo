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
    XCTAssertFalse((view.layer as? CAMetalLayer)?.wantsExtendedDynamicRangeContent ?? true)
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
    XCTAssertTrue(view.isHidden)
    XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    let alphaMask = try XCTUnwrap(backdrop.mask)
    func alphaBytes() throws -> [UInt8] {
      let value = try XCTUnwrap(alphaMask.contents)
      XCTAssertEqual(CFGetTypeID(value as CFTypeRef), CGImage.typeID)
      return try bytes(value as! CGImage)
    }
    XCTAssertTrue(try alphaBytes().allSatisfy { $0 == 0 })
    let envelope = [Float](repeating: 28, count: WaveRenderer.envelopeColumns)
    for _ in 0..<20 {
      container.setSiriGlassPresented(true)
      container.updateBlur(envelope: envelope)
      XCTAssertFalse(backdrop.isHidden)
      XCTAssertFalse(view.isHidden)
      XCTAssertTrue(try bytes(mask()).contains { $0 > 0 })
      let visibleMask = try alphaBytes()
      XCTAssertTrue(visibleMask.contains { $0 > 0 })
      let image = try mask()
      for row in 0..<image.height {
        XCTAssertTrue(visibleMask[(row * image.width * 4)..<(row * image.width * 4 + 4)].allSatisfy { $0 == 0 })
        let last = (row * image.width + image.width - 1) * 4
        XCTAssertTrue(visibleMask[last..<(last + 4)].allSatisfy { $0 == 0 })
      }
      container.setSiriGlassPresented(false)
      XCTAssertTrue(renderer.isPaused)
      XCTAssertTrue(backdrop.isHidden)
      XCTAssertTrue(view.isHidden)
      XCTAssertTrue(try alphaBytes().allSatisfy { $0 == 0 })
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
      container.updateBlur(envelope: envelope)
      XCTAssertTrue(try bytes(mask()).allSatisfy { $0 == 0 })
    }
    XCTAssertEqual(backdrop.shadowOpacity, 0)
    XCTAssertFalse(backdrop.isOpaque)
  }
  @MainActor func testActualMetalPixelsHaveTransparentBordersAndValidPremultipliedColor() throws {
    let view = try XCTUnwrap(WaveRenderer.makeView())
    let renderer = try XCTUnwrap(WaveRenderer(view: view, levelProvider: { 0.6 }))
    var results: [[String: Any]] = []
    for scale in [1, 2] {
      for light in [false, true] {
        for level: Float in [0, 0.5, 1] {
          let width = 640 * scale, height = 168 * scale
          let pixels = try XCTUnwrap(renderer.auditPixels(width: width, height: height,
            scale: Float(scale), light: light, level: level))
          var invalid = 0, invalidPremultiplication = 0, invisibleColor = 0, borderColor = 0
          var clear = 0, colored = 0
          for (index, pixel) in pixels.enumerated() {
            if (0..<4).contains(where: { !pixel[$0].isFinite || pixel[$0] < 0 || pixel[$0] > 1.001 }) { invalid += 1 }
            if (0..<3).contains(where: { pixel[$0] > pixel.w + 0.001 }) { invalidPremultiplication += 1 }
            if pixel.w == 0 {
              clear += 1
              if pixel.x != 0 || pixel.y != 0 || pixel.z != 0 { invisibleColor += 1 }
            } else { colored += 1 }
            let x = index % width, y = index / width
            if x < 2 * scale || x >= width - 2 * scale || y < 2 * scale || y >= height - 2 * scale {
              if pixel != .zero { borderColor += 1 }
            }
          }
          XCTAssertEqual(invalid, 0); XCTAssertEqual(invalidPremultiplication, 0)
          XCTAssertEqual(invisibleColor, 0); XCTAssertEqual(borderColor, 0)
          XCTAssertGreaterThan(clear, pixels.count / 2)
          XCTAssertGreaterThan(colored, 100)
          results.append(["scale": scale, "light": light, "level": level,
            "pixels": pixels.count, "transparent_pixels": clear,
            "invalid_pixels": invalid, "invalid_premultiplication": invalidPremultiplication,
            "zero_alpha_with_color": invisibleColor, "colored_border_pixels": borderColor])
        }
      }
    }
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    try JSONSerialization.data(withJSONObject: ["offscreen_gpu_readback": true,
      "desktop_screenshot": false, "edr_enabled": false, "cases": results], options: [.prettyPrinted, .sortedKeys])
      .write(to: root.appendingPathComponent("outputs/qa/siri-transparent-pixels.json"))
  }

}
