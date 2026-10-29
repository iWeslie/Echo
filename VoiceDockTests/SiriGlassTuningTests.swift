import XCTest
@testable import VoiceDock

final class SiriGlassTuningTests: XCTestCase {
  func testFactoryCurveReproducesOriginalBlurFalloff() {
    let curve = SiriGlassTuning.factory.curve()
    var worst = 0.0
    for i in 0...720 {
      let d = Double(i) / 20
      worst = max(worst, abs(curve.value(at: d / 36) - SiriGlassTuning.originalFalloff(d)))
    }
    XCTAssertLessThan(worst, 2.5 / 255, "Editable default curve must match the approved original falloff")
  }

  func testCurveStaysMonotoneBetweenPointsAndInRange() {
    let points: [SiriGlassTuning.Point] = [.init(x: 0, y: 1), .init(x: 0.1, y: 0.2), .init(x: 0.2, y: 0.9), .init(x: 1, y: 0)]
    let curve = MonotoneCurve(points: points)
    for (a, b) in zip(points, points.dropFirst()) {
      for i in 0...50 {
        let x = a.x + (b.x - a.x) * Double(i) / 50
        let v = curve.value(at: x)
        XCTAssertGreaterThanOrEqual(v, min(a.y, b.y) - 1e-9)
        XCTAssertLessThanOrEqual(v, max(a.y, b.y) + 1e-9, "No overshoot between control points")
      }
    }
  }

  func testNormalizationPinsEndpointsSortsAndClamps() {
    let messy = SiriGlassTuning(points: [.init(x: 0.7, y: 2), .init(x: 0.2, y: -1), .init(x: .nan, y: 0.5)],
                                band: 1000, maxRadius: -3, glowRadius: 4, glowStrength: 9)
    let clean = messy.normalized()
    XCTAssertEqual(clean.points.map(\.x), [0, 1])
    XCTAssertEqual(clean.points.map(\.y), [0, 1])
    XCTAssertEqual(clean.band, SiriGlassTuning.bandRange.upperBound)
    XCTAssertEqual(clean.maxRadius, SiriGlassTuning.maxRadiusRange.lowerBound)
    XCTAssertEqual(clean.glowStrength, SiriGlassTuning.glowStrengthRange.upperBound)
    XCTAssertEqual(SiriGlassTuning.factory.normalized(), .factory)
  }

  func testTuningRoundTripsThroughJSON() throws {
    var tuning = SiriGlassTuning.factory
    tuning.points.insert(.init(x: 0.5, y: 0.3), at: 4)
    tuning.band = 48
    let decoded = try JSONDecoder().decode(SiriGlassTuning.self, from: JSONEncoder().encode(tuning))
    XCTAssertEqual(decoded, tuning)
  }

  func testUnitTestsNeverSeeThisMachinesCommittedTuning() {
    XCTAssertEqual(SiriGlassTuningStore.shared.committed, .factory)
  }
}
