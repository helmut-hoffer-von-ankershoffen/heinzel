// Offscreen harness for the menu bar window: asserts the palette's contrast, renders the window (header, chat column,
// needs block, roster, static stand-ins for the page's columns) and Settings in an unordered AppKit window (no app
// bundle, nothing shown on screen) to image snapshots, and drives real key events through the window to its text view.
// Compile with App/NativePrompt.swift, App/MenuBarQuickEntryModel.swift, App/MenuBarFeatures.swift,
// App/MenuBarPanelFrame.swift, App/MenuBarPanel.swift, App/MenuBarContextMenu.swift, App/MenuBarSettings.swift and App/MenuPreferences.swift; run
// with a fresh output directory. It never contacts a host: sends go to the injected transport.
#if os(macOS)
import AppKit
import SwiftUI

struct WidgetHeinzel: Identifiable, Equatable {
    let id: String
    let name: String
    var state = "active"
    var activity: String?
    var lastApproved: Double?
    var widgetHeinzel: Self { self }
    var portraitImage: Image? { nil }
    func upcomingWake(after now: Date) -> Date? { nil }
    static func scheduleText(_ wake: Date, now: Date) -> String { "Scheduled" }
    var widgetPriority: Int { activity == "waiting_for_you" ? 0 : 2 }
    var status: String {
        switch activity {
        case "waiting_for_you": "Waiting for you"
        case "working": "Working"
        case "asleep": "Asleep"
        default: "Idle"
        }
    }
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
}
enum CloudLoginItem { static func ownerChose() {} }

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

