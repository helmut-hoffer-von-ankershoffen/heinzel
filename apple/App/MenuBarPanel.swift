#if os(macOS)
import AppKit
import SwiftUI
import WebKit

/// The selected workspace's page, kept by the retained workspace host; the menu bar panel borrows its session.
@MainActor
final class MenuBarWorkspaceLink {
    static let shared = MenuBarWorkspaceLink()
    weak var navigation: Navigation?
}

// MARK: - Palette

/// The panel's solid surface and its text colours: the web app's default tokens (`web/src/index.css`), so the native
/// chrome and the calendar page are one surface. The panel follows the Mac's appearance, never the workspace's mode.
/// Nothing that carries text here is translucent, and no system secondary colour is used on it.
struct MenuBarPalette {
    enum Role: CaseIterable { case surface, card, ink, sub, rule, accent, ok, warn, bad }

    /// sRGB values as 0xRRGGBB.
    static func hex(_ role: Role, _ scheme: ColorScheme) -> UInt32 {
        let dark = scheme == .dark
        switch role {
        case .surface: return dark ? 0x18231E : 0xFAF8F3
        case .card: return dark ? 0x213128 : 0xFFFDF8
        case .ink: return dark ? 0xE9EDE5 : 0x263B32
        case .sub: return dark ? 0xB4C3B5 : 0x56675E
        case .rule: return dark ? 0x405347 : 0xD8DDD3
        case .accent: return dark ? 0xFFB398 : 0xA64028
        case .ok: return dark ? 0x7CC39A : 0x1F7444
        case .warn: return dark ? 0xE0B45F : 0x8A5C00
        case .bad: return dark ? 0xE5806F : 0xB4372D
        }
    }

    static func color(_ role: Role, _ scheme: ColorScheme) -> Color {
        let value = hex(role, scheme)
        return Color(.sRGB, red: Double((value >> 16) & 255) / 255, green: Double((value >> 8) & 255) / 255,
                     blue: Double(value & 255) / 255, opacity: 1)
    }

    /// WCAG 2.1 contrast ratio of two roles in one scheme.
    static func contrast(_ a: Role, _ b: Role, _ scheme: ColorScheme) -> Double {
        func luminance(_ value: UInt32) -> Double {
            func channel(_ shift: UInt32) -> Double {
                let c = Double((value >> shift) & 255) / 255
                return c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4)
            }
            return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0)
        }
        let first = luminance(hex(a, scheme)), second = luminance(hex(b, scheme))
        return (max(first, second) + 0.05) / (min(first, second) + 0.05)
    }

    let surface, card, ink, sub, rule, accent, ok, warn, bad: Color

    init(_ scheme: ColorScheme) {
        surface = Self.color(.surface, scheme); card = Self.color(.card, scheme)
        ink = Self.color(.ink, scheme); sub = Self.color(.sub, scheme); rule = Self.color(.rule, scheme)
        accent = Self.color(.accent, scheme); ok = Self.color(.ok, scheme)
        warn = Self.color(.warn, scheme); bad = Self.color(.bad, scheme)
    }
}

/// An outlined action on the card colour: the panel's one button look. `expands` fills the row; `selected` draws the
/// accent as its border (the minutes chooser).
struct MenuBarButtonStyle: ButtonStyle {
    var expands = true
    var selected = false
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let palette = MenuBarPalette(scheme)
        configuration.label
            .font(.system(size: 13, weight: .medium))
            .foregroundStyle(enabled ? palette.ink : palette.sub)
            .frame(maxWidth: expands ? .infinity : nil, minHeight: 28)
            .padding(.horizontal, expands ? 0 : 10)
            .background(palette.card, in: RoundedRectangle(cornerRadius: 8))
            .overlay { RoundedRectangle(cornerRadius: 8).strokeBorder(selected ? palette.accent : palette.rule, lineWidth: selected ? 2 : 1) }
            .opacity(configuration.isPressed ? 0.8 : 1)
            .contentShape(RoundedRectangle(cornerRadius: 8))
    }
}

/// The only picture in the panel: a Heinzel's head, or the menu bar glyph while none is known.
struct MenuBarHead: View {
    let image: NSImage?
    let size: CGFloat
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Group {
            if let image {
                Image(nsImage: image).resizable().scaledToFit()
            } else {
                // Until the Heinzel's own look is known: the coloured Heinzel of the status item, never a grey template.
                Image(nsImage: Self.fallback).renderingMode(.original).resizable().scaledToFit()
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// The image while no look is known.
    static var fallback: NSImage { MenuBarIconImage.colour }
}

/// A section's title row: the head, the title, and at the right the Heinzel it is with.
struct MenuBarSectionHeader: View {
    let title: String
    let detail: String?
    let head: NSImage?
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        HStack(spacing: 8) {
            MenuBarHead(image: head, size: 28)
            Text(title).font(.system(size: 15, weight: .semibold)).foregroundStyle(palette.ink)
            Spacer(minLength: 0)
            if let detail { Text(detail).font(.system(size: 12)).foregroundStyle(palette.sub) }
        }
        .frame(height: 28)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(detail.map { "\(title), \($0)" } ?? title)
        .accessibilityAddTraits(.isHeader)
    }
}

/// One card for a state the panel cannot show its content in (the workspace is down or its status is old).
struct MenuBarNotice: View {
    let title: String
    let detail: String
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle").font(.system(size: 14))
                .foregroundStyle(palette.warn).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .semibold)).foregroundStyle(palette.ink)
                Text(detail).font(.system(size: 12)).foregroundStyle(palette.sub)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(palette.rule, lineWidth: 1) }
        .accessibilityElement(children: .combine)
    }
}

/// The page column when it cannot show the page: the reason, Try again and Open Heinzel, never a blank area.
struct MenuBarPageUnavailable: View {
    let reason: String?
    let retry: () -> Void
    let open: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            MenuBarNotice(title: "Calendar and widgets unavailable",
                          detail: reason ?? MenuBarPageFailure.empty.message)
            HStack(spacing: 8) {
                Button("Try again", action: retry).buttonStyle(MenuBarButtonStyle(expands: false))
                Button("Open Heinzel", action: open).buttonStyle(MenuBarButtonStyle(expands: false))
            }
        }
    }
}

// MARK: - Buttons and labels

/// The window's one filled button: Send, Join, Approve. The accent on the surface already reads at 4.5:1, so the
/// label is drawn in the surface colour.
struct MenuBarFilledButtonStyle: ButtonStyle {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let palette = MenuBarPalette(scheme)
        configuration.label
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(palette.surface)
            .padding(.horizontal, 14)
            .frame(minHeight: 32)
            .background(enabled ? palette.accent : palette.sub, in: RoundedRectangle(cornerRadius: 8))
            .opacity(configuration.isPressed ? 0.85 : 1)
            .contentShape(RoundedRectangle(cornerRadius: 8))
    }
}

/// A 11 pt upper-case label over a block.
struct MenuBarLabel: View {
    let text: String
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Text(text.uppercased()).font(.system(size: 11, weight: .semibold)).foregroundStyle(MenuBarPalette(scheme).sub)
            .accessibilityAddTraits(.isHeader)
    }
}

