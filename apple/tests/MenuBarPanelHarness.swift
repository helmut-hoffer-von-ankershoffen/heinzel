// Offscreen harness for the menu bar quick entry: renders it in an unordered AppKit window (no app bundle, nothing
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
    func menuBarCalendarURL() async -> URL? { nil }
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

    static func window(_ view: some View, appearance: NSAppearance.Name) -> NSWindow {
        let host = NSHostingView(rootView: view.frame(width: 380).padding(16).background(.background))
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

    static func run() {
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
            }
            window.close()
        }
        let calendar = window(MenuBarCalendar(openCalendar: {}), appearance: .aqua)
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
