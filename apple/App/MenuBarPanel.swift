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

/// An outlined action on the card colour: the panel's one button look.
struct MenuBarButtonStyle: ButtonStyle {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        let palette = MenuBarPalette(scheme)
        configuration.label
            .font(.system(size: 13, weight: .medium))
            .foregroundStyle(enabled ? palette.ink : palette.sub)
            .frame(maxWidth: .infinity, minHeight: 28)
            .background(palette.card, in: RoundedRectangle(cornerRadius: 8))
            .overlay { RoundedRectangle(cornerRadius: 8).strokeBorder(palette.rule, lineWidth: 1) }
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
                Image("MenuBarIcon").renderingMode(.template).resizable().scaledToFit()
                    .foregroundStyle(MenuBarPalette(scheme).sub)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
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

// MARK: - Quick entry

/// Quick entry: one field, the Heinzel it goes to and Send, on an opaque card.
struct MenuBarQuickEntry: View {
    @Bindable var composer: NativePromptComposer
    let scope: String
    let openChat: (NativePromptRequest) -> Void
    let close: () -> Void
    var recents = QuickEntryRecents.shared
    @FocusState private var editing: Bool
    @Environment(\.colorScheme) private var scheme
    private var palette: MenuBarPalette { MenuBarPalette(scheme) }

