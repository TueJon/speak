import AVFoundation
import CoreAudio

/// Records the real microphone as the 16 kHz mono 16-bit WAV that transcribe.py expects. It opens the
/// microphone itself, so closing the gate to the calls does not touch it.
final class Recorder {
    private let device: AudioObjectID
    private var proc: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "speak.recorder", qos: .userInitiated)
    private let converter: AVAudioConverter
    private let source: AVAudioFormat
    private let file: FileHandle
    private let url: URL
    private(set) var failed = false

    static let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!

    init(mic: Microphone, url: URL) throws {
        device = mic.id
        self.url = url
        guard let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: CA.sampleRate(mic.id),
                                         channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: format, to: Self.target) else {
            throw AudioError(message: "\(mic.name) has an unknown audio format")
        }
        source = format
        self.converter = converter
        guard FileManager.default.createFile(atPath: url.path, contents: Self.header(bytes: 0),
                                             attributes: [.posixPermissions: 0o600]) else {
            throw AudioError(message: "Could not write \(url.path)")
        }
        file = try FileHandle(forWritingTo: url)
        try file.seekToEnd()
        do {
            try check(AudioDeviceCreateIOProcIDWithBlock(&proc, device, queue) { [weak self] _, input, _, _, _ in
                self?.take(input)
            }, "open \(mic.name)")
            try check(AudioDeviceStart(device, proc), "start \(mic.name)")
        } catch {
            close()
            throw error
        }
    }

    private func take(_ input: UnsafePointer<AudioBufferList>) {
        let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
        guard let first = buffers.first, let from = first.mData?.assumingMemoryBound(to: Float.self) else { return }
        let width = Int(max(1, first.mNumberChannels)), used = min(width, 2)
        let frames = Int(first.mDataByteSize) / 4 / width
        guard frames > 0, let mono = AVAudioPCMBuffer(pcmFormat: source, frameCapacity: AVAudioFrameCount(frames)),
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
        let frames = Double(mono?.frameLength ?? 4096) * 16000 / source.sampleRate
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
            AudioDeviceStop(device, proc)
            AudioDeviceDestroyIOProcID(device, proc)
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
