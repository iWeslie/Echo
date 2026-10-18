import AVFoundation
import AppKit
import ApplicationServices
import Carbon
import SwiftUI

@MainActor final class PermissionsCenter: ObservableObject {
  @Published var microphone = false
  @Published var accessibility = false
  @Published var monitoring = false
  init() { refresh() }
  func refresh() {
    microphone = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    accessibility = AXIsProcessTrusted()
    monitoring = CGPreflightListenEventAccess()
  }
  func requestMic() async {
    _ = await AVCaptureDevice.requestAccess(for: .audio)
    refresh()
  }
  func requestAX() {
    let opts = ["AXTrustedCheckOptionPrompt": true]
    _ = AXIsProcessTrustedWithOptions(opts as CFDictionary)
    refresh()
  }
  func requestMonitoring() {
    _ = CGRequestListenEventAccess()
    refresh()
  }
  func open(_ pane: String) {
    if let url = URL(
      string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)")
    {
      NSWorkspace.shared.open(url)
    }
  }
}

final class AudioConverterBox: @unchecked Sendable {
  let converter: AVAudioConverter
  let format: AVAudioFormat
  let onFrame: @Sendable (Data, Double) -> Void
  var pending = Data()
  init(input: AVAudioFormat, onFrame: @escaping @Sendable (Data, Double) -> Void) throws {
    guard
      let format = AVAudioFormat(
        commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false),
      let converter = AVAudioConverter(from: input, to: format)
    else { throw NSError(domain: "Audio", code: 1) }
    self.converter = converter
    self.format = format
    self.onFrame = onFrame
  }
  func process(_ buffer: AVAudioPCMBuffer) {
    let capacity = AVAudioFrameCount(
      Double(buffer.frameLength) * 16000 / buffer.format.sampleRate + 32)
    guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return }
    var supplied = false
    var error: NSError?
    converter.convert(to: output, error: &error) { _, status in
      if supplied {
        status.pointee = .noDataNow
        return nil
      }
      supplied = true
      status.pointee = .haveData
      return buffer
    }
    guard error == nil, let floats = output.floatChannelData?[0], output.frameLength > 0 else {
      return
    }
    var pcm = [Int16]()
    pcm.reserveCapacity(Int(output.frameLength))
    var energy: Double = 0
    for i in 0..<Int(output.frameLength) {
      let x = floats[i]
      energy += Double(x * x)
      pcm.append(Int16(max(-32767, min(32767, x * 32767))))
    }
    pending.append(pcm.withUnsafeBytes { Data($0) })
    let rms = sqrt(energy / Double(output.frameLength))
    while pending.count >= 640 {
      onFrame(Data(pending.prefix(640)), rms)
      pending.removeFirst(640)
    }
  }
}

@MainActor final class AudioCapture {
  let engine = AVAudioEngine()
  private var box: AudioConverterBox?
  func start(voiceProcessing: Bool = false, onFrame: @escaping @Sendable (Data, Double) -> Void)
    throws
  {
    stop()
    let input = engine.inputNode
    if voiceProcessing { try input.setVoiceProcessingEnabled(true) }
    let format = input.outputFormat(forBus: 0)
    guard format.sampleRate > 0 else {
      throw NSError(domain: "Audio", code: 2, userInfo: [NSLocalizedDescriptionKey: "没有可用的麦克风"])
    }
    let box = try AudioConverterBox(input: format, onFrame: onFrame)
    self.box = box
    input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in box.process(buffer)
    }
    engine.prepare()
    try engine.start()
  }
  func stop() {
    if box != nil { engine.inputNode.removeTap(onBus: 0) }
    engine.stop()
    box = nil
  }
}

@MainActor final class AudioPlayback {
  private let engine = AVAudioEngine()
  private let player = AVAudioPlayerNode()
  private var ready = false
  var volume: Float = 1 { didSet { player.volume = volume } }
  func append(_ data: Data) throws {
    guard
      let format = AVAudioFormat(
        commonFormat: .pcmFormatFloat32, sampleRate: 24000, channels: 1, interleaved: false)
    else { return }
    if !ready {
      engine.attach(player)
      engine.connect(player, to: engine.mainMixerNode, format: format)
      try engine.start()
      player.play()
      ready = true
    }
    let n = data.count / 2
    guard n > 0,
      let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(n)),
      let out = buffer.floatChannelData?[0]
    else { return }
    buffer.frameLength = AVAudioFrameCount(n)
    data.withUnsafeBytes { raw in
      for i in 0..<n {
        out[i] =
          Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: Int16.self)))
          / 32768
      }
    }
    player.scheduleBuffer(buffer)
  }
  func stop() {
    player.stop()
    engine.stop()
    if ready {
      engine.disconnectNodeOutput(player)
      engine.detach(player)
    }
    ready = false
  }
}

