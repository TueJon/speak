import AppKit
import CoreAudio

/// Opens and closes the way from the real microphone to the call microphone. Shared with the audio thread,
/// which must not lock or allocate, so it is plain memory that lives as long as the app.
final class Gate {
    /// 1: calls hear you, 0: calls hear silence.
    let target = UnsafeMutablePointer<Float>.allocate(capacity: 1)
    init() { target.initialize(to: 1) }
    deinit { target.deallocate() }
    var closed: Bool {
        get { target.pointee == 0 }
        set { target.pointee = newValue ? 0 : 1 }
    }
}

/// What the audio callback changes. The callback holds it, so it stays valid for one that still runs while the
/// bridge goes away.
private final class Memory {
    let gain = UnsafeMutablePointer<Float>.allocate(capacity: 1)
    let phase = UnsafeMutablePointer<Float>.allocate(capacity: 1)
    let ticks = UnsafeMutablePointer<UInt64>.allocate(capacity: 1)
    init() {
        gain.initialize(to: 0)
        phase.initialize(to: 0)
        ticks.initialize(to: 0)
    }
    deinit {
        gain.deallocate()
        phase.deallocate()
        ticks.deallocate()
    }
}

/// Copies the real microphone to the call microphone. A private aggregate device puts both on one clock, so
/// Core Audio takes care of sample rates and drift, and one callback sees input and output together.
final class Bridge {
    private var aggregate = AudioObjectID(kAudioObjectUnknown)
    private var proc: AudioDeviceIOProcID?
    private let memory = Memory()
    let mic: Microphone
    private let rate: Double

    /// Callbacks so far; stands still if the device died.
    var callbacks: UInt64 { memory.ticks.pointee }

    /// True while the microphone still has the rate the bridge was built for (AirPods change it mid-call).
    var upToDate: Bool { CA.sampleRate(mic.id) == rate }

    /// `tone`: send a test tone instead of the microphone.
    init(mic: Microphone, to outputUID: String, gate: Gate, tone: Bool = false) throws {
        self.mic = mic
        rate = CA.sampleRate(mic.id)

        let description: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Speak bridge",
            kAudioAggregateDeviceUIDKey: "\(Devices.aggregateUID).\(UUID().uuidString)",
            kAudioAggregateDeviceIsPrivateKey: 1,
            kAudioAggregateDeviceMainSubDeviceKey: mic.uid,
            kAudioAggregateDeviceSubDeviceListKey: [
                [kAudioSubDeviceUIDKey: mic.uid],
                [kAudioSubDeviceUIDKey: outputUID, kAudioSubDeviceDriftCompensationKey: 1],
            ],
        ]
        try check(AudioHardwareCreateAggregateDevice(description as CFDictionary, &aggregate), "create the bridge")
        // Streams come in the order of the device list: the microphone's first. A headset is both microphone
        // and speaker; its output gets silence.
        let micInputs = CA.streams(mic.id, CA.input), micOutputs = CA.streams(mic.id, CA.output)
        for _ in 0..<100 where CA.streams(aggregate, CA.output) <= micOutputs { usleep(10_000) }
        guard CA.streams(aggregate, CA.output) > micOutputs, CA.streams(aggregate, CA.input) >= micInputs else {
            throw AudioError(message: "The bridge has no output")
        }

        let memory = self.memory
        memory.gain.pointee = gate.target.pointee
        let step = Float(1 / (0.005 * max(rate, 8000)))  // 5 ms fade, no click
        let toneStep = Float(2 * Double.pi * 440 / max(rate, 8000))
        let status = AudioDeviceCreateIOProcIDWithBlock(&proc, aggregate, nil) { _, input, _, output, _ in
            let sources = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
            let sinks = UnsafeMutableAudioBufferListPointer(output)
            for sink in sinks { if let data = sink.mData { memset(data, 0, Int(sink.mDataByteSize)) } }
            memory.ticks.pointee &+= 1
            guard sources.count >= micInputs, micInputs > 0, sinks.count > micOutputs,
                  let from = sources[0].mData?.assumingMemoryBound(to: Float.self) else { return }
            let width = Int(max(1, sources[0].mNumberChannels))
            let used = min(width, 2)  // a stereo pair or an interface with the voice on either input
            var frames = Int(sources[0].mDataByteSize) / 4 / width
            for index in micOutputs..<sinks.count {
                frames = min(frames, Int(sinks[index].mDataByteSize) / 4 / Int(max(1, sinks[index].mNumberChannels)))
            }
            let wanted = gate.target.pointee
            var gain = memory.gain.pointee, phase = memory.phase.pointee
            for frame in 0..<frames {
                if gain < wanted { gain = min(wanted, gain + step) } else if gain > wanted { gain = max(wanted, gain - step) }
                var sample: Float = 0
                if tone {
                    sample = 0.1 * sinf(phase)
                    phase += toneStep
                    if phase > 2 * .pi { phase -= 2 * .pi }
                } else {
                    for channel in 0..<used { sample += from[frame * width + channel] }
                    sample /= Float(used)
                }
                sample *= gain
                for index in micOutputs..<sinks.count {
                    guard let to = sinks[index].mData?.assumingMemoryBound(to: Float.self) else { continue }
                    let channels = Int(sinks[index].mNumberChannels)
                    for channel in 0..<channels { to[frame * channels + channel] = sample }
                }
            }
            memory.gain.pointee = gain
            memory.phase.pointee = phase
        }
        try check(status, "attach to the bridge")
        try check(AudioDeviceStart(aggregate, proc), "start the bridge")
    }

    deinit {
        if let proc {
            AudioDeviceStop(aggregate, proc)
            AudioDeviceDestroyIOProcID(aggregate, proc)
        }
        if aggregate != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(aggregate) }
    }
}