/// A card: the card colour, a 1 pt rule and a radius of 12.
extension View {
    func menuBarCard(_ palette: MenuBarPalette, padding: CGFloat = 12) -> some View {
        self.padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(palette.card, in: RoundedRectangle(cornerRadius: 12))
            .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(palette.rule, lineWidth: 1) }
    }
}

/// A Heinzel's portrait, or a glyph while none is known.
struct MenuBarPortrait: View {
    let heinzel: WidgetHeinzel?
    let size: CGFloat
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Group {
            if let image = heinzel?.portraitImage {
                image.resizable().scaledToFit().clipShape(Circle())
            } else {
                Image(systemName: "person.crop.circle.fill").resizable().scaledToFit()
                    .foregroundStyle(MenuBarPalette(scheme).sub)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

// MARK: - Header

/// The window's head: one button (the Heinzel that keeps the calendar, its name, "Open Heinzel ⌘O" and the line under
/// it) and, at the right, Settings. A click on the block or ⌘O opens the main window.
struct MenuBarHeader: View {
    let name: String
    let head: NSImage?
    let workspace: String
    let status: String
    var statusIsWarning = false
    /// What needs attention, by name; nil when nothing does.
    var attention: String? = nil
    /// Opens what fixes it.
    var fix: (() -> Void)? = nil
    let open: () -> Void
    let settings: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        HStack(alignment: .center, spacing: 12) {
            HStack(spacing: 12) {
                MenuBarHead(image: head, size: 44)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 10) {
                        Text(name).font(.system(size: 20, weight: .semibold)).foregroundStyle(palette.ink)
                        // Only this capsule opens the app (and ⌘O): its hit area and its accessibility frame are its own.
                        Button(action: open) {
                            Text("Open Heinzel ⌘O").font(.system(size: 13, weight: .medium)).foregroundStyle(palette.ink)
                                .padding(.horizontal, 10).frame(height: 26)
                                .fixedSize()
                                .background(palette.card, in: Capsule())
                                .overlay { Capsule().strokeBorder(palette.rule, lineWidth: 1) }
                                .contentShape(Capsule())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Open Heinzel")
                        .accessibilityIdentifier("menuBarOpen")
                    }
                    HStack(spacing: 0) {
                        Text("keeps your calendar · \(workspace) · ").foregroundStyle(palette.sub)
                        if let attention, let fix {
                            // What needs attention, by name; a click opens the Heinzel (or the app) that fixes it.
                            Button(action: fix) {
                                Text("\(status): \(attention) ›").foregroundStyle(palette.warn).underline()
                            }
                            .buttonStyle(.plain)
                            .help("\(attention). Click to open it.")
                            .accessibilityLabel("\(status): \(attention)")
                            .accessibilityHint("Opens what needs attention")
                            .accessibilityIdentifier("menuBarAttention")
                        } else {
                            Text(status).foregroundStyle(statusIsWarning ? palette.warn : palette.sub)
                        }
                    }
                    .font(.system(size: 13))
                    .lineLimit(1)
                }
                .accessibilityElement(children: .contain)
                Spacer(minLength: 0)
            }
            Button(action: settings) {
                Label("Settings", systemImage: "gearshape").labelStyle(.titleAndIcon)
            }
            .buttonStyle(MenuBarButtonStyle(expands: false))
            .fixedSize()
            .accessibilityIdentifier("menuBarSettings")
        }
        .frame(height: 76)
    }
}

/// The row under the header while the countdown window is put away: the only way back to that window.
struct MenuBarCountdownRow: View {
    let line: String
    /// Where the next meeting is, one short line under `line`, and that place in full for the tooltip and VoiceOver.
    var place: String? = nil
    var placeFull: String? = nil
    let head: NSImage?
    var buttonTitle = "Show countdown window"
    let show: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        HStack(spacing: 10) {
            MenuBarHead(image: head, size: 28)
            VStack(alignment: .leading, spacing: 1) {
                Text(line).font(.system(size: 15, weight: .semibold).monospacedDigit()).foregroundStyle(palette.ink)
                if let place {
                    Text(place).font(.system(size: 12)).foregroundStyle(palette.sub)
                        .lineLimit(1).truncationMode(.tail)
                        .help(placeFull ?? place)
                        .accessibilityLabel("Location: \(placeFull ?? place)")
                }
            }
            Spacer(minLength: 0)
            Button(buttonTitle, action: show)
                .buttonStyle(MenuBarButtonStyle(expands: false)).fixedSize()
                .accessibilityIdentifier("menuBarCountdownShow")
        }
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity, minHeight: 48)
        .background(palette.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(palette.rule, lineWidth: 1) }
        .accessibilityElement(children: .contain)
    }
}

// MARK: - The menu bar item

/// The menu bar's Heinzel in his own colours (red hat, as in the app icon), never tinted as a template: 18 points,
/// drawn from vector at any scale, with a dark rim that keeps him legible on light, dark and tinted menu bars.
@MainActor
enum MenuBarIconImage {
    /// The asset's file, for a probe that runs without the app bundle.
    static let file = "apple/App/Assets.xcassets/MenuBarIconColour.imageset/MenuBarHeinzelColour.svg"

    static let colour: NSImage = {
        let image = (NSImage(named: "MenuBarIconColour") ?? NSImage(contentsOfFile: file) ?? NSImage()).copy() as! NSImage
        image.isTemplate = false
        image.size = NSSize(width: 18, height: 18)
        return isDevVariant ? tinted(image) : image
    }()

    /// "Heinzel Dev" (`make mac-dev`) runs beside the released app; a blue icon tells the two apart in the menu bar.
    static let isDevVariant = Bundle.main.bundleIdentifier == "team.heinzel.apple.dev"

    static func tinted(_ image: NSImage) -> NSImage {
        NSImage(size: image.size, flipped: false) { rect in
            image.draw(in: rect)
            NSColor.systemBlue.withAlphaComponent(0.75).set()
            rect.fill(using: .sourceAtop)
            return true
        }
    }
}

/// The menu bar item: the icon with the time left in the running meeting, or the countdown, beside it. It names no
/// meeting, not to VoiceOver either: that is read aloud, whoever is in the room.
struct MenuBarCountdownLabel: View {
    /// `CountdownModel.menuBarText`; nil shows the icon alone.
    let countdown: String?
    let status: String

    var body: some View {
        HStack(spacing: 4) {
            Image(nsImage: MenuBarIconImage.colour).renderingMode(.original)
            // The time keeps the menu bar's own text colour.
            if let countdown { Text(countdown).monospacedDigit() }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Heinzelmännchen, \(status)" + (countdown.map { ", countdown \($0)" } ?? ""))
        .accessibilityHint("Click for chat and your calendar. Right-click for workspaces and Settings.")
    }
}

// MARK: - Chat column

/// "Chat with": the Heinzel the message goes to, with its portrait and state. A click opens the list.
struct MenuBarRecipientPicker: View {
    @Bindable var composer: NativePromptComposer
    var recent: [WidgetHeinzel] = []
    var choose: (String) -> Void = { _ in }
    @Environment(\.colorScheme) private var scheme

