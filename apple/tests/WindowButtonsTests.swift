import AppKit

/// Builds a window like the workspace window (hidden title bar, content under it) without ordering it on screen, and
/// checks that the window buttons share the web title bar row's vertical centre, also after a resize and a key change.
@main
struct WindowButtonsTests {
    @MainActor
    static func main() {
        precondition(WindowButtons.originY(buttonHeight: 14) == 15)
        precondition(WindowButtons.originY(buttonHeight: 16) == 14)
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false
        )
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isReleasedWhenClosed = false
        let row = WindowButtons.rowHeight / 2
        let before = WindowButtons.closeCentreFromTop(window) ?? 0
        precondition(abs(before - row) > 1, "AppKit's own title bar is not the row: the test would prove nothing")
        WindowButtons.attach(window)
        func centred(_ step: String) {
            for role in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] {
                guard let button = window.standardWindowButton(role) else { preconditionFailure("\(step): no button") }
                let centre = window.frame.height - button.convert(button.bounds, to: nil).midY
                precondition(abs(centre - row) <= 0.5, "\(step): button centre \(centre), row centre \(row)")
            }
        }
        centred("attached")
        window.setContentSize(NSSize(width: 700, height: 500))
        NotificationCenter.default.post(name: NSWindow.didResizeNotification, object: window)
        centred("resized")
        NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: window)
        centred("key")
        // Collapsed or not, the row is the same: the sidebar's state never moves the buttons.
        WindowButtons.attach(window)
        centred("attached twice")
        window.close()
        print("WindowButtonsTests passed: centre \(row) pt from the top")
    }
}
