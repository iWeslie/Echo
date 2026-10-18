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
    let status = AVCaptureDevice.authorizationStatus(for: .audio)
    if status == .denied || status == .restricted {
      open("Microphone")
    } else {
      _ = await AVCaptureDevice.requestAccess(for: .audio)
    }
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
    if !monitoring { open("ListenEvent") }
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

final class AudioRing: @unchecked Sendable {
  private let lock = NSLock()
  private var frames: [(Data, Double)] = []
  private var handler: (@Sendable (Data, Double) -> Void)?
  func feed(_ frame: Data, level: Double) {
    lock.lock()
    defer { lock.unlock() }
    frames.append((frame, level))
    if frames.count > 15 { frames.removeFirst(frames.count - 15) }
    handler?(frame, level)
  }
  func activate(_ callback: @escaping @Sendable (Data, Double) -> Void) {
    lock.lock()
    defer { lock.unlock() }
    for (frame, level) in frames { callback(frame, level) }
    handler = callback
  }
  func park() {
    lock.lock()
    handler = nil
    lock.unlock()
  }
}

@MainActor final class AudioCapture {
  let engine = AVAudioEngine()
  private var box: AudioConverterBox?
  private var ring = AudioRing()
  private var processing = false
  func prepare(voiceProcessing: Bool = false) throws {
    if engine.isRunning && processing == voiceProcessing { return }
    stop()
    ring = AudioRing()
    let input = engine.inputNode
    try AudioDevices.select(input, preference: "inputDevice")
    if input.isVoiceProcessingEnabled != voiceProcessing {
      try input.setVoiceProcessingEnabled(voiceProcessing)
    }
    processing = voiceProcessing
    try AudioDevices.select(engine.outputNode, preference: "outputDevice")
    let format = input.outputFormat(forBus: 0)
    guard format.sampleRate > 0 else {
      throw NSError(domain: "Audio", code: 2, userInfo: [NSLocalizedDescriptionKey: "没有可用的麦克风"])
    }
    let router = ring
    let box = try AudioConverterBox(input: format) { frame, level in
      router.feed(frame, level: level)
    }
    self.box = box
    input.installTap(onBus: 0, bufferSize: 1024, format: format) { @Sendable buffer, _ in
      box.process(buffer)
    }
    engine.prepare()
    try engine.start()
  }
  func start(voiceProcessing: Bool = false, onFrame: @escaping @Sendable (Data, Double) -> Void)
    throws
  {
    try prepare(voiceProcessing: voiceProcessing)
    ring.activate(onFrame)
  }
  func park() { ring.park() }
  func stop() {
    ring.park()
    if box != nil { engine.inputNode.removeTap(onBus: 0) }
    engine.stop()
    box = nil
  }
}

@MainActor final class AudioPlayback {
  private let engine: AVAudioEngine
  private let shared: Bool
  private let player = AVAudioPlayerNode()
  private var ready = false
  private var generation = 0
  private var queued = 0
  private var expectingMore = false
  private var didStart = false
  private var playedSegments = Set<Int>()
  var segment = 0
  var onStart: ((Double) -> Void)?
  var onFinish: ((Double) -> Void)?
  var onSegment: ((Int) -> Void)?
  var volume: Float = 1 { didSet { player.volume = volume } }
  init(engine: AVAudioEngine? = nil) {
    self.shared = engine != nil
    self.engine = engine ?? AVAudioEngine()
  }
  func beginStream() {
    stop()
    expectingMore = true
    didStart = false
    playedSegments = []
  }
  func finishStream() {
    expectingMore = false
    if queued == 0 && didStart { onFinish?(ProcessInfo.processInfo.systemUptime * 1000) }
  }
  func append(_ data: Data) throws {
    guard
      let format = AVAudioFormat(
        commonFormat: .pcmFormatFloat32, sampleRate: 24000, channels: 1, interleaved: false)
    else { return }
    if !ready {
      if !shared { try AudioDevices.select(engine.outputNode, preference: "outputDevice") }
      engine.attach(player)
      engine.connect(player, to: engine.mainMixerNode, format: format)
      if !engine.isRunning { try engine.start() }
      player.play()
      ready = true
    } else if !engine.isRunning {
      try engine.start()
      player.play()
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
    queued += 1
    let version = generation
    let index = segment
    let lengthMs = Double(n) / 24
    player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) {
      @Sendable [weak self] _ in
      let actualEnd = ProcessInfo.processInfo.systemUptime * 1000
      Task { @MainActor in
        guard let self, self.generation == version else { return }
        if !self.didStart {
          self.didStart = true
          self.onStart?(actualEnd - lengthMs)
        }
        if self.playedSegments.insert(index).inserted { self.onSegment?(index) }
        self.queued = max(0, self.queued - 1)
        if self.queued == 0 && !self.expectingMore { self.onFinish?(actualEnd) }
      }
    }
  }
  func stop() {
    generation += 1
    queued = 0
    expectingMore = false
    player.stop()
    if !shared { engine.stop() }
    if ready {
      engine.disconnectNodeOutput(player)
      engine.detach(player)
    }
    ready = false
  }
}

