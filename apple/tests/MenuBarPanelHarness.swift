// Offscreen harness for the menu bar panel: asserts the palette's contrast, renders its parts in an unordered AppKit window (no app bundle, nothing
// shown on screen) to PNG snapshots, and drives real key events through the window to its text view.
// Compile with App/NativePrompt.swift, App/MenuBarQuickEntryModel.swift and App/MenuBarPanel.swift; run with a fresh
// output directory. It never contacts a host: sends go to the injected transport.
#if os(macOS)
import AppKit
import SwiftUI

struct WidgetHeinzel: Identifiable, Equatable {
    let id: String
    let name: String
    var state = "active"
    var lastApproved: Double?
    var widgetHeinzel: Self { self }
}
struct ActivityWidgetData {
    let workspaceScope: String
    let generation: String? = "fixture"
    nonisolated(unsafe) static var roster: [WidgetHeinzel] = []
    var roster: [WidgetHeinzel] { Self.roster }
    static func search(scope: String, generation: String, query: String, offset: Int) -> [WidgetHeinzel] { roster }
    static func find(scope: String, generation: String, id: String) -> WidgetHeinzel? { nil }
}
enum NativeRoute {
    static func isSessionID(_ id: String) -> Bool { !id.isEmpty }
}
@MainActor final class Navigation {
    func sendPrompt(_ request: NativePromptRequest, onDelivered: (@MainActor () -> Void)?) async -> NativePromptOutcome {
        preconditionFailure("The harness uses its injected transport")
    }
    func menuBarCalendarURL(mode: String) async -> URL? { nil }
}

@MainActor final class Transport {
    var requests: [NativePromptRequest] = []
    var inbox: [@MainActor () -> Void] = []
    var replies: [CheckedContinuation<NativePromptOutcome, Never>] = []
    func send(_ request: NativePromptRequest, delivered: @escaping @MainActor () -> Void) async -> NativePromptOutcome {
        requests.append(request)
        inbox.append(delivered)
        return await withCheckedContinuation { replies.append($0) }
    }
}

@MainActor enum Harness {
    static var output: URL!
    static var closed = 0

    static func settle(_ seconds: Double = 0.3) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    static func until(_ what: String, _ condition: () -> Bool) {
        for _ in 0..<200 where !condition() { settle(0.02) }
        precondition(condition(), "Expected: \(what)")
    }

    /// The panel's root: 380 wide, 16 padding, the palette's opaque surface behind everything.
    struct Panel<Content: View>: View {
        @Environment(\.colorScheme) private var scheme
        let content: Content
        var body: some View {
            content.frame(width: 380).padding(16).background(MenuBarPalette(scheme).surface)
        }
    }

    static func window(_ view: some View, appearance: NSAppearance.Name) -> NSWindow {
        let host = NSHostingView(rootView: Panel(content: view))
        host.appearance = NSAppearance(named: appearance)
        let window = NSWindow(contentRect: NSRect(x: -4000, y: -4000, width: 412, height: 260),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: appearance)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        window.setContentSize(host.fittingSize)
        settle()
        return window
    }

