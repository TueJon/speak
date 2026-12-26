import AppKit
import ApplicationServices
import Carbon.HIToolbox

/// Puts the text at the cursor: clipboard, then Cmd+V.
enum Paste {
    private static var last: (app: String, time: Date)?
    /// Their accessibility text is the screen, not what you typed.
    private static let terminals = ["com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
                                    "net.kovidgoyal.kitty", "org.alacritty", "com.github.wez.wezterm"]
    private static let closing = Set(".,;:!?…)]}%€“”’")

    static func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    /// False if macOS does not let Speak press keys yet; the text is on the clipboard then.
    static func paste(_ text: String) -> Bool {
        let app = NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? ""
        guard AXIsProcessTrusted() else { copy(text); return false }
        var around = terminals.contains(app) ? nil : cursor()
        if around == nil, let last, last.app == app, Date().timeIntervalSince(last.time) < 180 { around = (".", "") }
        copy(Config.isOn("spacing") ? join(around?.before ?? "", text, around?.after ?? "") : text)
        last = (app, Date())
        let source = CGEventSource(stateID: .privateState)
        let key = keyForV()
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: source, virtualKey: key, keyDown: down)
            event?.flags = .maskCommand
            event?.post(tap: .cghidEventTap)
        }
        return true
    }

    /// The key that types "v" while Cmd is held: key codes are positions, and V is elsewhere on Dvorak.
    private static func keyForV() -> CGKeyCode {
        let usual = CGKeyCode(kVK_ANSI_V)
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(),
              let property = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else { return usual }
        let data = Unmanaged<CFData>.fromOpaque(property).takeUnretainedValue() as Data
        return data.withUnsafeBytes { bytes in
            guard let layout = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return usual }
            func types(_ code: CGKeyCode) -> Bool {
                var dead: UInt32 = 0, length = 0
                var characters = [UniChar](repeating: 0, count: 4)
                let status = UCKeyTranslate(layout, code, UInt16(kUCKeyActionDown), UInt32(cmdKey >> 8), UInt32(LMGetKbdType()),
                                            OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &length, &characters)
                return status == noErr && String(utf16CodeUnits: characters, count: length).lowercased() == "v"
            }
            return types(usual) ? usual : (0..<CGKeyCode(50)).first(where: types) ?? usual
        }
    }

    /// The rules of spacing.py.
    static func join(_ before: String, _ text: String, _ after: String) -> String {
        guard let first = text.first, let end = text.last else { return text }
        var result = text
        if let char = before.last, char.isLetter || char.isNumber || closing.contains(char),
           !first.isWhitespace, !".,;:!?…)]}%".contains(first) { result = " " + result }
        if let char = after.first, char.isLetter || char.isNumber, !end.isWhitespace { result += " " }
        return result
    }

    /// The characters around the cursor, or nil if the app does not say.
    private static func cursor() -> (before: String, after: String)? {
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, 0.3)
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute as CFString, &value) == .success,
              let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        let element = value as! AXUIElement
        AXUIElementSetMessagingTimeout(element, 0.3)
        var selected: CFTypeRef?
        var range = CFRange()
        guard AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &selected) == .success,
              let selected, CFGetTypeID(selected) == AXValueGetTypeID(),
              AXValueGetValue(selected as! AXValue, .cfRange, &range) else { return nil }
        func text(_ location: Int) -> String? {
            var wanted = CFRange(location: location, length: 1)
            var result: CFTypeRef?
            guard let parameter = AXValueCreate(.cfRange, &wanted),
                  AXUIElementCopyParameterizedAttributeValue(element, kAXStringForRangeParameterizedAttribute as CFString,
                                                             parameter, &result) == .success else { return nil }
            return result as? String
        }
        if range.location == 0 { return ("", text(range.length) ?? "") }
        guard let before = text(range.location - 1) else { return nil }
        return (before, text(range.location + range.length) ?? "")
    }
}