enum VoiceDockInputEvent {
  static let tag: Int64 = 0x564F494345444F43
}

@MainActor final class TextInsertion {
  var target: AXUIElement?
  var targetPID: pid_t = 0
  private(set) var focusStatus = "not_checked"
  var appName = ""
  var windowTitle = ""
  var beforeText = ""
  var secure = false
  var rule = AppRule(id: "", name: "")
  var fallbackText = ""
  var usedFallback = false
  var insertedUTF16 = 0
  var initialRange: CFRange?
  private var revision: TrackedTextRevision?
  private(set) var liveRevisionChosen = false
  private var liveRevisionWritten = false
  private var originalSelection = ""
  private(set) var liveRevisionStatus = "not_attempted"
  private func blocked(_ reason: String) -> LiveRevisionResult {
    liveRevisionStatus = reason
    return .blocked
  }
  enum LiveRevisionResult { case unsupported, updated, blocked }
  func reviseLive(_ text: String) -> LiveRevisionResult {
    guard let target, let revision, ["auto", "ax"].contains(rule.method), !usedFallback else {
      return liveRevisionChosen ? .blocked : .unsupported
    }
    var selectionSettable: DarwinBoolean = false
    var textSettable: DarwinBoolean = false
    guard
      AXUIElementIsAttributeSettable(
        target, kAXSelectedTextRangeAttribute as CFString, &selectionSettable) == .success,
      AXUIElementIsAttributeSettable(target, kAXSelectedTextAttribute as CFString, &textSettable)
        == .success,
      selectionSettable.boolValue, textSettable.boolValue
    else { return liveRevisionChosen ? .blocked : .unsupported }
    liveRevisionChosen = true
    guard !secure, !IsSecureEventInputEnabled(),
      NSWorkspace.shared.frontmostApplication?.processIdentifier == targetPID
    else { return blocked("focus_changed") }
    var focused: CFTypeRef?
    var selected: CFTypeRef?
    let application = AXUIElementCreateApplication(targetPID)
    guard
      AXUIElementCopyAttributeValue(application, kAXFocusedUIElementAttribute as CFString, &focused)
        == .success,
      let focused, CFEqual(focused, target),
      AXUIElementCopyAttributeValue(target, kAXSelectedTextRangeAttribute as CFString, &selected)
        == .success,
      let selected, CFGetTypeID(selected) == AXValueGetTypeID()
    else { return blocked("focus_or_selection_unavailable") }
    var selection = CFRange()
    guard AXValueGetValue(unsafeBitCast(selected, to: AXValue.self), .cfRange, &selection) else {
      return blocked("selection_unavailable")
    }
    let expectedSelection =
      liveRevisionWritten
      ? NSRange(location: revision.range.location + revision.range.length, length: 0)
      : revision.range
    guard selection.location == expectedSelection.location,
      selection.length == expectedSelection.length
    else { return blocked("selection_changed") }
    var current: CFTypeRef?
    guard
      AXUIElementCopyAttributeValue(target, kAXValueAttribute as CFString, &current) == .success,
      let current = current as? String,
      let mutation = revision.mutation(currentValue: current, replacement: text)
    else { return blocked("target_value_changed") }
    var range = CFRange(location: mutation.range.location, length: mutation.range.length)
    guard let value = AXValueCreate(.cfRange, &range),
      AXUIElementSetAttributeValue(target, kAXSelectedTextRangeAttribute as CFString, value)
        == .success,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, text as CFTypeRef)
        == .success
    else { return blocked("ax_write_failed") }
    self.revision?.accept(mutation)
    liveRevisionWritten = true
    insertedUTF16 = text.utf16.count
    var caret = CFRange(location: mutation.range.location + insertedUTF16, length: 0)
    if let value = AXValueCreate(.cfRange, &caret) {
      AXUIElementSetAttributeValue(target, kAXSelectedTextRangeAttribute as CFString, value)
    }
    liveRevisionStatus = "ax_write_sent"
    return .updated
  }
  func cancelLiveRevision() {
    if liveRevisionWritten { _ = reviseLive(originalSelection) }
  }
  func lockTarget(readContext: Bool) {
    target = nil
    beforeText = ""
    windowTitle = ""
    fallbackText = ""
    usedFallback = false
    insertedUTF16 = 0
    initialRange = nil
    revision = nil
    liveRevisionChosen = false
    liveRevisionWritten = false
    originalSelection = ""
    liveRevisionStatus = "not_attempted"
    rule = AppRules.rule(NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "")
    secure = IsSecureEventInputEnabled()
    let front = NSWorkspace.shared.frontmostApplication
    targetPID = front?.processIdentifier ?? 0
    appName = front?.localizedName ?? ""
    let application = AXUIElementCreateApplication(targetPID)
    var ref: CFTypeRef?
    // Query the foreground application's own focus, rather than the system-wide
    // focus, which can point at a menu or another overlay during a global hotkey.
    let focusResult = AXUIElementCopyAttributeValue(
      application, kAXFocusedUIElementAttribute as CFString, &ref)
    focusStatus = secure ? "secure_input" : "focus_query_\(focusResult.rawValue)"
    if focusResult == .success, let ref
    {
      let element = unsafeBitCast(ref, to: AXUIElement.self)
      target = element
      // A web editor's AX element can belong to a renderer helper process.
      // Keep the foreground host PID for focus checks and application queries.
      var elementPID: pid_t = 0
      AXUIElementGetPid(element, &elementPID)
      var selected: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &selected)
      if let selected, CFGetTypeID(selected) == AXValueGetTypeID() {
        var range = CFRange()
        if AXValueGetValue(unsafeBitCast(selected, to: AXValue.self), .cfRange, &range) {
          initialRange = range
        }
      }
      var elementRole: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXRoleAttribute as CFString, &elementRole)
      if !["AXTextField", "AXTextArea", "AXComboBox"].contains(elementRole as? String ?? "")
        && initialRange == nil
      {
        target = nil
        focusStatus = "non_editable_\(elementRole as? String ?? "unknown")"
      } else {
        focusStatus = elementPID == targetPID ? "editable" : "editable_remote_renderer"
      }
      var role: CFTypeRef?
      AXUIElementCopyAttributeValue(element, kAXSubroleAttribute as CFString, &role)
      if (role as? String) == "AXSecureTextField" { secure = true }
      if secure { focusStatus = "secure_input" }
      if !secure, let range = initialRange {
        var value: CFTypeRef?
        if AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &value)
          == .success,
          let value = value as? String
        {
          revision = TrackedTextRevision(
            value: value, range: NSRange(location: range.location, length: range.length))
          if let selection = Range(
            NSRange(location: range.location, length: range.length), in: value)
          {
            originalSelection = String(value[selection])
          }
        }
      }
      if readContext && rule.readContext && !secure {
        let app = AXUIElementCreateApplication(targetPID)
        var window: CFTypeRef?
        if AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute as CFString, &window)
          == .success, let window
        {
          var title: CFTypeRef?
          AXUIElementCopyAttributeValue(
            unsafeBitCast(window, to: AXUIElement.self), kAXTitleAttribute as CFString, &title)
          windowTitle = title as? String ?? ""
        }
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
            initialRange = range
          }
          beforeText = (text as NSString).substring(to: min(location, (text as NSString).length))
          beforeText = String(beforeText.suffix(200))
        }
      }
    }
  }
  @discardableResult func insert(_ text: String) -> String? {
    guard !text.isEmpty else { return nil }
    guard rule.enabled else { return "此应用已关闭听写" }
    fallbackText += text
    guard !secure && !IsSecureEventInputEnabled() else { return "安全输入已开启，无法写入密码框" }
    guard let target else {
      usedFallback = true
      copy(fallbackText)
      return "没有可编辑焦点，结果已复制"
    }
    var settable: DarwinBoolean = false
    if ["auto", "ax"].contains(rule.method),
      AXUIElementIsAttributeSettable(target, kAXSelectedTextAttribute as CFString, &settable)
        == .success && settable.boolValue,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, text as CFTypeRef)
        == .success
    {
      insertedUTF16 += text.utf16.count
      return nil
    }
    guard NSWorkspace.shared.frontmostApplication?.processIdentifier == targetPID else {
      usedFallback = true
      copy(fallbackText)
      return "目标窗口已切换，结果已复制"
    }
    if ["auto", "unicode"].contains(rule.method), typeUnicode(text) {
      insertedUTF16 += text.utf16.count
      return nil
    }
    if rule.method == "ax" || rule.method == "unicode" {
      usedFallback = true
      copy(fallbackText)
      return "所选写入方式不可用，结果已复制"
    }
    insertedUTF16 += text.utf16.count
    // Restore all pasteboard flavors only if unchanged.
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
    down?.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
    up?.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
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
  func caretRect() -> CGRect? {
    guard let target, let initialRange, !secure else { return nil }
    var range = initialRange
    guard let value = AXValueCreate(.cfRange, &range) else { return nil }
    var bounds: CFTypeRef?
    guard
      AXUIElementCopyParameterizedAttributeValue(
        target, kAXBoundsForRangeParameterizedAttribute as CFString, value, &bounds) == .success,
      let bounds, CFGetTypeID(bounds) == AXValueGetTypeID()
    else { return nil }
    var rect = CGRect.zero
    guard AXValueGetValue(unsafeBitCast(bounds, to: AXValue.self), .cgRect, &rect) else {
      return nil
    }
    rect.origin.y = (NSScreen.screens.first?.frame.maxY ?? 0) - rect.maxY
    return rect
  }
  private func typeUnicode(_ text: String) -> Bool {
    guard let source = CGEventSource(stateID: .hidSystemState) else { return false }
    let previous = TISCopyCurrentKeyboardInputSource().takeRetainedValue()
    let filter = [kTISPropertyInputSourceIsASCIICapable as String: true] as CFDictionary
    if let list = TISCreateInputSourceList(filter, false)?.takeRetainedValue() as? [TISInputSource],
      let ascii = list.first
    {
      guard TISSelectInputSource(ascii) == noErr else { return false }
    } else {
      return false
    }
    defer { TISSelectInputSource(previous) }
    let units = Array(text.utf16)
    var offset = 0
    while offset < units.count {
      var end = min(offset + 20, units.count)
      if end < units.count && (0xD800...0xDBFF).contains(units[end - 1]) { end -= 1 }
      let chunk = Array(units[offset..<end])
      guard let down = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: true),
        let up = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: false)
      else { return false }
      chunk.withUnsafeBufferPointer { buffer in
        down.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: buffer.baseAddress!)
        up.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: buffer.baseAddress!)
      }
      // Physical Fn/modifier state must not turn dictated text into shortcuts.
      down.flags = []
      up.flags = []
      down.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
      up.setIntegerValueField(.eventSourceUserData, value: VoiceDockInputEvent.tag)
      down.post(tap: .cghidEventTap)
      up.post(tap: .cghidEventTap)
      offset = end
    }
    return true
  }
  func replaceInserted(with final: String) -> Bool {
    guard let target, let original = initialRange, insertedUTF16 > 0, !secure else {
      copy(final)
      return false
    }
    var range = CFRange(location: original.location, length: insertedUTF16)
    guard let value = AXValueCreate(.cfRange, &range),
      AXUIElementSetAttributeValue(target, kAXSelectedTextRangeAttribute as CFString, value)
        == .success,
      AXUIElementSetAttributeValue(target, kAXSelectedTextAttribute as CFString, final as CFTypeRef)
        == .success
    else {
      copy(final)
      return false
    }
    insertedUTF16 = final.utf16.count
    return true
  }
  func copy(_ text: String) {
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(text, forType: .string)
  }
}

