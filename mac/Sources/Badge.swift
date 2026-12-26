import AppKit

/// A small pill at the bottom of the screen while Speak records or transcribes. The menu bar icon alone is easy
/// to miss, and a forgotten recording keeps the call silent. It never takes the focus or a click.
final class Badge {
    private let label = NSTextField(labelWithString: "")
    private let panel: NSPanel
    private var timer: Timer?

    init() {
        panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        let back = NSView()
        back.wantsLayer = true
        back.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.85).cgColor
        back.layer?.cornerRadius = 17
        back.addSubview(label)
        panel.contentView = back
        label.font = .monospacedDigitSystemFont(ofSize: 14, weight: .semibold)
    }

    /// `note` is asked every half second, so it follows a call that starts or ends meanwhile.
    func record(note: @escaping () -> String) {
        let began = Date()
        let update = { [weak self] in
            let seconds = Int(Date().timeIntervalSince(began)), extra = note()
            self?.draw("Recording \(seconds / 60):" + String(format: "%02d", seconds % 60) + (extra.isEmpty ? "" : "  ·  \(extra)"),
                       .systemRed)
        }
        timer?.invalidate()
        let timer = Timer(timeInterval: 0.5, repeats: true) { _ in update() }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
        update()
    }

    func show(_ text: String, color: NSColor) {
        timer?.invalidate()
        draw(text, color)
    }

    func hide() {
        timer?.invalidate()
        panel.orderOut(nil)
    }

    private func draw(_ text: String, _ color: NSColor) {
        let line = NSMutableAttributedString(string: "●  ", attributes: [.foregroundColor: color])
        line.append(NSAttributedString(string: text, attributes: [.foregroundColor: NSColor.white]))
        label.attributedStringValue = line
        label.sizeToFit()
        let size = NSSize(width: label.frame.width + 32, height: 34)
        label.setFrameOrigin(NSPoint(x: 16, y: (size.height - label.frame.height) / 2))
        guard let screen = NSScreen.main?.visibleFrame else { return }
        panel.setFrame(NSRect(x: screen.midX - size.width / 2, y: screen.minY + 24, width: size.width, height: size.height),
                       display: true)
        panel.orderFrontRegardless()
    }
}
