import SwiftUI

/// The one state a directory row shows: its health mark, its words and the one action beside it. The same words
/// are the row's status line, its VoiceOver value and the recovery label.
enum WorkspaceRowState: Equatable, CaseIterable {
    // The workspace you are in.
    case connected, reconnecting, paused, waitingForNetwork
    // Any other workspace.
    case checking, online, onlineSignIn, notReachable, serviceUnavailable, accessDenied, checkAddress,
         certificateProblem, noNetwork, connecting
    // Why another workspace is out of reach, when this device can tell (WorkspaceUnreachableReason).
    case tailscaleOff, notOnTailnet, asleep, heinzelNotRunning
    // This Mac while it is not the workspace you are in.
    case localNotRunning, localRunning

    /// design/tokens.json light values: color-ok, color-warn, color-bad, color-muted-foreground.
    enum Tone: Equatable { case ok, warn, bad, muted }

    var text: String {
        switch self {
        case .connected: "Connected"
        case .reconnecting: "Reconnecting…"
        case .paused: "Paused"
        case .waitingForNetwork: "Waiting for network"
        case .checking: "Checking…"
        case .online: "Online"
        case .onlineSignIn: "Online · Sign in"
        case .notReachable: "Not reachable"
        case .tailscaleOff: "Waiting for Tailscale"
        case .notOnTailnet: "Name not found on your tailnet"
        case .asleep: "Asleep or offline"
        case .heinzelNotRunning: "Heinzel not running"
        case .serviceUnavailable: "Service unavailable"
        case .accessDenied: "Access denied"
        case .checkAddress: "Check address"
        case .certificateProblem: "Certificate problem"
        case .noNetwork: "No network"
        case .connecting: "Connecting…"
        case .localNotRunning: "Not running"
        case .localRunning: "Running"
        }
    }

    /// The health mark in the leading slot. A checkmark only when the session is verifiably connected.
    var symbol: String {
        switch self {
        case .connected: "checkmark.circle.fill"
        case .reconnecting: "arrow.triangle.2.circlepath"
        case .paused: "pause.circle"
        case .waitingForNetwork, .noNetwork: "wifi.slash"
        case .checking: "circle.dotted"
        case .online, .localRunning: "circle.fill"
        case .onlineSignIn: "person.crop.circle.badge.exclamationmark"
        case .notReachable, .localNotRunning, .asleep: "circle"
        case .tailscaleOff, .notOnTailnet: "network.slash"
        case .heinzelNotRunning: "exclamationmark.circle"
        case .serviceUnavailable: "exclamationmark.circle"
        case .accessDenied, .checkAddress, .certificateProblem: "exclamationmark.triangle.fill"
        case .connecting: "progress.indicator"
        }
    }

    var tone: Tone {
        switch self {
        case .connected, .online, .localRunning: .ok
        case .reconnecting, .onlineSignIn, .serviceUnavailable, .heinzelNotRunning: .warn
        case .accessDenied, .checkAddress, .certificateProblem: .bad
        case .paused, .waitingForNetwork, .checking, .notReachable, .noNetwork, .connecting, .localNotRunning,
             .tailscaleOff, .notOnTailnet, .asleep: .muted
        }
    }

    /// The row of the workspace you are in: tinted and selected. A blocked session is never one of these.
    var isCurrent: Bool { [.connected, .reconnecting, .paused, .waitingForNetwork].contains(self) }

    /// At most one action beside the row.
    func action(removable: Bool) -> WorkspaceDirectoryRow.Action? {
        switch self {
        case .connected: .disconnect
        case .reconnecting, .waitingForNetwork: .pause
        case .paused: .resume
        case .connecting, .localNotRunning, .localRunning: nil
        default: removable ? .remove : nil
        }
    }

    /// The long-press or right-click menu of a row that is still trying: leave it, or remove it.
    func menuActions(removable: Bool) -> [WorkspaceDirectoryRow.Action] {
        guard [.reconnecting, .paused, .waitingForNetwork].contains(self) else { return [] }
        return removable ? [.disconnect, .remove] : [.disconnect]
    }
}