    private var choices: [WidgetHeinzel] { composer.roster.filter { $0.state != "retired" } }
    private var current: WidgetHeinzel? { choices.first { $0.id == composer.recipientID } }
    private var name: String { composer.pending?.recipientName ?? current?.name ?? "Choose a Heinzel" }

    var body: some View {
        let palette = MenuBarPalette(scheme)
        VStack(alignment: .leading, spacing: 6) {
            MenuBarLabel(text: "Chat with")
            if composer.pending != nil {
                label(palette, chevron: false)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Sending to \(name)")
            } else if choices.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    Text("No Heinzels yet").font(.system(size: 15, weight: .semibold)).foregroundStyle(palette.ink)
                    Text("Create one in Heinzel").font(.system(size: 12)).foregroundStyle(palette.sub)
                }
                .frame(height: 36, alignment: .leading)
                .menuBarCard(palette)
            } else {
                Menu {
                    if !recent.isEmpty {
                        Section("Recent chats") { recipientButtons(recent) }
                        Divider()
                    }
                    recipientButtons(choices.filter { item in !recent.contains { $0.id == item.id } })
                    if composer.pageCount >= 50 || composer.page > 0 {
                        Divider()
                        Button("Previous Heinzels") { composer.page -= 1 }.disabled(composer.page == 0)
                        Button("More Heinzels") { composer.page += 1 }.disabled(composer.pageCount < 50)
                    }
                } label: {
                    label(palette, chevron: true)
                }
                .menuStyle(.button)
                .buttonStyle(.plain)
                .menuIndicator(.hidden)
                .accessibilityLabel("Chat with")
                .accessibilityValue(name)
                .accessibilityIdentifier("menuBarQuickEntryRecipient")
            }
        }
    }

    private func recipientButtons(_ items: [WidgetHeinzel]) -> some View {
        ForEach(items) { item in
            Button { choose(item.id) } label: {
                let line = "\(item.name) · \(item.status)"
                if item.id == composer.recipientID { Label(line, systemImage: "checkmark") } else { Text(line) }
            }
        }
    }

    private func label(_ palette: MenuBarPalette, chevron: Bool) -> some View {
        HStack(spacing: 10) {
            MenuBarPortrait(heinzel: current, size: 36)
            VStack(alignment: .leading, spacing: 1) {
                Text(name).font(.system(size: 15, weight: .semibold)).foregroundStyle(palette.ink)
                Text(composer.pending != nil ? "Sending…" : (current?.status ?? "")).font(.system(size: 12))
                    .foregroundStyle(palette.sub)
            }
            Spacer(minLength: 0)
            if chevron {
                Image(systemName: "chevron.up.chevron.down").font(.system(size: 12)).foregroundStyle(palette.sub)
            }
        }
        .frame(height: 36)
        .menuBarCard(palette, padding: 12)
        .contentShape(RoundedRectangle(cornerRadius: 12))
    }
}

struct QuickChatLayout<Content: View>: View {
    let workspace: String
    @ViewBuilder let content: () -> Content
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        VStack(alignment: .leading, spacing: 12) {
            Label(workspace, systemImage: "square.grid.2x2")
                .font(.subheadline.weight(.medium)).foregroundStyle(palette.sub)
                .accessibilityLabel("Workspace, \(workspace)")
            content()
        }
        .padding(16)
        .frame(width: 408)
        .fixedSize(horizontal: false, vertical: true)
        .background(palette.surface)
    }
}

enum QuickChatCapture {
    case area, window
    enum Result { case image(Data), cancelled, failed(String) }
}

/// The editor's own window is the only one hidden while selecting a screenshot.
@MainActor
private final class QuickChatEditorHost {
    weak var anchor: NSView?
}

private struct QuickChatEditorAnchor: NSViewRepresentable {
    let host: QuickChatEditorHost
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        host.anchor = view
        return view
    }
    func updateNSView(_ view: NSView, context: Context) { host.anchor = view }
}

struct QuickChatAttachment: View {
    @Bindable var composer: NativePromptComposer

    var body: some View {
        if composer.screenshotData != nil || composer.pending?.screenshotID != nil {
            HStack(spacing: 8) {
                if let data = composer.screenshotData, let image = NSImage(data: data) {
                    Image(nsImage: image).resizable().scaledToFit().frame(width: 72, height: 44)
                        .accessibilityLabel("Screenshot preview")
                }
                VStack(alignment: .leading) {
                    Text("Screenshot attached").font(.callout.weight(.medium))
                    if let target = composer.screenshotDestination {
                        Text("Included when you send to \(target).").font(.caption)
                    }
                }
                Spacer(minLength: 0)
                if composer.pending == nil && !composer.sending {
                    Button { composer.removeScreenshot() } label: { Image(systemName: "xmark.circle") }
                        .help("Remove screenshot").accessibilityLabel("Remove screenshot")
                }
            }
        }
    }
}

/// The message field: a text editor, Send and the line under it. The recipient is the picker's.
struct MenuBarQuickEntry: View {
    @Bindable var composer: NativePromptComposer
    let scope: String
    let openChat: (NativePromptRequest) -> Void
    let close: () -> Void
    var recents = QuickEntryRecents.shared
    /// A change asks for focus in the field (a roster row was clicked).
    var focusRequest = 0
    var capture: ((QuickChatCapture, NSWindow) async -> QuickChatCapture.Result)?
    @State private var host = QuickChatEditorHost()
    @State private var takingPicture = false
    @State private var toolMessage: String?
    @FocusState private var editing: Bool
    @Environment(\.colorScheme) private var scheme
    private var palette: MenuBarPalette { MenuBarPalette(scheme) }

