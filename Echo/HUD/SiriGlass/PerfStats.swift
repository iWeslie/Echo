// PerfStats.swift — SIRIGLASS_PERF=1 时每 2 秒打印一次帧率 / CPU / GPU / 蒙版耗时，平时完全不参与
import Foundation
import Metal
import os

final class PerfStats: @unchecked Sendable {
    private let lock = NSLock()
    static let enabled = ProcessInfo.processInfo.environment["SIRIGLASS_PERF"] != nil
    static let shared = PerfStats()

    private let gpu = OSAllocatedUnfairLock(initialState: (sum: 0.0, max: 0.0, n: 0))
    private var frames = 0, drops = 0, masks = 0
    private var waitSum = 0.0, levelSum = 0.0, cpuSum = 0.0, cpuMax = 0.0, maskSum = 0.0
    private var windowStart = 0.0
    private var lastFrame: Double?

    /// 每帧结束时调用（主线程）
    func frame(start: Double, end: Double, wait: Double, level: Double, fps: Int, commandBuffer: MTLCommandBuffer) {
        lock.lock(); defer { lock.unlock() }
        let cpu = end - start
        frames += 1; cpuSum += cpu; waitSum += wait; levelSum += level; cpuMax = max(cpuMax, cpu)
        if let lastFrame, start - lastFrame > 1.5 / Double(fps) { drops += 1 }
        lastFrame = start
        commandBuffer.addCompletedHandler { [gpu] cb in
            let t = cb.gpuEndTime - cb.gpuStartTime
            gpu.withLock { $0.sum += t; $0.max = max($0.max, t); $0.n += 1 }
        }
        if windowStart == 0 { windowStart = start }
        if start - windowStart >= 2 { flush(now: start) }
    }

    func mask(_ seconds: Double) { lock.lock(); defer { lock.unlock() }; masks += 1; maskSum += seconds }

    private func flush(now: Double) {
        let span = now - windowStart
        let g = gpu.withLock { v -> (Double, Double, Int) in let r = (v.sum, v.max, v.n); v = (0, 0, 0); return r }
        NSLog("PERF fps %.1f  drops %d  cpu/frame avg %.3fms max %.3fms  gpu/frame avg %.3fms max %.3fms  mask %d× avg %.3fms  drawableWait avg %.3fms  level %.3f",
              Double(frames) / span, drops, cpuSum / Double(max(frames, 1)) * 1000, cpuMax * 1000,
              g.0 / Double(max(g.2, 1)) * 1000, g.1 * 1000, masks, maskSum / Double(max(masks, 1)) * 1000,
              waitSum / Double(max(frames, 1)) * 1000, levelSum / Double(max(frames, 1)))
        frames = 0; drops = 0; waitSum = 0; levelSum = 0; masks = 0; cpuSum = 0; cpuMax = 0; maskSum = 0; windowStart = now
    }
}
