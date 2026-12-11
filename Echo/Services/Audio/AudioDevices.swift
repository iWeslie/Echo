import AVFoundation
import AudioToolbox
import CoreAudio
import Foundation

struct AudioDevice: Identifiable {
  let id: String
  let deviceID: AudioDeviceID
  let name: String
  let input: Bool
  let output: Bool
  let bluetooth: Bool
}

enum AudioDevices {
  static func captureFormat(_ input: AVAudioInputNode) throws -> AVAudioFormat {
    let format = input.inputFormat(forBus: 0)
    guard format.sampleRate.isFinite, format.sampleRate > 0, format.channelCount > 0 else {
      throw NSError(domain: "AudioDevice", code: 2,
        userInfo: [NSLocalizedDescriptionKey: String(localized: "没有可用的麦克风")])
    }
    return format
  }
  static func inputSelection() throws -> AudioDeviceID {
    if let uid = UserDefaults.standard.string(forKey: "inputDevice"), !uid.isEmpty {
      guard let device = all().first(where: { $0.id == uid && $0.input }) else {
        throw NSError(domain: "AudioDevice", code: 1,
          userInfo: [NSLocalizedDescriptionKey: String(localized: "所选的麦克风已断开。请在设置里重新选择。")])
      }
      return device.deviceID
    }
    var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice,
      mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var device = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    let status = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &device)
    guard status == noErr, device != 0 else {
      throw NSError(domain: "AudioDevice", code: Int(status),
        userInfo: [NSLocalizedDescriptionKey: String(localized: "没有可用的系统麦克风")])
    }
    return device
  }
  static func all() -> [AudioDevice] {
    var address = AudioObjectPropertyAddress(
      mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal,
      mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard
      AudioObjectGetPropertyDataSize(
        AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size) == noErr
    else { return [] }
    var devices = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard
      AudioObjectGetPropertyData(
        AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &devices) == noErr
    else { return [] }
    func string(_ id: AudioDeviceID, _ selector: AudioObjectPropertySelector) -> String {
      var value: Unmanaged<CFString>?
      var bytes = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
      var property = AudioObjectPropertyAddress(
        mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
      guard AudioObjectGetPropertyData(id, &property, 0, nil, &bytes, &value) == noErr else {
        return ""
      }
      return value?.takeRetainedValue() as String? ?? ""
    }
    func hasStreams(_ id: AudioDeviceID, _ scope: AudioObjectPropertyScope) -> Bool {
      var property = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyStreams, mScope: scope,
        mElement: kAudioObjectPropertyElementMain)
      var bytes: UInt32 = 0
      return AudioObjectGetPropertyDataSize(id, &property, 0, nil, &bytes) == noErr && bytes > 0
    }
    return devices.map { id in
      var transport: UInt32 = 0
      var bytes = UInt32(MemoryLayout<UInt32>.size)
      var property = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyTransportType, mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
      _ = AudioObjectGetPropertyData(id, &property, 0, nil, &bytes, &transport)
      return AudioDevice(
        id: string(id, kAudioDevicePropertyDeviceUID), deviceID: id,
        name: string(id, kAudioObjectPropertyName),
        input: hasStreams(id, kAudioObjectPropertyScopeInput),
        output: hasStreams(id, kAudioObjectPropertyScopeOutput),
        bluetooth: [kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE]
          .contains(transport))
    }.filter { !$0.id.isEmpty }
  }

  static func select(_ node: AVAudioIONode, preference: String) throws {
    // AVAudioEngine owns the aggregate that joins the system input and output.
    // Replacing its HAL device with an input-only physical device invalidates
    // the graph (!dev). Follow the engine's default route unless explicitly
    // configured; the held backend still tracks the resolved input ID and
    // rebuilds its graph when that route changes or capture becomes all zero.
    guard let uid = UserDefaults.standard.string(forKey: preference), !uid.isEmpty else { return }
    guard let device = all().first(where: { $0.id == uid }), let unit = node.audioUnit else {
      throw NSError(
        domain: "AudioDevice", code: 1, userInfo: [NSLocalizedDescriptionKey: String(localized: "所选的音频设备已断开。请在设置里重新选择。")]
      )
    }
    var id = device.deviceID
    let result = AudioUnitSetProperty(
      unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &id,
      UInt32(MemoryLayout<AudioDeviceID>.size))
    guard result == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(result)) }
  }
}

struct AudioInputRoute: Equatable {
  let device: AudioDeviceID
  let sampleRate: Double
  let channels: AVAudioChannelCount
  let commonFormat: AVAudioCommonFormat
  let interleaved: Bool
  init(device: AudioDeviceID, format: AVAudioFormat) {
    self.device = device; sampleRate = format.sampleRate; channels = format.channelCount
    commonFormat = format.commonFormat; interleaved = format.isInterleaved
  }
}
