import Foundation

/// The same files as on Linux, shared with transcribe.py.
enum Paths {
    static let home = FileManager.default.homeDirectoryForCurrentUser
    static let config = home.appending(path: ".config/speak/config.json")
    static let state = home.appending(path: ".local/state/speak")
    static let recordings = state.appending(path: "recordings")
    static let current = recordings.appending(path: "current.wav")
    static let history = state.appending(path: "history.jsonl")
    static let runtime = URL(filePath: "/tmp/speak-\(getuid())")
    static var script: URL { Bundle.main.resourceURL!.appending(path: "transcribe.py") }

    static func prepare() throws {
        for folder in [state, recordings, runtime, config.deletingLastPathComponent()] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        }
        // Anyone can create files in /tmp; do not use a folder that belongs to somebody else.
        let attributes = try FileManager.default.attributesOfItem(atPath: runtime.path)
        guard attributes[.type] as? FileAttributeType == .typeDirectory,
              attributes[.ownerAccountID] as? UInt == UInt(getuid()) else {
            throw AudioError(message: "Speak runtime directory is unsafe: \(runtime.path)")
        }
    }
}

/// config.json: strings only, mode 0600, as transcribe.py wants it.
enum Config {
    /// nil if there is a file that cannot be read.
    static func all() -> [String: String]? {
        do {
            return try JSONDecoder().decode([String: String].self, from: Data(contentsOf: Paths.config))
        } catch CocoaError.fileReadNoSuchFile { return [:] } catch { return nil }
    }

    static func string(_ name: String) -> String? {
        guard let value = all()?[name], !value.isEmpty else { return nil }
        return value
    }

    static func isOn(_ name: String) -> Bool { string(name) != "off" }

    static func set(_ name: String, _ value: String?) -> Bool {
        guard var config = all() else { return false }  // never overwrite a file we cannot read
        config[name] = value
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        guard let data = try? encoder.encode(config) else { return false }
        let staging = Paths.config.appendingPathExtension("tmp")
        try? FileManager.default.removeItem(at: staging)
        guard FileManager.default.createFile(atPath: staging.path, contents: data,
                                             attributes: [.posixPermissions: 0o600]) else { return false }
        return rename(staging.path, Paths.config.path) == 0
    }
}

/// A recording outlives every failure: it is renamed, with the reason next to it, and can be tried again.
enum Clips {
    static func begin() {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd'T'HH-mm-ss"
        try? format.string(from: Date()).write(to: Paths.runtime.appending(path: "clip"), atomically: true, encoding: .utf8)
    }

    static func keep(reason: String?) -> Bool {
        var name = (try? String(contentsOf: Paths.runtime.appending(path: "clip"), encoding: .utf8)) ?? ""
        let url = { Paths.recordings.appending(path: "\(name).wav") }
        if name.isEmpty || FileManager.default.fileExists(atPath: url().path) {
            name = "clip_\(Int(Date().timeIntervalSince1970))"
        }
        guard rename(Paths.current.path, url().path) == 0 else { return false }
        if let reason {
            try? reason.write(to: Paths.recordings.appending(path: "\(name).txt"), atomically: true, encoding: .utf8)
        }
        return true
    }

    static func discard() { try? FileManager.default.removeItem(at: Paths.current) }

    /// What a crash or a reboot left behind.
    static func recover() -> Bool {
        guard FileManager.default.fileExists(atPath: Paths.current.path) else { return false }
        guard Recorder.seconds(Paths.current) >= 1 else { discard(); return false }
        Recorder.repairHeader(Paths.current)
        return keep(reason: "Interrupted before it was transcribed")
    }

    /// The names of the recordings that were not transcribed yet, oldest first.
    static func failed() -> [String] {
        let files = (try? FileManager.default.contentsOfDirectory(atPath: Paths.recordings.path)) ?? []
        return files.filter { $0.hasSuffix(".txt") }.map { String($0.dropLast(4)) }
            .filter { files.contains($0 + ".wav") }.sorted()
    }

    /// E.g. "26 Dec 2026 at 15:20, 12 min".
    static func label(_ clip: String) -> String {
        let url = Paths.recordings.appending(path: "\(clip).wav")
        let date = (try? FileManager.default.attributesOfItem(atPath: url.path)[.modificationDate] as? Date) ?? Date()
        let seconds = Int(Recorder.seconds(url))
        return date.formatted(date: .abbreviated, time: .shortened) + ", " + (seconds < 60 ? "\(seconds) s" : "\(seconds / 60) min")
    }

    static func history(_ count: Int) -> [String] {
        struct Entry: Decodable { let text: String }
        guard let text = try? String(contentsOf: Paths.history, encoding: .utf8) else { return [] }
        return text.split(separator: "\n").suffix(count).reversed().compactMap {
            try? JSONDecoder().decode(Entry.self, from: Data($0.utf8)).text
        }
    }
}

/// The local model, in the two places where transcribe.py looks for it.
enum Model {
    static var missing: Bool {
        guard Config.string("backend") ?? "local" == "local" else { return false }
        return ![".local/share/speak/models", ".cache/whisper.cpp/models"].contains {
            FileManager.default.fileExists(atPath: Paths.home.appending(path: "\($0)/ggml-large-v3-turbo.bin").path)
        }
    }
}

/// transcribe.py, run by the Python that comes with Apple's command line tools (standard library only).
final class Transcription {
    private let process = Process()

    func run(_ arguments: [String], done: @escaping (_ text: String, _ problem: String?) -> Void) {
        let out = Pipe(), err = Pipe()
        process.executableURL = URL(filePath: "/usr/bin/python3")
        process.arguments = [Paths.script.path] + arguments
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        environment["SPEAK_DESKTOP"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        // The app and the script must agree on the folders.
        for name in ["XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"] { environment[name] = nil }
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = out
        process.standardError = err
        do { try process.run() } catch { return done("", error.localizedDescription) }
        DispatchQueue.global(qos: .userInitiated).async { [process] in
            var log = Data()
            let reading = DispatchGroup()
            DispatchQueue.global().async(group: reading) { log = err.fileHandleForReading.readDataToEndOfFile() }
            let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            reading.wait()
            process.waitUntilExit()
            var problem: String?
            if process.terminationStatus != 0 {
                let last = String(decoding: log, as: UTF8.self).split(separator: "\n").last.map(String.init)
                problem = last?.replacingOccurrences(of: "speak: ", with: "")
                    ?? "The transcription stopped (status \(process.terminationStatus))"
            }
            DispatchQueue.main.async { done(text.trimmingCharacters(in: .whitespacesAndNewlines), problem) }
        }
    }

    func cancel() { if process.isRunning { process.terminate() } }
}
