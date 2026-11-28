import CoreGraphics
#if os(macOS)
import AppKit
#endif

/// The web's title bar row (ADR 0078) and the window buttons in it: one height for both, so the red, yellow and green
/// buttons share their vertical centre with the sidebar's toolbar icons. Electron uses the same numbers
/// (desktop/src/window-options.js).
enum WindowButtons {
    /// The height of the web's title bar row, handed to the page as `heinzelDesktop.titlebar.height`.
    static let rowHeight: CGFloat = 44
    /// The room the buttons take at the row's left, handed to the page as `titlebar.left`.
    static let insetLeft: CGFloat = 80

    /// The y origin that centres a button of `height` in the row; the same from the top or the bottom.
    static func originY(buttonHeight height: CGFloat) -> CGFloat {
        ((rowHeight - height) / 2).rounded(.down)
    }

    #if os(macOS)
    private static let roles: [NSWindow.ButtonType] = [.closeButton, .miniaturizeButton, .zoomButton]
    /// AppKit lays the title bar out again on these, back to its own height; the buttons are centred after each.
    private static let relayouts: [Notification.Name] = [
        NSWindow.didResizeNotification, NSWindow.didEndLiveResizeNotification, NSWindow.didBecomeKeyNotification,
        NSWindow.didResignKeyNotification, NSWindow.didExitFullScreenNotification, NSWindow.didChangeScreenNotification,
        NSWindow.didBecomeMainNotification,
    ]
    @MainActor private static var attached: [ObjectIdentifier: [NSObjectProtocol]] = [:]

    /// Keep `window`'s buttons centred in the row from now on; attaching a window twice does nothing more.
    @MainActor
    static func attach(_ window: NSWindow?) {
        guard let window else { return }
        let key = ObjectIdentifier(window)
        align(window)
        guard attached[key] == nil else { return }
        let center = NotificationCenter.default
        var tokens = relayouts.map { name in
            center.addObserver(forName: name, object: window, queue: .main) { [weak window] _ in
                MainActor.assumeIsolated { if let window { align(window) } }
            }
        }
        tokens.append(center.addObserver(forName: NSWindow.willCloseNotification, object: window, queue: .main) { _ in
            MainActor.assumeIsolated {
                for token in attached.removeValue(forKey: key) ?? [] { center.removeObserver(token) }
            }
        })
        attached[key] = tokens
    }

    /// Move each button down to the row's centre inside AppKit's own title bar; only a title bar too short to hold
    /// them there (older macOS) grows, so the page keeps its clicks everywhere else. In full screen the buttons live in
    /// the system's own bar above the page, so they are left as they are.
    @MainActor
    static func align(_ window: NSWindow) {
        guard !window.styleMask.contains(.fullScreen),
              let close = window.standardWindowButton(.closeButton),
              let bar = close.superview, let container = bar.superview, let frame = container.superview else { return }
        let bottom = originY(buttonHeight: close.frame.height) + close.frame.height
        if container.frame.height < bottom {
            let top = frame.isFlipped ? 0 : frame.bounds.height - bottom
            container.frame = NSRect(x: container.frame.minX, y: top, width: container.frame.width, height: bottom)
            bar.frame = NSRect(x: 0, y: 0, width: container.frame.width, height: bottom)
        }
        for role in roles {
            guard let button = window.standardWindowButton(role) else { continue }
            let top = originY(buttonHeight: button.frame.height)
            // The title bar view counts from its bottom unless flipped.
            let y = bar.isFlipped ? top : bar.bounds.height - top - button.frame.height
            if button.frame.minY != y { button.setFrameOrigin(NSPoint(x: button.frame.minX, y: y)) }
        }
    }

    /// The vertical centre of the close button, measured from the window's top, in points.
    @MainActor
    static func closeCentreFromTop(_ window: NSWindow) -> CGFloat? {
        guard let button = window.standardWindowButton(.closeButton) else { return nil }
        let rect = button.convert(button.bounds, to: nil)
        return window.frame.height - rect.midY
    }
    #endif
}