    private var state: QuickEntryState {
        .of(sending: composer.sending, delivered: composer.delivered, accepted: composer.accepted,
            working: composer.working, message: composer.message)
    }
    private var choices: [WidgetHeinzel] { composer.roster.filter { $0.state != "retired" } }
    private var recipientName: String {
        composer.pending?.recipientName ?? choices.first { $0.id == composer.recipientID }?.name ?? "a Heinzel"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .trailing, spacing: 8) {
                field
                QuickChatAttachment(composer: composer)
                HStack(spacing: 10) {
                    if let capture {
                        if let target = composer.screenshotDestination {
                            tool("Capture an area for \(target)", symbol: "viewfinder") { take(.area, with: capture) }
                            tool("Capture a window for \(target)", symbol: "macwindow") { take(.window, with: capture) }
                        }
                        tool("How to dictate", symbol: "mic") { dictate() }
                    }
                    Spacer(minLength: 0)
                    sendButton
                }
                if let toolMessage { Text(toolMessage).font(.caption).foregroundStyle(palette.warn) }
            }
            .menuBarCard(palette)
            status
        }
        .onAppear {
            chooseDefault()
            editing = true
        }
        .onChange(of: focusRequest) { _, _ in editing = true }
        .onChange(of: composer.roster) { _, _ in chooseDefault() }
        .task(id: "\(composer.recipientID)-\(composer.screenshotData != nil)-\(composer.catalogAvailable)-\(focusRequest)") {
            if capture != nil, composer.screenshotData == nil { await composer.checkScreenshots() }
        }
        .onChange(of: state) { _, next in
            if let text = next.announcement { AccessibilityNotification.Announcement(text).post() }
        }
        .onExitCommand(perform: close)
        .privacySensitive()
    }

    private var field: some View {
        ZStack(alignment: .topLeading) {
            if composer.text.isEmpty {
                Text("What can I help you with?")
                    .font(.system(size: 15))
                    .foregroundStyle(palette.sub)
                    .padding(.horizontal, 5).padding(.vertical, 1)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
            TextEditor(text: $composer.text)
                .font(.system(size: 15))
                .foregroundStyle(palette.ink)
                .scrollContentBackground(.hidden)
                .frame(minHeight: 96, maxHeight: 220)
                .fixedSize(horizontal: false, vertical: true)
                .background(QuickChatEditorAnchor(host: host))
                .focused($editing)
                .disabled(composer.pending != nil || composer.sending)
                .accessibilityLabel("Message to a Heinzel")
                .accessibilityHint("Return sends. Shift-Return adds a new line. Escape closes.")
                .accessibilityIdentifier("menuBarQuickEntryText")
                .onKeyPress(keys: [.return], phases: .down) { press in
                    let flags = press.modifiers
                    switch QuickEntryKey.action(shift: flags.contains(.shift), option: flags.contains(.option),
                                                command: flags.contains(.command), control: flags.contains(.control)) {
                    case .send:
                        if !takingPicture { composer.startSend() }
                        return .handled
                    case .newline, .ignore:
                        return .ignored
                    }
                }
        }
    }

    private func tool(_ name: String, symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: symbol).frame(width: 26, height: 26) }
            .buttonStyle(.borderless)
            .help(name).accessibilityLabel(name)
            .disabled(takingPicture || composer.pending != nil || composer.sending)
    }

    private func dictate() {
        editing = true
        toolMessage = "Press the microphone key or your Mac’s Dictation shortcut. Review the words, then press Return."
    }

    private func take(_ kind: QuickChatCapture,
                      with capture: @escaping (QuickChatCapture, NSWindow) async -> QuickChatCapture.Result) {
        guard !takingPicture, let window = host.anchor?.window, window.isKeyWindow else { return }
        let recipient = composer.recipientID
        takingPicture = true
        toolMessage = nil
        Task { @MainActor in
            defer { takingPicture = false }
            guard await composer.checkScreenshots(), composer.recipientID == recipient else {
                toolMessage = "This chat can’t accept screenshots right now."
                return
            }
            let result = await capture(kind, window)
            guard host.anchor?.window === window, composer.scope == scope, composer.recipientID == recipient,
                  composer.pending == nil, !composer.sending else { return }
            switch result {
            case .image(let data):
                if !composer.attachScreenshot(data) { toolMessage = "Choose a smaller screenshot (up to 20 MiB)." }
            case .failed(let reason): toolMessage = reason
            case .cancelled: break
            }
            editing = true
        }
    }

    private var sendButton: some View {
        Button {
            composer.startSend()
        } label: {
            if composer.sending && !composer.delivered {
                ProgressView().controlSize(.small).frame(width: 60)
            } else {
                Text(composer.pending == nil ? "Send ↩" : "Retry ↩")
            }
        }
        .buttonStyle(MenuBarFilledButtonStyle())
        .disabled(takingPicture || !composer.canSend)
        .help("Send (Return)")
        .accessibilityLabel(composer.pending == nil ? "Send" : "Retry sending")
        .accessibilityIdentifier("menuBarQuickEntrySend")
    }

    private var delivery: String {
        switch state {
        case .replied: "Sent. \(recipientName) replied."
        case .working: "Sent. \(recipientName) is still working on it."
        default: "Sent to \(recipientName)."
        }
    }

    @ViewBuilder private var status: some View {
        switch state {
        case .composing:
            Text(composer.catalogAvailable ? "Return sends · ⇧Return new line"
                 : "Heinzels are temporarily unavailable. Your draft is kept.")
                .font(.system(size: 12)).foregroundStyle(palette.sub)
        case .sending:
            Label("Sending…", systemImage: "paperplane").font(.system(size: 12)).foregroundStyle(palette.sub)
        case .sent, .working, .replied:
            HStack(spacing: 8) {
                Label(delivery, systemImage: "checkmark.circle.fill")
                    .foregroundStyle(palette.ok)
                Spacer(minLength: 0)
                chatLink
                if !composer.sending {
                    Button("New") { composer.newPrompt(); editing = true }
                        .buttonStyle(.link).foregroundStyle(palette.accent)
                        .accessibilityLabel("Write a new message")
                }
            }
            .font(.system(size: 12))
            .tint(palette.accent)
        case .failed(let message):
            VStack(alignment: .leading, spacing: 4) {
                Label("Not sent. \(message)", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(palette.warn)
                    .fixedSize(horizontal: false, vertical: true)
                if composer.pending != nil {
                    HStack {
                        chatLink
                        Spacer(minLength: 0)
                        Button("Discard") { composer.discardPending() }
                            .buttonStyle(.link).foregroundStyle(palette.accent)
                            .accessibilityLabel("Discard the saved message")
                    }
                }
            }
            .font(.system(size: 12))
            .tint(palette.accent)
            .accessibilityIdentifier("menuBarQuickEntryResult")
        }
    }

    @ViewBuilder private var chatLink: some View {
        if let request = composer.pending {
            Button("Open chat") { openChat(request) }
                .buttonStyle(.link).foregroundStyle(palette.accent)
                .accessibilityLabel("Open the chat with \(request.recipientName)")
        }
    }

    private func chooseDefault() {
        guard composer.pending == nil, !composer.mustChoose, !choices.contains(where: { $0.id == composer.recipientID }) else { return }
        if composer.screenshotData != nil { composer.address(nil); return }
        composer.recipientID = QuickEntryTarget.defaultRecipient(roster: composer.roster,
                                                                remembered: recents.recipients(scope: scope, roster: choices).first?.id) ?? ""
    }
}

// MARK: - Needs you

/// What the buttons of a "Needs you" card do.
struct MenuBarNeedActions {
    var approve: (MenuBarNeed) -> Void = { _ in }
    var notNow: (MenuBarNeed) -> Void = { _ in }
    var open: (MenuBarNeed) -> Void = { _ in }
    var minutes: (Int) -> Void = { _ in }
}

