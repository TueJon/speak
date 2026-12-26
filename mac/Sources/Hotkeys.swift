import Carbon.HIToolbox

/// Global shortcuts. They need no permission, unlike a keyboard monitor.
final class Hotkeys {
    private static var actions: [UInt32: () -> Void] = [:]
    private static let keys: [String: Int] = [
        "space": kVK_Space, "a": kVK_ANSI_A, "d": kVK_ANSI_D, "e": kVK_ANSI_E, "f": kVK_ANSI_F, "m": kVK_ANSI_M,
        "r": kVK_ANSI_R, "s": kVK_ANSI_S, "t": kVK_ANSI_T, "v": kVK_ANSI_V, "f5": kVK_F5, "f6": kVK_F6,
        "f13": kVK_F13, "f14": kVK_F14, "f15": kVK_F15, "f16": kVK_F16, "f17": kVK_F17, "f18": kVK_F18, "f19": kVK_F19,
    ]
    private static let modifiers = ["ctrl": controlKey, "alt": optionKey, "shift": shiftKey, "cmd": cmdKey]

    static func install() {
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
            var id = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
                              MemoryLayout<EventHotKeyID>.size, nil, &id)
            Hotkeys.actions[id.id]?()
            return noErr
        }, 1, &type, nil, nil)
    }

    /// `shortcut` like "ctrl+alt+d". False if it is unknown or taken.
    static func register(_ shortcut: String, extra: Int = 0, action: @escaping () -> Void) -> Bool {
        var parts = shortcut.lowercased().split(separator: "+").map(String.init)
        guard let key = parts.popLast().flatMap({ keys[$0] }) else { return false }
        var flags = extra
        for part in parts {
            guard let flag = modifiers[part] else { return false }
            flags |= flag
        }
        let id = UInt32(actions.count + 1)
        var reference: EventHotKeyRef?
        guard RegisterEventHotKey(UInt32(key), UInt32(flags), EventHotKeyID(signature: 0x5350_4B21, id: id),
                                  GetApplicationEventTarget(), 0, &reference) == noErr else { return false }
        actions[id] = action
        return true
    }

    static func label(_ shortcut: String) -> String {
        shortcut.lowercased().split(separator: "+").map {
            ["ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘", "space": "Space"][String($0)] ?? $0.uppercased()
        }.joined()
    }
}