@MainActor final class HotkeyService: ObservableObject {
  @Published private(set) var status = "尚未启动"
  @Published private(set) var lastTrigger: Date?
  var onPress: (() -> Void)?
  var onDown: (() -> Void)?
  var onUp: (() -> Void)?
  var onCancel: (() -> Void)?
  var keyCode: Int64 = 63
  var custom = false
  var customCode: Int64 = 49
  var customFlags: UInt64 = CGEventFlags.maskControl.union(.maskAlternate).rawValue
  var toggle = false
  var holdMs = 250
  private var tap: CFMachPort?
  private var source: CFRunLoopSource?
  private var pending: Task<Void, Never>?
  private var active = false
  private var pressed = false
  func start() {
    guard CGPreflightListenEventAccess() else {
      status = "输入监控权限未生效"
      return
    }
    if let tap {
      if !CGEvent.tapIsEnabled(tap: tap) { CGEvent.tapEnable(tap: tap, enable: true) }
      status = CGEvent.tapIsEnabled(tap: tap) ? "监听已启动" : "监听恢复失败，请重启应用"
      return
    }
    let mask =
      (1 << CGEventType.flagsChanged.rawValue) | (1 << CGEventType.keyDown.rawValue)
      | (1 << CGEventType.keyUp.rawValue)
    let ref = Unmanaged.passUnretained(self).toOpaque()
    tap = CGEvent.tapCreate(
      tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
      eventsOfInterest: CGEventMask(mask),
      callback: { _, type, event, ref in
        guard let ref else { return Unmanaged.passUnretained(event) }
        let service = Unmanaged<HotkeyService>.fromOpaque(ref).takeUnretainedValue()
        let code = event.getIntegerValueField(.keyboardEventKeycode)
        let flags = event.flags.rawValue
        let sourceTag = event.getIntegerValueField(.eventSourceUserData)
        Task { @MainActor in service.handle(type: type, code: code, flags: flags, sourceTag: sourceTag) }
        return Unmanaged.passUnretained(event)
      }, userInfo: ref)
    if let tap {
      source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
      CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
      CGEvent.tapEnable(tap: tap, enable: true)
      status = "监听已启动"
    } else {
      status = "监听创建失败，请核对当前安装版权限"
    }
  }
  func handle(type: CGEventType, code: Int64, flags: UInt64, sourceTag: Int64 = 0) {
    guard sourceTag != VoiceDockInputEvent.tag else { return }
    if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
      if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
      return
    }
    if custom {
      let modifiers = CGEventFlags(rawValue: flags).intersection([
        .maskCommand, .maskControl, .maskAlternate, .maskShift,
      ]).rawValue
      if type == .keyDown && code == customCode && modifiers == customFlags && !pressed {
        pressed = true
        lastTrigger = Date()
        onPress?()
        if toggle {
          active.toggle()
          if active { onDown?() } else { onUp?() }
        } else {
          active = true
          onDown?()
        }
      } else if type == .keyUp && code == customCode {
        pressed = false
        if !toggle && active {
          active = false
          onUp?()
        }
      }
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
      lastTrigger = Date()
      onPress?()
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
      let wasPressed = pressed
      pressed = false
      pending?.cancel()
      if !toggle && active {
        active = false
        onUp?()
      } else if !toggle && wasPressed {
        onCancel?()
      }
    }
  }
}

