// Native port of halildurmus/siri_wave's iOS 9 painter, revision
// 012a6935bc1a115e4e92133be4e10048d90c3dcc.
// Copyright (c) 2023, Halil Durmus. BSD-3-Clause.
// Full license: assets/ThirdPartyNotices/siri_wave.txt (also bundled in the app).
import Foundation
import AppKit
import SwiftUI

/// Upstream attenuation, positive/negative filled curves, spawn ranges and additive colors.
final class SiriWaveIOS9Simulation: @unchecked Sendable {
  struct Curve: Sendable {
    var amplitude = 0.0
    var phase = 0.0
    var timeout = Double.random(in: 0.5...2)
    var offset = Double.random(in: -3...3)
    var speed = Double.random(in: 0.5...1)
    var finalAmplitude = Double.random(in: 0.3...1)
    var width = Double.random(in: 1...3)
    var verse = Double.random(in: -1...1)
  }
  struct Wave: Sendable {
    var curves: [Curve] = []
    var spawned = 0.0
    var previousMax = 0.0
  }
  private let lock = NSLock()
  private var waves = [Wave(), Wave(), Wave()]
  private var previousTime: Double?
  private var smoothedAmplitude = 0.0
  static func attenuation(_ x: Double) -> Double { pow(4 / (4 + x * x), 4) }
  static func relativeHeight(_ x: Double, curves: [Curve]) -> Double {
    guard curves.count > 1 else { return 0 }
    var height = 0.0
    for (i, curve) in curves.enumerated() {
      let offset = 4 * (-1 + Double(i) / Double(curves.count - 1) * 2) + curve.offset
      let position = x / curve.width - offset
      height += abs(curve.amplitude * sin(curve.verse * position - curve.phase) * attenuation(position))
    }
    return height / Double(curves.count)
  }
  func paths(time: Double, amplitude: Double, size: CGSize, moving: Bool) -> [[CGPoint]] {
    lock.lock()
    defer { lock.unlock() }
    let frames = min(3, max(0.1, (time - (previousTime ?? time - 1.0 / 60)) * 60))
    previousTime = time
    smoothedAmplitude += (amplitude - smoothedAmplitude) * min(1, 0.1 * frames)
    var paths: [[CGPoint]] = []
    for index in waves.indices {
      if waves[index].curves.isEmpty {
        waves[index].spawned = time
        waves[index].curves = (0..<Int.random(in: 2..<5)).map { _ in Curve() }
      }
      for i in waves[index].curves.indices {
        let expired = time >= waves[index].spawned + waves[index].curves[i].timeout
        let delta = 0.02 * frames * (expired ? -1.0 : 1.0)
        waves[index].curves[i].amplitude = min(waves[index].curves[i].finalAmplitude,
          max(0, waves[index].curves[i].amplitude + delta))
        if moving {
          waves[index].curves[i].phase = (waves[index].curves[i].phase
            + 0.2 * waves[index].curves[i].speed * frames).truncatingRemainder(dividingBy: 2 * .pi)
        }
      }
      var top: [CGPoint] = []
      var maxY = 0.0
      for sample in 0...500 {
        let x = -25 + Double(sample) * 0.1
        let y = 0.8 * size.height / 2 * smoothedAmplitude
          * Self.relativeHeight(x, curves: waves[index].curves) * Self.attenuation(x / 25 * 2)
        top.append(CGPoint(x: size.width * ((x + 25) / 50), y: size.height / 2 - y))
        maxY = max(maxY, y)
      }
      paths.append(top)
      if maxY < 2 * size.height / 200 && waves[index].previousMax >= maxY { waves[index].curves = [] }
      waves[index].previousMax = maxY
    }
    return paths
  }
}

enum DictationHUDMetrics {
  static let width: CGFloat = 640
  static let height: CGFloat = 168
  static let waveWidth: CGFloat = 640
  static let waveHeight: CGFloat = 168
}

/// A native behind-window material with feathered edges, rather than a glass box.
struct DictationBackdrop: NSViewRepresentable {
  func makeNSView(context: Context) -> NSVisualEffectView {
    let view = NSVisualEffectView()
    view.material = .hudWindow
    view.blendingMode = .behindWindow
    view.state = .active
    view.isEmphasized = false
    let size = NSSize(width: DictationHUDMetrics.width, height: DictationHUDMetrics.height)
    view.maskImage = NSImage(size: size, flipped: false) { rect in
      guard let cg = NSGraphicsContext.current?.cgContext,
        let gradient = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
          colors: [NSColor.white.withAlphaComponent(0.85).cgColor,
                   NSColor.white.withAlphaComponent(0.65).cgColor,
                   NSColor.white.withAlphaComponent(0).cgColor] as CFArray,
          locations: [0, 0.38, 1]) else { return false }
      cg.saveGState()
      cg.translateBy(x: rect.midX, y: rect.midY)
      cg.scaleBy(x: rect.width / 2, y: rect.height / 2)
      cg.drawRadialGradient(gradient, startCenter: .zero, startRadius: 0,
        endCenter: .zero, endRadius: 1, options: [])
      cg.restoreGState()
      return true
    }
    return view
  }
  func updateNSView(_ view: NSVisualEffectView, context: Context) {}
}

struct SiriWaveIOS9: View {
  var level: Double
  var active: Bool
  var failed: Bool
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  @State private var simulation = SiriWaveIOS9Simulation()
  var body: some View {
    TimelineView(.animation(minimumInterval: 1.0 / 60, paused: reduceMotion || !active)) { clock in
      Canvas { context, size in
        let amplitude = active ? min(1, max(0.18, level * 24)) : 0.12
        let paths = simulation.paths(time: clock.date.timeIntervalSinceReferenceDate,
          amplitude: amplitude, size: size, moving: active && !reduceMotion)
        let colors: [Color] = failed ? [.red, .orange, .red]
          : [Color(red: 173 / 255, green: 57 / 255, blue: 76 / 255),
             Color(red: 48 / 255, green: 220 / 255, blue: 155 / 255),
             Color(red: 15 / 255, green: 82 / 255, blue: 169 / 255)]
        context.fill(Path(CGRect(x: 0, y: size.height / 2, width: size.width, height: 0.5)),
          with: .linearGradient(Gradient(stops: [.init(color: .clear, location: 0),
            .init(color: .white.opacity(0.45), location: 0.1),
            .init(color: .white.opacity(0.45), location: 0.8), .init(color: .clear, location: 1)]),
            startPoint: .zero, endPoint: CGPoint(x: size.width, y: 0)))
        context.drawLayer { layer in
          layer.blendMode = .plusLighter
          for (index, points) in paths.enumerated() {
            for sign in [1.0, -1.0] {
              var path = Path()
              path.move(to: CGPoint(x: 0, y: size.height / 2))
              for point in points {
                path.addLine(to: CGPoint(x: point.x, y: size.height / 2 + sign * (point.y - size.height / 2)))
              }
              path.closeSubpath()
              layer.fill(path, with: .color(colors[index]))
            }
          }
        }
      }
    }.frame(width: DictationHUDMetrics.waveWidth, height: DictationHUDMetrics.waveHeight).accessibilityHidden(true)
  }
}