    private var state: QuickEntryState {
        .of(sending: composer.sending, delivered: composer.delivered, accepted: composer.accepted, message: composer.message)
    }
    private var choices: [WidgetHeinzel] { composer.roster.filter { $0.state != "retired" } }
    private var recipientName: String {
        composer.pending?.recipientName ?? choices.first { $0.id == composer.recipientID }?.name ?? "Choose a Heinzel"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            field
            HStack(spacing: 8) {
                recipientPicker
                Spacer(minLength: 0)
                sendButton
            }
            status
        }
        .padding(12)
        .background(palette.card, in: RoundedRectangle(cornerRadius: 12))
        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(palette.rule, lineWidth: 1) }
        .onAppear {
            chooseDefault()
            editing = true
        }
        .onChange(of: composer.roster) { _, _ in chooseDefault() }
        .onChange(of: composer.delivered) { _, delivered in
            if delivered, let request = composer.pending { recents.remember(request.recipientID, scope: scope) }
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
                .frame(minHeight: 44, maxHeight: 140)
                .fixedSize(horizontal: false, vertical: true)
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
                        composer.startSend()
                        return .handled
                    case .newline, .ignore:
                        return .ignored
                    }
                }
        }
    }

    @ViewBuilder private var recipientPicker: some View {
        if composer.pending != nil {
            Label(recipientName, systemImage: "person.crop.circle")
                .font(.system(size: 13)).foregroundStyle(palette.sub)
                .accessibilityLabel("Sending to \(recipientName)")
        } else {
            Menu {
                if choices.isEmpty { Text("No Heinzels yet") }
                ForEach(choices) { item in
                    Button {
                        composer.recipientID = item.id
                    } label: {
                        if item.id == composer.recipientID { Label(item.name, systemImage: "checkmark") } else { Text(item.name) }
                    }
                }
                if composer.pageCount >= 50 || composer.page > 0 {
                    Divider()
                    Button("Previous Heinzels") { composer.page -= 1 }.disabled(composer.page == 0)
                    Button("More Heinzels") { composer.page += 1 }.disabled(composer.pageCount < 50)
                }
            } label: {
                Label(recipientName, systemImage: "person.crop.circle")
                    .font(.system(size: 13)).foregroundStyle(palette.sub)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .accessibilityLabel("Send to")
            .accessibilityValue(recipientName)
            .accessibilityIdentifier("menuBarQuickEntryRecipient")
        }
    }

    private var sendButton: some View {
        Button {
            composer.startSend()
        } label: {
            if composer.sending && !composer.delivered {
                ProgressView().controlSize(.small)
            } else {
                Image(systemName: "arrow.up.circle.fill").font(.system(size: 24))
                    .foregroundStyle(composer.canSend ? palette.accent : palette.sub)
            }
        }
        .buttonStyle(.borderless)
        .disabled(!composer.canSend)
        .help("Send (Return)")
        .accessibilityLabel(composer.pending == nil ? "Send" : "Retry sending")
        .accessibilityIdentifier("menuBarQuickEntrySend")
    }

    @ViewBuilder private var status: some View {
        switch state {
        case .composing:
            if !composer.catalogAvailable {
                Text("Heinzels are temporarily unavailable. Your draft is kept.").font(.system(size: 12)).foregroundStyle(palette.sub)
            }
        case .sending:
            Label("Sending…", systemImage: "paperplane").font(.system(size: 12)).foregroundStyle(palette.sub)
        case .sent, .replied:
            HStack(spacing: 8) {
                Label(state == .replied ? "Sent. \(recipientName) replied." : "Sent to \(recipientName).",
                      systemImage: "checkmark.circle.fill")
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
        guard composer.pending == nil, !choices.contains(where: { $0.id == composer.recipientID }) else { return }
        composer.recipientID = QuickEntryTarget.defaultRecipient(roster: composer.roster,
                                                                remembered: recents.recent(scope: scope)) ?? ""
    }
}

// MARK: - Countdown

/// The menu bar item while the countdown window is put away: the icon with the time beside it.
struct MenuBarCountdownLabel: View {
    /// `CountdownModel.menuBarText`; nil shows the icon alone.
    let countdown: String?
    let status: String

    var body: some View {
        HStack(spacing: 4) {
            Image("MenuBarIcon").renderingMode(.template)
            if let countdown { Text(countdown).monospacedDigit() }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Heinzelmännchen, \(status)" + (countdown.map { ", countdown \($0)" } ?? ""))
    }
}

/// The panel's way back to a put-away countdown window: the whole row is the button.
struct MenuBarCountdownRow: View {
    let countdown: String
    let head: NSImage?
    let show: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let palette = MenuBarPalette(scheme)
        Button(action: show) {
            HStack(spacing: 10) {
                MenuBarHead(image: head, size: 28)
                Text(countdown).font(.system(size: 17, weight: .semibold).monospacedDigit()).foregroundStyle(palette.ink)
                Spacer(minLength: 0)
                Text("Show countdown").font(.system(size: 13)).foregroundStyle(palette.accent)
            }
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, minHeight: 44)
            .background(palette.card, in: RoundedRectangle(cornerRadius: 10))
            .overlay { RoundedRectangle(cornerRadius: 10).strokeBorder(palette.rule, lineWidth: 1) }
            .contentShape(RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Countdown \(countdown). Show countdown")
        .accessibilityIdentifier("menuBarCountdownShow")
    }
}

// MARK: - Calendar

/// The footer calendar pane, drawn by the workspace's own web page in a small view that shares its session.
struct MenuBarCalendar: View {
    /// The panel's mode, `light` or `dark`: the page paints its own opaque surface in it.
    let mode: String
    let openCalendar: () -> Void
    @Environment(\.colorScheme) private var scheme
    @State private var url: URL?
    @State private var phase = Phase.loading
    @State private var height: CGFloat = 120
    private enum Phase { case loading, ready, unavailable }

    var body: some View {
        ZStack(alignment: .topLeading) {
            if let url {
                MenuBarCalendarWebView(url: url, ready: { phase = .ready },
                                       resized: { height = min(max($0, 60), 420) }, openCalendar: openCalendar)
                    .frame(height: height)
                    .opacity(phase == .ready ? 1 : 0)
                    .accessibilityHidden(phase != .ready)
            }
            switch phase {
            case .loading:
                Text("Loading calendar…").font(.system(size: 13)).foregroundStyle(MenuBarPalette(scheme).sub).padding(12)
            case .unavailable:
                Text("Open the workspace to see your calendar.").font(.system(size: 13)).foregroundStyle(MenuBarPalette(scheme).sub).padding(12)
            case .ready:
                EmptyView()
            }
        }
        .frame(maxWidth: .infinity, minHeight: phase == .ready ? height : 44, alignment: .topLeading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Calendar")
        .task {
            guard let navigation = MenuBarWorkspaceLink.shared.navigation,
                  let address = await navigation.menuBarCalendarURL(mode: mode) else {
                phase = .unavailable
                return
            }
            url = address
        }
    }
}

/// Loads only the calendar surface of the workspace origin; every other link leaves for the default browser.
struct MenuBarCalendarWebView: NSViewRepresentable {
    let url: URL
    let ready: () -> Void
    let resized: (CGFloat) -> Void
    let openCalendar: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator(surface: url) }

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(context.coordinator, contentWorld: .page, name: "heinzelMenuBar")
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.setValue(false, forKey: "drawsBackground")
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsBackForwardNavigationGestures = false
        view.allowsMagnification = false
        context.coordinator.update(self)
        view.load(URLRequest(url: url))
        return view
    }

    func updateNSView(_ view: WKWebView, context: Context) { context.coordinator.update(self) }

    static func dismantleNSView(_ view: WKWebView, coordinator: Coordinator) {
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelMenuBar", contentWorld: .page)
        view.stopLoading()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        private let surface: URL
        private var parent: MenuBarCalendarWebView?
        init(surface: URL) { self.surface = surface }
        func update(_ parent: MenuBarCalendarWebView) { self.parent = parent }

        private func isSurface(_ url: URL?) -> Bool {
            guard let url, var components = URLComponents(url: url, resolvingAgainstBaseURL: false),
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

        /// Only a click may open a link, and only a web link: a meeting's Join goes to the default browser.
        private func leave(_ action: WKNavigationAction) {
            guard action.navigationType == .linkActivated || action.targetFrame == nil,
                  let url = action.request.url, url.scheme == "https" || url.scheme == "http" else { return }
            NSWorkspace.shared.open(url)
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, isSurface(message.webView?.url),
                  let body = message.body as? [String: Any], let type = body["type"] as? String else { return }
            switch type {
            case "ready": parent?.ready()
            case "height":
                if let value = body["value"] as? Double, value.isFinite { parent?.resized(CGFloat(value)) }
            case "open-calendar": parent?.openCalendar()
            default: break
            }
        }
    }
}
#endif