    static func snapshot(_ window: NSWindow, _ name: String) {
        guard let view = window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { preconditionFailure("No bitmap") }
        view.cacheDisplay(in: view.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { preconditionFailure("No PNG") }
        try! png.write(to: output.appendingPathComponent(name + ".png"))
        print("SNAPSHOT \(name).png \(Int(view.bounds.width))x\(Int(view.bounds.height))")
    }

    /// The pixel at a point measured from the top left, as sRGB bytes.
    static func pixel(_ window: NSWindow, x: Int, y: Int) -> [Int] {
        guard let view = window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { preconditionFailure("No bitmap") }
        view.cacheDisplay(in: view.bounds, to: rep)
        let scale = rep.pixelsWide / Int(view.bounds.width)
        guard let color = rep.colorAt(x: x * scale, y: y * scale)?.usingColorSpace(.sRGB) else { preconditionFailure("No pixel") }
        return [color.redComponent, color.greenComponent, color.blueComponent].map { Int(($0 * 255).rounded()) }
    }

    static func bytes(_ role: MenuBarPalette.Role, _ scheme: ColorScheme) -> [Int] {
        let value = MenuBarPalette.hex(role, scheme)
        return [Int((value >> 16) & 255), Int((value >> 8) & 255), Int(value & 255)]
    }

    /// Every text pairing the panel uses reads at 4.5:1 or better, in both schemes.
    static func assertContrast() {
        typealias R = MenuBarPalette.Role
        let pairs: [(R, R)] = [
            (.ink, .surface), (.ink, .card), (.sub, .surface), (.sub, .card), (.accent, .surface), (.accent, .card),
            (.ok, .card), (.warn, .card), (.bad, .card),
        ]
        for scheme in [ColorScheme.light, .dark] {
            for (text, ground) in pairs {
                let ratio = MenuBarPalette.contrast(text, ground, scheme)
                precondition(ratio >= 4.5, "Contrast \(text) on \(ground) in \(scheme) is \(ratio)")
            }
        }
        print("PASS palette-contrast")
    }

    static func textView(in view: NSView) -> NSTextView? {
        if let text = view as? NSTextView, text.isEditable { return text }
        for child in view.subviews { if let found = textView(in: child) { return found } }
        return nil
    }

    static func key(_ window: NSWindow, code: UInt16, characters: String, flags: NSEvent.ModifierFlags = []) {
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            let event = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: 0,
                                         windowNumber: window.windowNumber, context: nil, characters: characters,
                                         charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code)!
            window.sendEvent(event)
        }
        settle(0.1)
    }

    /// The pixel in the card's empty top right is the card colour itself, not a blend over the surface behind it:
    /// it equals a plain fill of the card colour rendered through the same bitmap path (which shifts colours a little).
    static func opaqueCard(_ window: NSWindow, scheme: ColorScheme, appearance: NSAppearance.Name) {
        let width = Int(window.contentView!.bounds.width)
        let got = pixel(window, x: width - 16 - 14, y: 16 + 8)
        let reference = self.window(Rectangle().fill(MenuBarPalette(scheme).card).frame(height: 60), appearance: appearance)
        let want = pixel(reference, x: width / 2, y: 16 + 30)
        reference.close()
        precondition(zip(got, want).allSatisfy { abs($0 - $1) <= 2 }, "Card pixel \(got) is not the card colour \(want)")
        precondition(got != pixel(window, x: 4, y: 4), "The card is not told apart from the surface")
        print("PASS opaque-card-\(scheme == .dark ? "dark" : "light")")
    }

    static func parts(appearance: NSAppearance.Name) {
        let suffix = appearance == .aqua ? "light" : "dark"
        let head = NSImage(systemSymbolName: "person.crop.circle.fill", accessibilityDescription: nil)
        let blocks: [(String, AnyView)] = [
            ("countdown-row-head", AnyView(MenuBarCountdownRow(countdown: "12:40", head: head, show: {}))),
            ("countdown-row-glyph", AnyView(MenuBarCountdownRow(countdown: "12:40", head: nil, show: {}))),
            ("header-named", AnyView(MenuBarSectionHeader(title: "Calendar", detail: "with Helmi", head: head))),
            ("header-plain", AnyView(MenuBarSectionHeader(title: "Calendar", detail: nil, head: nil))),
            ("notice-offline", AnyView(MenuBarNotice(title: "Workspace offline",
                                                    detail: "Open Heinzel to reconnect. Your drafts are kept."))),
            ("actions", AnyView(HStack(spacing: 8) {
                Button("Open Heinzel") {}.buttonStyle(MenuBarButtonStyle())
                Button("Switch Workspace") {}.buttonStyle(MenuBarButtonStyle())
            })),
        ]
        for (name, view) in blocks {
            let window = window(view, appearance: appearance)
            snapshot(window, "\(name)-\(suffix)")
            window.close()
        }
    }

    static func run() {
        assertContrast()
        let scope = String(repeating: "a", count: 64)
        ActivityWidgetData.roster = [
            WidgetHeinzel(id: "ada", name: "Ada", lastApproved: 100),
            WidgetHeinzel(id: "bo", name: "Bo", lastApproved: 300),
        ]
        let storage = output.appendingPathComponent("drafts")
        let suite = UserDefaults(suiteName: "MenuBarPanelHarness.\(UUID())")!

        for appearance in [NSAppearance.Name.aqua, .darkAqua] {
            let suffix = appearance == .aqua ? "light" : "dark"
            let transport = Transport()
            let composer = NativePromptComposer(storageRoot: storage.appendingPathComponent(suffix),
                                                stagedDelivery: transport.send)
            composer.prepareCatalog(scope: scope, snapshot: ActivityWidgetData(workspaceScope: scope))
            let entry = MenuBarQuickEntry(composer: composer, scope: scope, openChat: { _ in },
                                          close: { closed += 1 }, recents: QuickEntryRecents(defaults: suite))
            let window = window(entry, appearance: appearance)
            until("default recipient") { composer.recipientID == "bo" }
            snapshot(window, "quick-entry-empty-\(suffix)")
            guard let text = textView(in: window.contentView!) else { preconditionFailure("No text view") }
            window.makeFirstResponder(text)

            if appearance == .aqua {
                // Shift-Return adds a line and sends nothing.
                text.insertText("First line", replacementRange: text.selectedRange())
                key(window, code: 36, characters: "\r", flags: .shift)
                text.insertText("second", replacementRange: text.selectedRange())
                until("shift-return newline") { composer.text == "First line\nsecond" }
                precondition(transport.requests.isEmpty, "Shift-Return must not send")
                print("PASS shift-return-adds-a-line")
                snapshot(window, "quick-entry-typed-\(suffix)")
                opaqueCard(window, scheme: .light, appearance: appearance)
                // Return sends to the default Heinzel.
                key(window, code: 36, characters: "\r")
                until("return sends") { transport.requests.count == 1 }
                precondition(transport.requests[0].recipientID == "bo" && transport.requests[0].text == "First line\nsecond")
                print("PASS return-sends")
                snapshot(window, "quick-entry-sending-\(suffix)")
                transport.inbox[0]()
                settle()
                snapshot(window, "quick-entry-sent-\(suffix)")
                transport.replies[0].resume(returning: .accepted)
                until("replied") { composer.accepted }
                settle()
                snapshot(window, "quick-entry-replied-\(suffix)")
                // Escape closes the panel.
                window.makeFirstResponder(text)
                key(window, code: 53, characters: "\u{1b}")
                until("escape closes") { closed == 1 }
                print("PASS escape-closes")
                composer.newPrompt()
                composer.recipientID = "ada"
                composer.text = "Will fail"
                composer.startSend()
                until("second send") { transport.requests.count == 2 }
                transport.replies[1].resume(returning: .signIn)
                until("failed") { !composer.sending }
                settle()
                snapshot(window, "quick-entry-failed-\(suffix)")
            } else {
                composer.text = "Summarise my afternoon"
                settle()
                snapshot(window, "quick-entry-typed-\(suffix)")
                opaqueCard(window, scheme: .dark, appearance: appearance)
            }
            window.close()
            parts(appearance: appearance)
        }
        let calendar = window(MenuBarCalendar(mode: "light", openCalendar: {}), appearance: .aqua)
        settle(0.5)
        snapshot(calendar, "calendar-unavailable-light")
    }
}

@main struct MenuBarPanelHarnessMain {
    @MainActor static func main() {
        let path = CommandLine.arguments.dropFirst().first ?? ""
        precondition(!path.isEmpty && !FileManager.default.fileExists(atPath: path), "Use a fresh output directory")
        Harness.output = URL(fileURLWithPath: path, isDirectory: true)
        try! FileManager.default.createDirectory(at: Harness.output, withIntermediateDirectories: true)
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Harness.run()
        print("PASS menu bar panel harness")
    }
}
#endif
