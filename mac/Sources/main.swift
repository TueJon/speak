import AppKit

if CommandLine.arguments.contains("--selftest") {
    do { print("Call muting works:", try SelfTest.run()) } catch {
        print("Call muting does not work:", error.localizedDescription)
        exit(1)
    }
    exit(0)
}
let delegate = App()
NSApplication.shared.delegate = delegate
NSApplication.shared.setActivationPolicy(.accessory)
NSApplication.shared.run()