/// One entry of the menu bar's Switch Workspace menu, saying what its row in the Workspaces list says. A workspace
/// nobody has checked yet reads as checking, never as online or offline.
struct WorkspaceMenuEntry: Equatable {
    let title: String
    let symbol: String

    init(name: String, state: WorkspaceRowState?) {
        let state = state ?? .checking
        title = name + " — " + state.text
        symbol = state.symbol
    }
}

enum WorkspaceRowPalette {
    static func color(_ tone: WorkspaceRowState.Tone) -> Color {
        switch tone {
        case .ok: Color(red: 0x1f / 255, green: 0x74 / 255, blue: 0x44 / 255)
        case .warn: Color(red: 0x8a / 255, green: 0x5c / 255, blue: 0x00 / 255)
        case .bad: Color(red: 0xb4 / 255, green: 0x37 / 255, blue: 0x2d / 255)
        case .muted: Color(red: 0x56 / 255, green: 0x67 / 255, blue: 0x5e / 255)
        }
    }

    /// The deep green ink at 7%: the row of the workspace you are in.
    static let selected = Color(red: 0.149, green: 0.231, blue: 0.196).opacity(0.07)
}

/// The release beside a workspace name: the exact version (`v0.9.99rc7`, never a cut `v0.9.99`), its update channel,
/// the installed release when it differs from the running one, and for a recorded version when it was seen.
enum WorkspaceReleaseText {
    /// A build as people read it: `0.9.100-dev.31`, not the file form `0.9.100.dev31`. Every other version stays.
    static func readable(_ version: String) -> String {
        version.replacing(/^([0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?)\.dev([0-9]+)$/) { "\($0.1)-dev.\($0.2)" }
    }

    static func channel(_ channel: String?) -> String? {
        switch channel {
        case "stable": "Stable"
        case "beta": "Beta"
        case "dev", "edge": "Dev"  // "edge": an hz up to 0.9.99 on another Mac, or a sighting kept from one
        case "main": "Main"
        default: nil
        }
    }

    /// The installed release, only when it is known and not the one running (an update waiting for its restart).
    static func pending(version: String, installed: String?) -> String? {
        guard let installed, !installed.isEmpty, installed != version else { return nil }
        return installed
    }

    /// "v0.9.100-dev.31 · Dev"; "v0.9.98 · Dev · v0.9.99rc7 installed"; "v0.9.98 · Dev · last seen 1 hour ago".
    static func label(version: String?, channel: String? = nil, installed: String? = nil, note: String? = nil) -> String {
        guard let version else { return "Version unknown" }
        return (["v" + readable(version), self.channel(channel), pending(version: version, installed: installed).map { "v" + readable($0) + " installed" },
                 note].compactMap { $0 }).joined(separator: " · ")
    }

    static func accessibility(version: String?, channel: String? = nil, installed: String? = nil,
                              note: String? = nil) -> String {
        guard let version else { return "Server version unknown" }
        return (["Server version " + readable(version), self.channel(channel).map { $0 + " channel" },
                 pending(version: version, installed: installed).map { "version " + readable($0) + " installed" }, note]
            .compactMap { $0 }).joined(separator: ", ")
    }
}

enum WorkspaceWidgetRowNotice: String {
    case retry = "Home Screen widgets haven’t connected yet. Retrying automatically."
    case update = "Widget refresh is unavailable. Update Heinzel on the computer that runs this workspace, then reopen the app."
}

struct WorkspaceDirectoryRow: View {
    enum Action: Equatable { case disconnect, pause, resume, remove }