/// One card: who and what, then the buttons. A countdown message waiting for approval says "Send" (or "Decline").
struct MenuBarNeedCard: View {
    let need: MenuBarNeed
    let head: WidgetHeinzel?
    var primary = "Approve"
    var busy = false
    /// The text of a failure ("The terms changed. Open the chat to review.").
    var failure: String?
    /// The minutes chooser of a "running late" message.
    var minutes: Int?
    let actions: MenuBarNeedActions
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                MenuBarPortrait(heinzel: head, size: 28)
                VStack(alignment: .leading, spacing: 2) {
                    Text(need.title).font(.system(size: 14, weight: .semibold)).foregroundStyle(palette.ink)
                        .lineLimit(1)
                    Text(need.detail).font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                Button { actions.open(need) } label: {
                    Image(systemName: "chevron.right").font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.sub).frame(width: 24, height: 28)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(need.isDraft ? "Open the countdown window" : "Open the chat")
            }
            if let minutes {
                HStack(spacing: 6) {
                    Text("Minutes late").font(.system(size: 12)).foregroundStyle(palette.sub)
                    ForEach([1, 5, 10, 15], id: \.self) { value in
                        Button("\(value)") { actions.minutes(value) }
                            .buttonStyle(MenuBarButtonStyle(selected: value == minutes))
                            .frame(width: 36)
                            .accessibilityLabel("\(value) minutes")
                            .accessibilityAddTraits(value == minutes ? .isSelected : [])
                    }
                }
            }
            if let failure {
                Text(failure).font(.system(size: 12)).foregroundStyle(palette.warn)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                Button(primary) { actions.approve(need) }.buttonStyle(MenuBarFilledButtonStyle()).disabled(busy)
                Button("Not now") { actions.notNow(need) }.buttonStyle(MenuBarButtonStyle(expands: false)).fixedSize()
                    .disabled(busy)
                Spacer(minLength: 0)
            }
        }
        .menuBarCard(palette, padding: 10)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("\(need.title). \(need.detail)")
    }
}

/// The "Needs you" block: at most three cards and a line for the rest.
struct MenuBarNeedsView: View {
    let items: [MenuBarNeed]
    let more: Int
    let roster: [WidgetHeinzel]
    var busy: Set<String> = []
    var failures: [String: String] = [:]
    var chooser: Int?
    var primary: (MenuBarNeed) -> String = { _ in "Approve" }
    let actions: MenuBarNeedActions
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                MenuBarLabel(text: "Needs you · \(items.count + more)")
                ForEach(items) { need in
                    MenuBarNeedCard(need: need, head: roster.first { $0.id == need.session }, primary: primary(need),
                                    busy: busy.contains(need.id), failure: failures[need.id],
                                    minutes: need.isDraft ? chooser : nil, actions: actions)
                }
                if more > 0 {
                    Text("and \(more) more in Heinzel").font(.system(size: 12)).foregroundStyle(MenuBarPalette(scheme).sub)
                }
            }
        }
    }
}

// MARK: - Roster

/// The Heinzels: always open. A click on a row picks that one to chat with; the arrow opens its chat.
struct MenuBarRoster: View {
    let roster: [WidgetHeinzel]
    let awake: Int
    let selected: String
    /// Heinzels that already show under "Needs you" are not marked a second time.
    var excluding: Set<String> = []
    var locked = false
    let pick: (String) -> Void
    let open: (String) -> Void
    @Environment(\.colorScheme) private var scheme

    static let rowHeight: CGFloat = 44
    static let scrollsAbove = 6

    private var rows: [WidgetHeinzel] { roster.filter { $0.state != "retired" } }

    var body: some View {
        let palette = MenuBarPalette(scheme)
        VStack(alignment: .leading, spacing: 6) {
            MenuBarLabel(text: "Heinzels · \(awake) awake")
            if rows.isEmpty {
                Text("No Heinzels yet").font(.system(size: 13)).foregroundStyle(palette.sub)
            } else {
                let list = VStack(spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, item in
                        row(item, palette)
                        if index < rows.count - 1 { Rectangle().fill(palette.rule).frame(height: 1) }
                    }
                }
                if rows.count > Self.scrollsAbove {
                    ScrollView { list }.frame(height: 264)
                        .menuBarCard(palette, padding: 0)
                } else {
                    list.menuBarCard(palette, padding: 0)
                }
            }
        }
    }

    /// The state in words, with the scheduled time only for a wake still ahead.
    private func stateLine(_ item: WidgetHeinzel) -> String {
        guard let wake = item.upcomingWake(after: .now) else { return item.status }
        return "\(item.status) · \(WidgetHeinzel.scheduleText(wake, now: .now))"
    }

    private func row(_ item: WidgetHeinzel, _ palette: MenuBarPalette) -> some View {
        HStack(spacing: 8) {
            Button { pick(item.id) } label: {
                HStack(spacing: 8) {
                    MenuBarPortrait(heinzel: item, size: 28)
                    VStack(alignment: .leading, spacing: 0) {
                        HStack(spacing: 4) {
                            Text(item.name).font(.system(size: 14)).foregroundStyle(palette.ink)
                            if item.id == selected {
                                Image(systemName: "checkmark").font(.system(size: 11, weight: .semibold))
                                    .foregroundStyle(palette.accent).accessibilityHidden(true)
                            }
                        }
                        Text(excluding.contains(item.id) ? "Waiting in Needs you" : stateLine(item))
                            .font(.system(size: 12))
                            .foregroundStyle(item.widgetPriority == 0 ? palette.warn : palette.sub)
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(locked)
            .accessibilityLabel("\(item.name), \(item.status)")
            .accessibilityHint("Chat with \(item.name)")
            .accessibilityAddTraits(item.id == selected ? .isSelected : [])
            Button { open(item.id) } label: {
                Image(systemName: "chevron.right").font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.sub).frame(width: 24, height: 28)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open the chat with \(item.name) in Heinzel")
        }
        .padding(.horizontal, 10)
        .frame(height: Self.rowHeight)
    }
}

/// The Chat column: the recipient, the field, what needs approval and the Heinzels. Drawn by the window and, alone,
/// by the Quick Chat window.
struct MenuBarChatColumn: View {
    @Bindable var composer: NativePromptComposer
    let scope: String
    let roster: [WidgetHeinzel]
    let awake: Int
    var showNeeds = true
    var showRoster = true
    var needs: (items: [MenuBarNeed], more: Int) = ([], 0)
    var busy: Set<String> = []
    var failures: [String: String] = [:]
    var chooser: Int?
    var primary: (MenuBarNeed) -> String = { _ in "Approve" }
    let actions: MenuBarNeedActions
    let openChat: (NativePromptRequest) -> Void
    let openRoster: (String) -> Void
    let close: () -> Void
    var recents = QuickEntryRecents.shared
    var capture: ((QuickChatCapture, NSWindow) async -> QuickChatCapture.Result)?
    var reopenFocus = 0
    @State private var focus = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            MenuBarRecipientPicker(composer: composer, recent: recents.recipients(scope: scope, roster: composer.roster)) {
                composer.address($0)
                focus += 1
            }
            .disabled(composer.sending)
            MenuBarQuickEntry(composer: composer, scope: scope, openChat: openChat, close: close, recents: recents,
                              focusRequest: focus + reopenFocus, capture: capture)
            if showNeeds {
                MenuBarNeedsView(items: needs.items, more: needs.more, roster: roster, busy: busy, failures: failures,
                                 chooser: chooser, primary: primary, actions: actions)
            }
            if showRoster {
                MenuBarRoster(roster: roster, awake: awake, selected: composer.recipientID,
                              excluding: Set(needs.items.compactMap(\.session)), locked: composer.pending != nil || composer.sending,
                              pick: { composer.recipientID = $0; focus += 1 }, open: openRoster)
            }
        }
    }
}

