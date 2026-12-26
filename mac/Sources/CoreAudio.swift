import AppKit
import CoreAudio

/// Thin helpers around Core Audio's C property interface.
enum CA {
    static let system = AudioObjectID(kAudioObjectSystemObject)
    static let global = kAudioObjectPropertyScopeGlobal
    static let input = kAudioObjectPropertyScopeInput
    static let output = kAudioObjectPropertyScopeOutput

    private static func address(_ selector: AudioObjectPropertySelector,
                                _ scope: AudioObjectPropertyScope) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    static func ids(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
                    _ scope: AudioObjectPropertyScope = global) -> [AudioObjectID] {
        var addr = address(selector, scope)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &addr, 0, nil, &size) == noErr, size > 0 else { return [] }
        var found = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(object, &addr, 0, nil, &size, &found) == noErr else { return [] }
        return Array(found.prefix(Int(size) / MemoryLayout<AudioObjectID>.size))
    }

    static func number(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
                       _ scope: AudioObjectPropertyScope = global) -> UInt32? {
        ids(object, selector, scope).first
    }

    static func string(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
        var addr = address(selector, global)
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        var value: Unmanaged<CFString>?
        guard AudioObjectGetPropertyData(object, &addr, 0, nil, &size, &value) == noErr else { return nil }
        return value?.takeRetainedValue() as String?
    }

    static func sampleRate(_ device: AudioObjectID) -> Double {
        var addr = address(kAudioDevicePropertyNominalSampleRate, global)
        var size = UInt32(MemoryLayout<Float64>.size)
        var rate: Float64 = 0
        AudioObjectGetPropertyData(device, &addr, 0, nil, &size, &rate)
        return rate
    }

    static func streams(_ device: AudioObjectID, _ scope: AudioObjectPropertyScope) -> Int {
        ids(device, kAudioDevicePropertyStreams, scope).count
    }
}

struct Microphone: Equatable {
    let id: AudioObjectID
    let uid: String
    let name: String
}

enum Devices {
    /// The virtual microphone that calls listen to. Whatever is played into it comes out of its input.
    static let callMicUID = "BlackHole2ch_UID"
    static let aggregateUID = "at.jonastuechler.Speak.bridge"

    static func callMic() -> AudioObjectID? { all().first { $0.uid == callMicUID }?.id }

    private static func all() -> [Microphone] {
        CA.ids(CA.system, kAudioHardwarePropertyDevices).compactMap { id in
            guard let uid = CA.string(id, kAudioDevicePropertyDeviceUID) else { return nil }
            return Microphone(id: id, uid: uid, name: CA.string(id, kAudioObjectPropertyName) ?? uid)
        }
    }

    /// Real microphones: no loopback devices, not our own bridge.
    static func microphones() -> [Microphone] {
        all().filter {
            CA.streams($0.id, CA.input) > 0 && !$0.uid.hasPrefix("BlackHole") && !$0.uid.hasPrefix(aggregateUID)
        }
    }

    /// The chosen microphone, else the system default, else the built-in one. The default can be the call
    /// microphone itself, which would feed the bridge its own output.
    static func microphone() -> Microphone? {
        let usable = microphones()
        if let chosen = Config.string("mac_microphone"), let mic = usable.first(where: { $0.uid == chosen }) {
            return mic
        }
        let standard = CA.number(CA.system, kAudioHardwarePropertyDefaultInputDevice)
        return usable.first { $0.id == standard }
            ?? usable.first { CA.number($0.id, kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeBuiltIn }
            ?? usable.first
    }
}

/// An app that has a microphone open right now.
struct Listener: Equatable {
    let name: String
    /// It listens to the call microphone, so the bridge has to run.
    let onCallMic: Bool
    /// It listens to nothing else, so Speak can silence it. A browser can have both open in two tabs.
    let mutable: Bool

    static func all(callMic: AudioObjectID?) -> [Listener] {
        var found: [Listener] = []
        for process in CA.ids(CA.system, kAudioHardwarePropertyProcessObjectList) {
            guard CA.number(process, kAudioProcessPropertyIsRunningInput) == 1,
                  let pid = CA.number(process, kAudioProcessPropertyPID), pid != UInt32(getpid()) else { continue }
            // System services (Siri's wake word) report no device and are not a call.
            let devices = CA.ids(process, kAudioProcessPropertyDevices, CA.input)
            guard !devices.isEmpty else { continue }
            let bundle = CA.string(process, kAudioProcessPropertyBundleID) ?? ""
            let one = Listener(name: name(pid: pid_t(pid), bundle: bundle),
                               onCallMic: devices.contains { $0 == callMic }, mutable: devices.allSatisfy { $0 == callMic })
            if !found.contains(one) { found.append(one) }
        }
        return found
    }

    /// Browsers and Electron apps open the microphone in a helper process; name the app it belongs to.
    private static func name(pid: pid_t, bundle: String) -> String {
        let owner = bundle.components(separatedBy: ".helper")[0]
        if !owner.isEmpty, let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: owner) {
            return url.deletingPathExtension().lastPathComponent
        }
        return NSRunningApplication(processIdentifier: pid)?.localizedName ?? (bundle.isEmpty ? "pid \(pid)" : bundle)
    }
}
