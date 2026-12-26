import AVFoundation
import CoreAudio

/// Records the real microphone as the 16 kHz mono 16-bit WAV that transcribe.py expects. It opens the
/// microphone itself, so closing the gate to the calls does not touch it.
final class Recorder {
    private(set) var mic: Microphone
    private var proc: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "speak.recorder", qos: .userInitiated)
    private var converter: AVAudioConverter
    private let file: FileHandle
    private let url: URL
    // Written on the queue.
    private var callbacks = 0
    private var failed = false
    // For check().
    private var lastCallbacks = 0
    private var stalled = 0
    private var waiting = true  // no audio since the microphone was opened
    private var openFailed = false
    private var lastAudio = Date()

    static let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!

    init(mic: Microphone, url: URL) throws {
        self.mic = mic
        self.url = url
        converter = try Self.converter(for: mic)
        guard FileManager.default.createFile(atPath: url.path, contents: Self.header(bytes: 0),
                                             attributes: [.posixPermissions: 0o600]) else {
            throw AudioError(message: "Could not write \(url.path)")
        }
        file = try FileHandle(forWritingTo: url)
        try file.seekToEnd()
        try open()
    }

    private static func converter(for mic: Microphone) throws -> AVAudioConverter {
        let rate = CA.sampleRate(mic.id)  // 0 for a device that is gone, which AVAudioFormat accepts
        guard rate > 0, let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate,
                                         channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: format, to: target) else {
            throw AudioError(message: "\(mic.name) has an unknown audio format")
        }
        return converter
    }

    private func open() throws {
        do {
            // The converter belongs to this opening: a late callback of the previous one must not feed the new one.
            let current = converter
            try Speak.check(AudioDeviceCreateIOProcIDWithBlock(&proc, mic.id, queue) { [weak self] _, input, _, _, _ in
                guard let self, converter === current else { return }
                take(input)
            }, "open \(mic.name)")
            try Speak.check(AudioDeviceStart(mic.id, proc), "start \(mic.name)")
        } catch {
            close()
            throw error
        }
    }

    /// Twice a second while recording. Opens the microphone again if it went away or changed its sample rate. True
    /// if it goes on with another one; throws after 10 seconds without any audio. What was recorded so far is in
    /// the file either way.
    func check() throws -> Bool {
        let (count, broken) = queue.sync { (callbacks, failed) }
        if broken { throw AudioError(message: "The recording could not be written, is the disk full?") }
        if count == lastCallbacks {
            stalled += 1
        } else {
            stalled = 0
            waiting = false
            lastAudio = Date()
        }
        lastCallbacks = count
        // A Bluetooth microphone can take seconds to start.
        guard openFailed || stalled >= (waiting ? 10 : 4) || CA.sampleRate(mic.id) != converter.inputFormat.sampleRate
        else { return false }
        if Date().timeIntervalSince(lastAudio) > 10 { throw AudioError(message: "The microphone delivers no sound") }
        guard let next = Devices.microphone() else {
            openFailed = true
            return false
        }
        let other = next.uid != mic.uid
        do { try reopen(next) } catch {
            openFailed = true
            return false
        }
        return other
    }

    func reopen(_ next: Microphone) throws {
        close()
        let fresh = try Self.converter(for: next)
        queue.sync {
            write(nil)
            converter = fresh
        }
        mic = next
        stalled = 0
        waiting = true
        openFailed = false
        try open()
    }

    private func take(_ input: UnsafePointer<AudioBufferList>) {
        callbacks += 1
        let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
        guard let first = buffers.first, let from = first.mData?.assumingMemoryBound(to: Float.self) else { return }
        let width = Int(max(1, first.mNumberChannels)), used = min(width, 2)
        let frames = Int(first.mDataByteSize) / 4 / width
        guard frames > 0, let mono = AVAudioPCMBuffer(pcmFormat: converter.inputFormat, frameCapacity: AVAudioFrameCount(frames)),
              let to = mono.floatChannelData?[0] else { return }
        mono.frameLength = AVAudioFrameCount(frames)
        for frame in 0..<frames {
            var sample: Float = 0
            for channel in 0..<used { sample += from[frame * width + channel] }
            to[frame] = sample / Float(used)
        }
        write(mono)
    }

    /// nil: the end, write what the converter still holds.
    private func write(_ mono: AVAudioPCMBuffer?) {
        let frames = Double(mono?.frameLength ?? 4096) * 16000 / converter.inputFormat.sampleRate
        guard let out = AVAudioPCMBuffer(pcmFormat: Self.target, frameCapacity: AVAudioFrameCount(frames) + 64) else { return }
        var next = mono
        converter.convert(to: out, error: nil) { _, status in
            if let buffer = next {
                next = nil
                status.pointee = .haveData
                return buffer
            }
            status.pointee = mono == nil ? .endOfStream : .noDataNow
            return nil
        }
        guard out.frameLength > 0, let data = out.int16ChannelData?[0] else { return }
        do {
            try file.write(contentsOf: Data(bytes: data, count: Int(out.frameLength) * 2))
        } catch { failed = true }  // disk full: keep what is there
    }

    private func close() {
        if let proc {
            AudioDeviceStop(mic.id, proc)
            AudioDeviceDestroyIOProcID(mic.id, proc)
        }
        proc = nil
    }

    func stop() {
        close()
        queue.sync {
            write(nil)
            try? file.close()
        }
        Self.repairHeader(url)
    }

    /// Seconds of audio in a recording, from its size.
    static func seconds(_ url: URL) -> Double {
        let size = (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? Int) ?? 0
        return max(0, Double(size - 44) / 32000)
    }

    /// Write the real length; a recording that a crash cut off still says 0.
    static func repairHeader(_ url: URL) {
        guard let file = try? FileHandle(forUpdating: url), let size = try? file.seekToEnd(), size >= 44 else { return }
        try? file.seek(toOffset: 0)
        try? file.write(contentsOf: header(bytes: UInt32(min(size - 44, UInt64(UInt32.max - 36)))))
        try? file.close()
    }

    private static func header(bytes: UInt32) -> Data {
        var data = Data()
        func add<T: FixedWidthInteger>(_ value: T) { withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) } }
        data.append(contentsOf: "RIFF".utf8); add(bytes + 36)
        data.append(contentsOf: "WAVEfmt ".utf8); add(UInt32(16)); add(UInt16(1)); add(UInt16(1))
        add(UInt32(16000)); add(UInt32(32000)); add(UInt16(2)); add(UInt16(16))
        data.append(contentsOf: "data".utf8); add(bytes)
        return data
    }
}