    let name: String
    let state: WorkspaceRowState
    let version: String?
    /// Set when the version is a recorded one ("last seen 12 Nov"); nil for a live read.
    var versionNote: String? = nil
    /// The update channel the workspace follows (`stable`, `beta`, `dev`, `main`), shown after the version.
    var channel: String? = nil
    /// The installed release; shown only when it differs from the running `version`.
    var installed: String? = nil
    /// Synced with iCloud: a small glyph after the name.
    var cloud = false
    var address: String? = nil
    var localBackend = false
    /// This Mac's own row: marked after the machine name.
    var thisMac = false
    var removable = true
    var widgetNotice: WorkspaceWidgetRowNotice? = nil
    let busy: Bool
    let open: () -> Void
    let perform: (Action) -> Void
    @Environment(\.dynamicTypeSize) private var typeSize

    var action: Action? { state.action(removable: removable) }
    var menuActions: [Action] { state.menuActions(removable: removable) }
    private var current: Bool { state.isCurrent }

    private var nameLabel: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            Text(name).font(.headline)
            if thisMac {
                Text("This Mac").font(.caption).foregroundStyle(.secondary)
            }
            if cloud {
                Image(systemName: "icloud").font(.caption2).foregroundStyle(.secondary)
                    .accessibilityLabel("Synced with iCloud")
            }
        }
    }

    private var versionLabel: some View {
        Text(versionText)
            .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
    }

    var versionText: String {
        WorkspaceReleaseText.label(version: version, channel: channel, installed: installed, note: versionNote)
    }

    private var accessibleName: String {
        guard let address else { return name }
        return name + ", " + address
    }

    var accessibilityName: String { thisMac ? accessibleName + ", this Mac" : accessibleName }

    /// VoiceOver reads the same words as the row: the mark is hidden, the text carries the state.
    var accessibilityValue: String {
        (current ? "Selected. " : "") + state.text + ". " + (cloud ? "Synced with iCloud. " : "") +
            WorkspaceReleaseText.accessibility(version: version, channel: channel, installed: installed, note: versionNote) +
            (widgetNotice.map { ". " + $0.rawValue } ?? "")
    }

    private var openButton: some View {
        Button(action: open) {
            HStack(spacing: 8) {
                Image(systemName: state.symbol)
                    .foregroundStyle(WorkspaceRowPalette.color(state.tone))
                    .dynamicTypeSize(...DynamicTypeSize.xxxLarge)  // larger, it would lie over the name beside it
                    .frame(width: 22).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    ViewThatFits(in: .horizontal) {
                        if !typeSize.isAccessibilitySize {
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                nameLabel
                                versionLabel
                            }
                            .fixedSize(horizontal: true, vertical: false)
                        }
                        VStack(alignment: .leading, spacing: 2) {
                            nameLabel
                            versionLabel
                        }
                    }
                    // Not .secondary: half the ink is under 4.5:1 here, and this line says that a sign-in is needed.
                    Text(state.text).font(.subheadline).opacity(0.75)
                    if let address {
                        Text(verbatim: address).font(.caption.monospaced()).foregroundStyle(.secondary)
                    }
                    if let widgetNotice {
                        Text(widgetNotice.rawValue)
                            .font(.footnote)
                            .foregroundStyle(WorkspaceRowPalette.color(widgetNotice == .update ? .warn : .muted))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityName)
        .accessibilityValue(accessibilityValue)
        .accessibilityAddTraits(current ? .isSelected : [])
    }

    static func label(_ action: Action, name: String) -> String {
        switch action {
        case .disconnect: "Disconnect from " + name
        case .pause: "Pause reconnecting to " + name
        case .resume: "Resume reconnecting to " + name
        case .remove: "Remove " + name
        }
    }

    static func symbol(_ action: Action) -> String {
        switch action {
        case .disconnect: "rectangle.portrait.and.arrow.right"
        case .pause: "pause"
        case .resume: "play"
        case .remove: "minus.circle"
        }
    }

    private func actionButton(_ action: Action) -> some View {
        let disconnect = action == .disconnect
        let label = Self.label(action, name: accessibleName)
        return Button { perform(action) } label: {
            Image(systemName: Self.symbol(action))
                .frame(width: WorkspaceDirectoryMetrics.actionSize, height: WorkspaceDirectoryMetrics.actionSize)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityHint(disconnect && localBackend ? "Leaves the local workspace running." : "")
        .help(disconnect && localBackend ? "Leave workspace. The local workspace keeps running." : label)
        .disabled(action == .remove && busy)
    }

    var body: some View {
        HStack(spacing: 8) {
            openButton
            if let action { actionButton(action) }
        }
        .padding(.leading, WorkspaceDirectoryMetrics.leadingInset)
        .padding(.trailing, WorkspaceDirectoryMetrics.trailingInset).padding(.vertical, 4)
        .background(current ? WorkspaceRowPalette.selected : .clear)
    }

    /// The items of the row's long-press or right-click menu; the directory adds them to its own menu.
    @ViewBuilder var menuItems: some View {
        ForEach(menuActions, id: \.self) { action in
            Button(action == .remove ? "Remove" : "Disconnect", systemImage: Self.symbol(action),
                   role: action == .remove ? .destructive : nil) { perform(action) }
                .disabled(action == .remove && busy)
        }
    }
}

/// The insets the heading, the brand and every row share, so their actions and leading edges line up.
enum WorkspaceDirectoryMetrics {
    static let leadingInset: CGFloat = 12
    static let trailingInset: CGFloat = 8
    static let actionSize: CGFloat = 44
}

/// "Workspaces" with its actions on the same trailing axis as the rows' remove and sign-out buttons.
struct WorkspaceDirectoryHeading<Actions: View>: View {
    @ViewBuilder var actions: () -> Actions

    var body: some View {
        HStack(spacing: 0) {
            Text("Workspaces").font(.title2.bold()).accessibilityAddTraits(.isHeader)
            Spacer(minLength: 8)
            actions()
        }
        .padding(.leading, WorkspaceDirectoryMetrics.leadingInset)
        .padding(.trailing, WorkspaceDirectoryMetrics.trailingInset)
    }
}

/// The logo and title block. The drawing has a transparent margin inside its square, so align its ink, not its
/// frame: the ink starts at the rows' leading inset and the title block is centred on the ink.
struct WorkspaceBrandHeader: View {
    /// Measured on `HeinzelCrew.svg` (512 x 512): ink from x 20 and between y 42 and 509.
    nonisolated static let inkLeading: CGFloat = 20 / 512
    nonisolated static let inkCenterY: CGFloat = 275.5 / 512

    let logo: Image
    let tagline: String
    var compact = false
    var muted: Color = .secondary
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let width: CGFloat = compact ? 84 : 96
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(alignment: .center, spacing: 12))
        layout {
            logo.resizable().scaledToFit()
                .frame(width: width, height: width)
                .padding(.leading, -width * Self.inkLeading)
                .alignmentGuide(VerticalAlignment.center) { $0.height * Self.inkCenterY }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                Text("Heinzelmännchen")
                    .font(.system(.title2, design: .serif, weight: .semibold))
                    .lineLimit(1).minimumScaleFactor(0.5)  // one long word: smaller before it is cut
                    .accessibilityAddTraits(.isHeader)
                Text(tagline)
                    .font(.footnote).multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .foregroundStyle(muted)
            }
        }
        .padding(.leading, WorkspaceDirectoryMetrics.leadingInset)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The one prominent button style. Containers set their ink as the foreground style, which would also colour the
