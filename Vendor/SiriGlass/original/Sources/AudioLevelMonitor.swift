// AudioLevelMonitor.swift — AVAudioEngine 采集麦克风，vDSP 计算 RMS → dBFS → 0...1
import AVFoundation
import Accelerate
import Observation
import os
import QuartzCore

@Observable
final class AudioLevelMonitor {
    enum State: Equatable {
        case idle, running, denied
        case failed(String)
    }

    private(set) var state: State = .idle

    @ObservationIgnored private let engine = AVAudioEngine()
    @ObservationIgnored private let levelLock = OSAllocatedUnfairLock<Float>(initialState: 0)
    @ObservationIgnored private var configObserver: NSObjectProtocol?

    // 动态范围映射：-55 dBFS 视为静音，-12 dBFS 视为满幅（正常说话距离下比较舒服）
    @ObservationIgnored var floorDB: Float = -55
    @ObservationIgnored var ceilDB: Float = -12

    /// 演示模式：SIRIGLASS_DEMO=1 时用合成的「说话」电平代替麦克风，方便调光效
    @ObservationIgnored private let demo = ProcessInfo.processInfo.environment["SIRIGLASS_DEMO"] != nil

    /// 归一化电平 0...1，任何线程可读（渲染线程每帧读一次）
    var level: Float {
        if demo {
            let t = CACurrentMediaTime()
            return Float(max(0, 0.45 + 0.5 * sin(t * 2.1) * sin(t * 0.63 + 1)))
        }
        return levelLock.withLock { $0 }
    }

    func start() {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            startEngine()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async {
                    if granted { self.startEngine() } else { self.state = .denied }
                }
            }
        default:
            state = .denied
        }
    }

    func stop() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        levelLock.withLock { $0 = 0 }
        if state == .running { state = .idle }
    }

    func toggle() {
        if state == .running { stop() } else { start() }
    }

    private func startEngine() {
        guard !engine.isRunning else { return }

        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            state = .failed("没有可用的音频输入设备")
            return
        }

        let lock = levelLock
        let floorDB = self.floorDB
        let range = max(self.ceilDB - floorDB, 1)

        input.removeTap(onBus: 0)
        // 512 帧 @48kHz ≈ 10.7ms 一次回调；系统不一定严格遵守，但会尽量接近
        input.installTap(onBus: 0, bufferSize: 512, format: format) { buffer, _ in
            guard let samples = buffer.floatChannelData?[0] else { return }
            var rms: Float = 0
            vDSP_rmsqv(samples, 1, &rms, vDSP_Length(buffer.frameLength))
            let db = 20 * log10(max(rms, 1e-7))
            let normalized = min(max((db - floorDB) / range, 0), 1)
            lock.withLock { $0 = normalized }
        }

        engine.prepare()
        do {
            try engine.start()
            state = .running
        } catch {
            state = .failed(error.localizedDescription)
            return
        }

        // 插拔耳机 / 切换输入设备时引擎会停，自动重启
        if configObserver == nil {
            configObserver = NotificationCenter.default.addObserver(
                forName: .AVAudioEngineConfigurationChange,
                object: engine,
                queue: .main
            ) { [weak self] _ in
                guard let self, self.state == .running else { return }
                self.engine.inputNode.removeTap(onBus: 0)
                self.engine.stop()
                self.state = .idle
                self.startEngine()
            }
        }
    }
}