// MARK: - Sections page (meetings, calendar and plugin sections)

/// What the workspace's page tells the app through `heinzelMenuBar` (and `heinzelAttention`). Parsing is pure and
/// strict: a paths must start with one slash, a link must be https, an act must be one the countdown knows.
enum MenuBarPageMessage: Equatable {
    case ready
    case height(CGFloat)
    case openCalendar
    case sections([MenuBarPluginSection])
    case needs([MenuBarNeed])
    case needsResult(id: String, ok: Bool, message: String?)
    case open(path: String)
    case openURL(URL)
    /// An act of a card, with the countdown and revision the card was drawn for; nil from an older page.
    case attention(act: String, id: String? = nil, rev: Int? = nil)
    /// The page stopped with a script error (its root error boundary); the error's words.
    case failed(String)

    static let acts: Set<String> = ["late", "extend", "ended", "gonext", "show", "refresh"]

    static func parse(_ body: Any) -> MenuBarPageMessage? {
        guard let body = body as? [String: Any], let type = body["type"] as? String else { return nil }
        switch type {
        case "ready": return .ready
        case "height":
            guard let value = body["value"] as? Double, value.isFinite else { return nil }
            return .height(CGFloat(value))
        case "open-calendar": return .openCalendar
        case "sections":
            return .sections(decode([MenuBarPluginSection].self, body["items"]) ?? [])
        case "needs":
            return .needs((decode([MenuBarNeed].self, body["items"]) ?? []).filter { $0.kind == "schedule" })
        case "needs-result":
            guard let id = body["id"] as? String, let ok = body["ok"] as? Bool else { return nil }
            return .needsResult(id: id, ok: ok, message: body["message"] as? String)
        case "open":
            guard let path = body["path"] as? String, path.hasPrefix("/"), !path.hasPrefix("//"), !path.contains("\\"),
                  path.count <= 512 else { return nil }
            return .open(path: path)
        case "open-url":
            guard let text = body["url"] as? String, let url = URL(string: text), url.scheme == "https",
                  url.host?.isEmpty == false else { return nil }
            return .openURL(url)
        case "attention":
            guard let act = body["act"] as? String, acts.contains(act) else { return nil }
            return .attention(act: act, id: body["id"] as? String, rev: body["rev"] as? Int)
        case "failed":
            let text = (body["message"] as? String).map { String($0.prefix(300)) } ?? ""
            return .failed(text.isEmpty ? "unknown error" : text)
        default: return nil
        }
    }

    private static func decode<T: Decodable>(_ type: T.Type, _ value: Any?) -> T? {
        guard let value, JSONSerialization.isValidJSONObject(value),
              let data = try? JSONSerialization.data(withJSONObject: value) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}

/// The page's address and the panel events it is sent. Pure helpers, probed.
enum MenuBarPageScript {
    /// `window.dispatchEvent(new CustomEvent("heinzel:panel", { detail }))` for a JSON-encodable detail.
    static func dispatch(_ detail: [String: Any]) -> String? {
        guard JSONSerialization.isValidJSONObject(detail),
              let data = try? JSONSerialization.data(withJSONObject: detail, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return nil }
        return "window.dispatchEvent(new CustomEvent('heinzel:panel', { detail: \(text) }));"
    }
}

/// The workspace's page in one web view, kept for the run of the app so the window opens with the last content.
/// It loads only the surface address; every other link leaves for the default browser.
@MainActor @Observable
final class MenuBarSectionsPage: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    static let shared = MenuBarSectionsPage()

    enum Phase: String { case idle, loading, ready, unavailable }
    private(set) var phase = Phase.idle
    /// Why the column shows no page; nil while it loads or draws.
    private(set) var reason: String?
    private(set) var height: CGFloat = 120
    private(set) var needs: [MenuBarNeed] = []
    private(set) var results: [String: (ok: Bool, message: String?)] = [:]
    private(set) var resultsRevision = 0

    /// What the app does with the page's requests; set by the window.
    @ObservationIgnored var openCalendar: () -> Void = {}
    @ObservationIgnored var open: (String) -> Void = { _ in }
    @ObservationIgnored var attention: (String, String?, Int?) -> Void = { _, _, _ in }
    @ObservationIgnored var sections: ([MenuBarPluginSection]) -> Void = { _ in }

    /// The holder the column shows now; each window open makes a new one and the kept web view moves into it.
    @ObservationIgnored private weak var holder: TopPinnedView?
    /// The content height the last probe measured; 0 until a probe saw the page draw.
    @ObservationIgnored private(set) var drawnHeight = 0.0
    /// The window the page's web view is in now; nil before the first load or between windows.
    var hostWindow: NSWindow? { web?.window }

    /// Measures the page now (the probe's script), for the reopen test and the log.
    func probeNow() async -> MenuBarPageProbe? {
        guard let web else { return nil }
        return MenuBarPageProbe.parse(try? await web.evaluateJavaScript(MenuBarPageProbe.script))
    }

    /// An image of what the web view draws now; nil when it cannot draw.
    func snapshotNow() async -> NSImage? {
        guard let web else { return nil }
        return try? await web.takeSnapshot(configuration: nil)
    }
    @ObservationIgnored private var health = MenuBarPageHealth()
    @ObservationIgnored private var probing: Task<Void, Never>?
    @ObservationIgnored private var deadline: Task<Void, Never>?
    @ObservationIgnored private var web: WKWebView?
    @ObservationIgnored private var surface: URL?
    @ObservationIgnored private var key = ""
    @ObservationIgnored private var loadedAt = Date.distantPast
    @ObservationIgnored private var loading: Task<Void, Never>?
    /// Seconds a finished load may take to say "ready", and a load to finish; shorter in tests.
    @ObservationIgnored var readySeconds = 10.0
    @ObservationIgnored var loadSeconds = MenuBarPageHealth.loadSeconds
    /// The page's address, asked afresh on every load and "Try again": a restarted Heinzel has a new session token.
    @ObservationIgnored private var address: (() async -> URL?)?

    /// Loads the page for a scope and mode, or keeps the kept one when nothing changed and it is recent.
    func load(scope: String, mode: String, meetings: String, plugins: String,
              address: @escaping () async -> URL?) {
        let wanted = [scope, mode, meetings, plugins].joined(separator: "|")
        if MenuBarPageHealth.keepsPage(sameKey: wanted == key, ready: phase == .ready,
                                       hosted: web?.window != nil, drawnHeight: drawnHeight,
                                       age: Date().timeIntervalSince(loadedAt)) {
            verify()
            return
        }
        MenuBarPageLog.note("load not kept: same \(wanted == key) phase \(phase.rawValue) window \(web?.window != nil) "
            + "drawn \(Int(drawnHeight))")
        key = wanted
        self.address = address
        health.reset()
        resolve("load")
    }

