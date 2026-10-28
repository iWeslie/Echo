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
    private var wake: (@Sendable ()->Void)?
    func setWakeHandler(_ handler:(@Sendable ()->Void)?) {
        lock.lock();wake=handler;lock.unlock()
    }
    func setRMS(_ value: Double) {
        lock.lock(); defer { lock.unlock() }
        if window == nil { rms = value }
    }
    func setListening(_ value: Bool) {
        lock.lock()
        listening = value
        if window?.isHeld != true { window = nil; if !value { rms = 0 } }
        let notify=value ? wake : nil
        lock.unlock();notify?()
    }
    func begin(_ session: HeldDictationSession) {
        lock.lock()
        guard session.began >= latestPress else { lock.unlock();return }
        if session.began == latestPress,window === session.window { lock.unlock();return }
        latestPress=session.began;window=session.window;rms=0;listening=true
        let notify=wake
        lock.unlock();notify?()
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

/// Reversible visual envelope, independent of microphone and main-actor work.
/// Release first flattens the spectrum, then fades its original support line.
struct WavePresenceMotion {
    struct Frame: Sendable {
        let amplitude: Float
        let opacity: Float
        var isVisible: Bool { opacity>0 }
    }
    static let entrance=0.22
    static let collapse=0.18
    static let fade=0.18
    static let dismissalDelay=collapse+fade+0.08
    private var held=false
    private var changedAt=0.0
    private var from=Frame(amplitude:0,opacity:0)
    mutating func sample(active:Bool,at time:Double,reduceMotion:Bool=false)->Frame {
        if held != active {
            from=value(at:time,reduceMotion:reduceMotion)
            held=active;changedAt=time
        }
        return value(at:time,reduceMotion:reduceMotion)
    }
    private func value(at time:Double,reduceMotion:Bool)->Frame {
        let elapsed=max(0,time-changedAt)
        func ease(_ value:Double)->Float {
            let t=Float(min(1,max(0,value)))
            return t*t*t*(t*(t*6-15)+10)
        }
        if held {
            let t=ease(elapsed/(reduceMotion ? 0.1 : Self.entrance))
            return Frame(amplitude:from.amplitude+(1-from.amplitude)*t,opacity:from.opacity+(1-from.opacity)*t)
        }
        let collapse=reduceMotion ? 0.06 : Self.collapse
        let fade=reduceMotion ? 0.1 : Self.fade
        return Frame(amplitude:from.amplitude*(1-ease(elapsed/collapse)),
            opacity:from.opacity*(1-ease((elapsed-collapse)/fade)))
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
                displayLink.preferredFrameLatency = 2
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