/// label and hide it on the accent fill. Only a filled button gets white: a disabled one, or one in an inactive
/// Mac window, has a light fill and keeps the surrounding style.
private struct ProminentButtonLabel: ViewModifier {
    @Environment(\.isEnabled) private var isEnabled
    #if os(macOS)
    @Environment(\.appearsActive) private var appearsActive
    #else
    private let appearsActive = true
    #endif

    func body(content: Content) -> some View {
        content.buttonStyle(.borderedProminent)
            .foregroundStyle(isEnabled && appearsActive ? AnyShapeStyle(.white) : AnyShapeStyle(.foreground))
    }
}

extension View {
    func prominentButtonStyle() -> some View { modifier(ProminentButtonLabel()) }
}

/// Connecting from the directory happens in a sheet: progress with Cancel, then Retry, Choose another workspace
/// or Close on failure. The sheet ends on success, cancel or another choice.
struct WorkspaceConnectFlow: Identifiable, Equatable {
    enum Phase: Equatable { case connecting, failed(String) }
    enum Choice { case cancel, retry, chooseAnother, close }

    let address: String
    let name: String
    var phase: Phase = .connecting
    var id: String { address }

    /// The attempt returned: success or a sign-in hand-off ends the sheet; an error keeps it open with choices.
    static func finished(_ flow: Self?, address: String, connected: Bool, error: String?) -> Self? {
        guard var flow, flow.address == address else { return flow }
        if connected { return nil }
        guard let error else { return nil }
        flow.phase = .failed(error)
        return flow
    }

