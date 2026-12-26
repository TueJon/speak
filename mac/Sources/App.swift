import AppKit
import AVFoundation
import Carbon.HIToolbox
import ServiceManagement
import UserNotifications

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    enum State { case idle, recording, transcribing }

    private let calls = CallMic()
    private var item: NSStatusItem!
    private var recorder: Recorder?
    private var transcription: Transcription?
    private var state = State.idle { didSet { showState() } }
    private let badge = Badge()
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
        Transcription().run(["--preload"]) { _, _ in }  // deletes old recordings
        AVCaptureDevice.requestAccess(for: .audio) { [calls] _ in calls.start() }
        calls.changed = { [weak self] in self?.showState() }
        AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    }

    func applicationWillTerminate(_: Notification) {
        if let recorder {
            recorder.stop()
            Clips.keep(reason: "Interrupted before it was transcribed")
        }
        calls.stop()
    }

    // MARK: Dictation

    @objc func toggle() {
        switch state {
        case .idle: start()
        case .recording: finish()
        case .transcribing: notify("Busy, still transcribing the previous recording.")
        }
    }

    private func start() {
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            return tell("Speak may not use the microphone.",
                        "Allow it in System Settings → Privacy & Security → Microphone.")
        }
        guard let mic = Devices.microphone() else { return notify("No microphone found.") }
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
        state = .recording
        play("Tink")
        let open = calls.listeners.filter { !$0.mutable }.map(\.name)
        if Config.isOn("mute_others"), !open.isEmpty {
            notify("\(open.joined(separator: ", ")) can still hear you: choose BlackHole 2ch as the microphone there.")
        }
    }

    private func endRecording() {
        recorder?.stop()
        recorder = nil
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
                if answer == .alertSecondButtonReturn { Clips.keep(reason: "Long recording, waiting for your OK") } else { Clips.discard() }
                state = .idle
                return
            }
        }
        let run = Transcription()
        transcription = run
        run.run([Paths.current.path]) { [weak self] text, problem in
            guard let self, transcription === run else { return }  // cancelled
            transcription = nil
            state = .idle
            deliver(text, problem)
        }
    }

    private func deliver(_ text: String, _ problem: String?) {
        if let problem {
            Clips.keep(reason: problem)
            return notify("Not transcribed, but your recording is saved. \(problem.prefix(200))")
        }
        if !text.isEmpty, Config.string("keep_recordings") == "all" { Clips.keep(reason: nil) } else { Clips.discard() }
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
        case .idle: return
        case .recording: endRecording()
        case .transcribing:
            guard let run = transcription else { return }  // the question about a long recording is open
            transcription = nil
            run.cancel()
        }
        Clips.discard()
        state = .idle
        play("Funk")
    }

    @objc private func retry() {
        guard state == .idle else { return }
        state = .transcribing
        // No recording is running, so cancel would find nothing to discard; it only stops the retry.
        let run = Transcription()
        transcription = run
        run.run(["--retry"]) { [weak self] text, problem in
            guard let self, transcription === run else { return }
            transcription = nil
            state = .idle
            if !text.isEmpty { Paste.copy(text) }
            notify(problem ?? "Transcribed, on the clipboard: \(text.prefix(80))")
        }
    }

    // MARK: Menu

    private func showState() {
        let symbol = switch state {
        case .idle: "waveform"
        case .recording: "record.circle.fill"
        case .transcribing: "ellipsis.circle"
        }
        item.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Speak")
        item.button?.contentTintColor = state == .recording ? .systemRed : nil
        switch state {
        case .idle: badge.hide()
        case .recording: badge.record { [weak self] in
            guard let self else { return "" }
            return calls.gate.closed && calls.listeners.contains(where: \.mutable) ? "Call hears silence" : ""
        }
        case .transcribing: badge.show("Transcribing…", color: .systemOrange)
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
        add(state == .recording ? "Stop and paste  \(keys)" : "Start dictation  \(keys)", state == .transcribing ? nil : #selector(toggle))
        if state != .idle { add("Discard  ⇧\(keys)", #selector(cancel)) }
        let failed = Clips.failed()
        if failed > 0 { add("Transcribe \(failed) saved recording\(failed == 1 ? "" : "s")", state == .idle ? #selector(retry) : nil) }

        menu.addItem(.separator())
        if calls.installed {
            for app in calls.listeners {
                add(app.mutable ? "\(app.name): silent while you dictate" : "⚠︎ \(app.name) always hears you, choose BlackHole 2ch there")
            }
            if calls.listeners.isEmpty { add("No call is using a microphone") }
            if let problem = calls.problem { add("⚠︎ \(problem)") }
            add("Test call muting", state == .idle ? #selector(testMuting) : nil)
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
        Config.set(name, Config.isOn(name) ? "off" : "on")
        if name == "mute_others" { calls.gate.closed = state == .recording && Config.isOn(name) }
    }

    @objc private func chooseMic(_ sender: NSMenuItem) { Config.set("mac_microphone", sender.representedObject as? String) }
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
            Config.set(engine.2, key)
        }
        Config.set("backend", id)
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
