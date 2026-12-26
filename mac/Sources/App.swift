import AppKit
import AVFoundation
import Carbon.HIToolbox
import ServiceManagement
import UserNotifications

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    enum State {
        case idle, recording, transcribing
        /// The recording broke off while you were speaking. Calls stay silent until you have seen that.
        case brokenOff
    }

    private let calls = CallMic()
    private var item: NSStatusItem!
    private var recorder: Recorder?
    private var transcription: Transcription?
    private var retrying = false
    private var state = State.idle { didSet { showState() } }
    private let badge = Badge()
    private var began = Date()
    private var watch: Timer?
    private let shortcut = Config.string("mac_shortcut") ?? "ctrl+alt+d"
    private let engines = [("local", "On this Mac (Whisper)", ""), ("openai", "OpenAI", "OPENAI_API_KEY"),
                           ("gemini", "Gemini", "GEMINI_API_KEY"), ("elevenlabs", "ElevenLabs", "ELEVEN_API_KEY"),
                           ("soniox", "Soniox", "SONIOX_API_KEY"), ("deepgram", "Deepgram", "DEEPGRAM_API_KEY")]

    func applicationDidFinishLaunching(_: Notification) {
        do { try Paths.prepare() } catch {
            tell(error.localizedDescription)
            return NSApp.terminate(nil)
        }
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        showState()

        UNUserNotificationCenter.current().requestAuthorization(options: [.alert]) { _, _ in }
        Hotkeys.install()
        let ok = Hotkeys.register(shortcut) { [weak self] in self?.toggle() }
            && Hotkeys.register(shortcut, extra: shiftKey) { [weak self] in self?.cancel() }
        if !ok { notify("The shortcut \(Hotkeys.label(shortcut)) is unknown or taken. Set mac_shortcut in config.json.") }

        if Clips.recover() { notify("An interrupted recording was saved. Transcribe it from the menu.") }
        if Model.missing { notify("Your first dictation downloads the speech model (1.6 GB, once).") }
        prune()
        AVCaptureDevice.requestAccess(for: .audio) { [calls] _ in calls.start() }
        AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    }

    func applicationWillTerminate(_: Notification) {
        if let recorder {
            recorder.stop()
            _ = Clips.keep(reason: "Interrupted before it was transcribed")
        }
        transcription?.cancel()  // its recording stays and is recovered at the next start
        calls.stop()
    }

    // MARK: Dictation

    @objc func toggle() {
        switch state {
        case .idle: start()
        case .recording: finish()
        case .transcribing: notify("Busy, still transcribing the previous recording.")
        case .brokenOff: break
        }
    }

    private func start() {
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            return tell("Speak may not use the microphone.",
                        "Allow it in System Settings → Privacy & Security → Microphone.")
        }
        guard let mic = Devices.microphone() else { return notify("No microphone found.") }
        // Never record over one that could not be put aside.
        if Clips.recover() { notify("An interrupted recording was saved. Transcribe it from the menu.") }
        guard !FileManager.default.fileExists(atPath: Paths.current.path) else {
            return tell("The previous recording could not be saved.", "Copy \(Paths.current.path) before you dictate again.")
        }
        // First the calls go silent, then the recording starts.
        if Config.isOn("mute_others") { calls.gate.closed = true }
        Clips.begin()
        do {
            recorder = try Recorder(mic: mic, url: Paths.current)
        } catch {
            calls.gate.closed = false
            Clips.discard()
            return notify(error.localizedDescription)
        }
        began = Date()
        state = .recording
        play("Tink")
        prune()
        let watch = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in self?.checkRecorder() }
        RunLoop.main.add(watch, forMode: .common)
        self.watch = watch
        let open = calls.listeners.filter { !$0.mutable }.map(\.name)
        if Config.isOn("mute_others"), !open.isEmpty {
            notify("\(open.joined(separator: ", ")) can still hear you: choose BlackHole 2ch as the microphone there.")
        }
    }

    /// Deletes recordings that are older than keep_days.
    private func prune() { Transcription().run(["--preload"]) { _, _ in } }

    /// AirPods that disconnect or a full disk must not cut the dictation short without a word.
    private func checkRecorder() {
        guard state == .recording, let recorder else { return }
        do {
            if try recorder.check() { notify("The microphone changed, Speak records with \(recorder.mic.name) now.") }
        } catch {
            // You may still be talking: the call must not hear the rest.
            stopRecorder()
            state = .brokenOff
            play("Basso")
            let saved = Clips.keep(reason: error.localizedDescription)
            tell("The recording stopped.", error.localizedDescription + (saved
                ? "\n\nWhat you said so far is saved, transcribe it from the menu."
                : "\n\nWhat you said so far is in \(Paths.current.path). Copy it before you dictate again.")
                + "\n\nCalls hear you again when you close this message.")
            calls.gate.closed = false
            state = .idle
        }
    }

    /// Keep the recording for a later try, and say so.
    private func keep(_ reason: String) {
        if Clips.keep(reason: reason) {
            notify("Not transcribed, but your recording is saved. \(reason.prefix(200))")
        } else {
            tell("Not transcribed.", "Your recording is \(Paths.current.path). Copy it before you dictate again. \(reason)")
        }
    }

    private func stopRecorder() {
        watch?.invalidate()
        watch = nil
        recorder?.stop()
        recorder = nil
    }

    private func endRecording() {
        stopRecorder()
        calls.gate.closed = false
    }

    private func finish() {
        endRecording()
        state = .transcribing
        play("Pop")
        let seconds = Recorder.seconds(Paths.current)
        guard seconds > 0.3 else {
            Clips.discard()
            state = .idle
            return notify("No audio captured, try again.")
        }
        // A forgotten stop press must not cost money.
        let limit = Double(Config.string("confirm_minutes") ?? "10") ?? 10
        if limit > 0, seconds >= limit * 60 {
            let target = NSWorkspace.shared.frontmostApplication
            let alert = NSAlert()
            alert.messageText = "Transcribe \(Int(seconds / 60)) minutes?"
            alert.informativeText = "The recording is long. Did you forget to stop it?"
            for title in ["Transcribe", "Keep for later", "Discard"] { alert.addButton(withTitle: title) }
            NSApp.activate()
            let answer = alert.runModal()
            target?.activate()
            if answer != .alertFirstButtonReturn {
                if answer == .alertSecondButtonReturn { keep("Long recording, waiting for your OK") } else { Clips.discard() }
                state = .idle
                return
            }
        }
        let run = Transcription()
        transcription = run
        retrying = false
        run.run([Paths.current.path]) { [weak self] text, problem in
            guard let self, transcription === run else { return }  // cancelled
            transcription = nil
            state = .idle
            deliver(text, problem)
        }
    }

    private func deliver(_ text: String, _ problem: String?) {
        if let problem { return keep(problem) }
        if text.isEmpty || Config.string("keep_recordings") != "all" || !Clips.keep(reason: nil) { Clips.discard() }
        guard !text.isEmpty else { return notify("Nothing heard. Check the microphone.") }
        play("Glass")
        guard Config.isOn("auto_paste") else {
            Paste.copy(text)
            return notify("On the clipboard: \(text.prefix(80))")
        }
        if !Paste.paste(text) {
            notify("On the clipboard. To paste by itself, Speak needs System Settings → Privacy & Security → Accessibility.")
        }
    }

    @objc func cancel() {
        switch state {
        case .idle, .brokenOff: return
        case .recording: endRecording()
        case .transcribing:
            guard let run = transcription else { return }  // the question about a long recording is open
            transcription = nil
            run.cancel()
            // A retry works on a saved recording, which stays.
            if retrying {
                state = .idle
                return play("Funk")
            }
        }
        Clips.discard()
        state = .idle
        play("Funk")
    }

    /// The named recording, long or not, or every short one.
    @objc private func retry(_ sender: NSMenuItem) {
        guard state == .idle else { return }
        let clip = sender.representedObject as? String
        state = .transcribing
        let run = Transcription()
        transcription = run
        retrying = true
        run.run(["--retry"] + (clip.map { [$0] } ?? [])) { [weak self] text, problem in
            guard let self, transcription === run else { return }
            transcription = nil
            state = .idle
            if !text.isEmpty { Paste.copy(text) }
            let done = text.isEmpty ? nil : "Transcribed, on the clipboard: \(text.prefix(80))"
            notify([done, problem].compactMap { $0 }.joined(separator: "\n"))
        }
    }

    // MARK: Menu

    private func showState() {
        let symbol = switch state {
        case .idle: "waveform"
        case .recording: "record.circle.fill"
        case .transcribing: "ellipsis.circle"
        case .brokenOff: "exclamationmark.triangle"
        }
        item.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Speak")
        item.button?.contentTintColor = state == .recording ? .systemRed : nil
        switch state {
        case .idle: badge.hide()
        case .brokenOff: badge.show("Recording stopped", color: .systemRed)
        case .recording: badge.record(since: began) { [weak self] in
            guard let self else { return "" }
            return calls.gate.closed && calls.listeners.contains(where: \.onCallMic) ? "Call hears silence" : ""
        }
        case .transcribing: badge.show(Model.missing ? "Downloading the speech model (1.6 GB, once)…" : "Transcribing…", color: .systemOrange)
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        @discardableResult
        func add(_ title: String, _ action: Selector? = nil, to target: NSMenu? = nil, value: String? = nil,
                 on: Bool = false) -> NSMenuItem {
            let entry = NSMenuItem(title: title, action: action, keyEquivalent: "")
            entry.target = self
            entry.isEnabled = action != nil
            entry.representedObject = value
            entry.state = on ? .on : .off
            (target ?? menu).addItem(entry)
            return entry
        }
        func submenu(_ title: String) -> NSMenu {
            let sub = NSMenu()
            sub.autoenablesItems = false
            let entry = add(title, nil)
            entry.isEnabled = true
            entry.submenu = sub
            return sub
        }

        let keys = Hotkeys.label(shortcut)
        add(state == .recording ? "Stop and paste  \(keys)" : "Start dictation  \(keys)", state == .idle || state == .recording ? #selector(toggle) : nil)
        if state == .recording || state == .transcribing { add("Discard  ⇧\(keys)", #selector(cancel)) }
        let failed = Clips.failed()
        if !failed.isEmpty {
            let saved = submenu("Transcribe a saved recording")
            let action = state == .idle ? #selector(retry) : nil
            for clip in failed { add(Clips.label(clip), action, to: saved, value: clip) }
            if failed.count > 1 { add("All short ones", action, to: saved) }
        }

        menu.addItem(.separator())
        if calls.installed {
            for app in calls.listeners {
                add(app.mutable ? "\(app.name): silent while you dictate" : "⚠︎ \(app.name) \(app.onCallMic ? "also uses another microphone and " : "")hears you, choose only BlackHole 2ch there")
            }
            if calls.listeners.isEmpty { add("No call is using a microphone") }
            if let problem = calls.problem { add("⚠︎ \(problem)") }
            let busy = calls.listeners.contains(where: \.onCallMic)
            add(busy ? "Test call muting (not during a call)" : "Test call muting", state == .idle && !busy ? #selector(testMuting) : nil)
        } else {
            add("Set up call muting…", #selector(explainCallMic))
        }
        add("Mute calls while dictating", #selector(flip), value: "mute_others", on: Config.isOn("mute_others"))
        add("Paste automatically", #selector(flip), value: "auto_paste", on: Config.isOn("auto_paste"))

        menu.addItem(.separator())
        let mics = submenu("Microphone")
        let chosen = Config.string("mac_microphone")
        add("System default", #selector(chooseMic), to: mics, on: chosen == nil)
        for mic in Devices.microphones() { add(mic.name, #selector(chooseMic), to: mics, value: mic.uid, on: mic.uid == chosen) }
        let engine = submenu("Engine")
        for (id, name, _) in engines {
            add(name, #selector(chooseEngine), to: engine, value: id, on: id == Config.string("backend") ?? "local")
        }
        let recent = submenu("Copy a recent dictation")
        for text in Clips.history(10) { add(String(text.prefix(60)), #selector(copyText), to: recent, value: text) }

        menu.addItem(.separator())
        add("Open at login", #selector(flipLogin), on: SMAppService.mainApp.status == .enabled)
        add("Quit Speak", #selector(quit))
    }

    @objc private func flip(_ sender: NSMenuItem) {
        guard let name = sender.representedObject as? String else { return }
        save(name, Config.isOn(name) ? "off" : "on")
        if name == "mute_others" { calls.gate.closed = (state == .recording || state == .brokenOff) && Config.isOn(name) }
    }

    @objc private func chooseMic(_ sender: NSMenuItem) { save("mac_microphone", sender.representedObject as? String) }
    @objc private func copyText(_ sender: NSMenuItem) { Paste.copy(sender.representedObject as? String ?? "") }
    @objc private func quit() { NSApp.terminate(nil) }

    @objc private func chooseEngine(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String, let engine = engines.first(where: { $0.0 == id }) else { return }
        let vertex = id == "gemini" && Config.string("GEMINI_VERTEX_PROJECT") != nil
        if id != "local", !vertex, Config.string(engine.2) == nil, Config.string(engine.2 + "_FILE") == nil {
            let alert = NSAlert()
            alert.messageText = "API key for \(engine.1)"
            alert.informativeText = "Your recordings are then sent to \(engine.1). The key is stored in ~/.config/speak/config.json, readable only by you."
            let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
            alert.accessoryView = field
            alert.addButton(withTitle: "Save")
            alert.addButton(withTitle: "Cancel")
            alert.window.initialFirstResponder = field
            NSApp.activate()
            let key = alert.runModal() == .alertFirstButtonReturn ? field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines) : ""
            guard !key.isEmpty, key.allSatisfy({ $0.isASCII && !$0.isWhitespace }) else { return }
            guard save(engine.2, key) else { return }
        }
        save("backend", id)
    }

    @discardableResult
    private func save(_ name: String, _ value: String?) -> Bool {
        if Config.set(name, value) { return true }
        tell("The setting was not saved.", "Speak cannot read or write \(Paths.config.path). Check that it is valid JSON and belongs to you.")
        return false
    }

    @objc private func flipLogin() {
        do {
            if SMAppService.mainApp.status == .enabled { try SMAppService.mainApp.unregister() } else { try SMAppService.mainApp.register() }
        } catch { tell("Could not change the login item.", error.localizedDescription) }
    }

    @objc private func explainCallMic() {
        tell("Calls need a second microphone that Speak can silence.", """
        1. In Terminal: brew install --cask blackhole-2ch
        2. Restart the Mac.
        3. In Discord, Zoom, Meet …, choose “BlackHole 2ch” as the microphone.

        Speak passes your voice on to it and sends silence while you dictate. It has to be running during calls.
        """)
    }

    @objc private func testMuting() {
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try SelfTest.run() }
            DispatchQueue.main.async { [self] in
                switch result {
                case let .success(levels): tell("Call muting works.", "Level at the call microphone: \(levels).")
                case let .failure(error): tell("Call muting does not work.", error.localizedDescription)
                }
            }
        }
    }

    // MARK: Feedback

    private func play(_ name: String) {
        guard Config.isOn("sounds"), let sound = NSSound(named: name) else { return }
        sound.volume = Float(Config.string("sound_volume") ?? "100").map { min(100, max(1, $0)) / 100 } ?? 1
        sound.play()
    }

    private func notify(_ text: String) {
        let content = UNMutableNotificationContent()
        content.title = "Speak"
        content.body = text
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    private func tell(_ title: String, _ text: String = "") {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        NSApp.activate()
        alert.runModal()
    }
}