    /// What remains after a choice, and whether the inline error must be cleared.
    static func choose(_ choice: Choice, in flow: Self) -> (flow: Self?, clearsError: Bool, retries: Bool) {
        switch choice {
        case .cancel: (nil, true, false)
        case .retry:
            (Self(address: flow.address, name: flow.name), true, true)
        case .chooseAnother: (nil, true, false)
        case .close: (nil, false, false)
        }
    }
}

/// Connecting to a workspace from the directory: progress with Cancel, then the choices after a failure.
struct WorkspaceConnectSheet: View {
    let flow: WorkspaceConnectFlow
    var warning: Color = .orange
    /// The workspace that is open now and stays so until the other one answers; nil on the start screen.
    var keeps: String?
    let choose: (WorkspaceConnectFlow.Choice) -> Void

    static func meanwhile(keeps: String?) -> String {
        keeps.map { "\($0) stays open until it answers." } ?? "Heinzel opens it as soon as it answers."
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            switch flow.phase {
            case .connecting:
                HStack(spacing: 12) {
                    ProgressView()
                    Text("Connecting to " + flow.name + "…").font(.headline).fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                Text(Self.meanwhile(keeps: keeps))
                    .font(.subheadline).opacity(0.75)
                    .fixedSize(horizontal: false, vertical: true)
                Button(role: .cancel) { choose(.cancel) } label: {
                    Text("Cancel").frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                }
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    #if os(macOS)
                    .keyboardShortcut(.cancelAction)
                    #endif
            case .failed(let message):
                Label("Couldn’t connect to " + flow.name, systemImage: "exclamationmark.triangle.fill")
                    .font(.headline).foregroundStyle(warning)
                    .accessibilityAddTraits(.isHeader)
                Text(message).font(.body).fixedSize(horizontal: false, vertical: true)
                ViewThatFits(in: .horizontal) {
                    HStack {
                        Button("Close") { choose(.close) }
                        Spacer(minLength: 8)
                        Button("Choose another workspace") { choose(.chooseAnother) }
                        Button("Retry") { choose(.retry) }.prominentButtonStyle()
                            .keyboardShortcut(.defaultAction)
                    }
                    VStack(alignment: .leading, spacing: 10) {
                        Button("Retry") { choose(.retry) }.prominentButtonStyle()
                            .keyboardShortcut(.defaultAction)
                        Button("Choose another workspace") { choose(.chooseAnother) }
                        Button("Close") { choose(.close) }
                    }
                }
                #if os(macOS)
                .background { Button("") { choose(.close) }.keyboardShortcut(.cancelAction).hidden() }
                #endif
            }
        }
        .padding(20)
        .frame(maxWidth: 440, alignment: .leading)
        #if os(macOS)
        .frame(width: 420)
        #endif
        .onAppear { AccessibilityNotification.Announcement(announcement).post() }
        .onChange(of: flow.phase) { _, _ in AccessibilityNotification.Announcement(announcement).post() }
    }

    private var announcement: String {
        switch flow.phase {
        case .connecting: "Connecting to " + flow.name
        case .failed(let message): "Couldn’t connect to " + flow.name + ". " + message
        }
    }
}
