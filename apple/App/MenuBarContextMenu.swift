#if os(macOS)
import AppKit

/// Renders `MenuBarMenuModel` as a native `NSMenu`: the right-click menu and the Dock menu. No custom views, so
/// keyboard, type-ahead and VoiceOver are the system's. Every row carries its id; a pick calls `perform` with it.
/// Second lines are `NSMenuItem.subtitle`.
@MainActor
final class MenuBarContextMenu: NSObject, NSMenuDelegate {
    static let shared = MenuBarContextMenu()

    /// The values the menu shows, read when it opens.
    var state: () -> MenuBarMenuState = { MenuBarMenuState() }
    /// A row of the right-click menu was picked.
    var perform: (String) -> Void = { _ in }
    /// A row of the Dock menu was picked (set by the delegate, which can run before the app's scenes have).
    var dockPerform: (String) -> Void = { _ in }
    /// Whether the menu bar icon is shown (the Dock menu's verb).
    var iconShown: () -> Bool = { true }
    /// Runs when the menu is about to open (the app refreshes the workspaces' statuses here).
    var willOpen: () -> Void = {}

    private static let dockTag = 1

    func menu() -> NSMenu { render(MenuBarMenuModel.items(state()), tag: 0) }

    func dockMenu() -> NSMenu { render(MenuBarMenuModel.dockItems(shown: iconShown()), tag: Self.dockTag) }

    func menuWillOpen(_ menu: NSMenu) { willOpen() }

    @objc func picked(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String else { return }
        if sender.tag == Self.dockTag { dockPerform(id) } else { perform(id) }
    }

    /// Pops the menu up under a button (a status item's button).
    func popUp(under view: NSView) {
        let menu = menu()
        willOpen()
        let y = view.isFlipped ? view.bounds.maxY + 4 : -4
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: y), in: view)
    }

    private func render(_ items: [MenuBarMenuItem], tag: Int) -> NSMenu {
        let menu = NSMenu(title: "Heinzel")
        menu.autoenablesItems = false
        menu.delegate = self
        for item in items {
            switch item {
            case .separator:
                menu.addItem(.separator())
            case .header(let title):
                menu.addItem(NSMenuItem.sectionHeader(title: title))
            case .action(let id, let title, let subtitle, let symbol, let key, let enabled, let help):
                let row = entry(id: id, title: title, tag: tag, enabled: enabled, help: help, key: key)
                row.subtitle = subtitle
                if let symbol { row.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) }
                menu.addItem(row)
            case .toggle(let id, let title, let on, let symbol, let enabled, let help):
                let row = entry(id: id, title: title, tag: tag, enabled: enabled, help: help, key: nil)
                row.state = on ? .on : .off
                if let symbol { row.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil) }
                menu.addItem(row)
            }
        }
        return menu
    }

    private func entry(id: String, title: String, tag: Int, enabled: Bool, help: String?, key: String?) -> NSMenuItem {
        let row = NSMenuItem(title: title, action: #selector(picked(_:)), keyEquivalent: key ?? "")
        row.target = self
        row.tag = tag
        row.representedObject = id
        row.isEnabled = enabled
        row.toolTip = help
        return row
    }
}

/// A right click, a two-finger tap or a Control-click on the menu bar icon opens the menu; a plain click still opens
/// the window. The icon is a SwiftUI `MenuBarExtra`, whose button reaches the app as an `NSStatusBarWindow` in this
/// process, so a local event monitor sees the click first. Should a future macOS host it elsewhere, the monitor never
/// matches and a right click behaves as it did before: Settings is also in the window's header.
enum StatusItemSecondaryClick {
    static let statusWindowClass = "NSStatusBarWindow"

    /// Whether an event is the secondary click on the icon. Pure, so a probe checks it without a status item.
    static func shouldHandle(type: NSEvent.EventType, control: Bool, windowClass: String, shown: Bool) -> Bool {
        guard shown, windowClass == statusWindowClass else { return false }
        switch type {
        case .rightMouseDown: return true
        case .leftMouseDown: return control
        default: return false
        }
    }

    /// Set while the window is open, so the monitor can close it before the menu.
    @MainActor static var windowOpen = false
    @MainActor private static var monitor: Any?
    @MainActor private static var swallowRightUp = false

    /// Installs the monitor once. `shown` is the icon's visibility (hiding leaves the status window object alive).
    @MainActor
    static func install(menu: MenuBarContextMenu = .shared, shown: @escaping @MainActor () -> Bool) {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.rightMouseDown, .rightMouseUp, .leftMouseDown]) { event in
            // AppKit calls local monitors on the main thread; NSEvent is not Sendable, so it crosses unchecked.
            nonisolated(unsafe) let incoming = event
            nonisolated(unsafe) var result: NSEvent? = incoming
            MainActor.assumeIsolated { result = handle(incoming, menu: menu, shown: shown) }
            return result
        }
    }

    @MainActor
    private static func handle(_ event: NSEvent, menu: MenuBarContextMenu, shown: () -> Bool) -> NSEvent? {
        if event.type == .rightMouseUp, swallowRightUp {
            swallowRightUp = false
            return nil
        }
        let name = event.window.map { NSStringFromClass(type(of: $0)) } ?? ""
        guard shouldHandle(type: event.type, control: event.modifierFlags.contains(.control),
                           windowClass: name, shown: shown()),
              let window = event.window, let button = statusButton(in: window, at: event.locationInWindow)
        else { return event }
        swallowRightUp = event.type == .rightMouseDown
        if windowOpen { button.performClick(nil) }
        menu.popUp(under: button)
        return nil
    }

    @MainActor
    private static func statusButton(in window: NSWindow, at point: NSPoint) -> NSButton? {
        var view = window.contentView?.hitTest(window.contentView?.convert(point, from: nil) ?? point)
        while let current = view {
            if let button = current as? NSButton { return button }
            view = current.superview
        }
        return nil
    }
}

#if DEBUG
/// "Heinzel Dev" only (`apple/scripts/mac-dev menu`): opens or closes the menu bar window on request, so a script
/// can show it, close it and reopen it without a click. The released app never listens.
@MainActor
enum DevMenuBarWindow {
    static let request = Notification.Name("team.heinzel.apple.dev.menu-bar-window")
    private static var listener: Listener?

    private final class Listener: NSObject {
        @MainActor @objc func requested(_ notification: Notification) { DevMenuBarWindow.toggle() }
    }

    static func install() {
        guard Bundle.main.bundleIdentifier == "team.heinzel.apple.dev", listener == nil else { return }
        let target = Listener()
        listener = target
        // Delivered at once: by default an app in the background receives these only when it becomes active.
        DistributedNotificationCenter.default().addObserver(
            target, selector: #selector(Listener.requested(_:)), name: request, object: nil,
            suspensionBehavior: .deliverImmediately)
    }

    static func toggle() {
        for window in NSApp.windows where NSStringFromClass(type(of: window)) == StatusItemSecondaryClick.statusWindowClass {
            guard let button = button(in: window.contentView) else { continue }
            // The window belongs to the active app: opened from the background it would close at once.
            NSApp.activate(ignoringOtherApps: true)
            button.performClick(nil)
            NSLog("Heinzel Dev: toggled the menu bar window on request")
            return
        }
        NSLog("Heinzel Dev: no menu bar button to toggle (the icon is hidden, or macOS hosts it elsewhere)")
    }

    private static func button(in view: NSView?) -> NSButton? {
        guard let view else { return nil }
        if let button = view as? NSButton { return button }
        return view.subviews.lazy.compactMap { button(in: $0) }.first
    }
}
#endif
#endif