@MainActor final class TextInsertion {
  var target: AXUIElement?
  var targetPID: pid_t = 0
  var appName = ""
  var beforeText = ""
  var secure = false
  func lockTarget(readContext: Bool) {
    target = nil
    beforeText = ""
    secure = IsSecureEventInputEnabled()
    let system = AXUIElementCreateSystemWide()
    var ref: CFTypeRef?
    appName = NSWorkspace.shared.frontmostApplication?.localizedName ?? ""
    if AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute as CFString, &ref)
      == .success, let ref
    {
      let element = unsafeBitCast(ref, to: AXUIElement.self)
      target = element
      AXUIElementGetPid(element, &targetPID)
      var role: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXSubroleAttribute as CFString, &role)
      if (role as? String) == "AXSecureTextField" { secure = true }
      if readContext && !secure {
        var value: CFTypeRef?
        AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &value)
        var rangeValue: CFTypeRef?
        AXUIElementCopyAttributeValue(
          element, kAXSelectedTextRangeAttribute as CFString, &rangeValue)
        if let text = value as? String {
          var range = CFRange()
          var location = (text as NSString).length
          if let rangeValue, CFGetTypeID(rangeValue) == AXValueGetTypeID(),
            AXValueGetValue(unsafeBitCast(rangeValue, to: AXValue.self), .cfRange, &range)
          {
            location = range.location
          }
          beforeText = (text as NSString).substring(to: min(location, (text as NSString).length))
          beforeText = String(beforeText.suffix(200))
        }
      }
    }
  }
  @discardableResult func insert(_ text: String) -> String? {
    guard !text.isEmpty else { return nil }
    guard !secure && !IsSecureEventInputEnabled() else { return "安全输入已开启，无法写入密码框" }
    guard let target else {
      copy(text)
      return "没有可编辑焦点，结果已复制"
    }
    var settable: DarwinBoolean = false
    if AXUIElementIsAttributeSettable(target, kAXSelectedTextAttribute as CFString, &settable)
      == .success && settable.boolValue,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, text as CFTypeRef)
        == .success
    {
      return nil
    }
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == targetPID else {
      copy(text)
      return "目标窗口已切换，结果已复制"
    }
    // Conservative terminal/Electron fallback. Restore all pasteboard flavors only if unchanged.
    let pb = NSPasteboard.general
    let snapshot =
      pb.pasteboardItems?.map { item in
        item.types.compactMap { type -> (NSPasteboard.PasteboardType, Data)? in
          guard let data = item.data(forType: type) else { return nil }
          return (type, data)
        }
      } ?? []
    pb.clearContents()
    pb.setString(text, forType: .string)
    pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))
    pb.setData(Data(), forType: NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType"))
    let count = pb.changeCount
    let down = CGEvent(keyboardEventSource: nil, virtualKey: 9, keyDown: true)
    let up = CGEvent(keyboardEventSource: nil, virtualKey: 9, keyDown: false)
    down?.flags = .maskCommand
    up?.flags = .maskCommand
    down?.post(tap: .cghidEventTap)
    up?.post(tap: .cghidEventTap)
    Task {
      try? await Task.sleep(for: .milliseconds(300))
      guard pb.changeCount == count else { return }
      pb.clearContents()
      let items = snapshot.map { values in
        let item = NSPasteboardItem()
        for (type, data) in values { item.setData(data, forType: type) }
        return item
      }
      pb.writeObjects(items)
    }
    return nil
  }
  func copy(_ text: String) {
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(text, forType: .string)
  }
}