/// What the page draws in the middle and right columns, as static stand-ins in the palette: the real columns are the
/// workspace's own web page.
struct StaticPage: View {
    let layout: MenuBarLayout
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        HStack(alignment: .top, spacing: 20) {
            VStack(alignment: .leading, spacing: 12) {
                MenuBarLabel(text: "Next · in 40 min")
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("Quarterly planning").font(.system(size: 17, weight: .semibold))
                        Spacer()
                        Text("Join Zoom").font(.system(size: 13, weight: .semibold)).foregroundStyle(palette.surface)
                            .padding(.horizontal, 10).frame(height: 28).background(palette.accent, in: RoundedRectangle(cornerRadius: 8))
                    }
                    Text("Today 14:00 – 15:00 · 1 h").font(.system(size: 14)).foregroundStyle(palette.sub)
                    Text("Room  Spree, 4th floor").font(.system(size: 14))
                    Text("Organizer  Mira Chen").font(.system(size: 14))
                    Text("Accepted (4)  You, Mira Chen, Tom Okafor").font(.system(size: 14))
                    Text("Open in Google Calendar ↗").font(.system(size: 14)).foregroundStyle(palette.accent)
                }
                .menuBarCard(palette)
                MenuBarLabel(text: "Then · 16:30 · in 3 h 10 min")
                HStack {
                    Text("Design review").font(.system(size: 15, weight: .semibold))
                    Spacer()
                    Text("Join Meet").font(.system(size: 13)).foregroundStyle(palette.ink)
                }
                .menuBarCard(palette)
                MenuBarLabel(text: "Calendar")
                VStack(alignment: .leading, spacing: 6) {
                    Text("09:30  Standup  done").font(.system(size: 14)).foregroundStyle(palette.sub)
                    Text("14:00  Quarterly planning").font(.system(size: 14))
                    Text("16:30  Design review").font(.system(size: 14))
                }
                .menuBarCard(palette)
            }
            .frame(width: layout == .three ? 360 : (layout == .two ? 410 : 400), alignment: .topLeading)
            if layout == .three {
                VStack(alignment: .leading, spacing: 12) {
                    MenuBarLabel(text: "World clock")
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Berlin  13:20  at work").font(.system(size: 14))
                        Text("New York  07:20").font(.system(size: 14))
                        Text("Singapore  19:20  done today").font(.system(size: 14)).foregroundStyle(palette.sub)
                    }
                    .menuBarCard(palette)
                    MenuBarLabel(text: "Weather")
                    Text("Berlin  8°  light rain").font(.system(size: 14)).menuBarCard(palette)
                }
                .frame(width: 270, alignment: .topLeading)
            }
        }
        .foregroundStyle(palette.ink)
        .frame(maxWidth: .infinity, alignment: .topLeading)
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

    /// A column of the window on the palette's solid surface, as wide as `width`.
    struct Panel<Content: View>: View {
        @Environment(\.colorScheme) private var scheme
        let width: CGFloat
        let content: Content
        var body: some View {
            content.frame(width: width).padding(16).background(MenuBarPalette(scheme).surface)
        }
    }

    static func window(_ view: some View, appearance: NSAppearance.Name, width: CGFloat = 380) -> NSWindow {
        host(Panel(width: width, content: view), appearance: appearance)
    }

    /// A view that sizes itself (the window), in an unordered window.
    static func host(_ view: some View, appearance: NSAppearance.Name) -> NSWindow {
        let host = NSHostingView(rootView: view)
        host.appearance = NSAppearance(named: appearance)
        let window = NSWindow(contentRect: NSRect(x: -4000, y: -4000, width: 412, height: 260),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: appearance)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        window.setContentSize(host.fittingSize)
        // Lay out at the final size before the unordered window is read back.
        host.layoutSubtreeIfNeeded()
        window.displayIfNeeded()
        return window
    }

    static func snapshot(_ window: NSWindow, _ name: String) {
        guard let view = window.contentView,
              let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { preconditionFailure("No bitmap") }
        view.cacheDisplay(in: view.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { preconditionFailure("No image data") }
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

    /// Every text pairing the window uses reads at 4.5:1 or better, in both schemes.
    static func assertContrast() {
        typealias R = MenuBarPalette.Role
        let pairs: [(R, R)] = [
            (.ink, .surface), (.ink, .card), (.sub, .surface), (.sub, .card), (.accent, .surface), (.accent, .card),
            (.ok, .card), (.warn, .card), (.bad, .card), (.ok, .surface), (.warn, .surface), (.bad, .surface),
            // The filled button: the surface colour on the accent, and on the grey of a disabled one.
            (.surface, .accent), (.surface, .sub),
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

    /// A card's empty top right is the card colour itself, not a blend over the surface behind it: it equals a plain
    /// fill of the card colour rendered through the same bitmap path (which shifts colours a little).
    static func opaqueCard(_ window: NSWindow, scheme: ColorScheme, appearance: NSAppearance.Name, x: Int, y: Int) {
        let got = pixel(window, x: x, y: y)
        let reference = self.window(Rectangle().fill(MenuBarPalette(scheme).card).frame(height: 60), appearance: appearance)
        let want = pixel(reference, x: 190, y: 46)
        reference.close()
        precondition(zip(got, want).allSatisfy { abs($0 - $1) <= 2 }, "Card pixel \(got) is not the card colour \(want)")
        precondition(got != pixel(window, x: 4, y: 4), "The card is not told apart from the surface")
        print("PASS opaque-card-\(scheme == .dark ? "dark" : "light")")
    }

    // MARK: Fixtures

    static let scope = String(repeating: "a", count: 64)
    static let roster = [
        WidgetHeinzel(id: "helmi", name: "Helmi", activity: "working", lastApproved: 300),
        WidgetHeinzel(id: "bruno", name: "Bruno", activity: "waiting_for_you", lastApproved: 200),
        WidgetHeinzel(id: "frieda", name: "Frieda", activity: "asleep", lastApproved: 100),
    ]
    static let schedule = MenuBarNeed(id: "schedule:bruno", kind: "schedule", session: "bruno", name: "Bruno",
                                      title: "Bruno wants to check in", detail: "Weekdays 08:00, \"Inbox triage\"", rev: "1")
    static let late = MenuBarNeed(id: "draft:late", kind: "draft", session: nil, name: "Mira Chen",
                                  title: "Message to Mira Chen", detail: "\"Running 5 min late for Quarterly planning.\"", rev: "d1")

    static func composer(_ suffix: String, _ transport: Transport, roster: [WidgetHeinzel] = roster) -> NativePromptComposer {
        ActivityWidgetData.roster = roster
        let composer = NativePromptComposer(storageRoot: output.appendingPathComponent("drafts").appendingPathComponent(suffix + UUID().uuidString),
                                            stagedDelivery: transport.send)
        composer.prepareCatalog(scope: scope, snapshot: ActivityWidgetData(workspaceScope: scope))
        return composer
    }

    static func chat(_ composer: NativePromptComposer, needs: [MenuBarNeed] = [], more: Int = 0, chooser: Int? = nil,
                     failures: [String: String] = [:], roster: [WidgetHeinzel] = roster, suite: UserDefaults) -> some View {
        MenuBarChatColumn(composer: composer, scope: scope, roster: roster, awake: roster.filter { $0.activity != "asleep" }.count,
                          needs: (needs, more), failures: failures, chooser: chooser,
                          primary: { $0.isDraft ? "Send" : "Approve" }, actions: MenuBarNeedActions(),
                          openChat: { _ in }, openRoster: { _ in }, close: { closed += 1 },
                          recents: QuickEntryRecents(defaults: suite))
    }

    static func windowView(_ layout: MenuBarLayout, screen: CGFloat = 1000, countdown: Bool = false, notice: Bool = false,
                           pageHeight: CGFloat = 640, chat: some View) -> some View {
        MenuBarWindowLayout(
            layout: layout, screenHeight: screen,
            header: MenuBarHeader(name: "Helmi", head: NSImage(systemSymbolName: "person.crop.circle.fill", accessibilityDescription: nil),
                                  workspace: "Mini (This Mac)", status: notice ? "Offline" : "1 waiting for you",
                                  statusIsWarning: true, open: {}, settings: {}),
            countdown: countdown ? MenuBarCountdownRow(line: "Planning starts in 12:34", head: nil, show: {}) : nil,
            notice: notice ? AnyView(MenuBarNotice(title: "Workspace offline", detail: "Open Heinzel to reconnect. Your drafts are kept.")) : nil,
            pageHeight: pageHeight, chat: { chat }, page: { StaticPage(layout: layout) })
    }

    static func shot(_ name: String, _ appearance: NSAppearance.Name, _ view: some View) {
        let suffix = appearance == .aqua ? "light" : "dark"
        let window = host(view, appearance: appearance)
        snapshot(window, "\(name)-\(suffix)")
        window.close()
    }

    static func windows(appearance: NSAppearance.Name) {
        let suite = UserDefaults(suiteName: "MenuBarPanelHarness.\(UUID())")!
        let transport = Transport()
        func fresh() -> NativePromptComposer { composer("w", transport) }
        let draft = fresh()
        draft.pictureSupport = { _, _ in PromptPictureTarget("Example AI", "v1-" + String(repeating: "a", count: 64)) }
        let quick = QuickChatLayout(workspace: "Example workspace") {
            MenuBarChatColumn(composer: draft, scope: scope, roster: roster, awake: 2,
                              showNeeds: false, showRoster: false, actions: MenuBarNeedActions(),
                              openChat: { _ in }, openRoster: { _ in }, close: {},
                              recents: QuickEntryRecents(defaults: suite),
                              capture: { _, _ in preconditionFailure("A render must never start screen capture") })
        }
        shot("quick-chat", appearance, quick)
        until("workspace accepts pictures") { draft.screenshotDestination == "Example AI" }
        let fixture = NSImage(systemSymbolName: "photo", accessibilityDescription: nil)!.tiffRepresentation!
        let png = NSBitmapImageRep(data: fixture)!.representation(using: .png, properties: [:])!
        precondition(draft.attachScreenshot(png))
        shot("quick-chat-attachment", appearance, quick)
        draft.removeScreenshot()
        precondition(draft.screenshotData == nil && transport.requests.isEmpty)
        shot("window-three-next", appearance, windowView(.three, chat: chat(fresh(), needs: [schedule], suite: suite)))
        shot("window-two", appearance, windowView(.two, chat: chat(fresh(), needs: [schedule], suite: suite)))
        shot("window-one", appearance, windowView(.one, chat: chat(fresh(), suite: suite)))
        shot("window-countdown-row", appearance, windowView(.three, countdown: true, chat: chat(fresh(), suite: suite)))
        shot("needs-schedule", appearance, windowView(.three, chat: chat(fresh(), needs: [schedule], suite: suite)))
        shot("needs-draft-late", appearance, windowView(.three, chat: chat(fresh(), needs: [late], chooser: 5, suite: suite)))
        shot("needs-both", appearance, windowView(.three, chat: chat(fresh(), needs: [late, schedule], suite: suite)))
        shot("needs-failed", appearance, windowView(.three, chat: chat(fresh(), needs: [schedule],
                                                                       failures: [schedule.id: "The terms changed. Open the chat to review."], suite: suite)))
        shot("needs-more", appearance, windowView(.three, chat: chat(fresh(), needs: [late, schedule, schedule], more: 2, suite: suite)))
        shot("window-no-heinzels", appearance, windowView(.three, chat: chat(composer("none", transport, roster: []), roster: [], suite: suite)))
        shot("window-offline", appearance, windowView(.two, screen: 700, notice: true, pageHeight: 0, chat: EmptyView()))
        shot("window-offline-with-draft", appearance, windowView(.two, notice: true, pageHeight: 0, chat: EmptyView()))
        shot("window-loading", appearance, MenuBarWindowLayout(
            layout: .three, screenHeight: 1000,
            header: MenuBarHeader(name: "Helmi", head: nil, workspace: "Mini (This Mac)", status: "Up to date", open: {}, settings: {}),
            pageHeight: 560, chat: { chat(fresh(), suite: suite) },
            page: { MenuBarSectionPlaceholders(titles: ["Meetings", "Calendar", "World clock"]).frame(width: 650, alignment: .topLeading) }))
        shot("header-focus", appearance, MenuBarHeader(name: "Helmi", head: nil, workspace: "Mini (This Mac)",
                                                       status: "Up to date", open: {}, settings: {}).frame(width: 900).padding(20)
            .background(MenuBarPalette(appearance == .aqua ? .light : .dark).surface))
        shot("recipient-menu", appearance, VStack(alignment: .leading, spacing: 0) {
            ForEach(roster) { item in
                Text("\(item.name) · \(item.status)").font(.system(size: 13)).padding(.horizontal, 12).frame(height: 24)
            }
        }.frame(width: 260, alignment: .leading).padding(8)
            .background(MenuBarPalette(appearance == .aqua ? .light : .dark).card))
        // The roster scrolls inside itself above six rows.
        let many = (0..<9).map { WidgetHeinzel(id: "h\($0)", name: "Heinzel \($0)", activity: $0 == 2 ? "waiting_for_you" : "working") }
        shot("window-nine-heinzels", appearance, windowView(.three, chat: chat(composer("many", transport, roster: many), roster: many, suite: suite)))
    }

    static func settings(appearance: NSAppearance.Name) {
        let suffix = appearance == .aqua ? "light" : "dark"
        let suite = UserDefaults(suiteName: "MenuBarSettingsHarness.\(UUID())")!
        let store = MenuBarSectionStore(defaults: suite)
        store.update(catalogue: [
            MenuBarPluginSection(id: "clock:zones", title: "World clock", plugin: "World Clock", size: "medium", order: 100),
            MenuBarPluginSection(id: "weather:weather-today", title: "Weather today", plugin: "Weather", size: "medium", order: 200),
            MenuBarPluginSection(id: "weather:forecast-today", title: "Forecast today", plugin: "Weather", size: "medium", order: 210),
        ], scope: scope)
        // A plugin gave a section up: Settings leaves it out, moving goes past it, and its choice waits for its return.
        let offered = store.plugins
        store.setOn("widget:weather:weather-today", false)
        store.update(catalogue: offered.filter { $0.id != "weather:weather-today" }, scope: scope)
        precondition(store.shown(.plugins).map(\.id) == ["widget:clock:zones", "widget:weather:forecast-today"], "left out")
        store.move("widget:weather:forecast-today", by: -1)
        precondition(store.shown(.plugins).map(\.id) == ["widget:weather:forecast-today", "widget:clock:zones"], "moved past it")
        store.move("widget:weather:forecast-today", by: -1)
        precondition(store.shown(.plugins).count == 2, "the first row stays")
        store.update(catalogue: offered, scope: scope)
        precondition(store.choices.first { $0.id == "widget:weather:weather-today" }?.on == false, "its choice was kept")
        store.restore()
        print("PASS settings sections")
        let preferences = MenuPreferences(defaults: suite)
        let context = MenuBarSettingsContext(workspaceName: "Mini (This Mac)", workspaceAvailable: true, backendVersion: "0.9.81")
        for (name, highlight, available) in [("settings", false, true), ("settings-hidden-highlight", true, true), ("settings-offline", false, false)] {
            var context = context
            context.workspaceAvailable = available
            let view = MenuBarSettingsView(preferences: preferences, highlight: highlight, context: context, store: store,
                                           appVersion: "0.9.81")
                .background(Color(nsColor: .windowBackgroundColor))
            let window = host(view, appearance: appearance)
            snapshot(window, "\(name)-\(suffix)")
            window.close()
        }
        typealias V = MenuBarSettingsView
        precondition(V.versionLine(app: "0.9.81", context: context) == "Heinzelmännchen 0.9.81 · Workspace 0.9.81", "versions")
        var offline = context
        offline.workspaceAvailable = false
        precondition(V.versionLine(app: "0.9.81", context: offline) == "Heinzelmännchen 0.9.81 · Workspace offline", "offline")
        var unknown = context
        unknown.backendVersion = nil
        precondition(V.versionLine(app: "", context: unknown) == "Heinzelmännchen (development build)", "no versions")
        print("PASS settings versions")
        let view = MenuBarSettingsView(preferences: preferences, context: context, store: store, appVersion: "0.9.81")
        shortScreen(view, appearance: appearance, suffix: suffix)
    }

    /// Settings on a laptop whose visible frame is only 560 pt tall (bead y9sa2): the window gets its frame from
    /// `MenuBarSettingsFrame`, its form is scrolled to the bottom, and the shot draws it on a stand-in screen with
    /// the menu bar and the Dock, so it shows the window above the Dock with the last section and the versions.
    static func shortScreen(_ view: MenuBarSettingsView, appearance: NSAppearance.Name, suffix: String) {
        let screen = CGRect(x: 0, y: 0, width: 1280, height: 660)
        let visible = CGRect(x: 0, y: 76, width: 1280, height: 560)
        let content = MenuBarSettingsWindow.contentHeight(view)
        let frame = MenuBarSettingsFrame.frame(content: content, titleBar: 0, visible: visible, saved: nil)
        precondition(content > frame.height, "The form must be taller than the window here: \(content) vs \(frame)")
        precondition(visible.contains(frame), "Settings outside the visible frame: \(frame)")
        let host = NSHostingView(rootView: view.background(Color(nsColor: .windowBackgroundColor)))
        host.appearance = NSAppearance(named: appearance)
        let window = NSWindow(contentRect: NSRect(x: -4000, y: -4000, width: frame.width, height: frame.height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: appearance)
        window.contentView = host
        host.frame = NSRect(origin: .zero, size: frame.size)
        host.layoutSubtreeIfNeeded()
        settle()
        guard let scroll = scrollViews(host).max(by: { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }),
              let document = scroll.documentView else { preconditionFailure("The Settings form does not scroll") }
        let clip = scroll.contentView
        precondition(document.frame.height > clip.bounds.height, "The form fits without scrolling: nothing to prove")
        let bottom = document.isFlipped ? document.frame.height - clip.bounds.height + scroll.contentInsets.bottom : 0
        clip.scroll(to: NSPoint(x: clip.bounds.minX, y: bottom))
        scroll.reflectScrolledClipView(clip)
        settle()
        snapshot(window, "settings-scrolled-\(suffix)")
        print("PASS settings scrolls \(Int(document.frame.height)) in \(Int(clip.bounds.height))")
        guard let shot = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { preconditionFailure("No bitmap") }
        host.cacheDisplay(in: host.bounds, to: shot)
        let image = NSImage(size: screen.size)
        image.lockFocus()
        NSColor(calibratedRed: 0.20, green: 0.32, blue: 0.45, alpha: 1).setFill()
        screen.fill()
        NSColor(white: 0.92, alpha: 0.95).setFill()
        CGRect(x: 0, y: visible.maxY, width: screen.width, height: screen.height - visible.maxY).fill()
        NSColor(white: 0.85, alpha: 0.9).setFill()
        NSBezierPath(roundedRect: CGRect(x: 340, y: 6, width: 600, height: visible.minY - 12), xRadius: 16, yRadius: 16).fill()
        NSColor.systemRed.withAlphaComponent(0.8).setFill()
        CGRect(x: 0, y: visible.minY - 1, width: screen.width, height: 2).fill()
        shot.draw(in: frame)
        NSColor.black.withAlphaComponent(0.4).setStroke()
        NSBezierPath(rect: frame).stroke()
        image.unlockFocus()
        guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { preconditionFailure("No image data") }
        try! png.write(to: output.appendingPathComponent("settings-short-screen-\(suffix).png"))
        print("SNAPSHOT settings-short-screen-\(suffix).png \(Int(screen.width))x\(Int(screen.height))")
        window.close()
    }

    static func scrollViews(_ view: NSView) -> [NSScrollView] {
        ((view as? NSScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrollViews)
    }

    static func parts(appearance: NSAppearance.Name) {
        let suffix = appearance == .aqua ? "light" : "dark"
        let head = NSImage(systemSymbolName: "person.crop.circle.fill", accessibilityDescription: nil)
        let blocks: [(String, AnyView)] = [
            ("countdown-row-head", AnyView(MenuBarCountdownRow(line: "Planning starts in 12:40", head: head, show: {}))),
            ("countdown-row-glyph", AnyView(MenuBarCountdownRow(line: "Planning ends in 12:40", head: nil, show: {}))),
            ("header-named", AnyView(MenuBarSectionHeader(title: "Calendar", detail: "with Helmi", head: head))),
            ("header-plain", AnyView(MenuBarSectionHeader(title: "Calendar", detail: nil, head: nil))),
            // The window's head without a known look shows the coloured Heinzel; "Needs attention" names who and why.
            ("header-attention", AnyView(MenuBarHeader(name: "Heinzel", head: nil, workspace: "Mini (This Mac)",
                                                       status: "Needs attention", statusIsWarning: true,
                                                       attention: "Helmi is stuck", fix: {}, open: {}, settings: {}))),
            ("notice-offline", AnyView(MenuBarNotice(title: "Workspace offline",
                                                    detail: "Open Heinzel to reconnect. Your drafts are kept."))),
            // The status item: the Heinzel in colour, alone and with the time left in a meeting.
            ("menu-bar-icon", AnyView(MenuBarCountdownLabel(countdown: nil, status: "idle").padding(4))),
            ("menu-bar-time-left", AnyView(MenuBarCountdownLabel(countdown: "38 min", status: "idle").padding(4))),
            // The page column that could not draw: the reason and two ways on, never a blank area.
            ("page-unavailable", AnyView(MenuBarPageUnavailable(reason: MenuBarPageFailure.crashed("TypeError: null is not an object").message, retry: {}, open: {})
                .frame(width: 410).padding(12))),
        ]
        precondition(!MenuBarHead.fallback.isTemplate, "the head without a look is the coloured Heinzel, never a template")
        let icon = MenuBarIconImage.colour
        precondition(!icon.isTemplate && icon.size == NSSize(width: 18, height: 18) && !icon.representations.isEmpty,
                     "the menu bar icon is a coloured 18 pt image, never a template")
        for (name, view) in blocks {
            let window = window(view, appearance: appearance, width: name == "header-attention" ? 860 : 380)
            snapshot(window, "\(name)-\(suffix)")
            window.close()
        }
    }

    /// A click at a point measured from the window's top left.
    static func click(_ window: NSWindow, x: CGFloat, y: CGFloat) {
        let point = NSPoint(x: x, y: window.frame.height - y)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            guard let event = NSEvent.mouseEvent(with: type, location: point, modifierFlags: [], timestamp: 0,
                                                 windowNumber: window.windowNumber, context: nil, eventNumber: 0,
                                                 clickCount: 1, pressure: 1) else { continue }
            window.sendEvent(event)
        }
        settle(0.05)
    }

    /// "Open Heinzel" is the capsule only, not the whole header (owner report of 2026-12-08: 852 x 46 pt).
    static func headerHitArea() {
        var opened = 0
        var fixed = 0
        let header = MenuBarHeader(name: "Heinzel", head: nil, workspace: "Mini (This Mac)", status: "Needs attention",
                                   statusIsWarning: true, attention: "Helmi is stuck", fix: { fixed += 1 },
                                   open: { opened += 1 }, settings: {})
        let window = window(header, appearance: .aqua, width: 860)
        // Events reach SwiftUI's buttons only in an ordered window; it stays far off screen.
        window.orderBack(nil)
        settle()
        // The head, the name and the empty middle of the header open nothing.
        for (x, y) in [(38.0, 54.0), (90.0, 40.0), (600.0, 40.0), (600.0, 64.0)] as [(CGFloat, CGFloat)] {
            click(window, x: x, y: y)
        }
        precondition(opened == 0, "a click outside the Open Heinzel capsule opened the app (\(opened))")
        // The capsule itself opens it: somewhere along the name row, right of the name.
        for x in stride(from: 120.0, through: 360.0, by: 8.0) where opened == 0 {
            for y in stride(from: 30.0, through: 50.0, by: 4.0) where opened == 0 { click(window, x: x, y: y) }
        }
        precondition(opened == 1, "the Open Heinzel capsule did not open the app (\(opened))")
        window.close()
        print("PASS header-hit-area")
    }

    /// The page's messages are parsed strictly: a path, a link and an act must be what the app accepts.
    static func messages() {
        typealias M = MenuBarPageMessage
        precondition(M.parse(["type": "open", "path": "/heinzel/x"]) == .open(path: "/heinzel/x"), "open path")
        for bad in ["heinzel", "//evil.example", "/a\\b", ""] {
            precondition(M.parse(["type": "open", "path": bad]) == nil, "bad path \(bad)")
        }
        precondition(M.parse(["type": "open-url", "url": "https://calendar.google.com/x"]) == .openURL(URL(string: "https://calendar.google.com/x")!), "https")
        for bad in ["http://calendar.example", "file:///etc/passwd", "javascript:alert(1)", "heinzel://app/workspace"] {
            precondition(M.parse(["type": "open-url", "url": bad]) == nil, "bad url \(bad)")
        }
        for act in ["late", "extend", "ended", "gonext"] { precondition(M.parse(["type": "attention", "act": act]) == .attention(act: act), act) }
        precondition(M.parse(["type": "attention", "act": "ended", "id": "a1", "rev": 3]) == .attention(act: "ended", id: "a1", rev: 3), "the countdown it was shown for")
        precondition(M.parse(["type": "attention", "act": "mute"]) == nil && M.parse(["type": "attention"]) == nil, "unknown acts")
        precondition(M.parse(["type": "height", "value": 480.0]) == .height(480) && M.parse(["type": "height", "value": Double.nan]) == nil, "height")
        let sections: [String: Any] = ["type": "sections", "items": [["id": "clock:zones", "title": "World clock", "plugin": "World Clock", "size": "medium", "order": 100]]]
        precondition(M.parse(sections) == .sections([MenuBarPluginSection(id: "clock:zones", title: "World clock", plugin: "World Clock", size: "medium", order: 100)]), "sections")
        let needs: [String: Any] = ["type": "needs", "items": [
            ["id": "s1", "kind": "schedule", "session": "bruno", "name": "Bruno", "title": "Bruno wants to check in", "detail": "Weekdays", "rev": "1"],
            ["id": "d1", "kind": "draft", "name": "x", "title": "t", "detail": "d", "rev": "1"],
        ]]
        if case .needs(let items) = M.parse(needs)! { precondition(items.map(\.id) == ["s1"], "the page cannot add a draft") } else { preconditionFailure("needs") }
        precondition(M.parse(["type": "needs-result", "id": "s1", "ok": false, "message": "The terms changed."]) == .needsResult(id: "s1", ok: false, message: "The terms changed."), "result")
        precondition(M.parse("nonsense") == nil && M.parse(["type": "unknown"]) == nil, "garbage")
        let script = MenuBarPageScript.dispatch(["decide": ["id": "s1", "approve": true]])!
        precondition(script == "window.dispatchEvent(new CustomEvent('heinzel:panel', { detail: {\"decide\":{\"approve\":true,\"id\":\"s1\"}} }));", script)
        print("PASS page messages")
    }

    static func run() {
        assertContrast()
        messages()
        MenuBarPageReopen.run()
        headerHitArea()
        let suite = UserDefaults(suiteName: "MenuBarPanelHarness.\(UUID())")!

        for appearance in [NSAppearance.Name.aqua, .darkAqua] {
            let suffix = appearance == .aqua ? "light" : "dark"
            let transport = Transport()
            let composer = composer(suffix, transport)
            let column = chat(composer, suite: suite)
            let window = window(column, appearance: appearance, width: 290)
            until("default recipient") { composer.recipientID == "helmi" }
            snapshot(window, "chat-column-empty-\(suffix)")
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
                snapshot(window, "chat-column-typed-\(suffix)")
                // The card around the field is the card colour (the pixel right of the field's text, inside the card).
                opaqueCard(window, scheme: .light, appearance: appearance, x: 16 + 290 - 14, y: 16 + 36 + 6 + 14 + 70)
                // Return sends to the default Heinzel.
                key(window, code: 36, characters: "\r")
                until("return sends") { transport.requests.count == 1 }
                precondition(transport.requests[0].recipientID == "helmi" && transport.requests[0].text == "First line\nsecond")
                print("PASS return-sends")
                snapshot(window, "window-sending-\(suffix)")
                transport.inbox[0]()
                settle()
                snapshot(window, "window-sent-\(suffix)")
                transport.replies[0].resume(returning: .accepted)
                until("replied") { composer.accepted }
                settle()
                // Escape closes the panel.
                window.makeFirstResponder(text)
                key(window, code: 53, characters: "\u{1b}")
                until("escape closes") { closed == 1 }
                print("PASS escape-closes")
                composer.newPrompt()
                composer.recipientID = "bruno"
                composer.text = "Will fail"
                composer.startSend()
                until("second send") { transport.requests.count == 2 }
                transport.replies[1].resume(returning: .signIn)
                until("failed") { !composer.sending }
                settle()
                snapshot(window, "window-failed-\(suffix)")
            } else {
                composer.text = "Summarise my afternoon"
                settle()
                snapshot(window, "chat-column-typed-\(suffix)")
                opaqueCard(window, scheme: .dark, appearance: appearance, x: 16 + 290 - 14, y: 16 + 36 + 6 + 14 + 70)
            }
            window.close()
            windows(appearance: appearance)
            settings(appearance: appearance)
            parts(appearance: appearance)
        }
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
