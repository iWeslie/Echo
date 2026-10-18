// WaveModel.swift — iOS 9 Siri 曲线的「生成 → 消散 → 重生」状态机
// CPU 每帧只更新 3 条曲线 × ≤5 个子波的参数（几十个 Float），逐像素的计算全部交给 GPU。
import simd

final class WaveModel {
    static let curveCount = 3
    static let maxSubwaves = 5
    /// 每个子波占 2 个 float4：(amp, offset, 1/width, verse) + (phase, 0, 0, 0)
    static let packedCount = curveCount * maxSubwaves * 2

    private static let despawnFactor = 0.02   // 每 60fps 帧的振幅增减量

    private struct Curve {
        var count = 0
        var phases: [Double] = []
        var amplitudes: [Double] = []
        var finalAmplitudes: [Double] = []
        var offsets: [Double] = []
        var speeds: [Double] = []
        var widths: [Double] = []
        var verses: [Double] = []
        var despawnTimeouts: [Double] = []
        var spawnAt: Double = 0

        mutating func respawn(now: Double) {
            spawnAt = now
            count = Int.random(in: 2...WaveModel.maxSubwaves)
            phases          = Array(repeating: 0, count: count)
            amplitudes      = Array(repeating: 0, count: count)
            finalAmplitudes = (0..<count).map { _ in .random(in: 0.3...1) }
            offsets         = (0..<count).map { _ in .random(in: -3...3) }
            speeds          = (0..<count).map { _ in .random(in: 0.5...1) }
            widths          = (0..<count).map { _ in .random(in: 1...3) }
            verses          = (0..<count).map { _ in .random(in: -1...1) }
            despawnTimeouts = (0..<count).map { _ in .random(in: 0.5...2.0) }
        }

        mutating func update(now: Double, frames: Double, speed: Double) {
            let elapsed = now - spawnAt
            for c in 0..<count {
                amplitudes[c] += (elapsed >= despawnTimeouts[c] ? -1 : 1) * WaveModel.despawnFactor * frames
                amplitudes[c] = min(max(amplitudes[c], 0), finalAmplitudes[c])
                phases[c] = (phases[c] + speed * speeds[c] * frames)
                    .truncatingRemainder(dividingBy: .pi * 2)
            }
            if amplitudes.allSatisfy({ $0 <= 0 }) && elapsed > (despawnTimeouts.max() ?? 0) {
                respawn(now: now)
            }
        }
    }

    private var curves: [Curve] = []
    private(set) var packed = [SIMD4<Float>](repeating: .zero, count: WaveModel.packedCount)
    private(set) var counts = SIMD4<Float>(repeating: 0)

    func update(now: Double, frames: Double, speed: Double) {
        if curves.isEmpty {
            curves = (0..<Self.curveCount).map { _ in
                var c = Curve()
                c.respawn(now: now)
                return c
            }
        }
        for i in curves.indices {
            curves[i].update(now: now, frames: frames, speed: speed)
        }
        pack()
    }

    private func pack() {
        for (ci, curve) in curves.enumerated() {
            counts[ci] = Float(curve.count)
            for k in 0..<curve.count {
                let base = (ci * Self.maxSubwaves + k) * 2
                packed[base] = SIMD4(Float(curve.amplitudes[k]),
                                     Float(curve.offsets[k]),
                                     Float(1 / curve.widths[k]),
                                     Float(curve.verses[k]))
                packed[base + 1] = SIMD4(Float(curve.phases[k]), 0, 0, 0)
            }
        }
    }
}
