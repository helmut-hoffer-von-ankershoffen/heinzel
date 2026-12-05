import SwiftUI

struct WorkspaceDirectoryRow: View {
    enum Action { case disconnect, remove }

    enum Session {
        case other, connected, needsRecovery

        init(origin: URL?, retained: URL?, confirmed: URL?) {
            guard let origin, retained == origin else { self = .other; return }
            self = confirmed == origin ? .connected : .needsRecovery
        }
    }

    let name: String
    let detail: String
    let version: String?
    /// Set when the version is a recorded one ("last seen 12 Nov"); nil for a live read.
    var versionNote: String? = nil
    let symbol: String
    let session: Session
    private var current: Bool { session == .connected }
    var address: String? = nil
    var available = true
    var localBackend = false
    let userAdded: Bool
    let busy: Bool
    var recoveryControl: (paused: Bool, toggle: () -> Void)? = nil
    let open: () -> Void
    let perform: (Action) -> Void
    @Environment(\.dynamicTypeSize) private var typeSize

    var action: Action? {
        if session != .other { return .disconnect }
        return userAdded ? .remove : nil
    }

    private var nameLabel: some View {
        Text(name).font(.headline)
    }

    private var versionLabel: some View {
        Text(version.map { "v" + $0 + (versionNote.map { " · " + $0 } ?? "") } ?? "Version unknown")
            .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
    }

    private var accessibleName: String {
        guard let address else { return name }
        return name + ", " + address
    }

    private var openButton: some View {
        Button(action: open) {
            HStack(spacing: 8) {
                Image(systemName: current ? "checkmark.circle.fill" : symbol)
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
                    Text(detail).font(.subheadline).foregroundStyle(.secondary)
                    if let address {
                        Text(verbatim: address).font(.caption.monospaced()).foregroundStyle(.secondary)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibleName)
        .accessibilityValue((current ? "Selected. " : "") + detail + ". " +
                            (version.map { "Server version " + $0 + (versionNote.map { ", " + $0 } ?? "") }
                             ?? "Server version unknown"))
        .accessibilityAddTraits(current ? .isSelected : [])
    }

    private func actionButton(_ action: Action) -> some View {
        let disconnect = action == .disconnect
        let label = (disconnect ? "Disconnect from " : "Remove ") + accessibleName
        return Button { perform(action) } label: {
            Image(systemName: disconnect ? "rectangle.portrait.and.arrow.right" : "minus.circle")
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
            openButton.disabled(!current && !available)
            if let recoveryControl {
                let label = (recoveryControl.paused ? "Resume reconnecting to " : "Pause reconnecting to ") + accessibleName
                Button(action: recoveryControl.toggle) {
                    Image(systemName: recoveryControl.paused ? "play" : "pause")
                        .frame(width: WorkspaceDirectoryMetrics.actionSize, height: WorkspaceDirectoryMetrics.actionSize)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(label)
                .help(label)
            } else if let action { actionButton(action) }
        }
        .padding(.leading, WorkspaceDirectoryMetrics.leadingInset)
        .padding(.trailing, WorkspaceDirectoryMetrics.trailingInset).padding(.vertical, 4)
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
    let choose: (WorkspaceConnectFlow.Choice) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            switch flow.phase {
            case .connecting:
                HStack(spacing: 12) {
                    ProgressView()
                    Text("Connecting to " + flow.name + "…").font(.headline)
                }
                .accessibilityElement(children: .combine)
                Text("Heinzel checks the workspace before it switches. Your current workspace stays open.")
                    .font(.subheadline).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Cancel", role: .cancel) { choose(.cancel) }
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