    /// The person's "Try again": the page loaded afresh, at an address asked anew (owner report of 2026-12-08: Try
    /// again reloaded the old address, whose session token a restarted Heinzel no longer accepts).
    func retry() {
        health.reset()
        guard address != nil else {
            guard let surface else { key = ""; move(.unavailable, "retry without an address", failure: .noAddress); return }
            move(.loading, "retry")
            show(surface)
            return
        }
        resolve("retry")
    }

    /// Asks for the page's address, then loads it; no address is named, never left loading.
    private func resolve(_ why: String) {
        loading?.cancel()
        move(.loading, why)
        let address = address
        loading = Task { @MainActor in
            guard let url = await address?(), !Task.isCancelled else {
                if !Task.isCancelled {
                    key = ""
                    move(.unavailable, "no address", failure: .noAddress)
                }
                return
            }
            show(url)
        }
    }

    private func show(_ url: URL) {
        surface = url
        loadedAt = Date()
        drawnHeight = 0
        let view = web ?? makeWeb()
        web = view
        MenuBarPageLog.note("load \(MenuBarPageLog.address(url))")
        view.load(URLRequest(url: url))
        // A load that never finishes (a hung web process, a page request nobody answers) is named, not left loading.
        expect(seconds: loadSeconds, .timedOut, "load took too long")
    }

    /// Names `failure` (after one reload) when the page has not said ready within `seconds`.
    private func expect(seconds: Double, _ failure: MenuBarPageFailure, _ why: String) {
        deadline?.cancel()
        deadline = Task { @MainActor in
            try? await Task.sleep(for: .seconds(seconds))
            guard !Task.isCancelled, phase == .loading else { return }
            apply(health.failed(failure), why)
        }
    }

    private func move(_ next: Phase, _ why: String, failure: MenuBarPageFailure? = nil) {
        MenuBarPageLog.note("phase \(phase.rawValue) -> \(next.rawValue): \(why)\(failure.map { " (\($0.message))" } ?? "")")
        phase = next
        reason = next == .unavailable ? (failure ?? .empty).message : nil
    }

    /// On every open and after "ready": the column starts at its top, and a page that draws nothing is loaded again
    /// once, then named, never left blank. The sizes go to the log.
    func verify() {
        guard phase == .ready, let web else { return }
        probing?.cancel()
        probing = Task { @MainActor in
            // The page's first answers arrive within a moment of "ready".
            try? await Task.sleep(for: .milliseconds(1500))
            guard !Task.isCancelled, self.web === web else { return }
            _ = try? await web.evaluateJavaScript("window.scrollTo(0, 0)")
            let probe = MenuBarPageProbe.parse(try? await web.evaluateJavaScript(MenuBarPageProbe.script))
            let column = holder?.bounds.size ?? .zero
            MenuBarPageLog.note("probe column \(Int(column.width))x\(Int(column.height)) reported \(Int(height)) "
                + (probe.map { "content \(Int($0.contentHeight)) sections \($0.sections) scroll \(Int($0.scrollY)) "
                    + "main \($0.main) text \($0.text) failed \($0.failure ?? "none")" } ?? "no answer"))
            drawnHeight = probe?.drawsSomething == true ? probe?.contentHeight ?? 0 : 0
            apply(health.judge(probe), "probe")
        }
    }

    private func apply(_ verdict: MenuBarPageVerdict, _ why: String) {
        switch verdict {
        case .fine: break
        case .reload:
            guard surface != nil || address != nil else { key = ""; move(.unavailable, why, failure: .noAddress); return }
            resolve("\(why): reload once")
        case .unavailable(let failure):
            key = ""
            deadline?.cancel()
            move(.unavailable, why, failure: failure)
        }
    }

    private func makeWeb() -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(self, contentWorld: .page, name: "heinzelMenuBar")
        configuration.userContentController.add(self, contentWorld: .page, name: "heinzelAttention")
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.setValue(false, forKey: "drawsBackground")
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = false
        view.allowsMagnification = false
        view.translatesAutoresizingMaskIntoConstraints = false
        if let holder { place(view, in: holder) }
        return view
    }

    /// A window opened the column with a new holder: the kept web view moves in, and once the holder is in a window
    /// with a size, the page is laid out, redrawn and probed (a re-hosted web view can otherwise draw nothing).
    func attach(to next: TopPinnedView) {
        holder = next
        next.onShown = { [weak self, weak next] in
            guard let self, let next, self.holder === next else { return }
            self.shown(in: next)
        }
        if let web, web.superview !== next { place(web, in: next) }
        if next.window != nil, next.bounds.width > 0, next.bounds.height > 0 { shown(in: next) }
    }

    private func place(_ view: WKWebView, in next: NSView) {
        view.removeFromSuperview()
        next.addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: next.leadingAnchor),
            view.trailingAnchor.constraint(equalTo: next.trailingAnchor),
            view.topAnchor.constraint(equalTo: next.topAnchor),
            view.bottomAnchor.constraint(equalTo: next.bottomAnchor),
        ])
    }

    private func shown(in next: TopPinnedView) {
        guard let web else { return }
        MenuBarPageLog.note("hosted in window \(next.window?.windowNumber ?? 0) size \(Int(next.bounds.width))x"
            + "\(Int(next.bounds.height)) phase \(phase.rawValue)")
        next.layoutSubtreeIfNeeded()
        web.needsLayout = true
        web.setNeedsDisplay(web.bounds)
        verify()
    }

    /// Tells the page something (`heinzel:panel`).
    func send(_ detail: [String: Any]) {
        guard phase == .ready, let script = MenuBarPageScript.dispatch(detail) else { return }
        web?.evaluateJavaScript(script, completionHandler: nil)
    }

    func forget(_ id: String) { results[id] = nil }

    private func isSurface(_ url: URL?) -> Bool {
        guard let url, let surface, var components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              var expected = URLComponents(url: surface, resolvingAgainstBaseURL: false) else { return false }
        components.fragment = nil
        expected.fragment = nil
        return components == expected
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        if action.targetFrame?.isMainFrame == true, isSurface(action.request.url) { return .allow }
        leave(action)
        return .cancel
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        leave(action)
        return nil
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: any Error) {
        failed(error, "navigation failed")
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: any Error) {
        failed(error, "load failed")
    }

    private func failed(_ error: any Error, _ why: String) {
        let error = error as NSError
        MenuBarPageLog.note("\(why) \(MenuBarPageLog.address(web?.url)): \(error.domain) \(error.code) \(error.localizedDescription)")
        // A load replaced by a newer one (Try again, a reopen) ends as cancelled: not a failure of the page.
        guard !MenuBarPageHealth.superseded(domain: error.domain, code: error.code) else { return }
        apply(health.failed(.unreachable(error.localizedDescription)), why)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        if response.isForMainFrame, let http = response.response as? HTTPURLResponse {
            MenuBarPageLog.note("response \(http.statusCode) \(MenuBarPageLog.address(http.url))")
        }
        return .allow
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        MenuBarPageLog.note("finished \(MenuBarPageLog.address(webView.url)), ready \(phase == .ready)")
        // A page that loads but never says "ready" (an old or broken app) is named after a while, not left loading.
        if phase == .loading { expect(seconds: readySeconds, .noReady, "no ready") }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        MenuBarPageLog.note("web content process ended \(MenuBarPageLog.address(webView.url))")
        apply(health.terminated(), "process ended")
    }

    /// Only a click may open a link, and only a web link: a meeting's Join goes to the default browser.
    private func leave(_ action: WKNavigationAction) {
        guard action.navigationType == .linkActivated || action.targetFrame == nil,
              let url = action.request.url, url.scheme == "https" || url.scheme == "http" else { return }
        NSWorkspace.shared.open(url)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, isSurface(message.webView?.url) else { return }
        // The attention handler's body is the act with what it was shown for, or the act alone.
        let body: Any = message.name == "heinzelAttention"
            ? (message.body as? [String: Any] ?? ["act": message.body]).merging(["type": "attention"]) { $1 }
            : message.body
        guard let parsed = MenuBarPageMessage.parse(body) else { return }
        switch parsed {
        case .ready:
            deadline?.cancel()
            move(.ready, "page ready")
            verify()
        case .failed(let text):
            MenuBarPageLog.note("page error: \(text)")
            apply(health.failed(.crashed(text)), "page error")
        case .height(let value):
            height = min(max(value, 60), 2000)
            MenuBarPageLog.note("height \(Int(value)) column \(Int(holder?.bounds.width ?? 0))x\(Int(holder?.bounds.height ?? 0))")
        case .openCalendar: openCalendar()
        case .sections(let items): sections(items)
        case .needs(let items): needs = items
        case .needsResult(let id, let ok, let text):
            results[id] = (ok, text)
            resultsRevision += 1
        case .open(let path): open(path)
        case .openURL(let url): NSWorkspace.shared.open(url)
        case .attention(let act, let id, let rev): attention(act, id, rev)
        }
    }
}

