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

// MARK: - Quick entry

/// Claude-style quick entry: the app icon, one field, the Heinzel it goes to and Send.
struct MenuBarQuickEntry: View {
    @Bindable var composer: NativePromptComposer
    let scope: String
    let openChat: (NativePromptRequest) -> Void
    let close: () -> Void
    var recents = QuickEntryRecents.shared
    @FocusState private var editing: Bool

    private var state: QuickEntryState {
        .of(sending: composer.sending, delivered: composer.delivered, accepted: composer.accepted, message: composer.message)
    }
    private var choices: [WidgetHeinzel] { composer.roster.filter { $0.state != "retired" } }
    private var recipientName: String {
        composer.pending?.recipientName ?? choices.first { $0.id == composer.recipientID }?.name ?? "Choose a Heinzel"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 10) {
                Image(nsImage: NSApp.applicationIconImage)
                    .resizable().frame(width: 28, height: 28)
                    .accessibilityHidden(true)
                field
            }
            HStack(spacing: 8) {
                recipientPicker
                Spacer(minLength: 0)
                sendButton
            }
            status
        }
        .padding(12)
        .background(.background.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(.separator) }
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
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 5).padding(.vertical, 1)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
            TextEditor(text: $composer.text)
                .font(.body)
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
                .font(.callout).foregroundStyle(.secondary)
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
                Image(systemName: "arrow.up.circle.fill").font(.title2)
                    .foregroundStyle(composer.canSend ? Color.accentColor : Color.secondary)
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
                Text("Heinzels are temporarily unavailable. Your draft is kept.").font(.caption).foregroundStyle(.secondary)
            }
        case .sending:
            Label("Sending…", systemImage: "paperplane").font(.caption).foregroundStyle(.secondary)
        case .sent, .replied:
            HStack(spacing: 8) {
                Label(state == .replied ? "Sent. \(recipientName) replied." : "Sent to \(recipientName).",
                      systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green)
                Spacer(minLength: 0)
                chatLink
                if !composer.sending {
                    Button("New") { composer.newPrompt(); editing = true }
                        .buttonStyle(.link)
                        .accessibilityLabel("Write a new message")
                }
            }
            .font(.caption)
        case .failed(let message):
            VStack(alignment: .leading, spacing: 4) {
                Label("Not sent. \(message)", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.orange)
                    .fixedSize(horizontal: false, vertical: true)
                if composer.pending != nil {
                    HStack {
                        chatLink
                        Spacer(minLength: 0)
                        Button("Discard") { composer.discardPending() }
                            .buttonStyle(.link)
                            .accessibilityLabel("Discard the saved message")
                    }
                }
            }
            .font(.caption)
            .accessibilityIdentifier("menuBarQuickEntryResult")
        }
    }

    @ViewBuilder private var chatLink: some View {
        if let request = composer.pending {
            Button("Open chat") { openChat(request) }
                .buttonStyle(.link)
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

/// The panel's way back to a put-away countdown window.
struct MenuBarCountdownRow: View {
    let countdown: String
    let show: () -> Void

    var body: some View {
        Button(action: show) {
            HStack {
                Text(countdown).font(.title3.monospacedDigit().weight(.semibold))
                Spacer(minLength: 0)
                Text("Show countdown")
            }
        }
        .accessibilityIdentifier("menuBarCountdownShow")
    }
}

// MARK: - Calendar

/// The footer calendar pane, drawn by the workspace's own web page in a small view that shares its session.
struct MenuBarCalendar: View {
    let openCalendar: () -> Void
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
                Text("Loading calendar…").font(.callout).foregroundStyle(.secondary).padding(12)
            case .unavailable:
                Text("Open the workspace to see your calendar.").font(.callout).foregroundStyle(.secondary).padding(12)
            case .ready:
                EmptyView()
            }
        }
        .frame(maxWidth: .infinity, minHeight: phase == .ready ? height : 44, alignment: .topLeading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Calendar")
        .task {
            guard let navigation = MenuBarWorkspaceLink.shared.navigation,
                  let address = await navigation.menuBarCalendarURL() else {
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