@MainActor final class HUDState: ObservableObject {
  @Published var text = "正在聆听"
  @Published var hypothesis: DictationHypothesis?
  @Published var rms: Double = 0
  @Published var listening = false
  @Published var error = false
  @Published var actionTitle: String?
  var action: (() -> Void)?
}
struct WaveBars: View {
  var level: Double
  var color: Color = .accentColor
  var count = 28
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    HStack(spacing: 3) {
      ForEach(0..<count, id: \.self) { i in
        Capsule().fill(color).frame(
          width: 3,
          height: reduceMotion
            ? 4 + min(24, level * 90)
            : 4 + min(27, level * 130) * abs(sin(Double(i) * 1.23 + level * 17)))
      }
    }.frame(height: 32).animation(reduceMotion ? nil : .easeOut(duration: 0.1), value: level)
  }
}
/// Compact, transparent classic Siri-style light: luminous overlapping petals, no container.
struct ListeningLight: View {
  var level: Double
  var active: Bool
  var failed: Bool
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  var body: some View {
    TimelineView(.animation(minimumInterval: 1.0 / 30, paused: reduceMotion || !active)) { clock in
      Canvas { context, size in
        let energy = active ? min(1, max(0, level * 8)) : 0
        let time = reduceMotion || !active ? 0 : clock.date.timeIntervalSinceReferenceDate
        let center = CGPoint(x: size.width / 2, y: size.height / 2)
        let radius = min(size.width, size.height) * (0.30 + energy * 0.025)
        let bounds = CGRect(x: center.x - radius, y: center.y - radius,
                            width: radius * 2, height: radius * 2)
        let sphere = Path(ellipseIn: bounds)
        var halo = context
        halo.addFilter(.blur(radius: 5))
        halo.opacity = 0.45
        halo.stroke(sphere, with: .linearGradient(
          Gradient(colors: [.purple, .blue.opacity(0.2), .cyan, .white.opacity(0.5)]),
          startPoint: CGPoint(x: bounds.minX, y: bounds.minY),
          endPoint: CGPoint(x: bounds.maxX, y: bounds.maxY)), lineWidth: 2)
        context.fill(sphere, with: .radialGradient(
          Gradient(stops: [.init(color: Color(red: 0.19, green: 0.13, blue: 0.29), location: 0),
                           .init(color: Color(red: 0.025, green: 0.04, blue: 0.10), location: 0.65),
                           .init(color: .black.opacity(0.95), location: 1)]),
          center: CGPoint(x: center.x - radius * 0.22, y: center.y - radius * 0.34),
          startRadius: 0, endRadius: radius * 1.4))
        var surfaces = context
        surfaces.clip(to: sphere)
        surfaces.blendMode = .screen
        let colors: [Color] = failed ? [.red, .orange, .pink] : [.cyan, .pink, .green]
        for i in 0..<3 {
          let angle = Double(i) * 2.08 + time * 0.22
          let stretch = 0.82 + sin(time * 0.8 + Double(i)) * 0.1 + energy * 0.08
          var petal = Path()
          petal.move(to: CGPoint(x: -0.68, y: -0.69))
          petal.addCurve(to: CGPoint(x: 0.74, y: -0.15),
                         control1: CGPoint(x: -0.13, y: -0.17), control2: CGPoint(x: 0.80, y: -0.86))
          petal.addCurve(to: CGPoint(x: 0.10, y: 0.86),
                         control1: CGPoint(x: 0.96, y: 0.66), control2: CGPoint(x: 0.08, y: 0.42))
          petal.addCurve(to: CGPoint(x: -0.68, y: -0.69),
                         control1: CGPoint(x: -0.08, y: 0.04), control2: CGPoint(x: -0.42, y: -0.22))
          petal.closeSubpath()
          let transform = CGAffineTransform(scaleX: radius, y: radius * stretch)
            .concatenating(CGAffineTransform(rotationAngle: angle))
            .concatenating(CGAffineTransform(translationX: center.x, y: center.y))
          petal = petal.applying(transform)
          surfaces.opacity = 0.9
          surfaces.fill(petal, with: .radialGradient(
            Gradient(stops: [.init(color: .white, location: 0),
                             .init(color: colors[i].opacity(0.95), location: 0.33),
                             .init(color: colors[i].opacity(0.48), location: 0.75),
                             .init(color: colors[i].opacity(0.08), location: 1)]),
            center: CGPoint(x: center.x - radius * 0.06, y: center.y - radius * 0.12),
            startRadius: 0, endRadius: radius))
          surfaces.opacity = 0.6
          surfaces.stroke(petal, with: .linearGradient(
            Gradient(colors: [.white.opacity(0.8), colors[i].opacity(0.5), .clear]),
            startPoint: CGPoint(x: center.x - radius * 0.4, y: center.y - radius * 0.5),
            endPoint: CGPoint(x: center.x + radius, y: center.y + radius)), lineWidth: 0.45)
        }
        var core = context
        core.addFilter(.blur(radius: 3))
        core.fill(Path(ellipseIn: CGRect(x: center.x - radius * 0.29, y: center.y - radius * 0.28,
                                        width: radius * 0.5, height: radius * 0.42)),
                  with: .color(.white.opacity(0.85)))
        context.stroke(sphere, with: .linearGradient(
          Gradient(colors: [.purple.opacity(0.5), .clear, .cyan.opacity(0.65)]),
          startPoint: bounds.origin, endPoint: CGPoint(x: bounds.maxX, y: bounds.maxY)), lineWidth: 0.5)
      }
    }.frame(width: 80, height: 80).accessibilityHidden(true)
  }
}
struct HUDView: View {
  @ObservedObject var state: HUDState
  var body: some View {
    ListeningLight(level: state.rms, active: state.listening, failed: state.error)
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(state.error ? state.text : "正在聆听")
  }
}
@MainActor final class HUDController {
  let state = HUDState()
  private var panel: NSPanel?
  private(set) var isPresented = false
  var anchor: CGRect?
  private var dismissal: Task<Void, Never>?
  func show(_ text: String) {
    dismissal?.cancel()
    state.text = text
    state.listening = false
    state.rms = 0
    state.hypothesis = nil
    state.error = false
    state.actionTitle = nil
    state.action = nil
    panel?.ignoresMouseEvents = true
    if panel == nil {
      let p = NSPanel(
        contentRect: NSRect(x: 0, y: 0, width: 80, height: 80),
        styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
      p.isFloatingPanel = true
      p.level = .floating
      p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
      p.backgroundColor = .clear
      p.isOpaque = false
      p.hasShadow = false
      p.ignoresMouseEvents = true
      p.contentView = NSHostingView(rootView: HUDView(state: state))
      panel = p
    }
    if UserDefaults.standard.string(forKey: "hudPosition") == "caret", let anchor {
      let screen = NSScreen.screens.first(where: { $0.frame.intersects(anchor) }) ?? NSScreen.main
      let f = screen?.visibleFrame ?? .zero
      panel?.setFrameOrigin(
        NSPoint(
          x: min(max(anchor.minX, f.minX), f.maxX - 80),
          y: min(max(anchor.minY - 88, f.minY), f.maxY - 80)))
    } else if let screen = NSScreen.main {
      let f = screen.visibleFrame
      panel?.setFrameOrigin(NSPoint(x: f.midX - 40, y: f.minY + 28))
    }
    isPresented = true
    panel?.orderFrontRegardless()
  }
  func hide() {
    isPresented = false
    state.listening = false
    state.rms = 0
    dismissal?.cancel()
    panel?.orderOut(nil)
  }
  func offer(_ text: String, button: String, action: @escaping () -> Void) {
    guard isPresented else { return }
    show(text)
    state.actionTitle = button
    state.action = { [weak self] in
      action()
      self?.hide()
    }
    panel?.ignoresMouseEvents = false
    dismissal = Task {
      try? await Task.sleep(for: .seconds(12))
      guard !Task.isCancelled else { return }
      self.hide()
    }
  }
  func finish(_ text: String, error: Bool = false) {
    state.listening = false
    state.rms = 0
    state.hypothesis = nil
    state.text = text
    state.error = error
    dismissal?.cancel()
    dismissal = Task {
      try? await Task.sleep(for: .seconds(error ? 3 : 0.3))
      guard !Task.isCancelled else { return }
      self.hide()
    }
  }
}