/// The page's holder, flipped so the web view is pinned to the column's top whatever its height.
final class TopPinnedView: NSView {
    override var isFlipped: Bool { true }
    /// Called once the holder is in a window and has a size, again after every move to another window.
    var onShown: (() -> Void)?

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        report()
    }

    override func setFrameSize(_ size: NSSize) {
        let was = frame.size
        super.setFrameSize(size)
        if was.width == 0 || was.height == 0 { report() }
    }

    private func report() {
        guard window != nil, bounds.width > 0, bounds.height > 0 else { return }
        onShown?()
    }
}

/// The page, as a view. The kept web view moves in when the window opens.
struct MenuBarSectionsView: NSViewRepresentable {
    let page: MenuBarSectionsPage
    func makeNSView(context: Context) -> TopPinnedView {
        let holder = TopPinnedView()
        page.attach(to: holder)
        return holder
    }
    func updateNSView(_ view: TopPinnedView, context: Context) {}
}

/// Grey stand-ins for the sections while the page loads for the first time.
struct MenuBarSectionPlaceholders: View {
    let titles: [String]
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        VStack(alignment: .leading, spacing: 12) {
            ForEach(titles, id: \.self) { title in
                VStack(alignment: .leading, spacing: 6) {
                    MenuBarLabel(text: title)
                    RoundedRectangle(cornerRadius: 12).fill(palette.card).frame(height: 96)
                        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(palette.rule, lineWidth: 1) }
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Loading")
    }
}

// MARK: - The window

private struct MenuBarChatHeight: PreferenceKey {
    static let defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

/// The window's frame: the header, the countdown row, then the Chat column and the page side by side (one column
/// stacks them), the surface behind everything. It computes its own height from the Chat column and the page.
struct MenuBarWindowLayout<Chat: View, Page: View>: View {
    let layout: MenuBarLayout
    let screenHeight: CGFloat
    let header: MenuBarHeader
    var countdown: MenuBarCountdownRow?
    /// Replaces both columns (offline, out of date).
    var notice: AnyView?
    /// The height the page reports for its content.
    var pageHeight: CGFloat = 0
    @ViewBuilder let chat: () -> Chat
    @ViewBuilder let page: () -> Page
    @State private var chatHeight: CGFloat = 0
    @Environment(\.colorScheme) private var scheme

    static var padding: CGFloat { 20 }
    static var gap: CGFloat { 12 }

    private var width: CGFloat { MenuBarPanelFrame.width(for: layout) }
    private var chatWidth: CGFloat { 290 }

    private var contentHeight: CGFloat {
        var total = Self.padding * 2 + 76
        if countdown != nil { total += Self.gap + 48 }
        let body = notice == nil ? max(chatHeight, pageHeight) : 120
        return total + Self.gap + (layout == .one ? chatHeight + pageHeight + Self.gap : body)
    }

    var body: some View {
        let palette = MenuBarPalette(scheme)
        let height = MenuBarPanelFrame.height(content: contentHeight, screen: screenHeight)
        VStack(alignment: .leading, spacing: Self.gap) {
            header
            if let countdown { countdown }
            if let notice {
                notice.frame(maxWidth: .infinity, alignment: .topLeading)
                Spacer(minLength: 0)
            } else {
                switch layout {
                case .one:
                    ScrollView {
                        VStack(alignment: .leading, spacing: Self.gap) {
                            chatColumn
                            page().frame(width: MenuBarPanelFrame.pageWidth(for: .one), height: max(pageHeight, 120))
                        }
                    }
                case .two, .three:
                    HStack(alignment: .top, spacing: Self.padding) {
                        chatColumn.frame(width: chatWidth)
                        page().frame(width: MenuBarPanelFrame.pageWidth(for: layout)).frame(maxHeight: .infinity, alignment: .top)
                    }
                }
            }
        }
        .padding(Self.padding)
        .foregroundStyle(palette.ink)
        .tint(palette.accent)
        .frame(width: width, height: height, alignment: .topLeading)
        .background(palette.surface)
        .onPreferenceChange(MenuBarChatHeight.self) { chatHeight = $0 }
    }

    private var chatColumn: some View {
        chat().fixedSize(horizontal: false, vertical: true)
            .background(GeometryReader { proxy in Color.clear.preference(key: MenuBarChatHeight.self, value: proxy.size.height) })
    }
}

// MARK: - Shortcuts

/// ⌘O, ⌘G and ⌘, while the window is open: hidden buttons, first in the key order.
struct MenuBarShortcuts: View {
    let open: () -> Void
    let calendar: () -> Void
    let settings: () -> Void

    var body: some View {
        HStack {
            Button("Open Heinzel", action: open).keyboardShortcut("o")
            Button("Open in Google Calendar", action: calendar).keyboardShortcut("g")
            Button("Settings", action: settings).keyboardShortcut(",")
        }
        .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
    }
}
#endif
