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
    guard let uid = UserDefaults.standard.string(forKey: preference), !uid.isEmpty else { return }
    guard let device = all().first(where: { $0.id == uid }), let unit = node.audioUnit else {
      throw NSError(
        domain: "AudioDevice", code: 1, userInfo: [NSLocalizedDescriptionKey: "所选音频设备已断开，请在设置中重新选择"]
      )
    }
    var id = device.deviceID
    let result = AudioUnitSetProperty(
      unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &id,
      UInt32(MemoryLayout<AudioDeviceID>.size))
    guard result == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(result)) }
  }
}