struct AudioError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

func check(_ status: OSStatus, _ what: String) throws {
    if status != noErr { throw AudioError(message: "Could not \(what) (Core Audio error \(status))") }
}

/// Runs the bridge only while an app listens to the call microphone, so the real microphone (and the orange
/// dot) stays off the rest of the time.
final class CallMic {
    let gate = Gate()
    private let queue = DispatchQueue(label: "speak.callmic", qos: .userInitiated)
    private var timer: DispatchSourceTimer?
    private var bridge: Bridge?
    private var lastCallbacks: UInt64 = 0
    private var stalled = 0

    // For the main thread.
    private(set) var installed = false
    private(set) var listeners: [Listener] = []
    private(set) var problem: String?

    func start() {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now(), repeating: 0.5, leeway: .milliseconds(50))
        timer.setEventHandler { [weak self] in self?.tick() }
        timer.resume()
        self.timer = timer
    }

    func stop() {
        timer?.cancel()
        queue.sync { bridge = nil }
    }

    private func tick() {
        let device = Devices.callMic()
        let current = Listener.all(callMic: device)
        var trouble: String?
        if device != nil, current.contains(where: \.onCallMic) {
            let mic = Devices.microphone()
            if let running = bridge {
                stalled = running.callbacks == lastCallbacks ? stalled + 1 : 0
                lastCallbacks = running.callbacks
                if running.mic != mic || !running.upToDate || stalled >= 4 { bridge = nil }
            }
            if bridge == nil {
                stalled = 0
                lastCallbacks = 0
                do {
                    guard let mic else { throw AudioError(message: "No microphone found") }
                    bridge = try Bridge(mic: mic, to: Devices.callMicUID, gate: gate)
                } catch { trouble = error.localizedDescription }
            }
        } else {
            bridge = nil
        }
        DispatchQueue.main.async { [self] in
            installed = device != nil
            listeners = current
            problem = trouble
        }
    }
}

/// Plays a tone through the real bridge and listens on the call microphone like a call would.
enum SelfTest {
    static func run() throws -> String {
        guard let device = Devices.callMic() else { throw AudioError(message: "BlackHole 2ch is not installed") }
        // A second bridge would play into the same call microphone, and a call would hear the tone.
        guard !Listener.all(callMic: device).contains(where: \.onCallMic) else {
            throw AudioError(message: "An app is using the call microphone. End the call first.")
        }
        guard !NSRunningApplication.runningApplications(withBundleIdentifier: "at.jonastuechler.Speak")
            .contains(where: { $0.processIdentifier != getpid() }) else {
            throw AudioError(message: "Speak is running. Use “Test call muting” in its menu.")
        }
        guard let mic = Devices.microphone() else { throw AudioError(message: "No microphone found") }
        let gate = Gate()
        let peak = UnsafeMutablePointer<Float>.allocate(capacity: 1)
        peak.initialize(to: 0)
        var proc: AudioDeviceIOProcID?
        try check(AudioDeviceCreateIOProcIDWithBlock(&proc, device, nil) { _, input, _, _, _ in
            for buffer in UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input)) {
                guard let data = buffer.mData?.assumingMemoryBound(to: Float.self) else { continue }
                for index in 0..<Int(buffer.mDataByteSize) / 4 { peak.pointee = max(peak.pointee, abs(data[index])) }
            }
        }, "listen to BlackHole")
        defer {
            AudioDeviceStop(device, proc)
            if let proc { AudioDeviceDestroyIOProcID(device, proc) }
            peak.deallocate()
        }
        let bridge = try Bridge(mic: mic, to: Devices.callMicUID, gate: gate, tone: true)
        try check(AudioDeviceStart(device, proc), "listen to BlackHole")

        func measure(closed: Bool) -> Float {
            gate.closed = closed
            usleep(300_000)
            peak.pointee = 0
            usleep(700_000)
            return peak.pointee
        }
        let before = measure(closed: false), during = measure(closed: true), after = measure(closed: false)
        withExtendedLifetime(bridge) {}
        let levels = String(format: "before %.4f, while dictating %.6f, after %.4f", before, during, after)
        guard before > 0.01, after > 0.01 else {
            throw AudioError(message: "No sound arrives at the call microphone (\(levels))")
        }
        guard during == 0 else { throw AudioError(message: "The call still hears something (\(levels))") }
        return levels
    }
}