@MainActor final class HotkeyService {
  var onDown: (() -> Void)?
  var onUp: (() -> Void)?
  var onCancel: (() -> Void)?
  var keyCode: Int64 = 63
  var toggle = false
  var holdMs = 250
  private var tap: CFMachPort?
  private var source: CFRunLoopSource?
  private var pending: Task<Void, Never>?
  private var active = false
  private var pressed = false
  func start() {
    guard tap == nil, CGPreflightListenEventAccess() else { return }
    let mask = (1 << CGEventType.flagsChanged.rawValue) | (1 << CGEventType.keyDown.rawValue)
    let ref = Unmanaged.passUnretained(self).toOpaque()
    tap = CGEvent.tapCreate(
      tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
      eventsOfInterest: CGEventMask(mask),
      callback: { _, type, event, ref in
        guard let ref else { return Unmanaged.passUnretained(event) }
        let service = Unmanaged<HotkeyService>.fromOpaque(ref).takeUnretainedValue()
        let code = event.getIntegerValueField(.keyboardEventKeycode)
        let flags = event.flags.rawValue
        Task { @MainActor in service.handle(type: type, code: code, flags: flags) }
        return Unmanaged.passUnretained(event)
      }, userInfo: ref)
    if let tap {
      source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
      CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
      CGEvent.tapEnable(tap: tap, enable: true)
    }
  }
  private func handle(type: CGEventType, code: Int64, flags: UInt64) {
    if type == .tapDisabledByTimeout {
      if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
      return
    }
    if type == .keyDown && pressed {
      pending?.cancel()
      pressed = false
      if active {
        active = false
        onCancel?()
      }
      return
    }
    guard type == .flagsChanged, code == keyCode else { return }
    let mask: CGEventFlags =
      keyCode == 63 ? .maskSecondaryFn : keyCode == 61 ? .maskAlternate : .maskCommand
    let down = CGEventFlags(rawValue: flags).contains(mask)
    if down && !pressed {
      pressed = true
      if toggle {
        active.toggle()
        if active { onDown?() } else { onUp?() }
        return
      }
      pending = Task {
        try? await Task.sleep(for: .milliseconds(holdMs))
        guard !Task.isCancelled, pressed else { return }
        active = true
        onDown?()
      }
    } else if !down {
      pressed = false
      pending?.cancel()
      if !toggle && active {
        active = false
        onUp?()
      }
    }
  }
}

@MainActor final class HUDState: ObservableObject {
  @Published var text = "正在聆听"
  @Published var rms: Double = 0
  @Published var error = false
}
struct WaveBars: View {
  var level: Double
  var color: Color = .accentColor
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    HStack(spacing: 3) {
      ForEach(0..<28, id: \.self) { i in
        Capsule().fill(color).frame(
          width: 3,
          height: reduceMotion
            ? 4 + min(24, level * 90)
            : 4 + min(27, level * 130) * abs(sin(Double(i) * 1.23 + level * 17)))
      }
    }.frame(height: 32).animation(reduceMotion ? nil : .easeOut(duration: 0.1), value: level)
  }
}
struct HUDView: View {
  @ObservedObject var state: HUDState
  var body: some View {
    HStack(spacing: 16) {
      WaveBars(level: state.rms, color: state.error ? .red : .primary)
      Text(state.text).font(.system(size: 12, weight: .medium)).lineLimit(1).frame(
        maxWidth: 230, alignment: .leading)
    }.padding(.horizontal, 20).frame(height: 48).background(.ultraThinMaterial, in: Capsule())
      .overlay(Capsule().stroke(.primary.opacity(0.12), lineWidth: 0.5)).padding(4)
  }
}
@MainActor final class HUDController {
  let state = HUDState()
  private var panel: NSPanel?
  func show(_ text: String) {
    state.text = text
    state.error = false
    if panel == nil {
      let p = NSPanel(
        contentRect: NSRect(x: 0, y: 0, width: 390, height: 56),
        styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
      p.isFloatingPanel = true
      p.level = .floating
      p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
      p.backgroundColor = .clear
      p.isOpaque = false
      p.hasShadow = true
      p.ignoresMouseEvents = true
      p.contentView = NSHostingView(rootView: HUDView(state: state))
      panel = p
    }
    if let screen = NSScreen.main {
      let f = screen.visibleFrame
      panel?.setFrameOrigin(NSPoint(x: f.midX - 195, y: f.minY + 28))
    }
    panel?.orderFrontRegardless()
  }
  func hide() { panel?.orderOut(nil) }
  func finish(_ text: String, error: Bool = false) {
    state.text = text
    state.error = error
    Task {
      try? await Task.sleep(for: .seconds(error ? 3 : 0.7))
      self.hide()
    }
  }
}
