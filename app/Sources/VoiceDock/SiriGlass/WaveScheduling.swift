import Foundation
import QuartzCore

/// Only scalar audio state crosses from capture to rendering. AppKit and the
/// ObservableObject stay on the main actor; audio never waits for drawing.
final class WaveAudioSignal: @unchecked Sendable {
    private let lock = NSLock()
    private var rms = 0.0
    private var listening = false
    private var window: HeldAudioWindow?
    private var latestPress = -Double.infinity
    func setRMS(_ value: Double) {
        lock.lock(); defer { lock.unlock() }
        if window == nil { rms = value }
    }
    func setListening(_ value: Bool) {
        lock.lock(); defer { lock.unlock() }
        listening = value
        if window?.isHeld != true { window = nil; if !value { rms = 0 } }
    }
    func record(_ session: HeldDictationSession, rms: Double) {
        lock.lock(); defer { lock.unlock() }
        guard session.began >= latestPress else { return }
        latestPress = session.began
        window = session.window
        self.rms = rms
    }
    var isActive: Bool {
        lock.lock(); let held = window; let fallback = listening; lock.unlock()
        return held?.isHeld ?? fallback
    }
    var level: Float {
        lock.lock(); let held = window; let fallback = listening; let value = rms; lock.unlock()
        guard held?.isHeld ?? fallback else { return 0 }
        let db = 20 * log10(max(Float(value), 1e-7))
        return min(max((db + 55) / 43, 0), 1)
    }
}

/// One dedicated user-interactive run loop for the Metal display link. It owns
/// link mutations and is stopped when its renderer is released, not per hold.
@available(macOS 15.0, *)
final class WaveDisplayLoop: @unchecked Sendable {
    private var link: CAMetalDisplayLink? // Drawing thread only.
    private weak var delegate: (any CAMetalDisplayLinkDelegate)?
    // The display link does not own the layer through asynchronous teardown.
    private let metalLayer: CAMetalLayer
    private let lock = NSLock()
    private var runLoop: CFRunLoop?
    private var paused = true
    private var stopped = false
    private var started = false
    init(layer: CAMetalLayer, delegate: any CAMetalDisplayLinkDelegate) {
        metalLayer = layer; self.delegate = delegate
    }
    func start() {
        lock.lock()
        guard !started, !stopped else { lock.unlock(); return }
        started = true
        lock.unlock()
        let thread = Thread { [self] in
            autoreleasepool {
                let current = CFRunLoopGetCurrent()!
                var context = CFRunLoopSourceContext()
                let keeper = CFRunLoopSourceCreate(nil, 0, &context)!
                CFRunLoopAddSource(current, keeper, .commonModes)
                let displayLink = CAMetalDisplayLink(metalLayer: metalLayer)
                displayLink.delegate = delegate
                displayLink.isPaused = true
                link = displayLink
                lock.lock(); runLoop = current; let stop = stopped; let pause = paused; lock.unlock()
                if !stop {
                    displayLink.add(to: .current, forMode: .common)
                    displayLink.isPaused = pause
                    while true {
                        lock.lock(); let shouldStop = stopped; lock.unlock()
                        if shouldStop { break }
                        // Framework-created display updates must not collect in
                        // a lifetime-long autorelease pool on this worker.
                        autoreleasepool {
                            CFRunLoopRunInMode(.defaultMode, 1, true)
                        }
                    }
                }
                displayLink.invalidate()
                link = nil
                CFRunLoopRemoveSource(current, keeper, .commonModes)
                lock.lock(); runLoop = nil; lock.unlock()
            }
        }
        thread.name = "VoiceDock Siri drawing"
        thread.qualityOfService = .userInteractive
        thread.start()
    }
    func setPaused(_ value: Bool) {
        lock.lock(); paused = value; let current = runLoop; let stop = stopped; lock.unlock()
        guard let current, !stop else { return }
        CFRunLoopPerformBlock(current, CFRunLoopMode.commonModes.rawValue) { [self] in
            lock.lock(); let value = paused; let stop = stopped; lock.unlock()
            if !stop { link?.isPaused = value }
        }
        CFRunLoopWakeUp(current)
    }
    func stop() {
        lock.lock(); stopped = true; let current = runLoop; lock.unlock()
        guard let current else { return }
        CFRunLoopPerformBlock(current, CFRunLoopMode.commonModes.rawValue) { [self] in
            CFRunLoopStop(current)
        }
        CFRunLoopWakeUp(current)
    }
}
