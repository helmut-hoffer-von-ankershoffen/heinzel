import AVFoundation
import Network
import SwiftUI
import UserNotifications
import WebKit
#if os(macOS)
import Carbon
import ServiceManagement
#endif
#if os(iOS)
import Combine
import UIKit
#endif

private let workspaceSwitchTitle = "Switch Workspace"
private let workspaceSwitchSymbol = "arrow.left.arrow.right"

private let heinzelTagline = """
    Durable agents accelerating product teams,
    like the little elves from Cologne.
    """

private var heinzelAppVersion: String {
    let bundle = Bundle.main
    let version = ReleaseVersion.of(bundle).map(WorkspaceReleaseText.readable) ?? "Unknown"  // a release candidate shows X.Y.ZrcN, not TestFlight's X.Y.Z
    let build = bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unknown"
    return "Heinzel app \(version) · Build \(build)"
}

private var heinzelAppBuild: AppBuildObservation.Build? {
    let bundle = Bundle.main
    return AppBuildObservation.Build(
        version: ReleaseVersion.of(bundle),
        number: bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String,
        revision: bundle.object(forInfoDictionaryKey: "HeinzelSourceRevision") as? String
    )
}

private enum ConnectionPalette {
    static let ink = Color(red: 0.149, green: 0.231, blue: 0.196)
    static let accent = Color(red: 0.188, green: 0.282, blue: 0.227)
    static let muted = Color(red: 0.30, green: 0.36, blue: 0.32)
    static let warning = Color(red: 0.50, green: 0.25, blue: 0.17)
    /// design/tokens.json state-done (#2e9e5b): a clear green mark, 3.1:1 or more on these light surfaces.
    static let ok = Color(red: 0.180, green: 0.620, blue: 0.357)
    static let rule = ink.opacity(0.14)
    static let appSurface = Color(red: 0.94, green: 0.96, blue: 0.98)
}

private struct ConnectionFooter: View {
    var body: some View {
        Text(heinzelAppVersion).font(.caption2)
        .foregroundStyle(ConnectionPalette.muted)
        .multilineTextAlignment(.center)
        .frame(maxWidth: 460)
        .padding(.horizontal, 24)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity)
    }
}

private struct WorkspaceVersionDetails: View {
    let app: AppBuildObservation?
    let checks: [(String, InformationCheck)]
    let internetClientAddress: String?
    let origin: URL?
    let name: String?
    let source: String?
    /// Live reachability of the workspace from this device's probe, independent of the facts request.
    let connection: (state: InformationRow.State, label: String)?
    let target: WorkspaceInformationRequest?
    let document: @MainActor @Sendable () -> WKWebView?

    @Environment(\.workspaceInformationVisible) private var visible
    @State private var facts = WorkspaceInformationFacts()
    #if os(macOS)
    @State private var signing: AppSigningFacts?
    #endif
    private var request: WorkspaceInformationRequest? { visible ? target : nil }
    private var current: WorkspaceInformationFacts.Snapshot? {
        guard let request, facts.snapshot?.target == request else { return nil }
        return facts.snapshot
    }

    var body: some View {
        let sections = self.sections
        VStack(alignment: .leading, spacing: 12) {
            InformationList(sections: sections, palette: InformationPalette(
                ink: ConnectionPalette.ink, muted: ConnectionPalette.muted, accent: ConnectionPalette.accent,
                ok: ConnectionPalette.ok, attention: Color(red: 0.52, green: 0.32, blue: 0.12),
                failed: Color(red: 0.65, green: 0.21, blue: 0.20), rule: ConnectionPalette.rule))
        }
        .preference(key: InformationCopyText.self, value: InformationText.copyAll(sections))
        .task(id: request) { await facts.observe(request, view: document) }
        #if os(macOS)
        .task(id: visible) {
            guard visible, signing == nil else { return }
            let bundle = Bundle.main.bundleURL
            // Signature checks read the bundle from disk; keep them off the main actor.
            signing = await Task.detached { AppSigningFacts.read(AppSigningFacts.checks(for: bundle)) }.value
        }
        #endif
    }

    private var sections: [InformationSection] {
        var result = [appSection, deviceSection]
        if let workspace = workspaceSection { result.append(workspace) }
        return result
    }

    private var appSection: InformationSection {
        let build = heinzelAppBuild
        let path = Bundle.main.bundleURL.path(percentEncoded: false)
        #if os(macOS)
        let mobile = false
        #else
        let mobile = true
        #endif
        var rows: [InformationRow] = [
            .plain("Name", "Heinzelmännchen"),
            .plain("Version", build.map { $0.version + " (" + $0.number + ")" }),
            .plain("Variant", "Swift (native)"),
            .technical("Revision", build?.revision, display: InformationText.revision(build?.revision)),
        ]
        #if os(macOS)
        rows.append(.plain("Installed", InformationText.date(signing?.installedAt)))
        #endif
        rows.append(.plain("First seen", InformationText.date(app?.observedSince)))
        rows.append(.technical("Bundle path", path, display: InformationText.location(
            path, home: NSHomeDirectory(), mobile: mobile)))
        #if os(macOS)
        rows += signingRows
        #endif
        return InformationSection(title: "Application", rows: rows)
    }

    #if os(macOS)
    private var signingRows: [InformationRow] {
        let cloud = CloudSignInCapability.enabled(Bundle.main.infoDictionary)
        let notarized: InformationRow = switch signing?.notarized {
        case nil: signing == nil ? .status("Notarized", .checking, "Checking") : .status("Notarized", .off, "Unknown")
        case true?: .status("Notarized", .ok, "Yes")
        case false?: .status("Notarized", .off, "No")
        }
        return [
            .plain("Signing", signing?.distributionLabel),
            .plain("Signing team", signing.map { $0.team ?? "None" }),
            notarized,
            .status("iCloud sign-in", cloud ? .ok : .off, cloud ? "In this build" : "Not in this build"),
        ]
    }
    #endif

    private var deviceSection: InformationSection {
        let info = ProcessInfo.processInfo
        let os = InformationText.operatingSystem(WorkspaceView.clientOS, info.operatingSystemVersion,
                                                 build: InformationText.build(in: info.operatingSystemVersionString))
        let address = (origin == nil ? nil : current?.clientAddress) ?? internetClientAddress
        var rows: [InformationRow] = [.plain("Operating system", os), .technical("IP address", address)]
        for (label, check) in checks {
            rows.append(.status(label, check.state, InformationText.stateWord(check.state), detail: check.detail))
        }
        return InformationSection(title: "Device", rows: rows)
    }

    private var workspaceSection: InformationSection? {
        guard let origin, let name else { return nil }
        let live = current?.version
        let connectionRow: InformationRow = if origin.scheme == "http" {
            .status("Connection", .ok, "Local")
        } else if let connection {
            .status("Connection", connection.state, connection.label)
        } else {
            .status("Connection", .checking, "Checking")
        }
        var section = InformationSection(title: "Workspace", rows: [
            .plain("Name", name),
            .plain("Heinzel version", live.map {
                WorkspaceReleaseText.label(version: $0.version, channel: $0.installedChannel, installed: $0.installedVersion)
            }),
            .technical("Address", origin.absoluteString),
            connectionRow,
        ])
        let service = live?.backgroundServiceStatus ?? "Unknown"
        let serviceState: InformationRow.State = switch service {
        case "Active": .ok
        case "Last tick overdue": .attention
        case "Loaded": .ok
        default: .off
        }
        let machine = live?.machine
        section.rows.append(.plain("Install source", live?.installSourceLabel))
        if let machine { section.rows.append(.technical("Directory", machine.installDirectory)) }
        section.rows += [
            .plain("Update channel", live?.channelLabel),
            .plain("Installed", InformationText.date(live?.installedUpdatedAt)),
            .status("Background service", serviceState, service),
            .plain("Server running since", InformationText.date(live?.webRunningSince)),
            .plain("Uptime", live?.uptimeAtObservation.map(uptime)),
            .technical("IP address", live?.backendIP),
        ]
        // A server older than these facts reports none, and then there are no rows to call unavailable.
        if let machine {
            section.rows += [
                .plain("Operating system", machine.operatingSystem),
                .plain("Processor", machine.processor),
                .plain("Memory", machine.memory),
                .plain("Disk", machine.disk),
                .plain("Load", machine.loadText),
            ]
        }
        section.rows.append(.plain("Found via", source))
        guard let live else {
            if request != nil { section.placeholder = "No report from this workspace yet" }
            return section
        }
        func yes(_ value: Bool?) -> String? { value.map { $0 ? "Yes" : "No" } }
        section.details = [
            .plain("Version report", InformationText.date(live.backendObservedAt ?? live.observedAt)),
            .plain("Web server initialized", InformationText.date(live.webObservedSince)),
            .plain("Installed version", live.differentInstalledVersion),
            .plain("Running version", live.daemonRunningVersion),
            .plain("Running since", InformationText.date(live.daemonRunningSince)),
            .plain("Observed version", live.daemonLastVersion),
            .plain("Last tick", InformationText.date(live.daemonLastObservedAt)),
            .plain("Tick stale", yes(live.daemonObservationStale)),
            .plain("Registered", InformationText.date(live.daemonRegisteredAt)),
            .plain("Loaded", yes(live.daemonLoaded)),
            .plain("Ownership verified", yes(live.daemonOwned)),
            .plain("Status checked", InformationText.date(live.daemonStatusObservedAt)),
        ].filter { $0.display != nil }
        if live.version.range(of: #"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$"#, options: .regularExpression) != nil,
           let release = URL(string: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v" + live.version) {
            section.link = ("Release details", release)
        }
        return section
    }

    private func uptime(_ interval: TimeInterval) -> String {
        if interval < 60 { return "Under a minute" }
        let minutes = Int(interval) / 60
        let hours = minutes / 60
        if hours >= 24 { return "\(hours / 24)d \(hours % 24)h" }
        if hours > 0 { return "\(hours)h \(minutes % 60)m" }
        return "\(minutes)m"
    }
}

private func connectionIcon(_ symbol: String, label: String) -> some View {
    Image(systemName: symbol)
        .font(.body.weight(.medium))
        .foregroundStyle(ConnectionPalette.accent)
        .frame(width: 44, height: 44)
        .contentShape(Rectangle())
        .accessibilityLabel(label)
}

@MainActor
private func connectionIconButton(_ symbol: String, label: String, action: @escaping () -> Void) -> some View {
    Button(action: action) { connectionIcon(symbol, label: label) }
        .buttonStyle(.plain)
        .help(label)
}

@MainActor
private func connectionSheetHeader<Actions: View>(_ title: String, @ViewBuilder actions: () -> Actions) -> some View {
    let heading = Text(title)
        .font(.system(.title2, design: .serif, weight: .semibold))
        .accessibilityAddTraits(.isHeader)
    let buttons = HStack(spacing: 0, content: actions)
    return ViewThatFits(in: .horizontal) {
        HStack(spacing: 4) {
            heading.fixedSize()
            Spacer(minLength: 0)
            buttons
        }
        VStack(alignment: .leading, spacing: 0) {
            heading
            buttons.frame(maxWidth: .infinity, alignment: .trailing)
        }
    }
}

private extension View {
    func connectionPanel() -> some View {
        let shape = RoundedRectangle(cornerRadius: 16)
        return padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white.opacity(0.63), in: shape)
            .overlay { shape.strokeBorder(ConnectionPalette.rule).allowsHitTesting(false) }
    }
}

/// hz also starts this program to ask for the person themself (`PersonCheck`); then it never becomes the app.
@main
enum HeinzelMain {
    @MainActor static func main() {
        #if os(macOS)
        PersonCheck.runIfAsked()
        #endif
        HeinzelApp.main()
    }
}

struct HeinzelApp: App {
    #if os(macOS)
    @NSApplicationDelegateAdaptor(LocalService.self) private var service
    @State private var menu = MacStatusMenu()
    @AppStorage(MenuBarPreferenceKey.showStatusItem) private var showStatusItem = true
    #else
    @UIApplicationDelegateAdaptor(PushAppDelegate.self) private var pushDelegate
    #endif

    init() {
        WorkspaceNotifications.shared.install()
        HeinzelCardHost.install()
        PushNotifications.cloudSignIn = { origin in
            WorkspaceKeychain.signIn(address: origin.absoluteString, newerThan: nil).flatMap { Endpoint($0.link)?.token }
        }
        PushNotifications.shared.alsoEnds = { NamedPlaces.shared.forget(scope: $0) }
        #if os(macOS)
        PushNotifications.shared.localOrigin = {
            guard let endpoint = MenuBarWorkspaceLink.shared.navigation?.countdownEndpoint,
                  WorkspaceNotifications.shared.scope(for: endpoint) == "local" else { return nil }
            return endpoint.origin
        }
        #endif
        #if os(iOS)
        #if targetEnvironment(simulator)
        // A phone's workspace is behind https; the simulator's may be an hz of its own on this Mac.
        PushNotifications.shared.localOrigin = {
            UserDefaults.standard.string(forKey: "serverOrigin").flatMap(URL.init(string:)).flatMap { $0.scheme == "http" ? $0 : nil }
        }
        #endif
        // At launch: a Lock Screen button or a notification may be what started the app.
        AttentionPhone.install(links: { PhoneCountdown.links() }, gone: { PhoneCountdown.gone() },
                               signer: { PhoneCountdown.signer() })
        PushNotifications.shared.endCountdown(of: { UserDefaults.standard.string(forKey: "serverOrigin") }) {
            PhoneWork.shared.forget()
            AttentionPhone.shared?.forget()
        }
        #endif
    }

    var body: some Scene {
        #if os(macOS)
        Window("Heinzelmännchen", id: "workspace") {
            MacWorkspaceHost(menu: menu, service: service)
                // The retained host must reach the title bar before its web toolbar can draw underneath it.
                .ignoresSafeArea(.container, edges: .top)
                .focusedSceneValue(\.workspaceMenuAvailable, menu.available)
                .focusedSceneValue(\.connectionMenuAvailable, menu.connectionAvailable)
                .frame(minWidth: 550, minHeight: 440)
        }
        .defaultSize(width: 1100, height: 760)
        .windowStyle(.hiddenTitleBar)
        .defaultLaunchBehavior(MacLoginLaunch.isLoginItem || WorkspaceReturn.atLaunch?.closed == true ? .suppressed : .automatic)
        .commands {
            WorkspaceCommands()
        }
        MenuBarExtra(isInserted: $showStatusItem) {
            MacStatusMenuView(menu: menu)
        } label: {
            MacStatusLabel(menu: menu, service: service)
                .modifier(MacShareStatusHost())
        }
        .menuBarExtraStyle(.window)
        Window("Quick Chat", id: "quick-chat") {
            MacStatusMenuView(menu: menu, quickChatWindow: true)
        }
        .defaultLaunchBehavior(.suppressed)
        .windowResizability(.contentSize)
        .defaultPosition(.center)
        #else
        WindowGroup {
            ConnectionView()
        }
        #endif
    }
}

#if os(iOS)
/// The iPhone countdown's connection: the widgets' read credential and the workspace's action key. Both are kept
/// readable after the first unlock, so a Lock Screen button works while the phone is locked. An iCloud sign-in also provides
/// a fallback while this installation waits for its own widget credential.
@MainActor
enum PhoneCountdown {
    static func links() -> [AttentionLink] { [widgets(), sharedSignIn()].compactMap { $0 } }

    /// With the widgets' credential, during its renewal still with the old one.
    private static func widgets() -> AttentionLink? {
        guard let store = WidgetCredentialStore.configured() else { return nil }
        let capture = store.capture(), replaced = capture == nil ? store.replaced() : nil
        guard let credential = capture?.credential ?? replaced?.credential, let origin = URL(string: credential.endpoint),
              let client = AttentionClient(origin: origin) else {
            if renewing { NotificationCenter.default.post(name: WidgetCredentialStore.resumeRenewal, object: nil) }
            return nil
        }
        return AttentionLink(client: client, token: credential.token, workspaceID: credential.workspaceID,
                             scope: ActivityWidgetData.currentScope(for: origin) ?? replaced?.scope ?? credential.workspaceID,
                             // In its last minutes a refusal is hz's clock, not a removal.
                             renewing: capture == nil || credential.expiresAt.timeIntervalSinceNow < 300,
                             refused: {
                                 guard let capture else { return }
                                 WidgetCredentialStore.invalidateShared(capture.activation)
                                 ActivityWidgetData.reload()
                             })
    }

    private static var renewing: Bool {
        WidgetCredentialStore.configured().flatMap { ActivityCatalog.pendingEnrollment(url: $0.catalogURL) } != nil
    }

    static func gone() -> Bool {
        let defaults = UserDefaults.standard
        #if DEBUG
        if defaults.string(forKey: "HeinzelDemoActivity") != nil { return false }
        #endif
        let workspace = defaults.string(forKey: "serverOrigin")
        return AttentionStanding.gone(workspace: workspace, shared: AttentionPhone.readWithSharedSignIn,
                                      inKeychain: WorkspaceKeychain.has(address: workspace ?? ""), renewing: renewing)
    }

    /// The chosen workspace's sign-in from iCloud; none once the person signed out of it or removed it here.
    static func sharedSignIn() -> AttentionLink? {
        let defaults = UserDefaults.standard
        guard let address = defaults.string(forKey: "serverOrigin"), let origin = URL(string: address),
              let client = AttentionClient(origin: origin),
              let shared = WorkspaceKeychain.signIn(address: address, newerThan: WorkspaceForgotten.dates(defaults)[address]),
              let token = Endpoint(shared.link)?.token else { return nil }
        return AttentionLink(client: client, token: token, workspaceID: "",
                             scope: ActivityWidgetData.currentScope(for: origin) ?? ActivityWidgetData.scope(for: origin),
                             signedIn: true)
    }

    static func signer() -> DeviceActionSigner? {
        guard let capture = WidgetCredentialStore.configured()?.capture(),
              let endpoint = Endpoint(capture.credential.endpoint) else { return nil }
        return DeviceActionSigner.ready(workspace: WorkspaceNotifications.shared.scope(for: endpoint))
    }
}

/// Reads the countdown on foreground, as a workspace opens, on each poll and once on leaving, and shows the preview its
/// buttons ask for.
private struct PhoneCountdownHost: ViewModifier {
    private struct Moment: Equatable { let phase: ScenePhase, workspace: URL? }

    @ObservedObject var phone: AttentionPhone
    /// The open workspace: a new one is asked at once, not at the next poll a minute later.
    let workspace: URL?
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .task(id: Moment(phase: scenePhase, workspace: workspace)) {
                if scenePhase == .background {
                    let task = UIApplication.shared.beginBackgroundTask()
                    await phone.refresh()
                    UIApplication.shared.endBackgroundTask(task)
                }
                while scenePhase == .active, !Task.isCancelled {
                    let object = await phone.refresh()
                    do { try await Task.sleep(for: .seconds(AttentionClient.pollInterval(object))) } catch { return }
                }
            }
            .safeAreaInset(edge: .top, spacing: 0) {
                if let line = phone.calendarStatusLine(workspace: workspace) {
                    Text(line)
                        .font(.footnote)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(.regularMaterial)
                }
            }
            .sheet(item: $phone.preview) { preview in
                Group {
                    if preview.act == .choose { AttentionChoiceSheet(phone: phone, tapped: preview.object) }
                    else { AttentionPreviewSheet(phone: phone, preview: preview) }
                }
                .makesNoRoomForKeyboard()
            }
    }
}
#endif

extension Notification.Name {
    static let showHeinzelConnection = Notification.Name("showHeinzelConnection")
    /// This device may be somewhere else than before: the page in the window tells its workspace.
    static let heinzelPlaceChanged = Notification.Name("heinzelPlaceChanged")
}

#if os(macOS)
enum MacLoginLaunch {
    static let isLoginItem = NSAppleEventManager.shared().currentAppleEvent?
        .paramDescriptor(forKeyword: AEKeyword(keyAEPropData))?.enumCodeValue == OSType(keyAELaunchedAsLogInItem)
}

/// One retained hosting view keeps the source and its Navigation alive while its window is closed.
private final class MacWorkspaceHostingView: NSHostingView<AnyView> {
    private let visibilityID = UUID().uuidString
    private var visibilityObservers: [NSObjectProtocol] = []
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        for observer in visibilityObservers { NotificationCenter.default.removeObserver(observer) }
        visibilityObservers = []
        if let window {
            for name in [NSWindow.didChangeOcclusionStateNotification, NSWindow.didBecomeKeyNotification,
                         NSWindow.didResignKeyNotification, NSWindow.didMiniaturizeNotification,
                         NSWindow.didDeminiaturizeNotification, NSWindow.willCloseNotification] {
                let closing = name == NSWindow.willCloseNotification
                visibilityObservers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated {
                        self?.updateVisibility(closing: closing)
                    }
                })
            }
        }
        updateVisibility()
    }
    private var defaultsObserver: NSObjectProtocol?
    private var workspaceWindowShown = false
    private func updateVisibility(closing: Bool = false) {
        MacMenuHostSource.scheduler.setVisible(!closing && window?.isVisible == true && window?.isMiniaturized == false,
                                              surface: visibilityID)
        // The parking window is borderless and never shown; only the titled workspace window counts.
        workspaceWindowShown = !closing && window?.styleMask.contains(.titled) == true
        if defaultsObserver == nil {
            defaultsObserver = NotificationCenter.default.addObserver(forName: UserDefaults.didChangeNotification,
                                                                      object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.updateDockPresence() }
            }
        }
        updateDockPresence()
    }
    /// While the menu bar item is on, closing the window leaves Heinzel running as an accessory without a Dock icon.
    private func updateDockPresence() {
        let shown = UserDefaults.standard.object(forKey: MenuBarPreferenceKey.showStatusItem) as? Bool ?? true
        let policy: NSApplication.ActivationPolicy =
            MacDockPresence.policy(statusItemShown: shown, workspaceWindowVisible: workspaceWindowShown) == .accessory
            ? .accessory : .regular
        if NSApp.activationPolicy() != policy { NSApp.setActivationPolicy(policy) }
    }
}

private struct MacWorkspaceHost: NSViewRepresentable {
    let menu: MacStatusMenu
    let service: LocalService
    func makeNSView(context: Context) -> NSHostingView<AnyView> {
        // The window exists even while the menu bar icon is hidden, so the launch wiring must not wait for its label.
        let openWindow = context.environment.openWindow
        MacAppStartup.run(menu: menu, service: service, openQuickChat: {
            openWindow(id: "quick-chat")
            NSApp.activate(ignoringOtherApps: true)
        })
        return menu.host(service: service)
    }
    func updateNSView(_ view: NSHostingView<AnyView>, context: Context) {}
    static func dismantleNSView(_ view: NSHostingView<AnyView>, coordinator: ()) {
        // Return the same source tree to an unordered window when the workspace closes.
        NotificationCenter.default.post(name: .init("parkHeinzelWorkspaceHost"), object: view)
    }
}

/// The Mac countdown's connection to the selected workspace's hz.
///
/// The setting `attention_countdown` switches it: without a credential hz answers 404 while it is off and 401 while it is
/// on, and nothing is issued or shown while it is off. The credential lives in memory only.
@MainActor
private final class MacCountdown {
    private var held: (origin: URL, token: String, workspaceID: String)?

    var wiring: CountdownWiring {
        CountdownWiring(
            connection: { await self.connection() },
            signer: { await self.answers() },
            session: { await self.sessionAct($0) },
            openSetup: { self.open($0) },
            look: { await self.look(speaker: $0) })
    }

    /// The last look read for one origin, with the tag hz gave it and who spoke then. The look is also kept in
    /// defaults, so only the very first start has none.
    private var kept: (origin: URL, speaker: String?, tag: String?, look: CountdownLook?)?
    private static let keptKey = "countdownLook"

    private func stored(_ origin: URL) -> CountdownLook? {
        guard let all = UserDefaults.standard.data(forKey: Self.keptKey),
              let table = try? JSONDecoder().decode([String: CountdownLook].self, from: all) else { return nil }
        return table[origin.absoluteString]?.sanitized
    }

    private func store(_ look: CountdownLook, _ origin: URL) {
        let all = UserDefaults.standard.data(forKey: Self.keptKey)
        var table = all.flatMap { try? JSONDecoder().decode([String: CountdownLook].self, from: $0) } ?? [:]
        table[origin.absoluteString] = look
        if let data = try? JSONEncoder().encode(table) { UserDefaults.standard.set(data, forKey: Self.keptKey) }
    }

    /// The personal Heinzel from hz's widget snapshot, with the credential the countdown already holds. A failed
    /// read, an old hz without the route and a 304 all give the look kept before. It never forgets the credential.
    private func look(speaker: AttentionObject.Speaker?) async -> CountdownLook? {
        guard let held else { return nil }
        let who = speaker?.session ?? speaker?.name
        let known = kept.flatMap { $0.origin == held.origin && $0.speaker == who ? $0 : nil }
        let fallback = (kept.flatMap { $0.origin == held.origin ? $0.look : nil }) ?? stored(held.origin)
        let url = held.origin.appending(path: "api/_web/widget-snapshot")
            .appending(queryItems: [URLQueryItem(name: "version", value: "2")])
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 5)
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer \(held.token)", forHTTPHeaderField: "Authorization")
        request.setValue(held.workspaceID, forHTTPHeaderField: "X-Hz-Workspace-Id")
        if let tag = known?.tag { request.setValue(tag, forHTTPHeaderField: "If-None-Match") }
        guard DeviceActionSigner.permits(origin: held.origin),
              let (data, response) = try? await AttentionClient.session(request),
              let http = response as? HTTPURLResponse, http.statusCode == 200, data.count <= 131_072
        else { return known?.look ?? fallback }
        let look = CountdownLook.pick(snapshot: data, speaker: speaker)
        kept = (held.origin, who, http.value(forHTTPHeaderField: "ETag"), look)
        if let look { store(look, held.origin) }
        return look
    }

    /// Set by the menu bar label, which can open the workspace window.
    static var showWorkspace: (@MainActor () -> Void)?

    /// Whether this Mac can answer, or the one reason it cannot (design D3, in the order of its table).
    private func answers() async -> CountdownAnswers {
        guard let navigation = MenuBarWorkspaceLink.shared.navigation else { return .needs(.workspaceClosed) }
        let scope = WorkspaceNotifications.shared.scope(for: navigation.countdownEndpoint)
        if PushKeyStore.current != nil, let signer = DeviceActionSigner.ready(workspace: scope) { return .ready(signer) }
        // No device key (a build without the push keychain, or Push to this device never used): the workspace's
        // signed-in session answers instead, as the web app does (owner decision of 2026-12-06).
        return .session
    }

    /// One act through the selected workspace page's session; nil when the page could not ask hz.
    private func sessionAct(_ action: AttentionAction) async -> AttentionActOutcome? {
        guard let navigation = MenuBarWorkspaceLink.shared.navigation, let body = try? AttentionClient.body(action),
              let text = String(data: body, encoding: .utf8),
              let (status, data) = await navigation.countdownWebAct(text, timeout: action.act == .approve ? 30 : 8)
        else { return nil }
        // The web head refused before the countdown saw the act (sign-in, origin, an hz without the route).
        guard let data else { return .refused(status) }
        return AttentionClient.outcome(action.act, status: status, data: data)
    }

    private func open(_ setup: CountdownSetup) {
        switch setup {
        case .noBuildKeychain, .gettingReady: break
        case .workspaceClosed: Self.showWorkspace?()
        case .noKey, .keyRefused: WorkspaceMenuRequest.send(.reload)
        }
    }

    private func connection() async -> CountdownConnection? {
        guard let navigation = MenuBarWorkspaceLink.shared.navigation else { return nil }
        let origin = navigation.countdownEndpoint.origin
        if held?.origin != origin {
            held = nil
            guard await Self.countdownOn(origin), let issued = await navigation.countdownCredential() else { return nil }
            held = (origin, issued.token, issued.workspaceID)
        }
        guard let held, let client = AttentionClient(origin: origin, perform: { [weak self] request in
            let (data, response) = try await AttentionClient.session(request)
            // An expired or replaced credential, or the feature switched off: start over at the next poll.
            if request.httpBody == nil, [401, 403, 404].contains((response as? HTTPURLResponse)?.statusCode ?? 0) {
                await self?.forget()
            }
            return (data, response)
        }) else { return nil }
        return CountdownConnection(client: client, token: held.token, workspaceID: held.workspaceID)
    }

    private func forget() { held = nil }

    private static func countdownOn(_ origin: URL) async -> Bool {
        guard let client = AttentionClient(origin: origin) else { return false }
        return await client.read(token: "", workspaceID: "") == .rejected
    }
}

/// What the alerts window is wired to: the selected workspace's page, and the countdown it gives way to (ADR 0245).
@MainActor
private enum MacAlerts {
    static func wiring(countdown: CountdownModel) -> AlertWiring {
        AlertWiring(
            request: { path, body, post in
                await MenuBarWorkspaceLink.shared.navigation?.alertRequest(path, body: body, post: post)
            },
            open: { route in
                MacCountdown.showWorkspace?()
                MenuBarWorkspaceLink.shared.navigation?.openAlert(route: route)
            },
            veiled: { countdown.audience == .shared },
            waits: { countdown.meetingShown },
            present: {
                // Any event of a key or the pointer within the last minute; asking needs no permission.
                guard let any = CGEventType(rawValue: ~0) else { return false }
                return CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: any) < 60
            }
        )
    }
}

/// Everything the menu bar needs once at launch: the workspace host, the Quick Chat shortcut, the right-click menu, the
/// Settings window's inputs and the window's page. Run from the label, which has `openWindow`, and from the workspace
/// host, which exists even when the icon is hidden; each part runs once.
@MainActor
private enum MacAppStartup {
    private static var wired = false
    private static var windowWired = false
    private static var keyKeeper: Task<Void, Never>?

    /// An AI's key on all of the person's Macs (ADR 0212). A key that was taken back on another Mac leaves this one also
    /// when nobody sits at it: the app looks once it reached hz, when it comes to the front, and every five minutes.
    private static func shareKeys(_ service: LocalService) {
        guard let cloud = SharedKeyCloud.current(Bundle.main.infoDictionary), let machine = SharedKeys.Machine.this else { return }
        let keys = SharedKeys(store: cloud, login: SharedKeyLoginKeychain(), machine: machine) { [weak service] arguments, input in
            await service?.command(arguments, input: input)
        }
        Navigation.sharedKeys = (keys, { [weak service] in service?.isLocal($0) == true })
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in if service.localSession != nil { await keys.settle() } }
        }
        keyKeeper = Task {
            while !Task.isCancelled {
                try? await Task.sleep(for: service.localSession == nil ? .seconds(15) : .seconds(300))
                if service.localSession != nil { await keys.settle() }
            }
        }
    }

    static func run(menu: MacStatusMenu, service: LocalService, openWorkspace: (@MainActor () -> Void)? = nil,
                    openQuickChat: (@MainActor () -> Void)? = nil) {
        _ = menu.host(service: service)
        if !wired {
            wired = true
            let context = MenuBarContextMenu.shared
            context.state = { menu.contextMenuState() }
            context.iconShown = { MenuBarVisibility.shown }
            context.willOpen = { menu.refreshWorkspaces?() }
            context.perform = { menu.perform($0) }
            context.dockPerform = { MenuBarContextMenu.dockAction($0) }
            StatusItemSecondaryClick.install { MenuBarVisibility.shown }
            MenuBarSettingsWindow.shared.preferences = menu.preferences
            MenuBarSettingsWindow.shared.context = {
                MenuBarSettingsContext(workspaceName: menu.currentWorkspaceName, workspaceAvailable: menu.available,
                                       backendVersion: menu.thisMacSelected ? ClientIdentity.backendVersion : nil,
                                       openWorkspaceSettings: {
                    MacCountdown.showWorkspace?()
                    WorkspaceMenuRequest.send(.settings)
                })
            }
            let page = MenuBarSectionsPage.shared
            page.sections = { MenuBarSectionStore.shared.update(catalogue: $0, scope: menu.scope) }
            page.openCalendar = { menu.openCalendarFromWindow() }
            page.open = { menu.openFromPage($0) }
            page.attention = { act, id, rev in
                Task { await menu.countdown.run(act, id: id, rev: rev); page.send(["refresh": "meetings"]) }
            }
            Navigation.attentionAct = { act, id, rev in Task { await menu.countdown.run(act, id: id, rev: rev) } }
            shareKeys(service)
        }
        if let openWorkspace, !windowWired {
            windowWired = true
            MacCountdown.showWorkspace = openWorkspace
            MenuBarVisibility.showWorkspace = openWorkspace
            menu.openWorkspace = openWorkspace
        }
        if let openQuickChat {
            menu.preferences.start {
                menu.prepareQuickChat?()
                menu.quickChatFocus += 1
                openQuickChat()
            }
        }
    }
}

private struct MacStatusLabel: View {
    let menu: MacStatusMenu
    let service: LocalService
    @Environment(\.openWindow) private var openWindow
    @AppStorage(MenuBarFeatureSpec.key("countdown")) private var showTime = true
    var body: some View {
        // A template image: macOS draws it for light, dark and tinted menu bars. The status stays in its label.
        MenuBarCountdownLabel(countdown: showTime ? menu.countdown.menuBarText : nil, status: menu.status.label)
            .task {
                MacAppStartup.run(menu: menu, service: service, openWorkspace: {
                    openWindow(id: "workspace")
                    NSApp.activate(ignoringOtherApps: true)
                }, openQuickChat: {
                    openWindow(id: "quick-chat")
                    NSApp.activate(ignoringOtherApps: true)
                })
            }
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                menu.preferences.refreshLogin()
            }
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
                menu.preferences.stop()
                menu.stopCountdown()
            }
    }
}

@MainActor @Observable
private final class MacStatusMenu {
    let preferences = MenuPreferences()
    let countdown = CountdownModel(wiring: MacCountdown().wiring)
    @ObservationIgnored private var countdownPanel: CountdownPanelController?
    @ObservationIgnored private var alertPanel: AlertPanelController?
    func stopCountdown() {
        countdownPanel?.stop()
        alertPanel?.stop()
    }
    @ObservationIgnored private var workspaceHost: NSHostingView<AnyView>?
    @ObservationIgnored private var backgroundWindow: NSWindow?
    @ObservationIgnored private var parkingObserver: NSObjectProtocol?
    func host(service: LocalService) -> NSHostingView<AnyView> {
        if let workspaceHost { return workspaceHost }
        let host = MacWorkspaceHostingView(rootView: AnyView(ConnectionView(service: service, statusMenu: self)))
        host.frame = NSRect(x: 0, y: 0, width: 1100, height: 760)
        workspaceHost = host
        let window = NSWindow(contentRect: host.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        backgroundWindow = window
        parkingObserver = NotificationCenter.default.addObserver(
            forName: .init("parkHeinzelWorkspaceHost"), object: host, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.backgroundWindow?.contentView = self.workspaceHost
            }
        }
        host.layoutSubtreeIfNeeded()
        countdownPanel = CountdownPanelController(model: countdown)
        countdownPanel?.start()
        alertPanel = AlertPanelController(model: AlertModel(wiring: MacAlerts.wiring(countdown: countdown)))
        alertPanel?.start()
        return host
    }
    var snapshot: ActivityWidgetData?
    var scope: String?
    var available = false
    var status: MacMenuStatus = .offline

    func configure(scope: String?, available: Bool) {
        guard self.scope != scope || self.available != available else {
            readCache()
            return
        }
        if self.scope != scope { snapshot = nil }
        self.scope = scope
        self.available = available
        restart()
    }

    func restart() {
        MacMenuHostSource.scheduler.didRefresh = { [weak self] in self?.readCache() }
        readCache()
    }

    func readCache() {
        let cached = ActivityWidgetData.read()
        snapshot = available && cached?.visibleInStatusMenu(scope: scope, at: .now) == true ? cached : nil
        status = MacMenuStatus.resolve(cached, scope: scope, available: available, now: .now)
    }
    var pending: NativeRoute?
    var workspaces: [RecentWorkspace] = []
    var selectedWorkspace: String?
    var workspaceStates: [String: WorkspaceRowState] = [:]
    var thisMacState: WorkspaceRowState?
    var thisMacSelected = false
    var thisMacTitle = "This Mac"
    var canSwitchWorkspace = false
    var connectionAvailable = false
    var pendingWorkspace: MacWorkspaceChoice?
    var refreshWorkspaces: (() -> Void)?
    // App-owned models survive popover dismissal and are never reused across scopes.
    let promptDrafts = NativePromptDrafts.shared
    var prepareQuickChat: (() -> Void)?
    var quickChatFocus = 0

    // MARK: The right-click menu and the window's requests

    /// Opens the workspace window; set at launch from a view that has `openWindow`.
    @ObservationIgnored var openWorkspace: (@MainActor () -> Void)?

    /// The selected workspace's name, for the window header and Settings.
    var currentWorkspaceName: String {
        if thisMacSelected { return thisMacTitle }
        return workspaces.first { $0.address == selectedWorkspace }?.name ?? thisMacTitle
    }

    /// The values of the right-click menu, read when it opens: the workspaces with the same status words as the
    /// Workspaces list, from what is known now (nothing here waits on a probe).
    func contextMenuState() -> MenuBarMenuState {
        var rows: [MenuBarWorkspaceRow] = []
        let local = WorkspaceMenuEntry(name: thisMacTitle, state: thisMacState)
        rows.append(MenuBarWorkspaceRow(id: "local", title: local.title, symbol: local.symbol, current: thisMacSelected, help: nil))
        for item in workspaces.filter({ URL(string: $0.address)?.scheme != "http" }) {
            let entry = WorkspaceMenuEntry(name: item.name, state: workspaceStates[item.address])
            rows.append(MenuBarWorkspaceRow(id: "recent:\(item.address)", title: entry.title, symbol: entry.symbol,
                                            current: item.address == selectedWorkspace, help: item.address))
        }
        let pill = MenuBarMenuModel.statusPill(status: status.rawValue, waiting: snapshot?.waiting ?? 0)
        return MenuBarMenuState(openLine: "\(currentWorkspaceName) · \(pill)", workspaces: rows,
                                canSwitch: canSwitchWorkspace && pendingWorkspace == nil)
    }

    /// A row of the right-click menu was picked.
    func perform(_ id: String) {
        func show() { openWorkspace?(); NSApp.activate(ignoringOtherApps: true) }
        switch id {
        case "open":
            pending = .workspace
            show()
        case "settings":
            MenuBarSettingsWindow.shared.show()
        case "quit":
            NSApp.terminate(nil)
        default:
            let choice: MacWorkspaceChoice
            if id == "workspace.manage" { choice = .manage }
            else if id == "workspace.local" { choice = .local }
            else if id.hasPrefix("workspace.recent:") { choice = .recent(String(id.dropFirst("workspace.recent:".count))) }
            else { return }
            guard canSwitchWorkspace, pendingWorkspace == nil else { return }
            pendingWorkspace = choice
            show()
        }
    }

    /// "Open calendar in app" and the page's own request: the app's calendar once the window can take it.
    func openCalendarFromWindow() {
        pending = .workspace
        openWorkspace?()
        NSApp.activate(ignoringOtherApps: true)
        Task { @MainActor in
            for _ in 0..<20 {
                try? await Task.sleep(for: .milliseconds(250))
                var handled = true
                WorkspaceMenuRequest.send(.calendar) { handled = false }
                if handled { return }
            }
        }
        NSApp.keyWindow?.close()
    }

    /// The page asked to open a place in the app (`open { path }`): the main window, on the page named when the app
    /// has a place for it, else where it was left.
    func openFromPage(_ path: String) {
        pending = .workspace
        openWorkspace?()
        NSApp.activate(ignoringOtherApps: true)
        let first = path.split(separator: "?").first.map(String.init) ?? path
        let action: WorkspaceMenuAction? = switch first {
        case "/": .today
        case "/heinzel": .heinzel
        case "/team": .team
        case "/plugins": .plugins
        default: nil
        }
        if let action {
            Task { @MainActor in
                for _ in 0..<20 {
                    try? await Task.sleep(for: .milliseconds(250))
                    var handled = true
                    WorkspaceMenuRequest.send(action) { handled = false }
                    if handled { return }
                }
            }
        }
        NSApp.keyWindow?.close()
    }

    var quickChat: NativePromptComposer? {
        guard let snapshot, snapshot.expiresAt > .now, let scope = snapshot.workspaceScope else { return nil }
        return promptDrafts.composer(for: scope)
    }
}

private enum MacWorkspaceChoice: Equatable {
    case local, recent(String), manage
}

/// Applies `CloudLoginItemPlan` to the app's login item.
@MainActor
enum CloudLoginItem {
    static func apply(syncEnabled: Bool, published: Bool, defaults: UserDefaults = .standard) {
        let service = SMAppService.mainApp
        let status: CloudLoginItemPlan.Status = switch service.status {
        case .notRegistered, .notFound: .notRegistered
        case .enabled: .enabled
        case .requiresApproval: .requiresApproval
        @unknown default: .unknown
        }
        switch CloudLoginItemPlan.decide(syncEnabled: syncEnabled, published: published, status: status,
                                         settled: defaults.bool(forKey: CloudLoginItemPlan.settledKey),
                                         addedBySync: defaults.bool(forKey: CloudLoginItemPlan.addedBySyncKey)) {
        case .none: return
        case .remember: defaults.set(true, forKey: CloudLoginItemPlan.settledKey)
        case .register:
            // A failure leaves nothing recorded; the next publishing pass looks again.
            guard (try? service.register()) != nil else { return }
            defaults.set(true, forKey: CloudLoginItemPlan.settledKey)
            defaults.set(true, forKey: CloudLoginItemPlan.addedBySyncKey)
        case .unregister:
            guard (try? service.unregister()) != nil else { return }
            defaults.removeObject(forKey: CloudLoginItemPlan.settledKey)
            defaults.removeObject(forKey: CloudLoginItemPlan.addedBySyncKey)
        }
    }

    /// The owner used the app's own login buttons: sync neither re-adds nor later removes what they chose.
    static func ownerChose(defaults: UserDefaults = .standard) {
        defaults.set(true, forKey: CloudLoginItemPlan.settledKey)
        defaults.removeObject(forKey: CloudLoginItemPlan.addedBySyncKey)
    }
}

/// A selection can outlive the window that opened it. Closing it must also cancel restoration.
@MainActor private final class QuickChatWindowLifetime: NSObject {
    private(set) var closed = false
    init(_ window: NSWindow) {
        super.init()
        NotificationCenter.default.addObserver(self, selector: #selector(didClose),
                                               name: NSWindow.willCloseNotification, object: window)
    }
    @objc private func didClose(_ note: Notification) { closed = true }
}

private struct MacStatusMenuView: View {
    let menu: MacStatusMenu
    var quickChatWindow = false
    @Environment(\.openWindow) private var openWindow
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(\.colorScheme) private var scheme
    @State private var visibilityID = UUID().uuidString
    @State private var snoozed = MenuBarNeeds.loadSnoozed()
    @State private var busy: Set<String> = []
    @State private var failures: [String: String] = [:]
    private let store = MenuBarSectionStore.shared
    private let page = MenuBarSectionsPage.shared

    private func open(_ route: NativeRoute) {
        menu.pending = route
        openWindow(id: "workspace")
        NSApp.activate(ignoringOtherApps: true)
        close()
    }

    private func close() {
        // SwiftUI has no dismissal for a menu bar extra's panel; closing its key window is the supported route.
        if quickChatWindow { dismissWindow(id: "quick-chat") } else { NSApp.keyWindow?.close() }
    }

    private var mode: String { scheme == .dark ? "dark" : "light" }
    private var screen: NSScreen? { NSApp.keyWindow?.screen ?? NSScreen.main ?? NSScreen.screens.first }

    /// The countdown message that waits for approval, as a "Needs you" card.
    private var draftNeed: MenuBarNeed? {
        let countdown = menu.countdown
        guard countdown.choice != nil, let draft = countdown.draft else { return nil }
        let meeting = countdown.object?.current?.title ?? countdown.object?.next?.title ?? "the meeting"
        return MenuBarNeed(id: "draft:\(draft.id)", kind: "draft", session: nil, name: draft.to,
                           title: draft.effect == .decline ? "Decline \(meeting)" : "Message to \(draft.to)",
                           detail: draft.text, rev: draft.id)
    }

    private func primaryLabel(_ need: MenuBarNeed) -> String {
        guard need.isDraft else { return "Approve" }
        switch menu.countdown.choice {
        case .decline: return "Decline"
        case .extend: return "Send and extend"
        default: return "Send"
        }
    }

    private func actions(scope: String) -> MenuBarNeedActions {
        MenuBarNeedActions(
            approve: { need in
                if need.isDraft { Task { await menu.countdown.send() } } else {
                    busy.insert(need.id)
                    failures[need.id] = nil
                    page.send(["decide": ["id": need.id, "approve": true]])
                }
            },
            notNow: { need in
                if need.isDraft { menu.countdown.dismiss() } else {
                    snoozed = MenuBarNeeds.snooze(need, into: snoozed, now: .now)
                    MenuBarNeeds.saveSnoozed(snoozed)
                }
            },
            open: { need in
                if need.isDraft { Task { await menu.countdown.show() }; close() }
                else if let session = need.session { open(.chat(workspace: scope, id: session)) }
            },
            minutes: { value in Task { await menu.countdown.pick(value) } })
    }

    private func settle(_ results: [String: (ok: Bool, message: String?)]) {
        for (id, result) in results {
            busy.remove(id)
            if !result.ok { failures[id] = result.message ?? "The terms changed. Open the chat to review." }
            page.forget(id)
        }
    }

    private func column(_ snapshot: ActivityWidgetData, scope: String, composer: NativePromptComposer,
                        showNeeds: Bool, showRoster: Bool) -> some View {
        MenuBarChatColumn(
            composer: composer, scope: scope, roster: snapshot.roster, awake: snapshot.awake,
            showNeeds: showNeeds, showRoster: showRoster,
            needs: MenuBarNeeds.shown(page: page.needs, draft: draftNeed, snoozed: snoozed, now: .now),
            busy: busy, failures: failures,
            chooser: menu.countdown.choice == .late ? menu.countdown.minutes : nil,
            primary: primaryLabel, actions: actions(scope: scope),
            openChat: { request in open(.chat(workspace: request.workspaceScope, id: request.recipientID)) },
            openRoster: { id in open(.chat(workspace: scope, id: id)) },
            close: close, capture: quickChatWindow ? { kind, window in
                await capture(kind, hiding: window, for: composer)
            } : nil, reopenFocus: quickChatWindow ? menu.quickChatFocus : 0)
        .onChange(of: composer.search) { _, _ in menu.prepareQuickChat?() }
        .onChange(of: composer.page) { _, _ in menu.prepareQuickChat?() }
    }

    var body: some View {
        let palette = MenuBarPalette(scheme)
        let snapshot = menu.snapshot.flatMap { $0.expiresAt > .now && $0.workspaceScope != nil ? $0 : nil }
        Group {
            if quickChatWindow {
                quickChat(snapshot)
            } else {
                window(snapshot, palette)
            }
        }
        .onExitCommand(perform: close)
        .modifier(MacShareEntryHost(composer: menu.quickChat))
        .onAppear {
            MacMenuHostSource.scheduler.setVisible(true, surface: visibilityID)
            menu.restart(); menu.prepareQuickChat?(); menu.preferences.refreshLogin()
            if !quickChatWindow {
                StatusItemSecondaryClick.windowOpen = true
                page.send(["shown": true])
            }
        }
        // Statuses are checked when the window opens, so they are there by the time the menu is.
        .onAppear { menu.refreshWorkspaces?() }
        .onDisappear {
            MacMenuHostSource.scheduler.setVisible(false, surface: visibilityID)
            if !quickChatWindow {
                StatusItemSecondaryClick.windowOpen = false
                page.send(["shown": false])
            }
        }
        .onChange(of: page.resultsRevision) { _, _ in settle(page.results) }
        .onChange(of: store.choices) { _, _ in
            page.send(["meetings": MenuBarSections.pageIDs(store.choices, place: .meetings),
                       "plugins": MenuBarSections.pageIDs(store.choices, place: .plugins)])
        }
    }

    private func capture(_ kind: QuickChatCapture, hiding window: NSWindow,
                         for composer: NativePromptComposer) async -> QuickChatCapture.Result {
        guard window.isKeyWindow, menu.quickChat === composer, composer.pending == nil, !composer.sending else { return .cancelled }
        let lifetime = QuickChatWindowLifetime(window)
        window.orderOut(nil)
        let answer: ScreenshotAnswer
        switch kind {
        case .area: answer = await AreaScreenshot().take()
        case .window: answer = await WindowScreenshot().take()
        }
        guard !lifetime.closed, menu.quickChat === composer else { return .cancelled }
        if NSApp.keyWindow == nil || NSApp.keyWindow === window {
            NSApp.activate()
            window.makeKeyAndOrderFront(nil)
        } else {
            window.orderBack(nil)
        }
        switch answer {
        case .taken(let data, let type): return type == .png ? .image(data) : .failed("Couldn’t read this screenshot.")
        case .givenUp: return .cancelled
        case .notAllowed: return .failed("Allow Screen Recording in System Settings, or choose a window.")
        case .failed: return .failed("Couldn’t capture the screenshot. Try again.")
        }
    }

    @ViewBuilder
    private func quickChat(_ snapshot: ActivityWidgetData?) -> some View {
        QuickChatLayout(workspace: menu.currentWorkspaceName) {
            if let snapshot, let scope = snapshot.workspaceScope, let composer = menu.quickChat {
                column(snapshot, scope: scope, composer: composer, showNeeds: false, showRoster: false)
                    .id(scope)
            } else {
                MenuBarNotice(title: "Workspace offline", detail: "Open Heinzel to reconnect. Your drafts are kept.")
            }
        }
    }

    @ViewBuilder
    private func window(_ snapshot: ActivityWidgetData?, _ palette: MenuBarPalette) -> some View {
        let sectionsOn = MenuBarSections.pluginCount(store.choices)
        let layout = MenuBarPanelFrame.layout(screenWidth: screen?.visibleFrame.width ?? 1440, pluginSections: sectionsOn)
        let status = MenuBarMenuModel.statusPill(status: menu.status.rawValue, waiting: menu.snapshot?.waiting ?? 0)
        let attention = menu.status == .attention
            ? MenuBarMenuModel.attention(heinzels: (menu.snapshot?.roster ?? []).map { ($0.id, $0.name, $0.activity) },
                                         waiting: menu.snapshot?.waiting ?? 0)
            : nil
        let pageOn = MenuBarSections.isOn("meetings", in: store.choices) || MenuBarSections.isOn("calendar", in: store.choices)
            || sectionsOn > 0
        let live = snapshot != nil && menu.available
        MenuBarWindowLayout(
            layout: live ? layout : .two, screenHeight: screen?.visibleFrame.height ?? 900,
            header: MenuBarHeader(
                name: menu.countdown.look?.name ?? "Heinzel", head: menu.countdown.head, workspace: menu.currentWorkspaceName,
                status: status, statusIsWarning: ["attention", "offline", "stale"].contains(menu.status.rawValue),
                attention: attention?.text,
                fix: attention.map { found in
                    { if let id = found.heinzel, let scope = snapshot?.workspaceScope {
                        open(.chat(workspace: scope, id: id))
                      } else { open(.workspace) } }
                },
                open: { open(.workspace) },
                settings: { close(); MenuBarSettingsWindow.shared.show() }),
            countdown: menu.countdown.menuBarLine.map { line in
                MenuBarCountdownRow(line: line, place: menu.countdown.presentation?.place,
                                    placeFull: menu.countdown.presentation?.placeFull, head: menu.countdown.head,
                                    buttonTitle: menu.countdown.calendarStatusLine == nil ? "Show countdown window" : "Show calendar status") {
                    Task { await menu.countdown.show() }
                    close()
                }
            },
            notice: live ? nil : AnyView(offline(snapshot, palette)),
            pageHeight: pageOn && live ? page.height : 0,
            chat: {
                if let snapshot, let scope = snapshot.workspaceScope, let composer = menu.quickChat {
                    column(snapshot, scope: scope, composer: composer,
                           showNeeds: MenuBarSections.isOn("needs", in: store.choices),
                           showRoster: MenuBarSections.isOn("roster", in: store.choices))
                }
            },
            page: { pageColumn(layout: layout, scope: snapshot?.workspaceScope, enabled: pageOn && live, palette: palette) })
        .background(MenuBarShortcuts(
            open: { open(.workspace) },
            calendar: { page.send(["key": "calendar"]) },
            settings: { close(); MenuBarSettingsWindow.shared.show() }))
    }

    @ViewBuilder
    private func pageColumn(layout: MenuBarLayout, scope: String?, enabled: Bool, palette: MenuBarPalette) -> some View {
        if enabled, let scope {
            ZStack(alignment: .topLeading) {
                MenuBarSectionsView(page: page).opacity(page.phase == .unavailable ? 0 : 1)
                switch page.phase {
                case .ready: EmptyView()
                case .unavailable:
                    MenuBarPageUnavailable(reason: page.reason, retry: { page.retry() }, open: { open(.workspace) })
                default: MenuBarSectionPlaceholders(titles: ["Meetings", "Calendar"])
                }
            }
            // The column is pinned to the top-left of its space, the same on every open.
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .clipped()
            .task(id: "\(scope)|\(mode)|\(MenuBarSections.query(store.choices, place: .meetings))|\(MenuBarSections.query(store.choices, place: .plugins))|\(layout)") {
                let meetings = MenuBarSections.query(store.choices, place: .meetings)
                let plugins = MenuBarSections.query(store.choices, place: .plugins)
                let mode = mode
                page.load(scope: scope, mode: mode, meetings: meetings, plugins: plugins) {
                    await MenuBarWorkspaceLink.shared.navigation?.menuBarSectionsURL(mode: mode, meetings: meetings, plugins: plugins)
                }
            }
        }
    }

    /// The workspace is offline or its status is old: one notice in place of the columns. A countdown message that
    /// waits for approval is native, so it still shows.
    private func offline(_ snapshot: ActivityWidgetData?, _ palette: MenuBarPalette) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            MenuBarNotice(title: menu.status == .offline ? "Workspace offline" : "Workspace status out of date",
                          detail: "Open Heinzel to reconnect. Your drafts are kept.")
            Button("Open Heinzel") { open(.workspace) }.buttonStyle(MenuBarButtonStyle(expands: false))
            MenuBarNeedsView(items: MenuBarNeeds.shown(page: [], draft: draftNeed, snoozed: [:], now: .now).items, more: 0,
                             roster: [], primary: primaryLabel, actions: actions(scope: ""))
                .frame(width: 290)
        }
    }
}

private struct WorkspaceMenuAvailableKey: FocusedValueKey {
    typealias Value = Bool
}

private struct ConnectionMenuAvailableKey: FocusedValueKey {
    typealias Value = Bool
}

private extension FocusedValues {
    var workspaceMenuAvailable: Bool? {
        get { self[WorkspaceMenuAvailableKey.self] }
        set { self[WorkspaceMenuAvailableKey.self] = newValue }
    }
    var connectionMenuAvailable: Bool? {
        get { self[ConnectionMenuAvailableKey.self] }
        set { self[ConnectionMenuAvailableKey.self] = newValue }
    }
}

private struct WorkspaceCommands: Commands {
    @FocusedValue(\.workspaceMenuAvailable) private var workspaceAvailable
    @FocusedValue(\.connectionMenuAvailable) private var connectionAvailable
    @AppStorage(MenuBarPreferenceKey.showStatusItem) private var showStatusItem = true
    private let website = "https://heinzel.team"
    private let repository = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel"

    var body: some Commands {
        CommandGroup(replacing: .appInfo) {
            Button("About Heinzelmännchen") {
                WorkspaceMenuRequest.send(.about) {
                    NSApp.orderFrontStandardAboutPanel(nil)
                }
            }
        }
        CommandGroup(replacing: .appSettings) {
            Button("Settings…") { MenuBarSettingsWindow.shared.show() }.keyboardShortcut(",")
            command("Workspace Settings…", .settings)
            command("Check for Updates…", .updates)
            Button("Workspaces…") {
                NotificationCenter.default.post(name: .showHeinzelConnection, object: nil)
            }
            .keyboardShortcut(",", modifiers: [.command, .shift])
            .disabled(connectionAvailable != true)
            Toggle("Show Icon in Menu Bar", isOn: Binding(get: { showStatusItem }, set: { MenuBarVisibility.set($0) }))
        }
        CommandGroup(replacing: .newItem) {
            command("New Chat", .newChat).keyboardShortcut("n")
        }
        CommandGroup(before: .toolbar) {
            command("Search…", .search).keyboardShortcut("k")
            command("Toggle Sidebar", .sidebar).keyboardShortcut("b")
            Divider()
            command("Toggle Terminal", .terminal).keyboardShortcut("j")
            command("Toggle Browser", .browser).keyboardShortcut("b", modifiers: [.command, .shift])
            command("Toggle Side Chat", .chat).keyboardShortcut(";")
            command("Show Notifications", .notifications).keyboardShortcut("n", modifiers: [.command, .shift])
            Divider()
            command("Actual Size", .resetZoom).keyboardShortcut("0")
            command("Zoom In", .zoomIn).keyboardShortcut("=")
            command("Zoom Out", .zoomOut).keyboardShortcut("-")
            command("Reload", .reload).keyboardShortcut("r")
        }
        CommandMenu("Go") {
            command("Today", .today).keyboardShortcut("1")
            command("Heinzelmännchen", .heinzel).keyboardShortcut("2")
            command("Team", .team).keyboardShortcut("3")
            command("Plugins", .plugins).keyboardShortcut("4")
        }
        CommandGroup(replacing: .help) {
            external("Heinzelmännchen Help", website + "/")
            external("Getting Started", website + "/guides/install/")
            external("Product Tour", website + "/guides/tour/")
            command("In-App Help", .help)
            external("Plugin Catalog", website + "/CATALOG/")
            command("View Release Notes", .changelog)
            Menu("Troubleshooting") {
                command("Run Doctor", .doctor)
                command("Copy Diagnostics", .copy)
                command("Restart Background Service…", .daemon)
            }
            Divider()
            // The page asks who gets it, then points; where that is switched off or no page answers, the public issues.
            Button("Suggest a Change…") {
                WorkspaceMenuRequest.send(.suggest) { open(repository + "/issues/new") }
            }
            .disabled(workspaceAvailable != true)
            external("Get Support", repository + "/issues")
            external("Report an Issue…", repository + "/issues/new")
            external("Heinzelmännchen on GitHub", repository)
            Divider()
            external("Privacy Policy", website + "/privacy/")
            external("Imprint", website + "/imprint/")
        }
    }

    private func command(_ title: String, _ action: WorkspaceMenuAction) -> some View {
        Button(title) { WorkspaceMenuRequest.send(action) }
            .disabled(workspaceAvailable != true)
    }

    private func external(_ title: String, _ address: String) -> some View {
        Button(title) { open(address) }
    }

    private func open(_ address: String) {
        if let url = URL(string: address) { NSWorkspace.shared.open(url) }
    }
}
#endif

struct ConnectionView: View {
    @State private var soundDockAvailableSize = CGSize(width: 600, height: 800)
    @State private var soundscape = SoundscapePlayback.shared
    #if os(macOS)
    @ObservedObject var service: LocalService
    @State private var localBackend: Endpoint.Lifecycle?
    @State private var menuStatusCheck: Task<Void, Never>?
    @State private var localCheckedForMenu: Date?
    @State private var returnAfterLocalRecovery = false
    fileprivate let statusMenu: MacStatusMenu
    #endif

    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL
    @State private var started = false
    @State private var showingColdStart = true
    #if os(iOS)
    /// The workspace being opened as the first thing shown; a notification that comes meanwhile replaces it.
    @State private var opening: UUID?
    /// Words beside the launch picture, once it takes longer than a moment.
    @State private var startupSpeaks = false
    @AppStorage(WorkspaceLeft.key) private var workspaceLeft = Data()
    @AppStorage(PhoneWork.preference) private var showWorkLiveActivity = true
    #endif
    @State private var startupStage = "Preparing Heinzelmännchen…"
    @State private var startupIsSlow = false
    @AppStorage("serverOrigin") private var serverOrigin = ""
    @AppStorage("workspaceHistory") private var workspaceHistory = Data()
    @AppStorage(WorkspaceForgotten.key) private var forgottenWorkspaces = Data()
    @AppStorage("workspaceBackendVersions") private var workspaceBackendVersions = Data()
    @AppStorage("appBuildObservation") private var appBuildObservation = Data()
    @State private var cloudDirectory = WorkspaceCloudDirectory()
    private var cloudDirectoryUnavailable: Bool { cloudDirectory.access == .unavailable }
    @State private var attemptedCloudSignIns: [String: Date] = [:]
    #if os(macOS)
    @AppStorage(CloudSyncPreference.key) private var syncWorkspaceSignIn = true
    @AppStorage("cloudPublishNoticeShown") private var cloudPublishNoticeShown = false
    @AppStorage("publishedWorkspaceOrigin") private var publishedWorkspaceOrigin = ""
    @AppStorage(ThisMacIdentity.ownOriginKey) private var ownWorkspaceOrigin = ""
    @State private var originsReachedHere: Set<String> = []
    @State private var syncStatus: String?
    private let offersCloudSignIn = CloudSignInCapability.enabled(Bundle.main.infoDictionary)
    #endif
    @State private var link = ""
    @State private var endpoint: Endpoint?
    private struct PendingSwitch {
        let page: WorkspacePage
        let previousEndpoint: Endpoint?
        let previousRevision: Int
        let remember: Bool
        let source: RecentWorkspace.Source?
        let cloudSignInRejected: Bool
        let menuRevision: Int
        var startsLocal = false
        /// The person gave a sign-in link: another machine may answer at its address now.
        var pastedLink = false
    }

    @State private var pendingSwitch: PendingSwitch?
    @State private var switchSequence = 0
    /// The chat the next workspace begins with, for a Heinzel that was picked in another one's list.
    @State private var arrivalChat: (origin: URL, heinzel: String)?
    @State private var connectingOrigin: URL?
    @State private var connectionAttempt: UUID?
    private enum WorkspaceEntry: Equatable {
        case add, signIn(URL)
    }
    @State private var workspaceEntry: WorkspaceEntry?
    private var signInDestination: URL? {
        if case .signIn(let origin) = workspaceEntry { return origin }
        return nil
    }
    @State private var switchCompletion: CheckedContinuation<Bool, Never>?
    @State private var confirmedOrigin: URL?
    @State private var needsSignIn: Set<URL> = []
    /// Live probes only: a result older than `WorkspaceReachabilityLedger.freshness` no longer counts.
    @State private var directoryLedger = WorkspaceReachabilityLedger()
    @State private var directoryClock = Date()
    @State private var recoveryRestart = WorkspaceRecoveryRestart()
    @State private var connectFlow: WorkspaceConnectFlow?
    @State private var siteDataRemoval: Task<Void, Never>?
    private var directoryResults: [URL: WorkspaceHostProbe] { directoryLedger.freshResults(now: directoryClock) }
    @State private var directoryHasNetwork: Bool?
    /// Whether this device itself has a Tailscale address; read on every path change and directory pass.
    @State private var deviceOnTailnet: Bool?
    @State private var directoryRevision = 0
    @State private var connecting = false
    @State private var deviceCheckInteracting = false
    @State private var internetClientAddress: String?
    @State private var observedDeviceChecks: [String: InformationCheck] = [:]
    private var informationDeviceChecks: [(String, InformationCheck)] {
        ["Internet", "Notifications", "System audio", "Microphone", "iCloud"].map {
            ($0, observedDeviceChecks[$0] ?? .checking)
        }
    }
    @State private var loadingWorkspace = false
    @State private var workspaceBackgrounds: [Int: Color] = [:]
    #if os(iOS)
    @State private var windowControls = CGSize.zero
    @State private var widgetEnrollmentPending: WorkspaceWidgetsNotice.Scope?
    @ScaledMetric(relativeTo: .body) private var bodyText: CGFloat = 17
    #endif
    @State private var error: String?
    @State private var widgetClearNotice: WidgetClearFailure?
    // A definitive missing enrollment route (404 on negotiate) for this workspace, page and scope only (0mdy).
    @State private var widgetBackendUnsupportedOrigin: URL?
    @State private var widgetBackendUnsupportedRevision: Int?
    @State private var widgetBackendUnsupportedScope: Int?
    private var widgetNoticeScope: Int {
        #if os(iOS)
        connectionScopeRevision
        #else
        loadRevision
        #endif
    }
    private func showsWidgetBackendNotice(_ endpoint: Endpoint, revision: Int) -> Bool {
        serverOrigin == endpoint.origin.absoluteString && widgetBackendUnsupportedOrigin == endpoint.origin &&
            widgetBackendUnsupportedRevision == revision && widgetBackendUnsupportedScope == widgetNoticeScope
    }
    @State private var showConnection = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var connectionSheetContentHeight: CGFloat = 350
    @State private var connectionSheetFooterHeight: CGFloat = 88
    private var connectionSheetHeight: CGFloat {
        min(620, max(300, (connectionSheetContentHeight + connectionSheetFooterHeight).rounded(.up)))
    }
    @State private var removalCandidate: RecentWorkspace?
    @State private var choosingWorkspace = false
    @State private var showConnectionHelp = false
    @State private var helpAfterConnection = false
    #if os(iOS)
    @State private var shortcutRouter = AppShortcutRouter.shared
    #endif
    @State private var shortcutDismissal = ShortcutSheetDismissal()
    @State private var pendingShortcut: ShortcutRequest?
    @State private var showHeinzelPicker = false
    @State private var pickerRoster: [WidgetHeinzel] = []
    @State private var pickerSearch = ""
    @State private var pickerPage = 0
    @State private var pickerHasSnapshot = false
    @State private var pickerTimedOut = false
    @State private var widgetRefreshRevision = 0
    @State private var versionRefreshRevision = 0
    @State private var chatRequest: HeinzelChatRequest?
    @State private var showPromptComposer = false
    @State private var dismissingPromptComposer = false
    @State private var tappedRecipient: WidgetPromptTarget?
    private var sheetComposer: NativePromptComposer {
        if let tappedRecipient { return NativePromptDrafts.shared.composer(for: tappedRecipient) }
        return promptComposer
    }
    @State private var disconnectedPromptComposer = NativePromptComposer()
    private var promptComposer: NativePromptComposer {
        guard let scope = widgetWorkspaceScope else { return disconnectedPromptComposer }
        return NativePromptDrafts.shared.composer(for: scope)
    }
    @State private var sharedWorkspace: Endpoint?
    @State private var loadFailure: WorkspaceProblem?
    @State private var loadRevision = 0
    @State private var widgetViewRotation = WidgetViewRotation()
    @State private var pageSessions = WorkspacePageSessions()
    @State private var returnAfterRemoteRecovery = false
    @State private var remoteRecovery: WorkspaceRemoteRecovery?
    @State private var monitorGeneration = 0

    private struct RemoteSessionWatch: Equatable {
        let origin: URL
        let page: Int
        let generation: Int
        let network: Bool?
        let authenticatedPage: Bool
    }

    private var remoteWatch: RemoteSessionWatch? {
        guard let origin = monitoredOrigin, !connecting, !deviceCheckInteracting, workspaceEntry == nil,
              !showConnectionHelp, sharedWorkspace == nil,
              remoteRecovery?.paused != true, remoteRecovery?.issue.canReconnectAutomatically != false else { return nil }
        return RemoteSessionWatch(origin: origin, page: loadRevision, generation: monitorGeneration,
                                  network: routeAvailable(to: origin),
                                  authenticatedPage: confirmedOrigin == origin || remoteRecovery != nil)
    }

    @State private var connectionIssue: WorkspaceProblem?
    /// When the open workspace answered last. Not observed: it changes every few seconds and shows only once it is lost.
    private final class LastAnswer { var at: Date? }
    @State private var lastAnswer = LastAnswer()
    @State private var askedKeptPage = false
    #if os(iOS)
    @State private var connectionProbeRevision = 0
    @State private var connectionProbe: ConnectionProbe?
    @State private var connectionScopeRevision = 0
    @State private var signInProbeScope: Int?

    private struct ConnectionProbe {
        let revision: Int
        let origin: URL
        let manual: Bool
        let task: Task<WorkspaceProblem?, Never>
    }
    #endif
    @FocusState private var editingLink: Bool
    #if os(iOS)
    @State private var refreshingConnection = false
    #endif

    #if os(macOS)
    @State private var connectionMenuIntent = MacConnectionIntent()
    @State private var follower = AppFollower()
    @State private var place = WorkspacePlace(.shared)

    private var menuState: MacMenuState {
        MacMenuState(hasEndpoint: endpoint != nil, choosingWorkspace: choosingWorkspace,
                     starting: showingColdStart || connecting || deviceCheckInteracting,
                     loading: loadingWorkspace, hasProblem: visibleProblem != nil || remoteRecovery != nil,
                     connectionPresented: showConnection,
                     otherSheetPresented: deviceCheckInteracting || workspaceEntry != nil || showConnectionHelp || helpAfterConnection || showHeinzelPicker ||
                        showPromptComposer || removalCandidate != nil || sharedWorkspace != nil)
    }

    private func refreshStatusMenu() {
        refreshWorkspaceMenu()
        statusMenu.configure(scope: widgetWorkspaceScope, available: menuState.workspaceAvailable)
        guard menuState.workspaceAvailable, let snapshot = ActivityWidgetData.read(),
              snapshot.visibleInStatusMenu(scope: widgetWorkspaceScope, at: .now) else {
            statusMenu.snapshot = nil
            return
        }
        statusMenu.snapshot = snapshot
        prepareQuickChat()
    }

    private func prepareQuickChat() {
        guard let snapshot = statusMenu.snapshot, snapshot.expiresAt > .now,
              let scope = snapshot.workspaceScope, scope == widgetWorkspaceScope else { return }
        let composer = statusMenu.promptDrafts.composer(for: scope)
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        guard composer.catalogAvailable, !composer.sending, composer.search.isEmpty,
              let generation = snapshot.generation else { return }
        // A recent chat may be outside the current 50-row page. Resolve it in this catalog's generation.
        for id in QuickEntryRecents.shared.ids(scope: scope) where !composer.roster.contains(where: { $0.id == id }) {
            if let entry = ActivityWidgetData.find(scope: scope, generation: generation, id: id), entry.state != "retired" {
                composer.roster.append(entry.widgetHeinzel)
            }
        }
    }

    private func refreshWorkspaceMenu() {
        statusMenu.workspaces = thisMac.others(recentWorkspaces)
        statusMenu.countdown.selectCalendarWorkspace(confirmedOrigin)
        statusMenu.selectedWorkspace = confirmedOrigin?.absoluteString
        statusMenu.thisMacSelected = confirmedOrigin.map { $0.scheme == "http" || thisMac.contains($0.absoluteString) } ?? false
        statusMenu.thisMacTitle = Self.machineName.map { $0 + " (This Mac)" } ?? "This Mac"
        statusMenu.canSwitchWorkspace = canSwitchWorkspaceFromMenu
        statusMenu.workspaceStates = Dictionary(
            directoryEntries(thisMac.others(recentWorkspaces), now: .now).map { ($0.workspace.address, $0.state) },
            uniquingKeysWith: { first, _ in first })
        // "Not running" only after somebody looked: the list asks the local workspace only while it is shown.
        let looked = directoryVisible || localCheckedForMenu.map {
            Date().timeIntervalSince($0) < WorkspaceReachabilityLedger.freshness
        } ?? false
        let state = thisMacRowState
        statusMenu.thisMacState = state == .localNotRunning && !looked ? .checking : state
    }

    /// The menu shows what is known at once and fills in as answers arrive; it never waits for a probe.
    private func checkMenuStatuses() {
        guard menuStatusCheck == nil else { return }
        let paused = remoteRecovery?.paused == true ? endpoint?.origin : nil
        let origins = recentWorkspaces.compactMap { Endpoint($0.address)?.origin }
            .filter { $0 != paused && directoryLedger.fresh($0, now: .now) == nil }
        menuStatusCheck = Task { @MainActor in
            defer { menuStatusCheck = nil }
            let backend = await service.runningBackend()
            localBackend = backend
            localCheckedForMenu = .now
            refreshWorkspaceMenu()
            let session = Endpoint.probeSession()
            defer { session.invalidateAndCancel() }
            directoryLedger.begin(origins)
            await WorkspaceReachabilityLedger.probeAll(origins, prober: { origin in
                await Endpoint.probeHost(at: origin, using: session)
            }, isCurrent: { true }) { origin, result, at in
                directoryLedger.record(result, for: origin, at: at)
                directoryClock = at
                observeThisMac(origin, probe: result)
                refreshWorkspaceMenu()
            }
        }
    }

    private var canSwitchWorkspaceFromMenu: Bool {
        !connecting && !deviceCheckInteracting && !showingColdStart && !loadingWorkspace &&
            !MacWorkspaceSwitchState.protectsEditor(link: link, focused: editingLink) &&
            !showPromptComposer && !showHeinzelPicker && removalCandidate == nil &&
            !showConnectionHelp && !helpAfterConnection && sharedWorkspace == nil
    }

    private func selectMenuWorkspace(_ choice: MacWorkspaceChoice) async {
        refreshWorkspaceMenu()
        guard statusMenu.canSwitchWorkspace else { return }
        // Discard an old chat destination before changing its workspace scope.
        statusMenu.pending = nil
        switch choice {
        case .local:
            if endpoint?.origin.scheme == "http", loadFailure == nil, service.recovery == nil { return }
            // A working session through this Mac's own address is not switched under the user.
            if let own = ownAddressSession, confirmedOrigin == own, loadFailure == nil, remoteRecovery == nil { return }
            showConnection = false
            if await startLocal() == false {
                var presentation = MacWorkspaceSwitchState(
                    choosingWorkspace: choosingWorkspace, connectionPresented: showConnection,
                    hasEndpoint: endpoint != nil)
                presentation.localStartFailed()
                choosingWorkspace = presentation.choosingWorkspace
                showConnection = presentation.connectionPresented
            }
        case .recent(let address):
            guard let item = recentWorkspaces.first(where: { $0.address == address }) else { return }
            showConnection = false
            await connectRecent(item.address, source: item.source)
        case .manage:
            openConnectionFromMenu()
        }
        refreshStatusMenu()
    }

    private func openConnectionFromMenu() {
        switch menuState.connectionRoute {
        case .setup:
            connectionMenuIntent.requestSetup()
            choosingWorkspace = true
        case .connection: showConnection = true
        case .alreadyVisible, .unavailable: break
        }
    }
    #endif

    private var draftOrigin: URL? {
        draftWorkspace?.origin
    }

    private var draftWorkspace: Endpoint? {
        guard workspaceEntry != nil || choosingWorkspace || endpoint == nil else { return nil }
        return parseWorkspaceLink(link)
    }

    private var forgottenWorkspaceDates: [String: Date] {
        WorkspaceForgotten.dates(forgottenWorkspaces)
    }

    private var availableCloudWorkspaces: [RecentWorkspace] {
        let forgotten = forgottenWorkspaceDates
        return cloudDirectory.workspaces.filter { $0.lastUsed > (forgotten[$0.address] ?? .distantPast) }
    }

    private var shouldRefreshSyncedWorkspaces: Bool {
        #if os(macOS)
        // The status menu is available even while the workspace window is in the background.
        scenePhase == .active
        #else
        scenePhase == .active && (endpoint == nil || choosingWorkspace || showConnection || loadFailure == .signIn)
        #endif
    }

    private struct DirectoryProbe: Equatable {
        let origins: [URL]
        let revision: Int
    }

    private var directoryVisible: Bool {
        scenePhase == .active && (endpoint == nil || choosingWorkspace || showConnection || loadFailure == .signIn)
    }

    private func routeAvailable(to origin: URL) -> Bool? {
        WorkspaceHostProbe.routeAvailable(networkAvailable: directoryHasNetwork, probe: directoryResults[origin])
    }

    private var directoryVersionExpiry: Date? {
        directoryVisible ? directoryLedger.nextVersionExpiry(after: directoryClock) : nil
    }

    /// The checks of the list also say why the workspace the app started with does not answer.
    private var checksDirectory: Bool {
        #if os(iOS)
        directoryVisible || (scenePhase == .active && visibleProblem != nil)
        #else
        directoryVisible
        #endif
    }

    private var directoryProbe: DirectoryProbe? {
        guard checksDirectory, directoryHasNetwork != nil else { return nil }
        let origins = recentWorkspaces.compactMap { Endpoint($0.address)?.origin }
        let paused = remoteRecovery?.paused == true ? endpoint?.origin : nil
        return DirectoryProbe(origins: origins.filter { $0 != paused }, revision: directoryRevision)
    }

    private func checkDirectory(_ probe: DirectoryProbe, forceVersions: Bool = false) async {
        let session = Endpoint.probeSession()
        defer { session.invalidateAndCancel() }
        deviceOnTailnet = WorkspaceTailnet.deviceConnected()
        directoryLedger.begin(probe.origins)
        // Every reachable workspace answers its release live, signed in or not (the public version route), right
        // after its own probe; one that does not answer keeps its last-seen record.
        let needsRead = Set(probe.origins.filter {
            directoryLedger.needsVersionRead($0, now: .now, force: forceVersions)
        })
        await WorkspaceReachabilityLedger.checkAll(probe.origins, needsRead: needsRead, prober: { origin in
            await Endpoint.probeHost(at: origin, using: session)
        }, reader: { origin in
            await Endpoint.readPublicVersion(at: origin, using: session)
        }, isCurrent: { probe == directoryProbe }) { origin, result, release, at in
            directoryLedger.record(result, for: origin, at: at)
            if let release {
                directoryLedger.recordVersion(release, for: origin, at: at)
                rememberSeenVersion(release, for: origin.absoluteString)
            }
            directoryClock = at
            #if os(macOS)
            observeThisMac(origin, probe: result)
            #endif
        }
        directoryClock = .now
        restartRecoveredWorkspaceIfReachable()
    }

    /// A live read is the newest sighting: an unreachable row later says "last seen" with this release and time.
    private func rememberSeenVersion(_ release: WorkspacePublicVersion, for address: String) {
        var versions = recordedVersions
        guard WorkspaceVersionObservation.seen(release, origin: address, at: .now, into: &versions) else { return }
        let newest = versions.sorted { $0.value.observedAt > $1.value.observedAt }.prefix(12)
        if let encoded = try? JSONEncoder().encode(Dictionary(uniqueKeysWithValues: newest.map { ($0.key, $0.value) })) {
            workspaceBackendVersions = encoded
        }
    }

    /// The selected workspace is recovering and the live probe sees its host again: start it over without the user.
    private func restartRecoveredWorkspaceIfReachable() {
        guard let origin = endpoint?.origin, origin.scheme == "https", !connecting, workspaceEntry == nil else { return }
        let recovering = remoteRecovery.map { !$0.paused && $0.issue != .signIn && $0.issue != .denied } ?? false
        if recoveryRestart.observe(reachable: directoryLedger.isReachable(origin, now: .now), recovering: recovering, now: .now) {
            restartRemoteWorkspace(returning: returnAfterRemoteRecovery, asked: askedKeptPage)
            askedKeptPage = true
        }
    }

    /// Drop every remembered failure of the selected workspace and try it now. A page that was kept is asked, not loaded
    /// again: a new one would know nothing of what was being written.
    private func restartRemoteWorkspace(returning: Bool, asked: Bool = false) {
        guard let origin = endpoint?.origin, origin.scheme == "https" else { return }
        let revision = loadRevision
        guard WorkspaceLoss.keepsPage(remoteRecovery), confirmedOrigin == origin,
              let view = pageSessions.view(for: revision) else { return reloadRemoteWorkspace(returning: returning) }
        if returning {
            choosingWorkspace = false
            showConnection = false
        }
        Task {
            let unsent = await WorkspaceWebSession.unsentText(in: view)
            guard loadRevision == revision, let lost = remoteRecovery, WorkspaceLoss.keepsPage(lost) else { return }
            guard WorkspaceLoss.comeBack(asked: asked, unsentText: unsent) == .ask else { return reloadRemoteWorkspace(returning: returning) }
            remoteRecovery = WorkspaceRemoteRecovery(issue: lost.issue)
            monitorGeneration &+= 1
        }
    }

    /// Load the selected workspace again; the monitor then confirms it.
    private func reloadRemoteWorkspace(returning: Bool) {
        remoteRecovery = nil
        connectionIssue = nil
        error = nil
        if returning {
            choosingWorkspace = false
            showConnection = false
        }
        returnAfterRemoteRecovery = false
        monitorGeneration &+= 1
        retryWorkspace()
    }

    private var recentWorkspaces: [RecentWorkspace] {
        let local = (try? JSONDecoder().decode([RecentWorkspace].self, from: workspaceHistory)) ?? []
        let forgotten = forgottenWorkspaceDates
        var entries: [String: RecentWorkspace] = [:]
        for item in local + availableCloudWorkspaces {
            guard let target = Endpoint(item.address), target.token == nil, target.origin.absoluteString == item.address else { continue }
            let origin = item.address
            if let known = entries[origin] {
                entries[origin] = RecentWorkspace(address: origin, hostName: item.hostName ?? known.hostName,
                                                  lastUsed: known.lastUsed, source: item.source ?? known.source)
            } else {
                entries[origin] = item
            }
        }
        if let saved = Endpoint(serverOrigin), entries[saved.origin.absoluteString] == nil,
           forgotten[saved.origin.absoluteString] == nil {
            let address = saved.origin.absoluteString
            entries[address] = RecentWorkspace(address: address, lastUsed: .distantPast)
        }
        return entries.values.sorted {
            $0.lastUsed == $1.lastUsed ? $0.name.localizedStandardCompare($1.name) == .orderedAscending : $0.lastUsed > $1.lastUsed
        }
    }

    private func rememberWorkspace(_ target: Endpoint, hostName: String? = nil, source: RecentWorkspace.Source? = nil) {
        guard target.origin.scheme == "https" else { return }
        let address = target.origin.absoluteString
        var local = (try? JSONDecoder().decode([RecentWorkspace].self, from: workspaceHistory)) ?? []
        let previous = local.first(where: { $0.address == address })
        let item = RecentWorkspace(address: address, hostName: hostName ?? previous?.hostName, lastUsed: .now,
                                   source: source ?? previous?.source ?? .pasted)
        local.removeAll { $0.address == address }
        local.insert(item, at: 0)
        if let encoded = try? JSONEncoder().encode(Array(local.prefix(12))) { workspaceHistory = encoded }
    }

    /// Removes any listed workspace, also the selected one (blocked or reconnecting): it is disconnected first. An
    /// iCloud entry also leaves iCloud Keychain, so every device drops it; if that fails the row stays.
    /// A merged row stands for older addresses of the same Mac (WorkspaceDirectoryMerge): all of them go, iCloud ones
    /// included, so no hidden twin comes back; a row that stands alone removes only itself.
    private func forgetWorkspace(_ item: RecentWorkspace) {
        guard !connecting, isRemovable(item) else { return }
        let rows = recentWorkspaces
        let members = WorkspaceDirectoryMerge.removal(of: item.address, in: directoryMerge(rows))
        // The shown row first: if its iCloud item cannot be removed, nothing else is.
        guard forgetSingle(item) else { return }
        for address in members where address != item.address {
            if let twin = rows.first(where: { $0.address == address }), isRemovable(twin) { _ = forgetSingle(twin) }
        }
    }

    private func directoryMerge(_ rows: [RecentWorkspace]) -> WorkspaceDirectoryMerge.Result {
        WorkspaceDirectoryMerge.merge(rows, ledger: directoryLedger, now: directoryClock, recorded: recordedVersions,
                                      pinned: directoryPinned)
    }

    /// The workspace you are in or connecting to keeps its own row.
    private var directoryPinned: Set<String> {
        Set([endpoint?.origin.absoluteString, connectingOrigin?.absoluteString].compactMap { $0 })
    }

    @discardableResult
    private func forgetSingle(_ item: RecentWorkspace) -> Bool {
        #if os(iOS)
        // Revoke on the exact workspace before removing the row. A failed removal must stay visible for retry.
        if CookieHandoff.enabled, let target = Endpoint(item.address) {
            guard let pins = CookieKeychainPins.current,
                  CookiePinning.forgetSender(workspace: target.origin.absoluteString, pins: pins,
                                             grants: CookieDefaultsGrants(), ledger: CookieDefaultsLedger()) else {
                error = "Couldn’t remove browser permissions. Unlock this device and try again."
                return false
            }
        }
        #endif
        if item.source == .iCloud {
            switch WorkspaceRemoval.removeSynced(address: item.address,
                                                 token: { WorkspaceKeychain.published(address: $0)?.token },
                                                 delete: { WorkspaceKeychain.remove(address: $0) }) {
            case .keychainFailed:
                error = WorkspaceRemoval.keychainFailure
                return false
            case .removed(let revoke):
                // hz drops this phone's push address first, while the sign-in still counts there.
                let told = Endpoint(item.address).map {
                    PushNotifications.shared.signedOut(scope: WorkspaceNotifications.shared.scope(for: $0), removed: true, signIn: revoke)
                }
                if let revoke {
                    Task {
                        await told??.value
                        await Self.revokeIssued(token: revoke, address: item.address)
                    }
                }
            }
        }
        #if os(iOS)
        let last = [endpoint?.origin.absoluteString, serverOrigin, left?.address].contains(item.address)
        #endif
        if endpoint?.origin.absoluteString == item.address { disconnect() }
        #if os(iOS)
        if last, let origin = URL(string: item.address) { remember(left: origin, .removed) }
        #endif
        var versions = (try? JSONDecoder().decode([String: WorkspaceVersionObservation].self, from: workspaceBackendVersions)) ?? [:]
        versions.removeValue(forKey: item.address)
        if let encoded = try? JSONEncoder().encode(versions) { workspaceBackendVersions = encoded }
        var local = (try? JSONDecoder().decode([RecentWorkspace].self, from: workspaceHistory)) ?? []
        local.removeAll { $0.address == item.address }
        if let encoded = try? JSONEncoder().encode(local) { workspaceHistory = encoded }
        var forgotten = (try? JSONDecoder().decode([String: Date].self, from: forgottenWorkspaces)) ?? [:]
        let latestSync = cloudDirectory.workspaces.first { $0.address == item.address }?.lastUsed ?? .distantPast
        forgotten[item.address] = max(.now, latestSync)
        if let encoded = try? JSONEncoder().encode(forgotten) { forgottenWorkspaces = encoded }
        if serverOrigin == item.address {
            clearWidgetActivity()
            serverOrigin = ""
            #if os(iOS)
            AttentionPhone.shared?.forget()
            #endif
        }
        // Nothing of the old sign-in may outlive removal: a fresh sign-in link must start from scratch.
        if let origin = URL(string: item.address) {
            needsSignIn.remove(origin)
            directoryLedger.forget(origin)
        }
        attemptedCloudSignIns.removeValue(forKey: item.address)
        if connectFlow?.address == item.address { connectFlow = nil }
        let others = recentWorkspaces.compactMap { URL(string: $0.address)?.host() }
        if let removed = Endpoint(item.address), let host = removed.origin.host() {
            withdrawSystemAudio(from: removed.origin)
            PushNotifications.shared.signedOut(scope: WorkspaceNotifications.shared.scope(for: removed), removed: true)
            let earlier = siteDataRemoval
            siteDataRemoval = Task {
                await earlier?.value
                await Self.removeSiteData(host: host, keeping: others)
                // The record above stays when another workspace shares its domain (two Macs on one tailnet).
                await WorkspaceOriginStorage.clear(removed.origin)
            }
        }
        if item.source == .iCloud { refreshSyncedWorkspaces() }
        return true
    }

    private static func revokeIssued(token: String, address: String, whole: Bool = true) async {
        guard token.hasPrefix("hzd_"), let remote = Endpoint(address + "/#token=" + token) else { return }
        await remote.revokeDeviceToken(whole: whole)
    }

    /// The removed workspace's WebKit data: its session and paired-device tokens, service worker and caches.
    private static func removeSiteData(host: String, keeping others: [String]) async {
        let store = WKWebsiteDataStore.default()
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        let records = await store.dataRecords(ofTypes: types)
        let names = WorkspaceSiteData.recordsToRemove(host: host, keeping: others, records: records.map(\.displayName))
        let matching = records.filter { names.contains($0.displayName) }
        guard !matching.isEmpty else { return }
        await store.removeData(ofTypes: types, for: matching)
    }

    private var diagnosticOrigin: URL? {
        if choosingWorkspace { return draftOrigin }
        if endpoint == nil, let sharedWorkspace { return sharedWorkspace.origin }
        return draftOrigin ?? endpoint?.origin ?? Endpoint(serverOrigin)?.origin
    }

    private var trimmedLink: String { link.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var visibleProblem: WorkspaceProblem? {
        if let loadFailure {
            return loadFailure.canReconnectAutomatically || loadFailure == .signIn ? connectionIssue ?? loadFailure : loadFailure
        }
        return loadingWorkspace ? connectionIssue : nil
    }

    private var monitoredOrigin: URL? {
        guard scenePhase == .active, endpoint?.origin.scheme == "https" else { return nil }
        return endpoint?.origin
    }

    private var canOpenShortcut: Bool {
        scenePhase == .active && !showingColdStart && !deviceCheckInteracting &&
            removalCandidate == nil && !dismissingPromptComposer && shortcutDismissal.waiting == nil &&
            (sharedWorkspace == nil || endpoint == nil)
    }

    private func queueShortcut(_ route: NativeRoute, workTicket: UUID? = nil) {
        endConnectionAttempt()
        pendingShortcut = ShortcutRequest(route: route, origin: endpoint?.origin ?? Endpoint(serverOrigin)?.origin,
                                          workTicket: workTicket)
        advanceShortcutDismissal()
    }

    private func advanceShortcutDismissal() {
        guard pendingShortcut != nil, !deviceCheckInteracting else { return }
        switch shortcutDismissal.next(entry: workspaceEntry != nil, connection: showConnection) {
        case .entry:
            workspaceEntry = nil
            editingLink = false
            link = ""
            error = nil
        case .connection:
            helpAfterConnection = false
            showConnection = false
        case nil: break
        }
    }

    private func shortcutSheetDidDismiss(_ sheet: ShortcutSheetDismissal.Sheet) {
        if shortcutDismissal.finished(sheet) { advanceShortcutDismissal() }
    }

    #if os(iOS)
    private func restoreShortcutWorkspace(for request: ShortcutRequest) async -> Bool {
        guard !connecting, sharedWorkspace == nil else { return false }
        let saved = Endpoint(serverOrigin)?.origin
        switch request.destination(selected: endpoint?.origin, saved: saved) {
        case .superseded: return false
        case .current: return true
        case .restore(let origin):
            switch request.route {
            case .chat(let scope, _), .write(let scope, _):
                if ActivityWidgetData.currentScope(for: origin) != scope { return true }
            default: break
            }
            await connectRecent(origin.absoluteString, checkHost: false, preservingShortcut: request.id)
            return endpoint?.origin == origin && sharedWorkspace == nil
        }
    }
    #endif

    private func canOpenChat(scope: String, id: String, workTicket: UUID?) -> Bool {
        #if os(iOS)
        if let workTicket {
            // A newly created chat can be verified before the widget catalog catches up. Recheck the
            // still-visible card after a cold launch, a workspace restore or the dismissal of a sheet.
            return widgetWorkspaceScope == scope && PhoneWork.shared.destination(workTicket) == .chat(workspace: scope, id: id)
        }
        #endif
        return currentWidgetSnapshot?.workspaceScope == scope && ActivityWidgetData.find(scope: scope, id: id) != nil
    }

    private func openShortcut(_ shortcut: NativeRoute, workTicket: UUID? = nil) {
        endConnectionAttempt()
        editingLink = false
        if showPromptComposer && !shortcut.writes {
            queueShortcut(shortcut, workTicket: workTicket)
            dismissingPromptComposer = true
            showPromptComposer = false
            return
        }
        switch shortcut {
        case .workspaces:
            // A widget can ask to show the picker, never to change the selection.
            #if os(macOS)
            openConnectionFromMenu()
            #else
            if endpoint == nil { choosingWorkspace = true }
            else if !connecting && !choosingWorkspace && workspaceEntry == nil { showConnection = true }
            #endif
        case .workspace:
            showPromptComposer = false
            showHeinzelPicker = false
            helpAfterConnection = false
            showConnectionHelp = false
            showConnection = false
            if endpoint != nil { choosingWorkspace = false }
        case .connectionHelp:
            if showConnection {
                helpAfterConnection = true
                showConnection = false
            } else {
                showConnectionHelp = true
            }
        case .chooseHeinzel:
            showConnection = false
            showConnectionHelp = false
            showHeinzelPicker = true
        case .writePrompt, .write:
            showConnection = false
            showConnectionHelp = false
            showHeinzelPicker = false
            if endpoint != nil { choosingWorkspace = false }
            if case .write(let scope, let id) = shortcut {
                tappedRecipient = WidgetPromptTarget(scope: scope, id: id)
                if scope == widgetWorkspaceScope, sheetComposer.accepted || sheetComposer.delivered { sheetComposer.handOver() }
            } else {
                tappedRecipient = nil
                promptComposer.openGenericWrite(lastCorrespondent: lastCorrespondent)
            }
            refreshPromptSheet()
            showPromptComposer = true
        case .chat(let scope, let id):
            if canOpenChat(scope: scope, id: id, workTicket: workTicket) {
                showConnection = false
                showConnectionHelp = false
                showHeinzelPicker = false
                if endpoint != nil { choosingWorkspace = false }
                chatRequest = HeinzelChatRequest(id: id, workspaceScope: scope, workTicket: workTicket)
            } else {
                showHeinzelPicker = true
            }
        }
    }

    private var widgetWorkspaceScope: String? {
        guard let endpoint else { return nil }
        #if os(macOS)
        guard endpoint.origin.scheme == "http" else { return nil }
        #else
        guard endpoint.origin.absoluteString == serverOrigin else { return nil }
        #endif
        return ActivityWidgetData.currentScope(for: endpoint.origin)
    }

    private var currentWidgetSnapshot: ActivityWidgetData? {
        guard let scope = widgetWorkspaceScope, let snapshot = ActivityWidgetData.read(),
              snapshot.workspaceScope == scope else { return nil }
        return snapshot
    }

    private func refreshPromptSheet() {
        let snapshot = currentWidgetSnapshot
        sheetComposer.prepareCatalog(scope: widgetWorkspaceScope,
                                    snapshot: tappedRecipient == nil ? snapshot : snapshot?.shown(at: .now))
        if tappedRecipient == nil { sheetComposer.addressIfOpen(lastCorrespondent) }
    }

    private var lastCorrespondent: String? { currentWidgetSnapshot.flatMap { WidgetChatPanel.correspondent($0.roster)?.id } }

    private var mayRefreshWidgetActivity: Bool {
        #if os(macOS)
        // Keep the desktop widgets useful while another app is frontmost.
        widgetWorkspaceScope != nil
        #else
        scenePhase == .active && widgetWorkspaceScope != nil
        #endif
    }

    private var heinzelPicker: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                connectionSheetHeader("Choose a Heinzel") {
                    connectionIconButton("xmark", label: "Close") { showHeinzelPicker = false }
                }
                if widgetWorkspaceScope == nil || loadFailure != nil {
                    #if os(macOS)
                    Text("Open the local workspace to load its Heinzels.")
                        .font(.callout).foregroundStyle(ConnectionPalette.muted)
                    Button("Open Local Workspace") {
                        showHeinzelPicker = false
                        if endpoint?.origin.scheme != "http" {
                            Task { await startLocal() }
                        } else if loadFailure != nil {
                            retryWorkspace()
                        }
                    }
                    .prominentButtonStyle()
                    #else
                    Text("Open your current workspace to load its Heinzels.")
                        .font(.callout).foregroundStyle(ConnectionPalette.muted)
                    Button("Open Workspace") {
                        showHeinzelPicker = false
                        if !serverOrigin.isEmpty, endpoint?.origin.absoluteString != serverOrigin {
                            Task { await connectRecent(serverOrigin) }
                        }
                    }
                    .prominentButtonStyle()
                    #endif
                } else if pickerRoster.isEmpty && pickerSearch.isEmpty && pickerPage == 0 {
                    if pickerHasSnapshot {
                        Text("No Heinzels yet").font(.callout).foregroundStyle(ConnectionPalette.muted)
                    } else if pickerTimedOut {
                        Text("Heinzels are unavailable right now.")
                            .font(.callout).foregroundStyle(ConnectionPalette.muted)
                        Button("Try Again") { widgetRefreshRevision += 1 }.prominentButtonStyle()
                    } else {
                        ProgressView("Loading Heinzels…").controlSize(.small)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 0) {
                        TextField("Search Heinzels", text: $pickerSearch).onChange(of: pickerSearch) { pickerPage = 0 }
                        ForEach(pickerRoster) { item in
                            Button {
                                if let snapshot = currentWidgetSnapshot, let scope = snapshot.workspaceScope,
                                   ActivityWidgetData.find(scope: scope, id: item.id) != nil {
                                    chatRequest = HeinzelChatRequest(id: item.id, workspaceScope: scope)
                                    showHeinzelPicker = false
                                }
                            } label: {
                                HStack(spacing: 10) {
                                    if let image = item.portraitImage {
                                        image.resizable().scaledToFit()
                                            .frame(width: 35, height: 35).accessibilityHidden(true)
                                    }
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(item.name).fontWeight(.medium)
                                        Text(item.wants.flatMap { $0.isEmpty ? nil : $0 } ?? item.line ?? item.status)
                                            .font(.caption).lineLimit(1).foregroundStyle(ConnectionPalette.muted)
                                    }
                                    Spacer(minLength: 4)
                                    Image(systemName: "chevron.forward").accessibilityHidden(true)
                                }
                                .frame(minHeight: 48).contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                        if pickerPage > 0 || pickerRoster.count >= 50 {
                            HStack {
                                Button("Previous") { pickerPage -= 1 }.disabled(pickerPage == 0)
                                Button("Next") { pickerPage += 1 }.disabled(pickerRoster.count < 50)
                            }
                        }
                    }
                    .connectionPanel()
                }
            }
            .frame(maxWidth: 420, alignment: .leading)
            .padding(24)
            .frame(maxWidth: .infinity)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            ConnectionFooter().background(Color("StartupBackground"))
        }
        .makesNoRoomForKeyboard(exceptWhileTyping: true)
        .environment(\.colorScheme, .light)
        .tint(ConnectionPalette.accent)
        .presentationBackground(Color("StartupBackground"))
        #if os(macOS)
        .frame(width: 460, height: 440)
        #endif
        .task(id: widgetRefreshRevision) {
            pickerTimedOut = false
            let start = ContinuousClock.now
            while !Task.isCancelled {
                let snapshot = currentWidgetSnapshot
                if let scope = snapshot?.workspaceScope, let generation = snapshot?.generation {
                    pickerRoster = ActivityWidgetData.search(scope: scope, generation: generation, query: pickerSearch, offset: pickerPage * 50).map { entry in
                        snapshot?.roster.first(where: { $0.id == entry.id }) ?? entry.widgetHeinzel
                    }
                } else { pickerRoster = [] }
                pickerHasSnapshot = snapshot != nil
                pickerTimedOut = ContinuousClock.now >= start + .seconds(8)
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }

    private var menuContent: some View {
        content
        .accessibilityHidden(choosingWorkspace)
        .allowsHitTesting(!choosingWorkspace)
        .overlay {
            if choosingWorkspace { setup }
        }
        #if os(macOS)
        .onChange(of: menuState.connectionRoute != .unavailable, initial: true) { _, available in
            statusMenu.connectionAvailable = available
        }
        .onReceive(NotificationCenter.default.publisher(for: .showHeinzelConnection)) { _ in
            openConnectionFromMenu()
        }
        .onChange(of: menuState.workspaceAvailable ? endpoint : nil, initial: true) { _, _ in
            refreshStatusMenu()
        }
        .onChange(of: confirmedOrigin) { _, _ in refreshWorkspaceMenu() }
        .onChange(of: directoryClock) { _, _ in refreshWorkspaceMenu() }
        .onChange(of: workspaceHistory) { _, _ in refreshWorkspaceMenu() }
        .onChange(of: forgottenWorkspaces) { _, _ in refreshWorkspaceMenu() }
        .onChange(of: cloudDirectoryUnavailable) { _, _ in refreshWorkspaceMenu() }
        .onChange(of: cloudDirectory.workspaces.map { "\($0.address)|\($0.name)|\($0.source?.rawValue ?? "")" }) { _, _ in
            refreshWorkspaceMenu()
        }
        .onChange(of: canSwitchWorkspaceFromMenu) { _, _ in refreshWorkspaceMenu() }
        .onAppear {
            service.onLost = { presentLocalLoss() }
            service.verifyRecoveredPage = { try await verifyLocalPage($0) }
            service.renewPageSession = { try await renewLocalPage($0, token: $1) }
            service.onRecovered = { restoreLocalSession($0) }
            service.setForeground(NSApp.isActive)
            followHz()
            knowThePlace()
            statusMenu.prepareQuickChat = { prepareQuickChat() }
            statusMenu.refreshWorkspaces = {
                refreshSyncedWorkspaces()
                refreshWorkspaceMenu()
                checkMenuStatuses()
            }
        }
        .task(id: statusMenu.pendingWorkspace) { @MainActor in
            guard let choice = statusMenu.pendingWorkspace else { return }
            // Keep the claim until completion so repeated clicks cannot start another connection.
            await selectMenuWorkspace(choice)
            statusMenu.pendingWorkspace = nil
        }
        .onReceive(NotificationCenter.default.publisher(for: ActivityWidgetData.changed)) { _ in
            refreshStatusMenu()
        }
        .task(id: statusMenu.snapshot?.expiresAt) {
            guard let expiry = statusMenu.snapshot?.expiresAt else { return }
            if expiry > .now {
                do { try await Task.sleep(for: .seconds(expiry.timeIntervalSinceNow)) } catch { return }
            }
            if statusMenu.snapshot?.expiresAt == expiry { statusMenu.readCache() }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            service.setForeground(true)
            directoryRevision &+= 1
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willResignActiveNotification)) { _ in
            service.setForeground(false)
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in
            service.setSleeping(true)
            follower.setSleeping(true)
        }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.didWakeNotification)) { _ in
            service.setSleeping(false)
            follower.setSleeping(false)
            WhereIAm.shared.again()
        }
        .onDisappear {
            service.setForeground(false)
            service.onLost = nil
            service.verifyRecoveredPage = nil
            service.renewPageSession = nil
            service.onRecovered = nil
            statusMenu.refreshWorkspaces = nil
        }
        .task(id: canOpenShortcut ? statusMenu.pending : nil) { @MainActor in
            guard !Task.isCancelled, canOpenShortcut, let route = statusMenu.pending else { return }
            statusMenu.pending = nil
            queueShortcut(route)
        }
        #endif
    }

    private var presentedContent: some View {
        menuContent
        .onGeometryChange(for: CGSize.self) { $0.size } action: { soundDockAvailableSize = $0 }
        #if !os(macOS)
        .onGeometryChange(for: CGSize.self) { proxy in
            guard #available(iOS 26.0, *) else { return .zero }
            return PageSurroundings.windowControls(corner: proxy.containerCornerInsets.topLeading, below: proxy.frame(in: .global).minY)
        } action: { windowControls = $0 }
        .environment(\.windowControlsHeight, windowControls.height)
        .sheet(isPresented: $soundscape.showingDock) {
            SoundDock(playback: soundscape, availableSize: soundDockAvailableSize)
                .presentationSizing(.fitted)
        }
        #endif
        .sheet(isPresented: Binding(get: { workspaceEntry != nil && !showConnection }, set: { showing in
            if !showing && !showConnection && workspaceEntry != nil { dismissWorkspaceEntry() }
        }), onDismiss: { shortcutSheetDidDismiss(.entry) }) { linkEntrySheet }
        .sheet(isPresented: Binding(get: { connectFlow != nil && workspaceEntry == nil && !showConnection }, set: { showing in
            if !showing && !showConnection { closeConnectSheet() }
        })) { connectSheet }
        .sheet(isPresented: Binding(get: { showConnection }, set: { showing in
            if showing { showConnection = true } else { dismissConnectionPicker() }
        }), onDismiss: {
            shortcutSheetDidDismiss(.connection)
            if helpAfterConnection {
                helpAfterConnection = false
                showConnectionHelp = true
            }
        }) {
            if let endpoint { connectionSheet(for: endpoint) }
        }
        .onChange(of: showConnection) { _, open in
            if open {
                versionRefreshRevision &+= 1
            } else if pendingSwitch != nil && !choosingWorkspace {
                endConnectionAttempt(supersedeShortcut: true)
            }
        }
        .sheet(isPresented: $showConnectionHelp, onDismiss: { directoryRevision += 1 }) {
            ConnectionHelp(
                origin: diagnosticOrigin,
                activeWorkspace: !choosingWorkspace && draftOrigin == nil && loadFailure == nil && !loadingWorkspace ? endpoint : nil,
                needsSignIn: !choosingWorkspace && loadFailure == .signIn,
                workspaceIsCurrent: { target in endpoint == target && loadFailure == nil && !loadingWorkspace }
            )
                .makesNoRoomForKeyboard()
                .presentationBackground(ConnectionPalette.appSurface)
        }
        .sheet(isPresented: $showHeinzelPicker) { heinzelPicker }
        .sheet(isPresented: $showPromptComposer, onDismiss: { dismissingPromptComposer = false }) {
            NativePromptSheet(composer: sheetComposer, workspaceMatches: tappedRecipient.map { $0.scope == widgetWorkspaceScope } ?? true,
                              refresh: refreshPromptSheet, openWorkspace: {
                if tappedRecipient != nil { queueShortcut(.workspaces) } else { showPromptComposer = false }
            }, openChat: { request in
                showPromptComposer = false
                if request.workspaceScope == widgetWorkspaceScope {
                    chatRequest = HeinzelChatRequest(id: request.recipientID, workspaceScope: request.workspaceScope)
                }
            })
            .id(tappedRecipient.map { $0.scope + "/" + $0.id })
            .presentationBackground(Color("StartupBackground"))
            .task {
                widgetRefreshRevision += 1
                while !Task.isCancelled {
                    refreshPromptSheet()
                    do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                }
            }
        }
    }

    private var lifecycleContent: some View {
        presentedContent
        .task {
            guard !started else { return }
            started = true
            if let build = heinzelAppBuild {
                let previous = try? JSONDecoder().decode(AppBuildObservation.self, from: appBuildObservation)
                let observation = AppBuildObservation.recording(build, previous: previous, now: .now)
                if observation != previous, let encoded = try? JSONEncoder().encode(observation) {
                    appBuildObservation = encoded
                }
            }
            #if os(macOS)
            // AppKit moves this retained host from its parking window into the visible window.
            // That transfer cancels view tasks while the one-shot local attach is still running.
            Task { @MainActor in
                await openInitialWorkspace()
                showingColdStart = false
                await returnToWorkspace()
            }
            #else
            await openInitialWorkspace()
            if opening == nil { showingColdStart = false }
            #endif
        }
        .task(id: shouldRefreshSyncedWorkspaces) {
            var fastReads = 0
            while !Task.isCancelled, shouldRefreshSyncedWorkspaces {
                refreshSyncedWorkspaces()
                resumeCloudSignInIfReady()
                let delay = fastReads < 5 ? 2 : 10
                fastReads += 1
                do { try await Task.sleep(for: .seconds(delay)) } catch { return }
            }
        }
        #if os(macOS)
        .task(id: service.publishingSession) {
            guard let session = service.publishingSession else { return }
            while !Task.isCancelled {
                let origin = await session.ownSharingOrigin(previous: ownWorkspaceOrigin)
                guard !Task.isCancelled else { return }
                if origin != ownWorkspaceOrigin { ownWorkspaceOrigin = origin }
                do { try await Task.sleep(for: .seconds(30)) } catch { return }
            }
        }
        .task(id: syncWorkspaceSignIn ? service.publishingSession : nil) {
            await publishLocalSignIn()
        }
        .onChange(of: syncWorkspaceSignIn) { _, enabled in
            if !enabled {
                removePublishedSignIn()
                CloudLoginItem.apply(syncEnabled: false, published: false)
            }
        }
        #endif
        .onChange(of: deviceCheckInteracting) { _, busy in
            if !busy { advanceShortcutDismissal() }
        }
        .onChange(of: scenePhase) { _, phase in
            #if os(iOS)
            if phase != .active, signInProbeScope == connectionScopeRevision {
                loadFailure = .signIn
                loadingWorkspace = false
            }
            invalidateConnectionScope()
            #endif
        }

        .task(id: pendingSwitch?.page.id) {
            guard let revision = pendingSwitch?.page.id else { return }
            do { try await Task.sleep(for: .seconds(12)) } catch { return }
            finishPendingSwitch(revision, issue: .slow)
        }
        .onDisappear {
            #if os(macOS)
            if showingColdStart { return }
            #endif
            endConnectionAttempt(supersedeShortcut: true)
        }
        .onReceive(NotificationCenter.default.publisher(for: ActivityWidgetData.clearFailed).receive(on: RunLoop.main)) { note in
            guard let failure = note.object as? WidgetClearFailure else { return }
            if failure.automatic, let target = failure.target {
                Task {
                    do { try await Task.sleep(for: .seconds(1)) } catch { return }
                    WidgetCredentialStore.retryShared(target)
                }
            } else {
                widgetClearNotice = failure
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: ActivityWidgetData.clearFinished).receive(on: RunLoop.main)) { note in
            if let notice = widgetClearNotice, notice.resolved(by: note) { widgetClearNotice = nil }
        }
        #if os(iOS)
        .onChange(of: widgetWorkspaceNames, initial: true) { _, names in
            ActivityWidgetData.updateWorkspaceNames(names, activation: ActivityWidgetData.currentActivation())
        }
        #endif
        .onReceive(NotificationCenter.default.publisher(for: WidgetCredentialStore.activationChanged).receive(on: RunLoop.main)) { notification in
            #if os(iOS)
            PhoneWork.shared.revalidate()
            ActivityWidgetData.updateWorkspaceNames(widgetWorkspaceNames, activation: ActivityWidgetData.currentActivation())
            // The countdown can be read from now on, not only at the next poll.
            Task { await AttentionPhone.shared?.refresh() }
            #endif
            let activation = ActivityWidgetData.currentActivation()
            guard widgetViewRotation.shouldReload(notificationID: notification.object as? String,
                                                  currentID: activation?.id, currentEndpoint: activation?.endpoint,
                                                  visibleEndpoint: endpoint?.origin.absoluteString) else { return }
            reloadForWidgets()
        }
        .onReceive(NotificationCenter.default.publisher(for: WidgetCredentialStore.preparationRecovered).receive(on: RunLoop.main)) { notification in
            guard let activation = ActivityWidgetData.currentActivation(),
                  notification.object as? String == activation.id,
                  activation.endpoint == endpoint?.origin.absoluteString else { return }
            reloadForWidgets()
        }
        .onReceive(NotificationCenter.default.publisher(for: WidgetCredentialStore.receiptRetired).receive(on: RunLoop.main)) { notification in
            let retired = notification.object as? ActivityCatalog.Activation
            guard WidgetViewRotation.shouldReloadRetirement(retired, current: ActivityWidgetData.currentActivation(),
                endpoint: retired?.endpoint, visibleEndpoint: endpoint?.origin.absoluteString,
                credentialFree: retired?.credentialGeneration == nil) else { return }
            reloadForWidgets()
        }
    }

    var body: some View {
        lifecycleContent
        .task(id: scenePhase == .active) {
            // Older results expire by age, so coming back keeps what is still fresh instead of blanking the list.
            directoryHasNetwork = nil
            guard scenePhase == .active else { return }
            var network = WorkspaceNetworkPath()
            let monitor = NWPathMonitor()
            defer { monitor.cancel() }
            for await path in monitor {
                guard !Task.isCancelled else { return }
                let available: Bool? = switch path.status {
                case .satisfied: true
                case .unsatisfied: false
                case .requiresConnection: nil
                @unknown default: nil
                }
                let change = network.observe(available: available, interfaces: path.availableInterfaces.map(\.name))
                if change.forgetResults { directoryLedger.reset() }
                directoryHasNetwork = available
                if available == true {
                    PushNotifications.shared.tellHosts()
                    #if os(iOS)
                    catchUp()
                    #endif
                }
                deviceOnTailnet = WorkspaceTailnet.deviceConnected()
                if change.probeAgain { directoryRevision &+= 1 }
            }
        }
        #if os(macOS)
        .task(id: directoryVisible && service.recovery == nil ? service.localSession : nil) {
            localBackend = nil
            guard directoryVisible, service.recovery == nil, service.localSession != nil else { return }
            while !Task.isCancelled {
                let backend = await service.runningBackend()
                guard !Task.isCancelled else { return }
                localBackend = backend
                do { try await Task.sleep(for: .seconds(10)) } catch { return }
            }
        }
        #endif
        .task(id: directoryVersionExpiry) {
            guard let expiry = directoryVersionExpiry else { return }
            do { try await Task.sleep(for: .seconds(max(0, expiry.timeIntervalSinceNow))) } catch { return }
            guard !Task.isCancelled else { return }
            directoryClock = .now
        }
        .task(id: directoryProbe) {
            guard let probe = directoryProbe else { return }
            // The first pass follows the list appearing or a pull to refresh: read every version again.
            var first = true
            while !Task.isCancelled {
                await checkDirectory(probe, forceVersions: first)
                first = false
                // With no default path, make one bounded check per destination on
                // discovery or path change. While the list is visible, check every 15 s:
                // Online means a probe answered within the last 30 s, or its successor is still in flight.
                guard directoryHasNetwork == true else { return }
                do { try await Task.sleep(for: .seconds(WorkspaceReachabilityLedger.interval)) } catch { return }
            }
        }
        .onChange(of: confirmedOrigin) { _, origin in
            guard let origin, origin.scheme == "https", let opened = Endpoint(origin.absoluteString) else { return }
            PushNotifications.shared.signedIn(scope: WorkspaceNotifications.shared.scope(for: opened))
        }
        .task(id: remoteWatch) {
            #if os(iOS)
            connectionProbeRevision += 1
            connectionProbe?.task.cancel()
            connectionProbe = nil
            #endif
            guard let watch = remoteWatch else { return }
            if watch.authenticatedPage {
                await watchRemoteSession(watch)
            } else {
                await watchConnection(to: watch.origin)
            }
        }
        .task(id: canOpenShortcut ? pendingShortcut?.id : nil) { @MainActor in
            guard !Task.isCancelled, canOpenShortcut, let request = pendingShortcut else { return }
            #if os(iOS)
            let restored = await restoreShortcutWorkspace(for: request)
            guard !Task.isCancelled, pendingShortcut?.id == request.id else { return }
            pendingShortcut = nil
            guard restored else { return }
            #else
            pendingShortcut = nil
            #endif
            openShortcut(request.route, workTicket: request.workTicket)
        }
        #if os(iOS)
        .task(id: shortcutRouter.pending) { @MainActor in
            guard !Task.isCancelled, let shortcut = shortcutRouter.pending else { return }
            shortcutRouter.pending = nil
            queueShortcut(shortcut)
        }
        #endif
        #if os(iOS) && DEBUG
        .task { await LiveActivityController.startDemoIfRequested() }
        .modifier(CookieHandoffDemo())
        #endif
        #if os(iOS)
        .modifier(PhoneCountdownHost(phone: AttentionPhone.shared!, workspace: confirmedOrigin))
        .onReceive(NotificationCenter.default.publisher(for: ActivityWidgetData.invalidated)) { _ in
            PhoneWork.shared.forget()
        }
        .onChange(of: showWorkLiveActivity) { _, enabled in
            if !enabled { PhoneWork.shared.forget() }
        }
        .onChange(of: scenePhase, initial: true) { _, phase in
            if phase == .active { PhoneWork.shared.revalidate() }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)) { _ in
            PhoneWork.shared.background()
        }
        .onReceive(NotificationCenter.default.publisher(for: WorkspaceNotifications.opened)) { _ in openNoticeWorkspace() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { NotificationCenter.default.post(name: WidgetCredentialStore.resumeRenewal, object: nil) }
        }
        #endif
        .modifier(ShareHost(origin: endpoint?.origin))
        .onOpenURL { url in
            #if os(iOS)
            if AttentionPhone.shared?.open(url) == true { return }
            if let ticket = LiveRoute.workTicket(url) {
                if let route = PhoneWork.shared.destination(ticket) { queueShortcut(route, workTicket: ticket) }
                return
            }
            if let id = LiveRoute.joinID(url) {
                if let join = LiveActivityController.joinURL(id) { openURL(join) }
                return
            }
            #endif
            if let card = HeinzelCardHost.destination(url) {
                switch card {
                case .address(let address): openURL(address)
                case .route(let route): queueShortcut(route)
                }
                return
            }
            if url == SoundscapeLink.artist {
                openURL(SoundscapeLink.artist)
                return
            }
            if url == SoundscapeLink.picker {
                soundscape.openPicker()
                return
            }
            if url == SoundscapeLink.video {
                soundscape.dockWidth = nil
                soundscape.openVideo()
                return
            }
            if let id = SoundscapeLink.trackID(url) {
                Task { await soundscape.openWidgetTrack(id) }
                return
            }
            if let shortcut = NativeRoute(url: url) {
                queueShortcut(shortcut)
                return
            }
            guard let target = Endpoint.sharedWorkspace(url) else {
                if endpoint == nil { error = "This Heinzel link is incomplete. Ask the host to share it again." }
                return
            }
            endConnectionAttempt(supersedeShortcut: true)
            if endpoint?.owns(target.origin) == true {
                if loadFailure != nil { retryWorkspace() }
            } else {
                sharedWorkspace = target
            }
        }
        .alert("Open workspace?", isPresented: Binding(
            get: { sharedWorkspace != nil && endpoint != nil && !showConnection && !showConnectionHelp && !connecting },
            set: { if !$0 { sharedWorkspace = nil } }
        ), presenting: sharedWorkspace) { target in
            Button("Open") {
                sharedWorkspace = nil
                Task { await connect(target.origin.absoluteString) }
            }
            Button("Cancel", role: .cancel) {
                // SwiftUI dismisses the alert without changing the selected workspace.
            }
        } message: { target in
            Text(target.origin.absoluteString)
        }
    }

    private func openInitialWorkspace() async {
        #if DEBUG
        if let link = ProcessInfo.processInfo.environment["HZ_SPIKE_SERVER"] {
            startupStage = "Checking workspace connection…"
            await connect(link, remember: false, checkHost: false, initialStartup: true)
            return
        }
        #endif
        #if os(macOS)
        startupStage = "Starting the local workspace…"
        await startLocal(initialStartup: true)
        #else
        refreshSyncedWorkspaces()
        let known = recentWorkspaces
        if let address = WorkspaceStart.opens(asked: WorkspaceNotifications.shared.openedScope, last: serverOrigin, left: left,
                                              known: known.map(\.address), rows: directoryMerge(known).rows.map(\.address)) {
            await openAtStart(address)
        }
        #endif
    }

    #if os(iOS)
    /// The connection or the person is back: what could not be asked meanwhile is asked now, not at the next poll.
    private func catchUp() {
        NotificationCenter.default.post(name: WidgetCredentialStore.resumeRenewal, object: nil)
        Task { await AttentionPhone.shared?.refresh() }
    }

    private var left: WorkspaceLeft? { try? JSONDecoder().decode(WorkspaceLeft.self, from: workspaceLeft) }

    private func remember(left origin: URL, _ reason: WorkspaceLeft.Reason) {
        let value = WorkspaceLeft(address: origin.absoluteString, name: workspaceName(origin), reason: reason)
        if let encoded = try? JSONEncoder().encode(value) { workspaceLeft = encoded }
    }

    /// Why the list is there although a workspace was used before.
    private var leftNote: String? {
        if loadFailure == .signIn, let origin = endpoint?.origin { return WorkspaceLeft.refused(workspaceName(origin)) }
        return endpoint == nil ? left?.note : nil
    }

    /// Opens a workspace as the first thing shown, with no list and no sheet before it. One that does not answer says so
    /// in its own place and goes on trying; the list is one tap away all the time.
    private func openAtStart(_ address: String) async {
        let start = UUID()
        opening = start
        endConnectionAttempt()
        showingColdStart = true
        startupStage = "Opening " + (URL(string: address).map { workspaceName($0) } ?? "the workspace") + "…"
        if let credential = WorkspaceKeychain.signIn(address: address, newerThan: forgottenWorkspaceDates[address]) {
            attemptedCloudSignIns[address] = credential.workspace.lastUsed
            cloudDirectory.observedSignIn(credential.workspace)
            await connect(credential.link, checkHost: false, fallBackToWorkspace: true, source: .iCloud, initialStartup: true)
        } else {
            await connect(address, checkHost: false, source: recentWorkspaces.first { $0.address == address }?.source,
                          initialStartup: true)
        }
        guard opening == start else { return }
        opening = nil
        showingColdStart = false
    }

    /// A tapped notification shows its own workspace, whichever one is open or about to open.
    private func openNoticeWorkspace() {
        guard let scope = WorkspaceNotifications.shared.openedScope, recentWorkspaces.contains(where: { $0.address == scope })
        else { return }
        showConnection = false
        if endpoint == nil {
            choosingWorkspace = false
            Task { await openAtStart(scope) }
        } else if endpoint?.origin.absoluteString == scope {
            choosingWorkspace = false
        } else {
            Task { await connectRecent(scope, checkHost: false) }
        }
    }
    #endif

    private var requestedChat: HeinzelChatRequest? {
        !loadingWorkspace && loadFailure == nil ? chatRequest : nil
    }

    #if os(iOS)
    /// For the closures the page keeps: `scenePhase` there stays what it was when the page was made, which is
    /// `inactive` during a launch, and then the page's Workspaces menu and widget sign-in never worked.
    private static var inFront: Bool { UIApplication.shared.applicationState == .active }
    #endif

    private var machineIdentity: ThisMacIdentity {
        #if os(macOS)
        thisMac
        #else
        ThisMacIdentity()
        #endif
    }

    /// Every workspace this app is signed in to, for a page of the owner's own.
    private func machines(shownAt endpoint: Endpoint) -> [MachineWorkspace] {
        #if os(macOS)
        let name = Self.machineName ?? "This Mac", localSession = service.localSession
        #else
        let name: String? = nil, localSession: Endpoint? = nil
        #endif
        return MachineGallery.workspaces(shown: endpoint, recent: recentWorkspaces, thisMac: machineIdentity,
                                         thisMacName: name, localSession: localSession)
    }

    /// Goes to another workspace and begins there in the chat of one of its Heinzels.
    private func go(to target: MachineWorkspace, chat heinzel: String) async {
        arrivalChat = (target.origin, heinzel)
        defer { arrivalChat = nil }
        #if os(macOS)
        if target.local {
            _ = await startLocal()
            return
        }
        #endif
        await connectRecent(target.origin.absoluteString)
    }

    private func page(_ target: Endpoint) -> WorkspacePage {
        WorkspacePage(endpoint: target, id: switchSequence,
                      chat: arrivalChat.flatMap { $0.origin == target.origin ? $0.heinzel : nil })
    }

    private func workspacePage(_ page: WorkspacePage, obscured: Bool) -> some View {
        let endpoint = page.endpoint
        let revision = page.id
        let scope = widgetNoticeScope
        let appBuild = AppBuildObservation.bridgeMember(
            heinzelAppBuild, observation: try? JSONDecoder().decode(AppBuildObservation.self, from: appBuildObservation)
        )
        #if os(iOS)
        var view = workspaceView(page, obscured: obscured, appBuild: appBuild, scope: scope)
        view.surroundings = PageSurroundings(
            windowControls: windowControls,
            textScale: PageSurroundings.textScale(body: bodyText, width: soundDockAvailableSize.width))
        return view.id(endpoint.url).id(revision)
        #else
        return workspaceView(page, obscured: obscured, appBuild: appBuild, scope: scope).id(endpoint.url).id(revision)
        #endif
    }

    private func workspaceView(_ page: WorkspacePage, obscured: Bool, appBuild: String, scope: Int) -> WorkspaceView {
        let endpoint = page.endpoint
        let revision = page.id
        return WorkspaceView(endpoint: endpoint, isObscured: obscured,
                      registerPage: { pageSessions.register($0, page: revision) },
                      reportsWidgetActivity: mayRefreshWidgetActivity && !obscured,
                      isSelected: { self.endpoint == endpoint && loadRevision == revision },
                      requiresVerification: {
                          pendingSwitch?.page.id == revision ||
                              (self.endpoint == endpoint && loadRevision == revision && confirmedOrigin != endpoint.origin)
                      },
                      isWidgetWorkspaceCurrent: {
            self.endpoint == endpoint && loadRevision == revision && widgetWorkspaceScope != nil
        }, isMenuWorkspaceCurrent: {
            #if os(macOS)
            self.endpoint == endpoint && loadRevision == revision && menuState.workspaceAvailable
            #else
            self.endpoint == endpoint && loadRevision == revision && Self.inFront &&
                confirmedOrigin == endpoint.origin && !choosingWorkspace && !showConnection &&
                workspaceEntry == nil && pendingSwitch == nil && !loadingWorkspace && loadFailure == nil
            #endif
        }, openWorkspaceChooser: {
            guard self.endpoint == endpoint, confirmedOrigin == endpoint.origin, loadRevision == revision,
                  !choosingWorkspace, !showConnection, workspaceEntry == nil, !connecting else { return false }
            #if os(macOS)
            openConnectionFromMenu()
            #else
            showConnection = true
            #endif
            return showConnection
        }, selectedWorkspaceName: {
            self.endpoint == endpoint && confirmedOrigin == endpoint.origin && loadRevision == revision
                ? workspaceName(endpoint.origin) : nil
        }, severalWorkspaces: {
            directoryMerge(recentWorkspaces).rows.count > 1
        }, isOwnWorkspace: {
            availableCloudWorkspaces.contains { Endpoint($0.address)?.origin == endpoint.origin }
        }, machineWorkspaces: {
            guard self.endpoint == endpoint, confirmedOrigin == endpoint.origin, loadRevision == revision else { return [] }
            return machines(shownAt: endpoint)
        }, openChatElsewhere: { address, heinzel in
            guard self.endpoint == endpoint, confirmedOrigin == endpoint.origin, loadRevision == revision, !connecting,
                  let target = MachineGallery.other(address, among: machines(shownAt: endpoint), thisMac: machineIdentity)
            else { return false }
            Task { await go(to: target, chat: heinzel) }
            return true
        }, startChat: page.chat, isEnrollmentViewCurrent: {
            #if os(iOS)
            self.endpoint == endpoint && loadRevision == revision && !choosingWorkspace && !showingColdStart && Self.inFront
            #else
            self.endpoint == endpoint && loadRevision == revision && !choosingWorkspace && !showingColdStart
            #endif
        }, chatRequest: requestedChat, promptComposer: promptComposer, widgetRefreshRevision: widgetRefreshRevision,
        versionRefreshRevision: versionRefreshRevision, appBuildMember: appBuild, ready: {
            if pendingSwitch?.page.id == revision { finishPendingSwitch(revision, issue: nil); return }
            guard self.endpoint == endpoint, loadRevision == revision, remoteRecovery == nil else { return }
            #if os(macOS)
            if service.recovery != nil && endpoint == service.localSession { return }
            #endif
            confirmedOrigin = endpoint.origin
            lastAnswer.at = .now
            loadingWorkspace = false
            loadFailure = nil
        }, reportHostName: { name in
            guard self.endpoint == endpoint, serverOrigin == endpoint.origin.absoluteString,
                  loadRevision == revision else { return }
            rememberWorkspace(endpoint, hostName: name)
        }, reportBackendVersion: { observation in
            guard self.endpoint == endpoint else { return }
            var versions = (try? JSONDecoder().decode([String: WorkspaceVersionObservation].self, from: workspaceBackendVersions)) ?? [:]
            guard WorkspaceVersionObservation.record(observation, origin: endpoint.origin.absoluteString,
                selectedOrigin: self.endpoint?.origin.absoluteString ?? "", requestRevision: revision, currentRevision: loadRevision,
                into: &versions) else { return }
            // The page just read it from this backend: a live version for the row while the probe sees it.
            directoryLedger.recordVersion(observation.release, for: endpoint.origin, at: .now)
            let newest = versions.sorted { $0.value.observedAt > $1.value.observedAt }.prefix(12)
            if let encoded = try? JSONEncoder().encode(Dictionary(uniqueKeysWithValues: newest.map { ($0.key, $0.value) })) {
                workspaceBackendVersions = encoded
            }
        }, reportWidgetBackendUnsupported: { unsupported in
            guard self.endpoint == endpoint, serverOrigin == endpoint.origin.absoluteString,
                  loadRevision == revision, widgetNoticeScope == scope else { return }
            widgetBackendUnsupportedOrigin = unsupported ? endpoint.origin : nil
            widgetBackendUnsupportedRevision = unsupported ? revision : nil
            widgetBackendUnsupportedScope = unsupported ? scope : nil
            #if os(iOS)
            // A same-pairing rotation installs a credential without posting activationChanged.
            if !unsupported { refreshWidgetNotice(for: endpoint) }
            #endif
        }, reportError: { message in
            if pendingSwitch?.page.id == revision { finishPendingSwitch(revision, issue: message); return }
            guard self.endpoint == endpoint, loadRevision == revision else { return }
            #if os(macOS)
            if endpoint == service.localSession, confirmedOrigin == endpoint.origin || service.recovery != nil,
               message != .interrupted {
                service.reportPageIssue(message, for: endpoint)
                return
            }
            #endif
            if endpoint.origin.scheme == "https", confirmedOrigin == endpoint.origin || remoteRecovery != nil,
               message != .interrupted {
                if remoteRecovery?.paused != true { monitorGeneration &+= 1 }
                return
            }
            if message.blocksSession { confirmedOrigin = nil }
            if message.revokesAccess && endpoint.origin.scheme == "https" {
                withdrawSystemAudio(from: endpoint.origin)
                PushNotifications.shared.signedOut(scope: WorkspaceNotifications.shared.scope(for: endpoint))
            }
            if message == .signIn && endpoint.origin.scheme == "https" {
                needsSignIn.insert(endpoint.origin)
                // The navigation error has no captured secure activation.
                // Do not let it revoke a newer credential at this origin.
                let signInWidgetToken = ActivityWidgetData.legacyRefreshToken()
                #if os(iOS)
                guard scenePhase == .active else {
                    loadFailure = .signIn
                    loadingWorkspace = false
                    return
                }
                let scope = connectionScopeRevision
                signInProbeScope = scope
                #endif
                Task {
                    #if os(iOS)
                    defer { if signInProbeScope == scope { signInProbeScope = nil } }
                    while self.endpoint == endpoint, loadRevision == revision,
                          connectionScopeRevision == scope, scenePhase == .active, !Task.isCancelled {
                        guard let result = await sharedConnectionProbe(endpoint.origin, manual: false) else { continue }
                        guard self.endpoint == endpoint, loadRevision == revision,
                              connectionScopeRevision == scope, scenePhase == .active else { return }
                        guard connectionProbe?.revision == result.revision else { continue }
                        connectionIssue = result.issue
                        loadFailure = result.issue ?? .signIn
                        if result.issue == nil, widgetWorkspaceScope != nil, let signInWidgetToken {
                            _ = WidgetCredentialStore.clearShared(expectedToken: signInWidgetToken)
                            ActivityWidgetData.reload()
                        }
                        loadingWorkspace = false
                        finishConnectionProbe(result.revision)
                        return
                    }
                    #else
                    let issue = await Endpoint.connectionIssue(at: endpoint.origin)
                    guard self.endpoint == endpoint, loadRevision == revision else { return }
                    connectionIssue = issue
                    loadFailure = issue ?? .signIn
                    if issue == nil, widgetWorkspaceScope != nil, let signInWidgetToken {
                        _ = WidgetCredentialStore.clearShared(expectedToken: signInWidgetToken)
                        ActivityWidgetData.reload()
                    }
                    loadingWorkspace = false
                    #endif
                }
            } else {
                loadingWorkspace = false
                loadFailure = message
            }
        }, appearance: { color in
            // A staged page paints before it is current, and WebKit does not repeat the colour then.
            workspaceBackgrounds[revision] = color
        })
    }

    @ViewBuilder
    private var content: some View {
        if endpoint != nil, loadFailure == .signIn, pendingSwitch == nil {
            if showingColdStart { startup } else { setup }
        } else if let endpoint = endpoint ?? pendingSwitch?.page.endpoint {
            let revision = loadRevision
            let obscured = self.endpoint == nil || choosingWorkspace || showingColdStart || loadingWorkspace || visibleProblem != nil
            VStack(spacing: 0) {
                WorkspaceSwitchPages(current: self.endpoint.map { WorkspacePage(endpoint: $0, id: revision) },
                                     pending: pendingSwitch?.page, obscured: obscured) { page, hidden in
                    workspacePage(page, obscured: hidden)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .opacity(obscured ? 0 : 1)
                #if os(iOS)
                .background {
                    // Behind the keyboard too: the page ends above it, and its rounded corners show what lies behind.
                    if !obscured { (workspaceBackgrounds[loadRevision] ?? Color("StartupBackground")).ignoresSafeArea() }
                }
                #endif
                .allowsHitTesting(!obscured)
                .task(id: loadingWorkspace) {
                    guard loadingWorkspace else { return }
                    do { try await Task.sleep(for: .seconds(12)) } catch { return }
                    guard self.endpoint == endpoint, loadRevision == revision, loadingWorkspace else { return }
                    loadingWorkspace = false
                    loadFailure = .slow
                }
                .overlay(alignment: .top) {
                    if let connectionIssue, !obscured, remoteRecovery == nil {
                        Button {
                            showConnection = true
                        } label: {
                            HStack(spacing: 8) {
                                Label(connectionIssue.title, systemImage: connectionIssue.icon)
                                Image(systemName: "chevron.forward").accessibilityHidden(true)
                            }
                            .font(.footnote.weight(.medium))
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .background(.regularMaterial, in: Capsule())
                        }
                        .buttonStyle(.plain)
                        .accessibilityHint("Opens Workspace Connection")
                        .padding(.top, 8)
                    } else if !obscured && showsWidgetBackendNotice(endpoint, revision: revision) {
                        Button { showConnection = true } label: {
                            Label("Widget refresh unavailable", systemImage: "exclamationmark.triangle")
                                .font(.footnote.weight(.medium))
                                .padding(.horizontal, 12)
                                .frame(minHeight: 44)
                                .background(.regularMaterial, in: Capsule())
                        }
                        .buttonStyle(.plain)
                        .accessibilityHint("Shows widget connection details")
                        .padding(.top, 8)
                    }
                }
                .accessibilityHidden(obscured)
                .overlay {
                    if showingColdStart {
                        startup
                    } else if self.endpoint == nil || loadFailure == .signIn {
                        if !choosingWorkspace { setup }
                    } else if let problem = visibleProblem {
                        recovery(problem, for: endpoint)
                    } else if loadingWorkspace {
                        startup
                    }
                }
                #if os(macOS)
                .ignoresSafeArea(edges: .top)
                #endif
                // Under the page, not over it: nothing is covered, and it stands above the keyboard while one writes.
                if !obscured, let notice = WorkspaceLoss.notice(remoteRecovery, lastAnswer: lastAnswer.at, now: .now) {
                    WorkspaceOfflineBar(notice: notice) { showConnection = true }
                }
            }
        } else if showingColdStart {
            startup
        } else if let target = sharedWorkspace {
            launchCard(compactBrand: true) {
                Text("Open workspace?")
                    .font(.system(.title2, design: .serif, weight: .semibold))
                    .accessibilityAddTraits(.isHeader)
                workspaceAddress(target.origin)
                Button("Open") {
                    sharedWorkspace = nil
                    Task { await connect(target.origin.absoluteString) }
                }
                .prominentButtonStyle()
                .controlSize(.large)
                Button("Cancel", role: .cancel) { sharedWorkspace = nil }
                    .buttonStyle(.borderless)
            }
        } else {
            setup
        }
    }

    private func connectionSheet(for endpoint: Endpoint) -> some View {
        WorkspaceInformationSurface(version: (heinzelAppBuild?.version).map(WorkspaceReleaseText.readable), background: ConnectionPalette.appSurface) { information in
            connectedDirectory(for: endpoint, information: information)
        } details: { workspaceInformation }
        #if os(macOS)
        .frame(width: 460, height: connectionSheetHeight)
        #endif
        .makesNoRoomForKeyboard()
        .environment(\.colorScheme, .light)
        .tint(ConnectionPalette.accent)
        .background(ConnectionPalette.appSurface)
        .presentationBackground(ConnectionPalette.appSurface)
        .sheet(isPresented: Binding(get: { workspaceEntry != nil }, set: { showing in
            if !showing && workspaceEntry != nil { dismissWorkspaceEntry() }
        }), onDismiss: { shortcutSheetDidDismiss(.entry) }) { linkEntrySheet }
        .sheet(isPresented: Binding(get: { connectFlow != nil && workspaceEntry == nil }, set: { showing in
            if !showing { closeConnectSheet() }
        })) { connectSheet }
        .interactiveDismissDisabled(deviceCheckInteracting)
        .presentationDetents([.height(connectionSheetHeight), .large])

    }

    private func connectedDirectory(for endpoint: Endpoint, information: WorkspaceInformationButton) -> some View {
        let problem = visibleProblem ?? connectionIssue
        return ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                #if os(macOS)
                connectionSheetHeader("Heinzel App") {
                    if let shareURL = endpoint.shareURL {
                        ShareLink(item: shareURL) { connectionIcon("square.and.arrow.up", label: "Share Workspace Link") }
                            .buttonStyle(.plain)
                            .help("Share Workspace Link")
                    }
                    connectionIconButton("questionmark.circle", label: "Connection Help") {
                        helpAfterConnection = true
                        showConnection = false
                    }
                    connectionIconButton("xmark", label: "Close") { showConnection = false }
                }
                #endif
                workspaceDirectoryHeading
                #if os(iOS)
                workspaceDirectoryRows(widgetNotice: widgetNotice(for: endpoint))
                Toggle(isOn: $showWorkLiveActivity) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Live Activities for work")
                        Text("Show longer work on the Lock Screen without names or messages. Updates pause when you leave the app.")
                            .font(.footnote).foregroundStyle(ConnectionPalette.muted)
                    }
                }
                .connectionPanel()
                #else
                workspaceDirectoryRows()
                if showsWidgetBackendNotice(endpoint, revision: loadRevision) {
                    Label("Widget refresh is unavailable. This workspace may need an update. Update Heinzel on its host, then reopen this app.", systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(ConnectionPalette.warning)
                        .connectionPanel()
                }
                #endif
                if let problem, problem != .signIn {
                    Button("Retry " + workspaceName(endpoint.origin), systemImage: "arrow.clockwise") {
                        showConnection = false
                        if remoteRecovery != nil { restartRemoteWorkspace(returning: true) } else { retryWorkspace() }
                    }
                }
                #if os(macOS)
                if endpoint.origin.scheme == "http", offersCloudSignIn {
                    VStack(alignment: .leading, spacing: 4) {
                        Toggle("Sync Sign-in with iCloud", isOn: $syncWorkspaceSignIn)
                        Text("While a sign-in is synced from this Mac, Heinzel opens at login. Switching sync off removes the login item that sync added.")
                            .font(.footnote).foregroundStyle(ConnectionPalette.muted)
                        if syncWorkspaceSignIn, let syncStatus {
                            Text(syncStatus).font(.footnote).foregroundStyle(ConnectionPalette.muted)
                        }
                    }
                    .connectionPanel()
                } else if endpoint.origin.scheme == "http" {
                    Label(CloudSignInCapability.detail(.notInBuild), systemImage: "icloud.slash")
                        .font(.footnote).foregroundStyle(ConnectionPalette.muted)
                        .connectionPanel()
                }
                #endif
                if dynamicTypeSize.isAccessibilitySize { directoryFooter(information) }
            }
            .frame(maxWidth: 420, alignment: .leading)
            .padding(.horizontal, 24)
            .padding(.vertical, 16)
            .frame(maxWidth: .infinity)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in
                connectionSheetContentHeight = height
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !dynamicTypeSize.isAccessibilitySize {
                directoryFooter(information).onGeometryChange(for: CGFloat.self) { $0.size.height } action: { connectionSheetFooterHeight = $0 }
            }
        }
        #if os(iOS)
        .refreshable {
            directoryRevision += 1
            await refreshConnectionStatus(for: endpoint)
            refreshWidgetNotice(for: endpoint)
        }
        .onReceive(Publishers.MergeMany([
            WidgetCredentialStore.activationChanged, WidgetCredentialStore.preparationRecovered,
            WidgetCredentialStore.receiptRetired, ActivityWidgetData.invalidated,
        ].map { NotificationCenter.default.publisher(for: $0) }).receive(on: RunLoop.main)) { _ in
            refreshWidgetNotice(for: endpoint)
        }
        .task(id: widgetEnrollmentScope(for: endpoint)) {
            refreshWidgetNotice(for: endpoint)
        }
        #endif
    }

    #if os(iOS)
    private func widgetEnrollmentScope(for target: Endpoint) -> WorkspaceWidgetsNotice.Scope {
        WorkspaceWidgetsNotice.Scope(origin: target.origin.absoluteString, revision: widgetNoticeScope)
    }

    private func refreshWidgetNotice(for target: Endpoint) {
        let scope = widgetEnrollmentScope(for: target)
        guard endpoint == target, serverOrigin == scope.origin else { return }
        guard let store = WidgetCredentialStore.configured() else {
            widgetEnrollmentPending = nil
            return
        }
        widgetEnrollmentPending = store.capture()?.activation.endpoint == scope.origin ? nil : scope
    }

    private func widgetNotice(for target: Endpoint) -> WorkspaceWidgetsNotice? {
        let scope = widgetEnrollmentScope(for: target)
        guard endpoint == target, serverOrigin == scope.origin else { return nil }
        return WorkspaceWidgetsNotice(active: scope, pending: widgetEnrollmentPending,
            backendUnsupported: showsWidgetBackendNotice(target, revision: loadRevision))
    }
    #endif

    private func recovery(_ problem: WorkspaceProblem, for endpoint: Endpoint) -> some View {
        launchCard(compactBrand: true) {
            Label(problem.title, systemImage: problem.icon)
                .font(.system(.title2, design: .serif, weight: .semibold))
                .foregroundStyle(ConnectionPalette.ink)
                .accessibilityAddTraits(.isHeader)
            if problem == .signIn {
                Label("Workspace reachable", systemImage: "checkmark.circle.fill")
                    .font(.callout.weight(.semibold))
                    .foregroundStyle(ConnectionPalette.accent)
            } else {
                Text(problem.detail(at: endpoint.origin, probe: directoryResults[endpoint.origin],
                                    deviceOnTailnet: deviceOnTailnet, device: WorkspaceTailnet.deviceWord))
                    .font(.callout)
                    .foregroundStyle(ConnectionPalette.muted)
            }
            if endpoint.origin.scheme == "https" {
                workspaceAddress(endpoint.origin, opensConnection: !choosingWorkspace)
            }
            if problem == .signIn {
                Button("Sign In", systemImage: "person.crop.circle") { showWorkspaceEntry(.signIn(endpoint.origin)) }
                    .prominentButtonStyle()
                Button(workspaceSwitchTitle, systemImage: workspaceSwitchSymbol, action: chooseAnotherWorkspace)
                    .buttonStyle(.borderless)
            } else if problem.shouldEnterLink {
                Button("Enter Workspace Link", action: chooseAnotherWorkspace)
                    .prominentButtonStyle()
                    .controlSize(.large)
            } else {
                #if os(iOS)
                if problem.canReconnectAutomatically, WorkspaceUnreachableReason.classify(
                    host: endpoint.origin.host(), failure: directoryResults[endpoint.origin]?.failure,
                    deviceOnTailnet: deviceOnTailnet) == .deviceOffTailnet {
                    Link(destination: WorkspaceTailnetCard.appStore) { Label("Open Tailscale", systemImage: "arrow.up.forward.app") }
                        .buttonStyle(.bordered)
                        .controlSize(.large)
                }
                #endif
                Button("Try Again") { retryWorkspace() }
                    .prominentButtonStyle()
                    .controlSize(.large)
                Button(workspaceSwitchTitle, systemImage: workspaceSwitchSymbol, action: chooseAnotherWorkspace)
                    .buttonStyle(.bordered)
                    .controlSize(.large)
            }
        }
        .multilineTextAlignment(.center)
    }

    private func workspaceAddress(_ origin: URL, opensConnection: Bool = false) -> some View {
        HStack(spacing: 6) {
            if opensConnection {
                connectionIconButton("point.3.connected.trianglepath.dotted", label: "Workspace") {
                    showConnection = true
                }
            } else {
                Image(systemName: "link").accessibilityHidden(true)
            }
            Group {
                if opensConnection { workspaceIdentity(origin).font(.callout.weight(.medium)) }
                else { Text(origin.absoluteString).font(.footnote.monospaced()) }
            }
            .textSelection(.enabled)
            .padding(.vertical, 8)
        }
        .foregroundStyle(ConnectionPalette.muted)
        .multilineTextAlignment(.leading)
        .padding(.leading, opensConnection ? 0 : 12)
        .padding(.trailing, 12)
        .background(.white.opacity(0.6), in: RoundedRectangle(cornerRadius: 8))
    }

    private func changeLink(_ value: String) {
        endConnectionAttempt(supersedeShortcut: true)
        link = value
        error = nil
    }

    private func linkField(_ title: String, submit: @escaping () -> Void) -> some View {
        HStack(spacing: 8) {
            SecureField(title, text: Binding(get: { link }, set: { value in changeLink(value) }))
                .textFieldStyle(.plain)
                .autocorrectionDisabled()
                #if os(iOS)
                .textInputAutocapitalization(.never)
                .keyboardType(.URL)
                .submitLabel(.go)
                #endif
                .focused($editingLink)
                .accessibilityIdentifier("serverLink")
                .onSubmit(submit)
            if !link.isEmpty {
                Button {
                    changeLink("")
                    editingLink = true
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(ConnectionPalette.muted)
                .accessibilityLabel("Clear sign-in URL")
                Button(action: submit) {
                    Group {
                        if connecting {
                            ProgressView().controlSize(.small)
                        } else {
                            Image(systemName: "arrow.right")
                        }
                    }
                    .frame(width: 44, height: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(connecting ? "Verifying workspace" : (workspaceEntry == .add ? "Add workspace" : "Sign in"))
                .disabled(connecting || trimmedLink.isEmpty)
            } else {
                PasteButton(payloadType: String.self) { values in
                    if let value = values.first { changeLink(value) }
                }
                .labelStyle(.titleOnly)
                .buttonStyle(.borderless)
                .controlSize(.regular)
                .fixedSize()
                .frame(minHeight: 44)
            }
        }
        .padding(.leading, 12)
        .padding(.trailing, 6)
        .frame(minHeight: 44)
        .background(.white.opacity(0.72), in: RoundedRectangle(cornerRadius: 10))
        .overlay {
            RoundedRectangle(cornerRadius: 10)
                .strokeBorder(editingLink ? ConnectionPalette.accent : ConnectionPalette.rule)
                .allowsHitTesting(false)
        }
    }

    private var startup: some View {
        #if os(iOS)
        // The picture the system starts the app with stays until the workspace is there. Words and the way to the list
        // come under it when that takes longer than a moment.
        Image("StartupIcon")
            .accessibilityElement()
            .accessibilityLabel(startupText)
            .accessibilityHidden(startupSpeaks)  // the words under it say the same
            .overlay(alignment: .top) {
                if startupSpeaks {
                    VStack(spacing: 18) {
                        HStack(spacing: 9) {
                            ProgressView().controlSize(.small).accessibilityHidden(true)
                            Text(startupText).font(.callout).multilineTextAlignment(.center)
                        }
                        .foregroundStyle(ConnectionPalette.ink)
                        Button("Workspaces", systemImage: workspaceSwitchSymbol, action: chooseAnotherWorkspace)
                            .buttonStyle(.bordered)
                            .controlSize(.large)
                    }
                    .frame(width: 300)
                    .fixedSize()
                    .dynamicTypeSize(...DynamicTypeSize.accessibility3)
                    .padding(.top, 104 + 28)  // under the picture, which is 104 points high
                    .transition(.opacity)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color("StartupBackground").ignoresSafeArea())
            .environment(\.colorScheme, .light)
            .tint(ConnectionPalette.accent)
            .animation(.easeIn(duration: 0.2), value: startupSpeaks)
            .task {
                startupIsSlow = false
                do {
                    if !startupSpeaks { try await Task.sleep(for: .seconds(2.5)) }
                    startupSpeaks = true
                    try await Task.sleep(for: .seconds(2.5))
                    startupIsSlow = true
                } catch { return }
            }
        #else
        startupCard
        #endif
    }

    private var startupCard: some View {
        launchCard(loading: true) {
            HStack(spacing: 9) {
                ProgressView()
                    .controlSize(.small)
                    .environment(\.colorScheme, .light)
                    .accessibilityHidden(true)
                Text(startupText).font(.callout)
            }
            .foregroundStyle(Color(red: 0.337, green: 0.404, blue: 0.369))
            .accessibilityElement(children: .combine)
        }
        .task {
            startupIsSlow = false
            do { try await Task.sleep(for: .seconds(4)) } catch { return }
            startupIsSlow = true
        }
    }

    private var startupText: String {
        #if os(macOS)
        // Starting or restarting the local workspace says what it is doing and when it tries again.
        if let progress = service.startState.progressText, !service.startState.isFailure { return progress }
        #endif
        if startupIsSlow { return "Still trying to open the workspace…" }
        if showingColdStart { return startupStage }
        #if os(iOS)
        if let origin = endpoint?.origin { return "Opening " + workspaceName(origin) + "…" }
        #endif
        return "Opening workspace…"
    }

    private func launchCard(
        loading: Bool = false, compactBrand: Bool = false, @ViewBuilder actions: () -> some View
    ) -> some View {
        ScrollView {
            VStack(spacing: 14) {
                brandHeader(compact: compactBrand || editingLink)
                actions()
                // At accessibility text sizes a pinned footer would cover the card, as on the picker screen.
                if !editingLink && dynamicTypeSize.isAccessibilitySize { ConnectionFooter() }
            }
            .frame(maxWidth: 420)
            .padding(24)
            .frame(maxWidth: .infinity)
        }
        // Pinned to the bottom edge like the setup, picker and help screens, never inside the scrolling content.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !editingLink && !dynamicTypeSize.isAccessibilitySize {
                ConnectionFooter().background(ConnectionPalette.appSurface)
            }
        }
        #if os(iOS)
        .refreshable {
            guard !loading, let endpoint else { return }
            await refreshConnectionStatus(for: endpoint)
        }
        #else
        // Content that fits the window does not scroll; larger text or a smaller window still does.
        .scrollBounceBehavior(.basedOnSize)
        #endif
        .defaultScrollAnchor(editingLink ? .top : .center, for: .alignment)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .environment(\.colorScheme, .light)
        .tint(ConnectionPalette.accent)
        .background(ConnectionPalette.appSurface.ignoresSafeArea())
        .overlay(alignment: .topTrailing) {
            if !loading || startupIsSlow {
                helpButton.padding(.trailing, 12)
            }
        }
    }

    private func brandHeader(compact: Bool = false) -> some View {
        WorkspaceBrandHeader(logo: Image("HeinzelCrew"), tagline: heinzelTagline, compact: compact,
                             muted: ConnectionPalette.muted)
    }

    private var helpButton: some View {
        connectionIconButton("questionmark.circle", label: "Connection Help") {
            editingLink = false
            showConnectionHelp = true
        }
    }

    private var setup: some View {
        WorkspaceInformationSurface(version: (heinzelAppBuild?.version).map(WorkspaceReleaseText.readable), background: ConnectionPalette.appSurface) { information in
            startDirectory(information)
        } details: { workspaceInformation }
        .environment(\.colorScheme, .light)
        .tint(ConnectionPalette.accent)
        .background(ConnectionPalette.appSurface.ignoresSafeArea())
    }

    private func startDirectory(_ information: WorkspaceInformationButton) -> some View {
        WorkspaceStartLayout {
            brandHeader(compact: true)
        } heading: {
            workspaceDirectoryHeading
        } rows: {
            VStack(alignment: .leading, spacing: 8) {
                workspaceDirectoryRows()
                if choosingWorkspace, remoteRecovery == nil, let current = confirmedOrigin, current == endpoint?.origin {
                    Button("Back to " + workspaceName(current), systemImage: "chevron.backward") {
                        endConnectionAttempt(supersedeShortcut: true)
                        choosingWorkspace = false
                        error = nil
                    }
                    .buttonStyle(.borderless)
                }
            }
            .foregroundStyle(ConnectionPalette.ink)
        } footer: {
            directoryFooter(information)
        }
        .refreshable {
            refreshSyncedWorkspaces()
            directoryRevision += 1
        }
    }

    private var workspaceDirectoryHeading: some View {
        WorkspaceDirectoryHeading {
            #if os(iOS)
            if showConnection {
                connectionIconButton("xmark", label: "Close workspace sheet", action: dismissConnectionPicker)
            }
            #endif
            // Last, on the rows' trailing action axis: the + sits above every - and sign-out button.
            connectionIconButton("plus", label: "Add Workspace") { showWorkspaceEntry(.add) }
        }
    }

    /// One list, each machine once: on the Mac this Mac first, then every other workspace by name.
    @ViewBuilder
    private func workspaceDirectoryRows(widgetNotice: WorkspaceWidgetsNotice? = nil) -> some View {
        #if os(macOS)
        let rows = directoryEntries(thisMac.others(recentWorkspaces), taken: Self.machineName)
        #else
        let rows = directoryEntries(orderedWorkspaces)
        #endif
        VStack(alignment: .leading, spacing: 8) {
            #if os(iOS)
            if let leftNote {
                Label(leftNote, systemImage: "info.circle").font(.callout).foregroundStyle(ConnectionPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, 4)
            }
            #endif
            // One card for the cause every tailnet row shares, instead of the same failure on each of them.
            if WorkspaceTailnetCard.shows(rows.map(\.state)) { tailnetCard }
            #if os(macOS)
            directoryCard {
                localDirectoryRow
                ForEach(rows) { remoteDirectoryRow($0) }
            }
            #else
            if !rows.isEmpty {
                directoryCard { ForEach(rows) { remoteDirectoryRow($0, widgetNotice: widgetNotice?.forRow($0)) } }
            }
            #endif
            #if os(iOS)
            if orderedWorkspaces.isEmpty && !cloudDirectoryUnavailable {
                directoryCard {
                    Text(cloudDirectory.access == .checking ? "Looking for workspaces…" : "No known workspaces")
                        .foregroundStyle(ConnectionPalette.muted)
                        .frame(maxWidth: .infinity, alignment: .leading).padding()
                }
            }
            #endif
        }
        .alert(removalCandidate?.source == .iCloud ? "Remove from all devices?" : "Remove workspace?",
               isPresented: Binding(get: { removalCandidate != nil }, set: { showing in
            if !showing { removalCandidate = nil }
        }), presenting: removalCandidate) { item in
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) { forgetWorkspace(item) }
        } message: { item in
            Text(WorkspaceRemoval.message(name: item.name, iCloud: item.source == .iCloud))
        }
        if let notice = widgetClearNotice {
            VStack(alignment: .leading, spacing: 6) {
                Label(notice.message, systemImage: notice.blocked ? "square.grid.2x2" : "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(notice.blocked ? ConnectionPalette.ink : ConnectionPalette.warning)
                    .fixedSize(horizontal: false, vertical: true)
                if let target = notice.target {
                    Button("Retry widget cleanup", systemImage: "arrow.clockwise") {
                        WidgetCredentialStore.retryShared(target)
                    }
                    .buttonStyle(.bordered)
                }
            }
            .connectionPanel()
        }
        if cloudDirectoryUnavailable {
            Label("iCloud sign-ins are temporarily unavailable.", systemImage: "icloud.slash")
                .font(.footnote).foregroundStyle(ConnectionPalette.muted)
        }
        if let error, workspaceEntry == nil, connectFlow == nil {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Label(error, systemImage: "exclamationmark.circle").font(.callout)
                    .foregroundStyle(ConnectionPalette.warning)
                    .frame(maxWidth: .infinity, alignment: .leading)
                connectionIconButton("xmark", label: "Dismiss message") { self.error = nil }
            }
        }
        if connecting, connectFlow == nil {
            HStack {
                ProgressView().controlSize(.small)
                Text("Verifying workspace…").font(.callout)
                Spacer()
                connectionIconButton("xmark", label: "Cancel connection") {
                    endConnectionAttempt(supersedeShortcut: true)
                }
            }
        }
    }

    private var tailnetCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(WorkspaceTailnetCard.title(device: WorkspaceTailnet.deviceWord), systemImage: "network.slash")
                .font(.headline).foregroundStyle(ConnectionPalette.ink)
            Text(WorkspaceTailnetCard.detail).font(.callout).foregroundStyle(ConnectionPalette.muted)
                .fixedSize(horizontal: false, vertical: true)
            #if os(iOS)
            Link(destination: WorkspaceTailnetCard.appStore) {
                Label("Open Tailscale", systemImage: "arrow.up.forward.app")
            }
            .prominentButtonStyle()
            #endif
        }
        .padding()
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.white))
        .accessibilityElement(children: .contain)
    }

    private func directoryCard<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(spacing: 0) { content() }
            .background(.white)
            .clipShape(RoundedRectangle(cornerRadius: 14))
    }

    #if os(macOS)
    /// This Mac: its session while it is the workspace you are in, else whether the local workspace runs.
    private var localRowState: WorkspaceRowState {
        let localOrigin = endpoint?.origin.scheme == "http" ? endpoint?.origin : nil
        switch service.recovery {
        case .signIn: return .onlineSignIn
        case .denied: return .accessDenied
        case .paused: return .paused
        case .reconnecting, .unavailable: return directoryHasNetwork == false ? .waitingForNetwork : .reconnecting
        case .stopped: return .localNotRunning
        case nil:
            if let localOrigin { return confirmedOrigin == localOrigin ? .connected : .connecting }
            return localBackend == nil ? .localNotRunning : .localRunning
        }
    }

    private static let machineName = Host.current().localizedName

    private var thisMac: ThisMacIdentity {
        ThisMacIdentity(publishedOrigin: publishedWorkspaceOrigin, ownOrigin: ownWorkspaceOrigin,
                        reachedHere: originsReachedHere)
    }

    /// The session or attempt that reaches this Mac through its private address instead of loopback.
    private var ownAddressSession: URL? {
        if let url = connectingOrigin, thisMac.contains(url.absoluteString) { return url }
        guard let url = endpoint?.origin, url.scheme == "https", thisMac.contains(url.absoluteString) else { return nil }
        return url
    }

    private func observeThisMac(_ origin: URL, probe: WorkspaceHostProbe) {
        var identity = thisMac
        identity.observe(origin.absoluteString, remoteAddress: probe.address, local: ThisMacIdentity.interfaceAddresses())
        if originsReachedHere != identity.reachedHere { originsReachedHere = identity.reachedHere }
    }

    /// This Mac's row: its session through this Mac's own address when there is one, else the local workspace.
    private var thisMacRowState: WorkspaceRowState {
        guard let remote = ownAddressSession else { return localRowState }
        if connectingOrigin == remote { return .connecting }
        return WorkspaceRowStatus.selected(recovery: remoteRecovery, loadFailure: loadFailure,
                                           confirmed: confirmedOrigin == remote, network: routeAvailable(to: remote))
    }

    @ViewBuilder
    private var localDirectoryRow: some View {
        let versions = recordedVersions
        let remote = ownAddressSession
        let localVersion = if let origin = remote ?? (endpoint?.origin.scheme == "http" ? endpoint?.origin : nil) {
            versions[origin.absoluteString]
        } else {
            WorkspaceVersionObservation.lastLocal(in: versions)
        }
        let state = thisMacRowState
        let row = WorkspaceDirectoryRow(name: Self.machineName ?? "This Mac", state: state,
            version: localBackend?.version ?? localVersion?.version,
            versionNote: localBackend == nil ? localVersion.map(WorkspaceVersionLabel.note) : nil,
            channel: localVersion?.installedChannel,
            installed: localBackend == nil ? localVersion?.installedVersion : nil,
            cloud: syncWorkspaceSignIn && !publishedWorkspaceOrigin.isEmpty,
            localBackend: remote == nil, thisMac: Self.machineName != nil, removable: false, busy: connecting, open: {
                endConnectionAttempt(supersedeShortcut: true)
                if state == .connected {
                    choosingWorkspace = false
                    showConnection = false
                } else {
                    Task { await startLocal() }
                }
            }, perform: { action in
                switch action {
                case .pause, .resume: if remote == nil { localRecoveryControl?.toggle() } else { toggleRecovery() }
                case .disconnect, .remove: disconnect()
                }
            })
        row.contextMenu { row.menuItems }
    }
    #endif

    private func isRemovable(_ item: RecentWorkspace) -> Bool {
        #if os(macOS)
        WorkspaceRemoval.removable(address: item.address, publishedOrigin: publishedWorkspaceOrigin,
                                   syncOn: syncWorkspaceSignIn)
        #else
        true
        #endif
    }

    private func directoryEntries(_ rows: [RecentWorkspace], taken: String? = nil,
                                  now: Date? = nil) -> [WorkspaceDirectoryEntry] {
        WorkspaceDirectoryEntry.list(rows, ledger: directoryLedger, network: directoryHasNetwork,
            recorded: recordedVersions, taken: taken, now: now ?? directoryClock, deviceOnTailnet: deviceOnTailnet,
            pinned: directoryPinned,
            needsSignIn: { item, url in needsSignIn.contains(url) && !hasFreshCloudSignIn(item) },
            session: { url in
                if connectingOrigin == url { return .connecting }
                guard endpoint?.origin == url else { return nil }
                return WorkspaceRowStatus.selected(recovery: remoteRecovery, loadFailure: loadFailure,
                                                   confirmed: confirmedOrigin == url, network: routeAvailable(to: url))
            })
    }

    @ViewBuilder
    private func remoteDirectoryRow(_ entry: WorkspaceDirectoryEntry, widgetNotice: WorkspaceWidgetRowNotice? = nil) -> some View {
        let item = entry.workspace
        if let target = Endpoint(item.address) {
            let url = target.origin
            let state = entry.state
            let row = WorkspaceDirectoryRow(name: item.name, state: state,
                version: entry.version, versionNote: entry.versionNote, channel: entry.channel, installed: entry.installed,
                cloud: item.source == .iCloud, address: entry.address, removable: isRemovable(item),
                widgetNotice: widgetNotice, busy: connecting,
                open: { openDirectoryRow(item, origin: url, state: state) },
                perform: { action in
                    switch action {
                    case .disconnect: disconnect()
                    case .pause, .resume: toggleRecovery()
                    case .remove: removalCandidate = item
                    }
                })
            row.contextMenu {
                row.menuItems
                #if os(iOS)
                if CookieHandoff.enabled {
                    BrowserPermissionMenu(workspace: url.absoluteString)
                }
                if state == .connected {
                    if let link = target.shareURL {
                        ShareLink(item: link) { Label("Share Workspace Link", systemImage: "square.and.arrow.up") }
                    }
                    Button("Connection Help", systemImage: "questionmark.circle") {
                        helpAfterConnection = true
                        showConnection = false
                    }
                }
                #endif
            }
        }
    }

    /// A tap always tries now: the workspace you are in starts over, a blocked one asks for what it needs, any other
    /// opens in the connect sheet, reachable or not.
    private func openDirectoryRow(_ item: RecentWorkspace, origin url: URL, state: WorkspaceRowState) {
        switch state {
        case .connected:
            endConnectionAttempt(supersedeShortcut: true)
            choosingWorkspace = false
            showConnection = false
        case .reconnecting, .paused, .waitingForNetwork:
            // A tap always starts over: no remembered failure, backoff or pause survives it.
            recoveryRestart.reset()
            restartRemoteWorkspace(returning: true)
        case .connecting:
            return
        case .checkAddress:
            showWorkspaceEntry(.add)
        case .onlineSignIn where !hasFreshCloudSignIn(item):
            showWorkspaceEntry(.signIn(url))
        default:
            directoryLedger.forget(url)
            openInConnectSheet(item)
        }
    }

    private var recordedVersions: [String: WorkspaceVersionObservation] {
        (try? JSONDecoder().decode([String: WorkspaceVersionObservation].self, from: workspaceBackendVersions)) ?? [:]
    }

    private func directoryFooter(_ information: WorkspaceInformationButton) -> some View {
        VStack(spacing: 0) {
            deviceChecks
            information.disabled(connecting).foregroundStyle(ConnectionPalette.muted)
        }
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity)
        .background(ConnectionPalette.appSurface)
    }

    private var deviceChecks: some View {
        ConnectionDeviceSummary(revision: directoryRevision, networkAvailable: directoryHasNetwork,
            cloud: ConnectionHelp.cloudStatus(cloudDirectory.access), interacting: $deviceCheckInteracting,
            report: { observedDeviceChecks = $0 }, reportAddress: { internetClientAddress = $0 },
            refresh: { refreshSyncedWorkspaces(); directoryRevision &+= 1 })
    }

    private var orderedWorkspaces: [RecentWorkspace] {
        WorkspaceDirectoryOrder.sorted(recentWorkspaces)
    }

    private func hasFreshCloudSignIn(_ item: RecentWorkspace) -> Bool {
        guard let origin = URL(string: item.address), !cloudDirectoryUnavailable, let cloud = availableCloudWorkspaces.first(where: { $0.address == item.address }) else { return false }
        return !needsSignIn.contains(origin) || attemptedCloudSignIns[item.address] != cloud.lastUsed
    }

    private var connectSheet: some View {
        Group {
            if let connectFlow {
                WorkspaceConnectSheet(flow: connectFlow, warning: ConnectionPalette.warning,
                                      keeps: confirmedOrigin.map { workspaceName($0) }, choose: chooseInConnectSheet)
            }
        }
        .foregroundStyle(ConnectionPalette.ink)
        .tint(ConnectionPalette.accent)
        .environment(\.colorScheme, .light)
        .makesNoRoomForKeyboard()
        .presentationBackground(ConnectionPalette.appSurface)
        .presentationDetents([.medium])
        .interactiveDismissDisabled(connectFlow?.phase == .connecting)
    }

    /// Choosing a row opens the connect sheet: it shows progress and, on failure, what to do next.
    private func openInConnectSheet(_ item: RecentWorkspace) {
        error = nil
        connectFlow = WorkspaceConnectFlow(address: item.address, name: item.name)
        runConnectFlow(item.address, source: item.source)
    }

    private func runConnectFlow(_ address: String, source: RecentWorkspace.Source?) {
        Task {
            await connectRecent(address, source: source)
            let connected = endpoint?.origin.absoluteString == address && confirmedOrigin?.absoluteString == address
            connectFlow = WorkspaceConnectFlow.finished(connectFlow, address: address, connected: connected,
                                                        error: workspaceEntry == nil ? error : nil)
        }
    }

    private func chooseInConnectSheet(_ choice: WorkspaceConnectFlow.Choice) {
        guard let flow = connectFlow else { return }
        let next = WorkspaceConnectFlow.choose(choice, in: flow)
        if choice == .cancel { endConnectionAttempt(supersedeShortcut: true) }
        if next.clearsError { error = nil }
        connectFlow = next.flow
        if next.retries {
            if let origin = URL(string: flow.address) { directoryLedger.forget(origin) }
            runConnectFlow(flow.address, source: recentWorkspaces.first { $0.address == flow.address }?.source)
        }
    }

    private func closeConnectSheet() {
        guard let connectFlow else { return }
        chooseInConnectSheet(connectFlow.phase == .connecting ? .cancel : .close)
    }

    private func dismissConnectionPicker() {
        if connectionAttempt != nil { endConnectionAttempt(supersedeShortcut: true) }
        showConnection = false
    }

    private func showWorkspaceEntry(_ entry: WorkspaceEntry) {
        #if os(macOS)
        service.pauseRecovery()
        #endif
        endConnectionAttempt(supersedeShortcut: true)
        link = ""
        error = nil
        workspaceEntry = entry
        returnAfterRemoteRecovery = false
        monitorGeneration &+= 1
    }

    private func dismissWorkspaceEntry() {
        if signInDestination != nil, remoteRecovery == nil, confirmedOrigin != nil, confirmedOrigin == endpoint?.origin {
            choosingWorkspace = false
        }
        endConnectionAttempt(supersedeShortcut: true)
        workspaceEntry = nil
        editingLink = false
        link = ""
        error = nil
    }

    private var workspaceInformation: some View {
        let origin = confirmedOrigin.flatMap { $0 == endpoint?.origin && remoteRecovery == nil ? $0 : nil }
        // The facts are read inside the workspace's own page session; a probe result or a passing route issue must
        // not withhold them, and a new probe address must not restart the read (jg2t5).
        let target = origin.flatMap { origin -> WorkspaceInformationRequest? in
            guard scenePhase == .active, !loadingWorkspace, directoryHasNetwork != false || origin.scheme == "http" else { return nil }
            return WorkspaceInformationRequest(origin: origin, page: loadRevision, networkRevision: directoryRevision,
                                               remoteAddress: nil, clientAddress: nil)
        }
        let connection = origin.flatMap { origin -> (state: InformationRow.State, label: String)? in
            if directoryHasNetwork == false { return (.failed, WorkspaceRowState.noNetwork.text) }
            guard let fresh = directoryLedger.fresh(origin, now: directoryClock) else { return nil }
            if directoryLedger.isReachable(origin, now: directoryClock) { return (.ok, "Online") }
            return (.failed, WorkspaceRowStatus.text(network: directoryHasNetwork, fresh: fresh, needsSignIn: false))
        }
        let source = origin.flatMap { origin -> String? in
            if origin.scheme == "http" { return "This Mac" }
            return recentWorkspaces.first(where: { $0.address == origin.absoluteString })?.sourceLabel
        }
        return WorkspaceVersionDetails(app: (try? JSONDecoder().decode(AppBuildObservation.self, from: appBuildObservation))
            .flatMap { $0.build == heinzelAppBuild ? $0 : nil },
            checks: informationDeviceChecks, internetClientAddress: internetClientAddress, origin: origin, name: origin.map(workspaceName), source: source,
            connection: connection, target: target, document: { target.flatMap { pageSessions.view(for: $0.page) } })
    }

    /// The start of everything on a new phone: the words name the buttons as they are on the Mac.
    private static let whereTheLinkIs =
        "On your Mac, open Heinzel, then Settings, Share over Tailscale. Press Share or Copy link, send the link to this device and paste it here."
    #if os(iOS)
    @State private var entrySheetHeight: CGFloat = 200
    #endif

    private var linkEntrySheet: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                connectionSheetHeader(signInDestination.map { "Sign in to " + workspaceName($0) } ?? "Add Workspace") {
                    connectionIconButton("xmark", label: "Cancel") { dismissWorkspaceEntry() }
                        #if os(macOS)
                        .keyboardShortcut(.cancelAction)
                        #endif
                }
                linkField("Sign-in link", submit: connectDraft)
                Text(Self.whereTheLinkIs).font(.footnote).foregroundStyle(ConnectionPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                if let error {
                    Label(error, systemImage: "exclamationmark.circle").font(.footnote)
                        .foregroundStyle(ConnectionPalette.warning)
                }
            }
            .frame(maxWidth: 440, alignment: .leading).padding(20)
            .frame(maxWidth: .infinity)
            #if os(iOS)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { entrySheetHeight = $0 }
            #endif
        }
        .background(ConnectionPalette.appSurface)
        .foregroundStyle(ConnectionPalette.ink).environment(\.colorScheme, .light)
        #if os(iOS)
        .onAppear { editingLink = true }
        .onChange(of: error) { _, message in
            if let message, !editingLink {
                editingLink = true
                AccessibilityNotification.Announcement(message).post()
            }
        }
        .presentationDetents([.height(max(160, entrySheetHeight)), .large])
        .presentationDragIndicator(.visible)
        #else
        .frame(minWidth: 380, idealWidth: 420, minHeight: 160, idealHeight: 200)
        #endif
    }

    private func connectDraft() {
        guard !connecting, !trimmedLink.isEmpty else { return }
        if let message = Endpoint.signInInputIssue(link, expectedOrigin: signInDestination) {
            error = message
            AccessibilityNotification.Announcement(message).post()
            return
        }
        guard let target = draftWorkspace, target.token != nil else { return }
        endConnectionAttempt(supersedeShortcut: true)
        let value = link
        let storedSource = recentWorkspaces.first { $0.address == target.origin.absoluteString }?.source
        editingLink = false
        Task { await connect(value, source: storedSource ?? .pasted, pastedLink: true) }
    }

    private func refreshSyncedWorkspaces() {
        cloudDirectory.update(WorkspaceKeychain.workspaces())
    }

    private func resumeCloudSignInIfReady() {
        guard workspaceEntry == nil, !connecting, !editingLink, trimmedLink.isEmpty, !choosingWorkspace,
              !showConnectionHelp, !showConnection, sharedWorkspace == nil, loadFailure == .signIn,
              let address = endpoint?.origin.absoluteString,
              let cloud = availableCloudWorkspaces.first(where: { $0.address == address }),
              attemptedCloudSignIns[address] != cloud.lastUsed else { return }
        // The chosen workspace stays the same; only its credential arrived after the first load.
        Task {
            guard workspaceEntry == nil, !connecting, !editingLink, trimmedLink.isEmpty, !choosingWorkspace,
                  loadFailure == .signIn, endpoint?.origin.absoluteString == address else { return }
            await connectCloudWorkspace(cloud, reportMissing: false)
        }
    }

    private func connectCloudWorkspace(_ workspace: RecentWorkspace, reportMissing: Bool = true) async {
        if reportMissing { endConnectionAttempt(supersedeShortcut: true) }
        guard let credential = WorkspaceKeychain.signIn(address: workspace.address,
                                                       newerThan: forgottenWorkspaceDates[workspace.address]) else {
            if reportMissing { error = "The iCloud sign-in is temporarily unavailable. Try again or paste a sign-in link." }
            return
        }
        await connectUsingCloud(credential)
    }

    private func connectRecent(_ address: String, checkHost: Bool = true, source: RecentWorkspace.Source? = nil,
                               preservingShortcut: UUID? = nil) async {
        if connecting, connectingOrigin?.absoluteString == address { return }
        endConnectionAttempt(supersedeShortcut: preservingShortcut != pendingShortcut?.id)
        workspaceEntry = nil
        if let credential = WorkspaceKeychain.signIn(address: address, newerThan: forgottenWorkspaceDates[address]) {
            await connectUsingCloud(credential, checkHost: checkHost, fallBackToWorkspace: true)
        } else {
            let previous = recentWorkspaces.first { $0.address == address }?.source
            await connect(address, checkHost: checkHost, source: source ?? previous)
        }
    }

    private func connectUsingCloud(_ credential: (link: String, workspace: RecentWorkspace),
                                   checkHost: Bool = true, fallBackToWorkspace: Bool = false) async {
        guard !connecting else { return }
        let item = credential.workspace
        attemptedCloudSignIns[item.address] = item.lastUsed
        cloudDirectory.observedSignIn(item)
        await connect(credential.link, checkHost: checkHost, fallBackToWorkspace: fallBackToWorkspace, source: .iCloud)
    }

    #if os(iOS)
    private static let showsSilentStart = true
    #else
    private static let showsSilentStart = false
    #endif

    private func connect(_ input: String, remember: Bool = true, checkHost: Bool = true,
                         fallBackToWorkspace: Bool = false, source: RecentWorkspace.Source? = nil,
                         initialStartup: Bool = false, pastedLink: Bool = false) async {
        // A removal still clearing storage must not erase the sign-in this attempt is about to store.
        await siteDataRemoval?.value
        guard !connecting else { return }
        #if os(macOS)
        service.pauseRecovery()
        let menuRevision = initialStartup ? 0 : connectionMenuIntent.revision
        #else
        let menuRevision = 0
        #endif
        let value = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var target = parseWorkspaceLink(value) else {
            error = "Enter the full workspace link from the host."
            return
        }
        // A shared address can refer to the active workspace, including a session
        // opened with a sign-in fragment. Keep its WebKit view and in-memory state.
        if (target.token == nil || target == endpoint), confirmedOrigin == target.origin, loadFailure != .signIn {
            workspaceEntry = nil
            showConnection = false
            choosingWorkspace = false
            if loadFailure != nil { retryWorkspace() }
            else { NotificationCenter.default.post(name: WidgetCredentialStore.resumeRenewal, object: nil) }
            return
        }
        let previousEndpoint = endpoint
        let previousRevision = loadRevision
        let attempt = UUID()
        if remoteRecovery != nil { returnAfterRemoteRecovery = false }
        connectingOrigin = target.origin
        monitorGeneration &+= 1
        connectionAttempt = attempt
        connecting = true
        error = nil
        defer {
            if connectionAttempt == attempt && pendingSwitch == nil { endConnectionAttempt() }
        }
        if checkHost {
            let probe = await Endpoint.probeHost(at: target.origin)
            guard connectionAttempt == attempt, !Task.isCancelled else { return }
            directoryLedger.record(probe, for: target.origin, at: .now)
            directoryClock = .now
            deviceOnTailnet = WorkspaceTailnet.deviceConnected()
            if probe.issue != nil, WorkspaceUnreachableReason.classify(host: target.origin.host(), failure: probe.failure,
                                                                     deviceOnTailnet: deviceOnTailnet) == .deviceOffTailnet,
               endpoint == nil || choosingWorkspace {
                // The Tailscale card above the list says it; no banner repeats it.
                return
            }
            if let failure = probe.issue?.failureText(at: target.origin, probe: probe, deviceOnTailnet: deviceOnTailnet,
                                                     device: WorkspaceTailnet.deviceWord) {
                // Named, so a list with other workspaces online says which one failed.
                error = workspaceName(target.origin) + ": " + failure
                if workspaceEntry == nil && endpoint != nil && loadFailure != .signIn && !choosingWorkspace { showConnection = true }
                return
            }
        }
        do {
            guard connectionAttempt == attempt, !Task.isCancelled else { return }
            var cloudSignInRejected = false
            do { try await target.verify() }
            catch ConnectionError.authentication where fallBackToWorkspace {
                withdrawSystemAudio(from: target.origin)
                guard let addressOnly = Endpoint(target.origin.absoluteString) else { throw ConnectionError.authentication }
                target = addressOnly
                cloudSignInRejected = source == .iCloud
            }
            // The workspace the app starts with is shown also while it does not answer; its page is loaded once it does.
            catch where initialStartup && Self.showsSilentStart && (error as? ConnectionError)?.refuses != true {}
            guard connectionAttempt == attempt, !Task.isCancelled, endpoint == previousEndpoint,
                  loadRevision == previousRevision else { return }
            let staged = !initialStartup && (endpoint != target || confirmedOrigin != target.origin)
            switchSequence = max(loadRevision, switchSequence) + 1
            let selection = PendingSwitch(page: page(target),
                                          previousEndpoint: previousEndpoint, previousRevision: previousRevision,
                                          remember: remember, source: source, cloudSignInRejected: cloudSignInRejected,
                                          menuRevision: menuRevision, pastedLink: pastedLink)
            if staged {
                _ = await stageWorkspace(selection)
                return
            }
            installWorkspace(selection, staged: false)
        } catch ConnectionError.authentication {
            guard connectionAttempt == attempt, !Task.isCancelled else { return }
            withdrawSystemAudio(from: target.origin)
            needsSignIn.insert(target.origin)
            if workspaceEntry == nil { workspaceEntry = .signIn(target.origin) }
            error = "This sign-in link expired or was rejected. Ask the host for a new one."
        } catch {
            guard connectionAttempt == attempt, !Task.isCancelled else { return }
            if (error as? ConnectionError)?.refuses == true { withdrawSystemAudio(from: target.origin) }
            self.error = (error as? ConnectionError)?.errorDescription ?? "The server could not be reached."
            if workspaceEntry == nil && endpoint != nil && loadFailure != .signIn && !choosingWorkspace { showConnection = true }
        }
    }

    private func installWorkspace(_ selection: PendingSwitch, staged: Bool) {
        let target = selection.page.endpoint
        if selection.pastedLink { withdrawSystemAudio(from: target.origin) }
        monitorGeneration &+= 1
        remoteRecovery = nil
        #if os(macOS)
        if selection.startsLocal {
            if let snapshot = ActivityWidgetData.read(), snapshot.workspaceScope != ActivityWidgetData.scope(for: target.origin) {
                clearWidgetActivity()
                chatRequest = nil
            }
        }
        returnAfterLocalRecovery = false
        service.selectWorkspace(target)
        #endif
        if selection.remember {
            #if os(macOS)
            clearWidgetActivity()
            chatRequest = nil
            #else
            if serverOrigin != target.origin.absoluteString {
                clearWidgetActivity()
                chatRequest = nil
            }
            #endif
            serverOrigin = target.origin.absoluteString
            #if os(iOS)
            workspaceLeft = Data()
            #endif
            let provenance = selection.source ?? recentWorkspaces.first { $0.address == target.origin.absoluteString }?.source ?? .pasted
            let cloudName = provenance == .iCloud
                ? availableCloudWorkspaces.first { $0.address == target.origin.absoluteString }?.hostName
                : nil
            rememberWorkspace(target, hostName: cloudName, source: provenance)
            if provenance == .pasted, target.token != nil {
                var forgotten = (try? JSONDecoder().decode([String: Date].self, from: forgottenWorkspaces)) ?? [:]
                forgotten.removeValue(forKey: target.origin.absoluteString)
                if let encoded = try? JSONEncoder().encode(forgotten) { forgottenWorkspaces = encoded }
            }
        }
        link = ""
        if staged || endpoint?.origin != target.origin { connectionIssue = nil }
        if staged || endpoint != target {
            loadFailure = nil
            loadingWorkspace = !staged
        }
        #if os(iOS)
        if endpoint != target { invalidateConnectionScope() }
        #endif
        workspaceEntry = nil
        needsSignIn.remove(target.origin)
        confirmedOrigin = staged ? target.origin : (endpoint == target ? confirmedOrigin : nil)
        showConnection = false
        if staged { loadRevision = selection.page.id }
        endpoint = target
        #if os(macOS)
        choosingWorkspace = connectionMenuIntent.keepSetup(afterStartedAt: selection.menuRevision)
        #else
        choosingWorkspace = false
        #endif
        // Success ends the connect sheet and every earlier inline error.
        connectFlow = nil
        error = nil
        if selection.cloudSignInRejected && !staged { error = "The workspace didn’t accept the saved iCloud sign-in." }
    }

    private func stageWorkspace(_ selection: PendingSwitch) async -> Bool {
        guard !Task.isCancelled else { return false }
        let id = selection.page.id
        return await withTaskCancellationHandler {
            await withCheckedContinuation { completion in
                switchCompletion = completion
                pendingSwitch = selection
            }
        } onCancel: {
            Task { @MainActor in
                if pendingSwitch?.page.id == id { endConnectionAttempt() }
            }
        }
    }

    private func endConnectionAttempt(supersedeShortcut: Bool = false, succeeded: Bool = false) {
        if supersedeShortcut { pendingShortcut = nil }
        guard connectionAttempt != nil else { return }
        pendingSwitch = nil
        switchCompletion?.resume(returning: succeeded)
        switchCompletion = nil
        connectionAttempt = nil
        connectingOrigin = nil
        connecting = false
    }

    private func finishPendingSwitch(_ revision: Int, issue: WorkspaceProblem?) {
        guard let candidate = pendingSwitch, candidate.page.id == revision else { return }
        guard candidate.previousEndpoint == endpoint, candidate.previousRevision == loadRevision else {
            endConnectionAttempt()
            return
        }
        if let issue {
            if issue.revokesAccess { withdrawSystemAudio(from: candidate.page.endpoint.origin) }
            endConnectionAttempt()
            if !showConnection && !choosingWorkspace { chooseAnotherWorkspace() }
            let name = workspaceName(candidate.page.endpoint.origin)
            if issue == .signIn && candidate.startsLocal {
                error = "Local sign-in expired. Select This Mac to reconnect."
            } else if issue == .signIn {
                needsSignIn.insert(candidate.page.endpoint.origin)
                if workspaceEntry != nil {
                    error = "This sign-in link expired or was rejected. Ask the host for a new one."
                } else {
                    link = ""
                    workspaceEntry = .signIn(candidate.page.endpoint.origin)
                    error = "\(name) needs sign-in. Paste a fresh sign-in link from that host."
                }
            } else {
                error = "\(name): \(issue.detail(at: candidate.page.endpoint.origin))"
            }
            return
        }
        installWorkspace(candidate, staged: true)
        endConnectionAttempt(succeeded: true)
    }

    private func parseWorkspaceLink(_ input: String) -> Endpoint? {
        Endpoint(input) ?? URL(string: input.trimmingCharacters(in: .whitespacesAndNewlines)).flatMap(Endpoint.sharedWorkspace)
    }

    private func chooseAnotherWorkspace() {
        endConnectionAttempt(supersedeShortcut: true)
        workspaceEntry = nil
        showConnection = false
        choosingWorkspace = true
        link = ""
        error = nil
    }

    private func workspaceIdentity(_ origin: URL) -> some View {
        HStack(spacing: 6) {
            Text(workspaceName(origin))
            if availableCloudWorkspaces.contains(where: { $0.address == origin.absoluteString }) {
                Image(systemName: "icloud").accessibilityLabel("Sign-in synced with iCloud")
            }
        }
    }

    #if os(iOS)
    private var widgetWorkspaceNames: [String: String] {
        var names: [String: String] = [:]
        for item in recentWorkspaces where item.source != nil {
            if let name = item.hostName, !name.isEmpty { names[item.address] = name }
        }
        return names
    }
    #endif

    private func workspaceName(_ origin: URL) -> String {
        if origin.scheme == "http" { return "This Mac" }
        let address = origin.absoluteString
        return recentWorkspaces.first { $0.address == address }?.name ?? RecentWorkspace.displayName(for: address)
    }

    /// Every way a workspace refuses this device, is signed out or is removed takes the yes to system audio with it:
    /// another machine may answer at the same address later. This Mac's own service keeps its yes.
    private func withdrawSystemAudio(from origin: URL) {
        #if os(macOS)
        guard origin.scheme == "https" else { return }
        SystemAudioConsent(origin: origin).withdraw()
        #endif
    }

    private func disconnect() {
        if let endpoint, endpoint.origin.scheme == "https" {
            withdrawSystemAudio(from: endpoint.origin)
            PushNotifications.shared.signedOut(scope: WorkspaceNotifications.shared.scope(for: endpoint))
            #if os(iOS)
            remember(left: endpoint.origin, .signedOut)
            #endif
        }
        monitorGeneration &+= 1
        remoteRecovery = nil
        confirmedOrigin = nil
        endConnectionAttempt(supersedeShortcut: true)
        workspaceEntry = nil
        #if os(macOS)
        service.selectWorkspace(nil)
        #endif
        showConnection = false
        choosingWorkspace = false
        #if os(iOS)
        invalidateConnectionScope()
        #endif
        endpoint = nil
        serverOrigin = ""
        clearWidgetActivity()
        #if os(iOS)
        AttentionPhone.shared?.forget()
        #endif
        chatRequest = nil
        link = ""
        loadFailure = nil
        connectionIssue = nil
        error = nil
    }

    private func clearWidgetActivity() {
        #if os(iOS)
        PhoneWork.shared.forget()
        #endif
        _ = WidgetCredentialStore.clearShared()
        ActivityWidgetData.reload()
    }

    /// The page belongs to the widgets' sign-in it was made with, so a new one loads it again. A text somebody is writing
    /// outweighs that: the widgets then get their next update with the next page.
    private func reloadForWidgets() {
        let revision = loadRevision
        guard let view = pageSessions.view(for: revision) else { return retryWorkspace() }
        Task {
            guard await WorkspaceWebSession.unsentText(in: view) != true, loadRevision == revision else { return }
            if let url = view.url, let endpoint { WorkspaceNotifications.shared.keepPlace(url, for: endpoint) }
            retryWorkspace()
        }
    }

    private func retryWorkspace() {
        endConnectionAttempt(supersedeShortcut: true)
        loadFailure = nil
        loadingWorkspace = true
        loadRevision += 1
    }

    #if os(iOS)
    private func invalidateConnectionScope() {
        connectionScopeRevision += 1
        connectionProbe?.task.cancel()
        connectionProbe = nil
        signInProbeScope = nil
    }

    private func refreshConnectionStatus(for target: Endpoint) async {
        guard endpoint == target, !refreshingConnection else { return }
        versionRefreshRevision &+= 1
        refreshingConnection = true
        defer {
            refreshingConnection = false
            if connectionProbe?.manual == true { connectionProbe = nil }
        }
        guard let result = await sharedConnectionProbe(target.origin, manual: true),
              endpoint == target, monitoredOrigin == target.origin,
              connectionProbe?.revision == result.revision else { return }
        connectionIssue = result.issue
        if result.issue == nil, loadFailure?.canReconnectAutomatically == true { retryWorkspace() }
        AccessibilityNotification.Announcement(result.issue?.title ?? "Workspace reachable").post()
        finishConnectionProbe(result.revision, manual: true)
    }

    private func sharedConnectionProbe(_ origin: URL, manual: Bool) async -> (revision: Int, issue: WorkspaceProblem?)? {
        let flight: ConnectionProbe
        if let existing = connectionProbe, existing.origin == origin, !manual || existing.manual {
            flight = existing
        } else {
            connectionProbe?.task.cancel()
            connectionProbeRevision += 1
            let task = Task { await Endpoint.connectionIssue(at: origin) }
            flight = ConnectionProbe(revision: connectionProbeRevision, origin: origin, manual: manual, task: task)
            connectionProbe = flight
        }
        let issue = await flight.task.value
        guard !Task.isCancelled, connectionProbe?.revision == flight.revision else { return nil }
        return (flight.revision, issue)
    }

    private func finishConnectionProbe(_ revision: Int, manual: Bool = false) {
        guard connectionProbe?.revision == revision, manual || connectionProbe?.manual == false else { return }
        connectionProbe = nil
    }
    #endif

    private func watchRemoteSession(_ watch: RemoteSessionWatch) async {
        guard let view = pageSessions.view(for: watch.page), let target = endpoint else { return }
        await WorkspaceRemoteMonitor.run(recovery: remoteRecovery, network: watch.network, isCurrent: {
            remoteWatch == watch && view === pageSessions.view(for: watch.page)
        }, probe: {
            await WorkspaceWebSession.issue(in: view, for: target, requireRenderedShell: remoteRecovery != nil)
        }, report: { event in
            switch event {
            case .healthy:
                connectionIssue = nil
                lastAnswer.at = .now
                askedKeptPage = false
                guard remoteRecovery != nil else { return }
                remoteRecovery = nil
                #if os(iOS)
                catchUp()
                #endif
                confirmedOrigin = watch.origin
                WorkspaceWebSession.reportRestored(in: view, for: target)
                if returnAfterRemoteRecovery { choosingWorkspace = false }
                returnAfterRemoteRecovery = false
                loadFailure = nil
                loadingWorkspace = false
            case .lost(let lost):
                if directoryHasNetwork != true && [.offline, .slow, .unavailable].contains(lost.issue) {
                    directoryLedger.forget(watch.origin)
                }
                if WorkspaceLoss.showsList(lost, after: remoteRecovery) {
                    returnAfterRemoteRecovery = !choosingWorkspace && !showConnection && workspaceEntry == nil
                    showConnection = false
                    choosingWorkspace = true
                }
                remoteRecovery = lost
                connectionIssue = lost.issue
                if lost.issue.blocksSession {
                    confirmedOrigin = nil
                    if lost.issue.revokesAccess {
                        withdrawSystemAudio(from: target.origin)
                        PushNotifications.shared.signedOut(scope: WorkspaceNotifications.shared.scope(for: target))
                    }
                    if lost.issue == .signIn { needsSignIn.insert(watch.origin) }
                }
            }
        })
    }

    private func toggleRecovery() {
        let confirmed = endpoint.map { confirmedOrigin == $0.origin } ?? false
        switch WorkspaceRecoveryToggle.step(recovery: remoteRecovery, loadFailure: loadFailure, confirmed: confirmed) {
        case .none: return
        case .startPaused:
            // A first load that failed has no recovery yet: pausing it starts one, paused.
            if let loadFailure { remoteRecovery = WorkspaceRemoteRecovery(issue: loadFailure) }
            remoteRecovery?.togglePause()
        case .pause, .resume:
            remoteRecovery?.togglePause()
        case .reload:
            // Never confirmed: no verified page to watch, so load it again.
            remoteRecovery = nil
            retryWorkspace()
        }
        monitorGeneration &+= 1
    }

    private func watchConnection(to origin: URL) async {
        let session = Endpoint.probeSession()
        defer { session.invalidateAndCancel() }
        var retryDelay = 2
        while !Task.isCancelled {
            #if os(iOS)
            guard let result = await sharedConnectionProbe(origin, manual: false) else {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                continue
            }
            let issue = result.issue
            #else
            let issue = await Endpoint.connectionIssue(at: origin, using: session)
            #endif
            guard !Task.isCancelled, monitoredOrigin == origin else { return }
            #if os(iOS)
            if refreshingConnection || connectionProbe?.revision != result.revision {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                continue
            }
            finishConnectionProbe(result.revision)
            #endif
            let recovered = connectionIssue != nil && issue == nil
            connectionIssue = issue
            if recovered && remoteRecovery?.paused != true &&
                (loadFailure?.canReconnectAutomatically == true || loadingWorkspace) { retryWorkspace() }
            let delay = issue == nil ? 12 : retryDelay
            retryDelay = issue == nil ? 2 : min(retryDelay * 2, 12)
            do { try await Task.sleep(for: .seconds(delay)) } catch { return }
        }
    }

    #if os(macOS)
    private func removePublishedSignIn() {
        guard !publishedWorkspaceOrigin.isEmpty else { return }
        let address = publishedWorkspaceOrigin
        let issued = WorkspaceKeychain.published(address: address)?.token
        if WorkspaceKeychain.remove(address: address) {
            // Switching sync off also revokes the iCloud device token on the host.
            if let issued { Task { await Self.revokeIssued(token: issued, address: address) } }
            publishedWorkspaceOrigin = ""
            syncStatus = nil
        } else {
            syncStatus = "Couldn’t remove the synced sign-in."
        }
    }

    /// The token for the iCloud item: a named device token, minted once and renewed after 14 days or a refusal.
    private func cloudToken(for address: String, endpoint: Endpoint) async throws -> (token: String, minted: Bool) {
        let existing = WorkspaceKeychain.published(address: address)
        var refused = false
        if let existing, existing.token.hasPrefix("hzd_"), let remote = Endpoint(address + "/#token=" + existing.token) {
            do { _ = try await remote.readLifecycle() } catch ConnectionError.authentication { refused = true } catch {}
        }
        if CloudSignInPlan.decide(existingToken: existing?.token, publishedAt: existing?.publishedAt,
                                  hostRefusedIt: refused) == .keep, let existing {
            return (existing.token, false)
        }
        guard !Task.isCancelled, syncWorkspaceSignIn, service.publishingSession == endpoint else { throw CancellationError() }
        let fresh = try await endpoint.mintDeviceToken(name: CloudSignInPlan.deviceName)
        guard !Task.isCancelled, syncWorkspaceSignIn, service.publishingSession == endpoint else { throw CancellationError() }
        if let old = existing?.token { await Self.revokeIssued(token: old, address: address, whole: false) }
        return (fresh, true)
    }

    private func publishLocalSignIn() async {
        guard offersCloudSignIn, syncWorkspaceSignIn, let endpoint = service.publishingSession, endpoint.origin.scheme == "http", endpoint.token != nil else { return }
        while !Task.isCancelled, syncWorkspaceSignIn, service.publishingSession == endpoint {
            do {
                let sharing = try await endpoint.sharedSignIn()
                guard !Task.isCancelled, syncWorkspaceSignIn, service.publishingSession == endpoint else { return }
                switch sharing {
                case .ready(let target):
                    let address = target.origin.absoluteString
                    if publishedWorkspaceOrigin != address { removePublishedSignIn() }
                    let item = RecentWorkspace(address: address, hostName: Host.current().localizedName, lastUsed: .now, source: .iCloud)
                    let issued = try await cloudToken(for: address, endpoint: endpoint)
                    guard !Task.isCancelled, syncWorkspaceSignIn, service.publishingSession == endpoint else { return }
                    if WorkspaceKeychain.publish(workspace: item, token: issued.token) {
                        publishedWorkspaceOrigin = address
                        syncStatus = "Available to your devices through iCloud Keychain."
                        if !cloudPublishNoticeShown {
                            cloudPublishNoticeShown = true
                            await WorkspaceNotifications.shared.announceCloudPublish()
                        }
                    } else {
                        syncStatus = "iCloud Keychain couldn’t save the sign-in."
                    }
                case .off:
                    removePublishedSignIn()
                    if publishedWorkspaceOrigin.isEmpty { syncStatus = "Enable private Tailscale sharing first." }
                case .notReady:
                    syncStatus = publishedWorkspaceOrigin.isEmpty ? "Enable private Tailscale sharing first."
                        : "Private sharing isn’t ready. The synced sign-in is kept."
                }
                CloudLoginItem.apply(syncEnabled: true, published: !publishedWorkspaceOrigin.isEmpty)
            } catch {
                guard !Task.isCancelled else { return }
                syncStatus = "Checking private sharing…"
            }
            do { try await Task.sleep(for: .seconds(30)) } catch { return }
        }
    }

    private var localRecoveryControl: (paused: Bool, toggle: () -> Void)? {
        guard let recovery = service.recovery, recovery.retries || recovery == .paused else { return nil }
        return (recovery == .paused, {
            if service.recovery == .paused { service.resumeRecovery() } else { service.pauseRecovery() }
        })
    }

    private func presentLocalLoss() {
        guard let endpoint, endpoint == service.localSession else { return }
        // Keep the installed workspace page alive. Only the chooser owns interaction during loss.
        returnAfterLocalRecovery = !choosingWorkspace && !showConnection && workspaceEntry == nil && !connecting
        confirmedOrigin = nil
        choosingWorkspace = true
        if workspaceEntry == nil && !deviceCheckInteracting { showConnection = false }
        if connecting || workspaceEntry != nil || deviceCheckInteracting { service.pauseRecovery() }
    }

    private func verifyLocalPage(_ target: Endpoint) async throws {
        let revision = loadRevision
        guard endpoint == target, let view = pageSessions.view(for: revision) else { throw ConnectionError.unverifiedWorkspace }
        let issue = await WorkspaceWebSession.issue(in: view, for: target)
        guard !Task.isCancelled, endpoint == target, revision == loadRevision,
              view === pageSessions.view(for: revision) else { throw CancellationError() }
        switch issue {
        case nil: return
        case .signIn: throw ConnectionError.authentication
        case .denied: throw ConnectionError.accessDenied
        default: throw ConnectionError.unverifiedWorkspace
        }
    }

    private func renewLocalPage(_ target: Endpoint, token: String) async throws {
        guard endpoint == target, let view = pageSessions.view(for: loadRevision) else {
            throw ConnectionError.unverifiedWorkspace
        }
        try await WorkspaceWebSession.renew(in: view, for: target, token: token)
    }

    private func restoreLocalSession(_ target: Endpoint) {
        guard endpoint == target else { return }
        if let view = pageSessions.view(for: loadRevision) {
            WorkspaceWebSession.reportRestored(in: view, for: target)
        }
        confirmedOrigin = target.origin
        connectionIssue = nil
        loadFailure = nil
        loadingWorkspace = false
        if returnAfterLocalRecovery && !connecting && workspaceEntry == nil {
            choosingWorkspace = false
        }
        returnAfterLocalRecovery = false
    }

    /// The page in the window tells its workspace where its person is; this Mac's own hz hears from the app where the
    /// Mac is, whichever workspace is in the window (ADR 0251).
    private func knowThePlace() {
        let mine = WhereIAm.shared
        mine.isOffered = service.knowsPlace
        mine.inFront = { NSApp.isActive }
        mine.onNew = {
            NotificationCenter.default.post(name: .heinzelPlaceChanged, object: nil)
            Task { await place.say() }
        }
        mine.onSwitch = { Task { await place.say() } }
        place.tell = { await service.tellPlace($0, device: mine.headers(for: Endpoint.thisMac, touched: false)) }
        place.start()
        if service.knowsPlace {
            NamedPlaces.shared.start(own: { await service.tellNamedPlaces($0, device: mine.headers(for: Endpoint.thisMac, touched: false)) })
        }
    }

    /// While another computer is in the window, no page of this Mac's hz asks for the app's update: the app does.
    private func followHz() {
        follower.asks = { service.asksForItself }
        follower.update = { word in
            await service.appStatus(saying: word?.rawValue).map {
                AppUpdate(behind: $0.behind, mayRestart: $0.mayRestart == true)
            }
        }
        follower.own = { appFacts.use }
        follower.use = { await appUse.answer() }
        follower.restart = { await service.restartApp() }
        follower.leave = {
            let open = NSApp.windows.contains { $0.styleMask.contains(.titled) && ($0.isVisible || $0.isMiniaturized) }
            WorkspaceReturn.note(origin: endpoint?.origin, open: open, hidden: NSApp.isHidden,
                                 menuBarItem: MenuBarVisibility.shown).keep()
        }
        service.staysOpen = { follower.staysOpen() }
        follower.start()
    }

    private var appFacts: AppFacts {
        AppFacts(
            seen: AppFollower.windowSeen(),
            opening: showingColdStart || connecting || loadingWorkspace,
            dialog: menuState.otherSheetPresented || showConnection || connectFlow != nil ||
                NSApp.modalWindow != nil || NSApp.windows.contains { $0.attachedSheet != nil },
            microphone: CountdownCall.active(),
            plays: SoundscapePlayback.shared.isPlaying,
            meeting: statusMenu.countdown.holdsRestart,
            downloads: AlbumLibrary.all.contains { $0.snapshot()["phase"] as? String == "downloading" },
            received: MacShareInbox.shared.pending != nil,
            unsent: NativePromptDrafts.shared.unsent)
    }

    private var appUse: AppUseQuestions {
        AppUseQuestions(
            own: { appFacts.use },
            surfaces: { await IntegratedBrowser.inUse() },
            page: {
                guard let endpoint else { return nil }
                let view = pageSessions.view(for: loadRevision)
                return await .page(
                    lost: remoteRecovery != nil || view == nil,
                    records: view.map { $0.cameraCaptureState != .none || $0.microphoneCaptureState != .none } ?? false,
                    says: { if let view { await WorkspaceWebSession.use(of: view, for: endpoint) } else { nil } })
            },
            known: { recentWorkspaces.contains { $0.address == endpoint?.origin.absoluteString } },
            signsIn: {
                guard let endpoint, let view = pageSessions.view(for: loadRevision) else { return false }
                return await WorkspaceWebSession.staysSignedIn(in: view, for: endpoint)
            })
    }

    private func returnToWorkspace() async {
        guard let address = WorkspaceReturn.atLaunch?.address,
              recentWorkspaces.contains(where: { $0.address == address }) else { return }
        await WayBack(
            open: { await connectRecent($0, preservingShortcut: $1) },
            link: { pendingShortcut?.id },
            arrived: { confirmedOrigin?.absoluteString == address },
            place: { [loadRevision, connectionMenuIntent.revision] },
            taken: { connecting || AppFollower.windowSeen() }
        ).go(to: address)
    }

    /// Cold launch and explicit selection share the supported local attach path.
    @discardableResult
    private func startLocal(initialStartup: Bool = false) async -> Bool? {
        guard !connecting else { return nil }
        guard service.shouldAttachOnSelection() else { return nil }
        let menuRevision = initialStartup ? 0 : connectionMenuIntent.revision
        let previousEndpoint = endpoint
        let previousRevision = loadRevision
        let attempt = UUID()
        monitorGeneration &+= 1
        connectionAttempt = attempt
        connecting = true
        error = nil
        defer {
            if connectionAttempt == attempt && pendingSwitch == nil { endConnectionAttempt() }
        }
        do {
            let target = try await service.start(monitoring: false)
            guard connectionAttempt == attempt, !Task.isCancelled, endpoint == previousEndpoint,
                  loadRevision == previousRevision else { return nil }
            switchSequence = max(loadRevision, switchSequence) + 1
            let selection = PendingSwitch(page: page(target),
                                          previousEndpoint: previousEndpoint, previousRevision: previousRevision,
                                          remember: false, source: nil, cloudSignInRejected: false,
                                          menuRevision: menuRevision, startsLocal: true)
            return await stageWorkspace(selection)
        } catch {
            guard connectionAttempt == attempt, !Task.isCancelled else { return nil }
            self.error = (error as? LocalizedError)?.errorDescription ?? ConnectionError.startup.errorDescription
            return false
        }
    }
    #endif
}


private struct NativePromptSheet: View {
    @Bindable var composer: NativePromptComposer
    let workspaceMatches: Bool
    let refresh: () -> Void
    let openWorkspace: () -> Void
    let openChat: (NativePromptRequest) -> Void
    var inline = false
    var closeInline: (() -> Void)?
    @Environment(\.dismiss) private var dismiss
    @FocusState private var editing: Bool
    @State private var confirmingDiscard = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                connectionSheetHeader(inline ? "Quick Chat" : "Write to a Heinzel") {
                    connectionIconButton("xmark", label: "Close") { close() }
                }
                if !workspaceMatches {
                    ContentUnavailableView("Open the widget’s workspace", systemImage: "link",
                                           description: Text("This widget’s Heinzel belongs to another workspace."))
                    Button("Open Workspaces", action: openWorkspace).prominentButtonStyle()
                } else if composer.scope == nil {
                    ContentUnavailableView("Open a workspace first", systemImage: "link",
                                           description: Text(composer.message ?? "Connect to your workspace to choose a Heinzel."))
                    Button("Open Workspace", action: openWorkspace).prominentButtonStyle()
                } else {
                    recipient
                        .disabled(composer.sending)
                    if !composer.catalogAvailable {
                        Text("Heinzels are temporarily unavailable. Your draft is still here.")
                            .font(.footnote).foregroundStyle(ConnectionPalette.warning)
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        ZStack(alignment: .topLeading) {
                            if composer.text.isEmpty {
                                Text("Message")
                                    .foregroundStyle(ConnectionPalette.muted)
                                    .padding(.horizontal, 5).padding(.vertical, 8)
                                    .allowsHitTesting(false)
                            }
                            TextEditor(text: $composer.text)
                                .scrollContentBackground(.hidden)
                                .frame(minHeight: inline ? 100 : 160, maxHeight: inline ? 160 : 260)
                                .focused($editing)
                                .disabled(composer.pending != nil || composer.sending)
                                .accessibilityLabel("Message")
                                .accessibilityIdentifier("nativePromptText")
                        }
                        .padding(8)
                        .background(.white.opacity(0.72), in: RoundedRectangle(cornerRadius: 12))
                        .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(ConnectionPalette.rule) }
                        #if os(macOS)
                        QuickChatAttachment(composer: composer)
                        #endif
                        if composer.text.unicodeScalars.count > 32_000 {
                            Text("Keep the message under 32,000 characters.")
                                .font(.footnote).foregroundStyle(ConnectionPalette.warning)
                        }
                    }
                    if let message = composer.message {
                        Label(message, systemImage: composer.accepted ? "checkmark.circle.fill" : "info.circle")
                            .font(.callout)
                            .fixedSize(horizontal: false, vertical: true)
                            .foregroundStyle(composer.accepted ? ConnectionPalette.accent : ConnectionPalette.warning)
                            .accessibilityIdentifier("nativePromptResult")
                    }
                    if composer.accepted {
                        if let request = composer.pending {
                            Button("Open Chat", systemImage: "bubble.left.and.bubble.right") { openChat(request) }
                                .prominentButtonStyle().controlSize(.large)
                        }
                        Button("Write Another") { composer.newPrompt(); editing = true }
                            .buttonStyle(.bordered)
                    } else {
                        Button {
                            editing = false
                            refresh()
                            composer.startSend()
                        } label: {
                            HStack(spacing: 8) {
                                if composer.sending { ProgressView().controlSize(.small) }
                                Text(sendPromptTitle)
                                if !composer.sending { Image(systemName: "arrow.up") }
                            }
                            .frame(maxWidth: .infinity, minHeight: 30)
                        }
                        .prominentButtonStyle().controlSize(.large)
                        .disabled(!composer.canSend)
                        .accessibilityIdentifier("nativePromptSend")
                        .keyboardShortcut(.return, modifiers: .command)
                        if let request = composer.pending {
                            HStack {
                                Button("Check Chat") { openChat(request) }.buttonStyle(.bordered)
                                Spacer()
                                if !composer.sending {
                                    Button("Discard…", role: .destructive) { confirmingDiscard = true }
                                        .buttonStyle(.borderless)
                                }
                            }
                        }
                        if composer.pending != nil, !composer.sending {
                            Text("Heinzel and text stay as they are until the delivery is confirmed.")
                                .font(.footnote).foregroundStyle(ConnectionPalette.muted)
                        }
                    }
                }
            }
            .frame(maxWidth: 460, alignment: .leading)
            .padding(24)
            .frame(maxWidth: .infinity)
        }
        // The field is there only once a workspace is known, so the keyboard waits for that, not for the sheet.
        .onChange(of: composer.scope == nil || !workspaceMatches, initial: true) { _, missing in
            guard !missing, composer.pending == nil else { return }
            editing = true
            Task {
                // While a sheet still rises, iOS can drop the first request.
                try? await Task.sleep(for: .milliseconds(350))
                if !composer.sending { editing = true }
            }
        }
        // In the inbox: the answer comes in the chat, so that is where the person goes.
        .onChange(of: composer.delivered) { _, delivered in
            guard delivered, let request = composer.pending else { return }
            openChat(request)
            composer.handOver()
        }
        #if os(macOS)
        // The Mac's windows only: on an iPad in landscape the keyboard leaves less, and the title was out of reach.
        .frame(idealWidth: inline ? 348 : 520, minHeight: inline ? 300 : 460, idealHeight: inline ? 430 : 630)
        .onExitCommand { close() }
        #endif
        .environment(\.colorScheme, .light)
        .foregroundStyle(ConnectionPalette.ink)
        .tint(ConnectionPalette.accent)
        .confirmationDialog("Discard this saved prompt?", isPresented: $confirmingDiscard, titleVisibility: .visible) {
            Button("Discard Saved Prompt", role: .destructive) { composer.discardPending() }
            Button("Keep Prompt", role: .cancel) {
                // Dismissing the confirmation keeps the saved retry copy.
            }
        } message: {
            Text("The host may have received it. This removes the saved retry copy from this device; it does not cancel work. Check the chat first if you’re unsure.")
        }
        .privacySensitive()
    }

    private func close() {
        if let closeInline { closeInline() } else { dismiss() }
    }

    private var sendPromptTitle: String {
        if composer.sending { return "Sending…" }
        return composer.pending == nil ? "Send" : "Try Again"
    }

    @ViewBuilder
    private var recipient: some View {
        if let request = composer.pending {
            LabeledContent("To", value: request.recipientName)
        } else if composer.widgetTarget != nil {
            if let chosen = composer.roster.first {
                LabeledContent("To", value: chosen.name)
            } else if composer.catalogAvailable {
                Text("This Heinzel is unavailable. Edit the widget to choose another.")
                    .font(.callout).foregroundStyle(ConnectionPalette.warning)
            }
        } else if composer.roster.isEmpty && composer.search.isEmpty && composer.page == 0 {
            VStack(alignment: .leading, spacing: 8) {
                Text("No Heinzels available yet").font(.headline)
                Text("Open the workspace to refresh your list or create a Heinzel.")
                    .font(.callout).foregroundStyle(ConnectionPalette.muted)
                Button("Open Workspace", action: openWorkspace).buttonStyle(.bordered)
            }
        } else {
            let chosen = composer.roster.first { $0.id == composer.recipientID }
            Menu {
                Picker("To", selection: $composer.recipientID) {
                    ForEach(composer.roster) { item in Text(item.name).tag(item.id) }
                }
                .pickerStyle(.inline)
            } label: {
                HStack(spacing: 10) {
                    if let image = chosen?.portraitImage {
                        image.resizable().scaledToFit().frame(width: 40, height: 40).accessibilityHidden(true)
                    }
                    Text(chosen?.name ?? "Choose a Heinzel").font(.headline).lineLimit(1)
                    Image(systemName: "chevron.up.chevron.down").font(.footnote.weight(.semibold))
                        .foregroundStyle(ConnectionPalette.muted).accessibilityHidden(true)
                    Spacer(minLength: 0)
                }
                .frame(minHeight: 44).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("To \(chosen?.name ?? "nobody yet")")
            .accessibilityIdentifier("nativePromptRecipient")
            // Only a workspace with more than a menu can hold needs to search.
            if composer.pageCount >= 50 || composer.page > 0 || !composer.search.isEmpty {
                TextField("Search Heinzels", text: $composer.search)
                    .onChange(of: composer.search) { composer.page = 0 }
                HStack {
                    Button("Previous") { composer.page -= 1 }.disabled(composer.page == 0)
                    Button("Next") { composer.page += 1 }.disabled(composer.pageCount < 50)
                }
            }
        }
    }
}

private struct ConnectionDeviceSummary: View {
    let revision: Int
    let networkAvailable: Bool?
    let cloud: ConnectionHelp.Result
    @Binding var interacting: Bool
    let report: ([String: InformationCheck]) -> Void
    let reportAddress: (String?) -> Void
    let refresh: () -> Void
    @Environment(\.scenePhase) private var phase
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.openURL) private var openURL
    @State private var internet: ConnectionHelp.Result?
    @State private var notifications: ConnectionHelp.Result?
    @State private var playback: ConnectionHelp.Result?
    @State private var permissionTask: Task<Void, Never>?

    private enum DeviceCheck: String, CaseIterable {
        case internet = "Internet", notifications = "Notifications", audio = "System audio", cloud = "iCloud"
    }

    var body: some View {
        ViewThatFits(in: .horizontal) {
            if !typeSize.isAccessibilitySize {
                HStack(spacing: 8) { indicators }.fixedSize(horizontal: true, vertical: false)
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), alignment: .center),
                                     count: typeSize.isAccessibilitySize ? 1 : 2), spacing: 0) {
                indicators
            }
        }
        .frame(maxWidth: 460)
        #if os(iOS)
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.routeChangeNotification)) { _ in
            if phase == .active { playback = Self.playbackCapability() }
        }
        #endif
        .onChange(of: internet?.clientAddress, initial: true) { _, value in reportAddress(value) }
        .onChange(of: informationValues, initial: true) { _, values in report(values) }
        .disabled(interacting)
        .onDisappear {
            if permissionTask != nil {
                permissionTask?.cancel()
                permissionTask = nil
                interacting = false
            }
        }
        .task(id: phase == .active ? revision : nil) {
            guard phase == .active else { return }
            playback = Self.playbackCapability()
            let session = Endpoint.probeSession()
            defer { session.invalidateAndCancel() }
            let permission = await ConnectionHelp.notificationStatus(for: nil)
            guard !Task.isCancelled else { return }
            notifications = permission
            guard networkAvailable == true else {
                internet = networkAvailable == false ? ConnectionHelp.Result(.failed, "Offline. This device has no network connection.") : nil
                return
            }
            let publicSite = await ConnectionHelp.internetStatus(using: session)
            if !Task.isCancelled { internet = publicSite }
        }
    }

    @ViewBuilder private var indicators: some View {
        indicator(.internet)
        indicator(.notifications)
        indicator(.audio)
        indicator(.cloud)
    }

    private var informationValues: [String: InformationCheck] {
        var values = Dictionary(uniqueKeysWithValues: DeviceCheck.allCases.map { ($0.rawValue, Self.check(result(for: $0))) })
        values["Microphone"] = Self.check(ConnectionHelp.microphone)
        return values
    }

    private static func check(_ result: ConnectionHelp.Result?) -> InformationCheck {
        guard let result else { return .checking }
        let state: InformationRow.State = switch result.status {
        case .pending, .checking: .checking
        case .passed: .ok
        case .action: .attention
        case .optional: .optional
        case .off, .unavailable: .off
        case .failed: .failed
        }
        return InformationCheck(state: state, detail: result.detail)
    }

    private func result(for check: DeviceCheck) -> ConnectionHelp.Result? {
        switch check {
        case .internet: internet
        case .notifications: notifications
        case .cloud: cloud
        case .audio: playback
        }
    }

    private static func playbackCapability() -> ConnectionHelp.Result {
        #if os(iOS)
        let available = !AVAudioSession.sharedInstance().currentRoute.outputs.isEmpty
        #else
        let available = SystemAudio.defaultPlaybackOutput != nil
        #endif
        return available ? .init(.passed, "An audio output is available for Soundscapes")
                         : .init(.unavailable, "No audio output is currently available")
    }

    @ViewBuilder private func indicator(_ check: DeviceCheck) -> some View {
        let result = result(for: check)
        if check == .notifications, result?.status == .optional {
            Button {
                guard !interacting else { return }
                interacting = true
                permissionTask = Task {
                    let updated = await ConnectionHelp.requestDeviceNotifications()
                    guard !Task.isCancelled else { return }
                    notifications = updated
                    finishPermission(updated)
                }
            } label: { statusLabel(check, result) }
            .buttonStyle(.plain).accessibilityHint("Requests notification permission")
        } else if check == .notifications, result?.status == .off {
            Button { openURL(ConnectionHelp.notificationSettingsURL) } label: { statusLabel(check, result) }
                .buttonStyle(.plain).accessibilityHint("Opens notification settings")
        } else if (check == .cloud || check == .internet || check == .notifications),
                  result?.status == .failed || result?.status == .unavailable {
            Button(action: refresh) { statusLabel(check, result) }
                .buttonStyle(.plain).accessibilityHint("Checks again")
        } else {
            statusLabel(check, result)
        }
    }

    private func statusLabel(_ check: DeviceCheck, _ result: ConnectionHelp.Result?) -> some View {
        Label {
            Text(check.rawValue).foregroundStyle(ConnectionPalette.muted)
        } icon: {
            switch result?.status {
            case .off, .failed, .unavailable:
                Image(systemName: "xmark.circle.fill").foregroundStyle(ConnectionHelp.Status.failed.color)
            case .optional:
                Image(systemName: "circle").foregroundStyle(ConnectionPalette.muted)
            default:
                Image(systemName: result?.status.symbol ?? "circle.dotted")
                    .foregroundStyle(result?.status.color ?? ConnectionPalette.muted)
            }
        }
        .font(.caption)
        .frame(minWidth: 44, minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(check.rawValue)
        .accessibilityValue(result?.detail ?? "Checking")
        .help(result?.detail ?? "Checking")
    }

    private func finishPermission(_ result: ConnectionHelp.Result) {
        permissionTask = nil
        interacting = false
        AccessibilityNotification.Announcement(result.detail).post()
    }
}

private struct ConnectionHelp: View {
    let origin: URL?
    let activeWorkspace: Endpoint?
    let needsSignIn: Bool
    let workspaceIsCurrent: (Endpoint) -> Bool
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL
    @State private var run = 1
    @State private var audioRun = 0
    #if os(macOS)
    @State private var audioYes = ConnectionHelp.systemAudioYes()

    private static func systemAudioYes() -> [URL] {
        ([URL(string: "http://127.0.0.1")].compactMap { $0 } + SystemAudioConsent.others().compactMap { URL(string: $0) })
            .filter { SystemAudioConsent(origin: $0).allowed }
    }
    #endif
    @State private var checking = true
    @State private var testingAudio = false
    @State private var askingPermission = false
    @State private var results: [Check: Result] = [:]
    #if os(iOS)
    @State private var showingDeviceFeatures = false
    #endif

    private enum Check: String, CaseIterable {
        case device = "Device Network", internet = "Internet", workspace = "Workspace", microphone = "Microphone"
        case systemAudio = "System Audio", notifications = "Notifications", cloud = "iCloud"
    }

    fileprivate enum Status {
        case pending, checking, passed, action, optional, off, failed, unavailable

        var symbol: String {
            switch self {
            case .pending: "circle.dotted"
            case .checking: "circle"
            case .passed: "checkmark.circle.fill"
            case .action: "exclamationmark.circle.fill"
            case .optional: "info.circle"
            case .off, .unavailable: "minus.circle.fill"
            case .failed: "xmark.circle.fill"
            }
        }

        var label: String {
            switch self {
            case .pending: "Waiting"
            case .checking: "Checking"
            case .passed: "Passed"
            case .action: "Needs attention"
            case .optional: "Optional"
            case .off: "Off"
            case .failed: "Failed"
            case .unavailable: "Unavailable"
            }
        }

        var color: Color {
            switch self {
            case .passed: ConnectionPalette.ok
            case .action: Color(red: 0.52, green: 0.32, blue: 0.12)
            case .failed: Color(red: 0.65, green: 0.21, blue: 0.20)
            default: .secondary
            }
        }
    }

    fileprivate struct Result {
        let status: Status
        let detail: String

        let clientAddress: String?

        init(_ status: Status, _ detail: String, clientAddress: String? = nil) {
            self.clientAddress = clientAddress
            self.status = status
            self.detail = detail
        }
    }

    fileprivate static var microphone: Result {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: Result(.passed, "Access allowed")
        case .denied: Result(.off, "Access is off in Settings")
        case .restricted: Result(.unavailable, "Restricted on this device")
        case .notDetermined: Result(.optional, "Allow access to use the microphone visualizer")
        @unknown default: Result(.failed, "Microphone permission could not be read")
        }
    }

    private var canTestSystemAudio: Bool {
        #if os(macOS)
        SystemAudio.available
        #elseif canImport(ScreenCaptureKit) && !targetEnvironment(simulator)
        if #available(iOS 27, *) { SystemAudio.available } else { false }
        #else
        false
        #endif
    }

    private var systemName: String {
        #if os(macOS)
        "macOS"
        #else
        UIDevice.current.userInterfaceIdiom == .pad ? "iPadOS" : "iOS"
        #endif
    }

    private var detectedSystem: String {
        #if os(macOS)
        let version = ProcessInfo.processInfo.operatingSystemVersion
        let number = version.patchVersion == 0
            ? "\(version.majorVersion).\(version.minorVersion)"
            : "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"
        #else
        let number = UIDevice.current.systemVersion
        #endif
        #if targetEnvironment(simulator)
        return "Simulator running \(systemName) \(number)"
        #else
        return "Running \(systemName) \(number)"
        #endif
    }

    private var systemAudio: Result {
        if canTestSystemAudio {
            #if os(macOS)
            return Result(.optional, "Check access to audio from other apps")
            #else
            return Result(.optional, "Choose what to share in the system picker")
            #endif
        }
        #if os(macOS)
        return Result(.unavailable, "System audio capture is unavailable on this Mac")
        #elseif targetEnvironment(simulator)
        return Result(.unavailable, "Requires a physical device running \(systemName) 27 or later")
        #else
        if #unavailable(iOS 27) {
            return Result(.unavailable, "Requires \(systemName) 27 or later")
        }
        return Result(.unavailable, "The system sharing picker is unavailable on this device")
        #endif
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                #if os(iOS)
                connectionSummary
                #endif
                diagnosticGroup([.device, .internet, .workspace])
                #if os(iOS)
                DisclosureGroup(isExpanded: $showingDeviceFeatures) {
                    diagnosticGroup([.microphone, .systemAudio, .notifications, .cloud])
                        .padding(.top, 8)
                } label: {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Device Features").font(.callout.weight(.semibold))
                        Text("Optional microphone, audio and notifications")
                            .font(.footnote)
                            .foregroundStyle(ConnectionPalette.muted)
                    }
                }
                #else
                VStack(alignment: .leading, spacing: 8) {
                    Text("Device Features")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(ConnectionPalette.muted)
                        .accessibilityAddTraits(.isHeader)
                    diagnosticGroup([.microphone, .systemAudio, .notifications, .cloud])
                }
                #endif

                DisclosureGroup("Which link should I use?") {
                    Text("Start with the link your workspace host sent you. If Heinzel asks you to sign in, ask the host for a sign-in link. It gives this device access, so keep it private.")
                        .font(.callout)
                        .padding(.top, 8)
                }
                DisclosureGroup("Why can’t I connect?") {
                    Text("For a private workspace, sign in to Tailscale and check that the computer hosting Heinzelmännchen is awake. If the workspace is reachable but sign-in fails, ask the host for a fresh sign-in link.")
                        .font(.callout)
                        .padding(.top, 8)
                }
                DisclosureGroup("Which permissions do I need?") {
                    Text("Microphone and system audio are for the visualizer. Notifications are optional. If you connect to a server on your local network, allow Local Network access when iPhone or iPad asks.")
                        .font(.callout)
                        .padding(.top, 8)
                }
            }
            .frame(maxWidth: 460, alignment: .leading)
            .padding(.horizontal, 24)
            .padding(.top, 8)
            .padding(.bottom, 24)
            .frame(maxWidth: .infinity)
        }
        #if os(iOS)
        .refreshable {
            guard !checking && !testingAudio && !askingPermission else { return }
            await runDiagnostics()
        }
        #endif
        .safeAreaInset(edge: .top, spacing: 0) { diagnosticsHeader }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            ConnectionFooter().background(ConnectionPalette.appSurface)
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && !checking && !testingAudio && !askingPermission {
                Task { await refreshPermissions() }
            }
        }
        .task(id: run) {
            await runDiagnostics()
        }
        .task(id: audioRun) {
            if audioRun > 0 { await testSystemAudio() }
        }
        .frame(idealWidth: 500, idealHeight: 610)
        .environment(\.colorScheme, .light)
        .tint(ConnectionPalette.accent)
    }

    #if os(iOS)
    @ViewBuilder
    private var connectionSummary: some View {
        if let workspace = results[.workspace], workspace.status != .checking {
            VStack(alignment: .leading, spacing: 8) {
                Text(connectionSummaryTitle(workspace))
                    .font(.system(.title3, design: .serif, weight: .semibold))
                    .foregroundStyle(ConnectionPalette.ink)
                    .accessibilityAddTraits(.isHeader)
                Text(connectionSummaryDetail(workspace))
                    .font(.callout)
                    .foregroundStyle(ConnectionPalette.muted)
                    .fixedSize(horizontal: false, vertical: true)
                if origin == nil {
                    Button("Enter Workspace Link") { dismiss() }
                        .prominentButtonStyle()
                        .controlSize(.large)
                } else if workspace.status == .passed {
                    Button(activeWorkspace == nil ? "Back to Connect" : "Back to Workspace") { dismiss() }
                        .prominentButtonStyle()
                        .controlSize(.large)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityIdentifier("connectionSummary")
        }
    }

    private func connectionSummaryTitle(_ workspace: Result) -> String {
        if origin == nil { return "Add your workspace" }
        if workspace.status == .passed { return activeWorkspace == nil ? "Ready to connect" : "Your workspace is connected" }
        if needsSignIn && workspace.status == .action { return "Sign in to continue" }
        return "Workspace unavailable"
    }

    private func connectionSummaryDetail(_ workspace: Result) -> String {
        if origin == nil { return "Paste the link your workspace host shared with you to check its connection." }
        if workspace.status == .passed { return "The workspace is reachable. Device features below are optional." }
        if needsSignIn && workspace.status == .action { return "Ask the host for a fresh sign-in link, then return to the sign-in screen." }
        return "Check that the host computer is awake. For a private workspace, make sure Tailscale is connected, then check again."
    }
    #endif

    private var diagnosticsHeader: some View {
        VStack(alignment: .leading, spacing: 4) {
            connectionSheetHeader("Connection Help") {
                connectionIconButton("arrow.clockwise", label: "Check Again") {
                    checking = true
                    results = [:]
                    run += 1
                }
                .disabled(checking || testingAudio || askingPermission)
                .opacity(checking || testingAudio || askingPermission ? 0.35 : 1)
                connectionIconButton("xmark", label: "Close") { dismiss() }
            }
            if checking {
                let finished = results.values.filter { $0.status != .checking }.count
                ProgressView(value: Double(finished), total: Double(Check.allCases.count)) {
                    Text("Checking \(finished)/\(Check.allCases.count)")
                        .font(.footnote)
                        .foregroundStyle(ConnectionPalette.muted)
                }
                .accessibilityIdentifier("diagnosticsProgress")
            }
        }
        .frame(maxWidth: 460, alignment: .leading)
        .padding(.horizontal, 24)
        .padding(.top, 16)
        .padding(.bottom, 8)
        .frame(maxWidth: .infinity)
        .background(ConnectionPalette.appSurface)
    }

    private func diagnosticGroup(_ checks: [Check]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(checks, id: \.self) { check in
                if check != checks.first { Divider().padding(.vertical, 10) }
                diagnostic(check)
            }
        }
        .connectionPanel()
    }

    private func refreshPermissions() async {
        let notifications = await Self.notificationStatus(for: activeWorkspace)
        guard !checking && !testingAudio && !askingPermission else { return }
        results[.microphone] = Self.microphone
        results[.notifications] = notifications
    }

    private func diagnostic(_ check: Check) -> some View {
        let result = results[check] ?? Result(.pending, "")
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(check.rawValue).font(.callout.weight(.semibold))
                    if !result.detail.isEmpty && result.status != .checking {
                        Text(result.detail).font(.footnote).foregroundStyle(ConnectionPalette.muted)
                    }
                    if check == .workspace, let origin {
                        Text(origin.absoluteString)
                            .font(.caption.monospaced())
                            .foregroundStyle(ConnectionPalette.muted)
                    }
                    if check == .systemAudio {
                        Text(detectedSystem).font(.footnote).foregroundStyle(ConnectionPalette.muted)
                    }
                }
                Spacer(minLength: 0)
                if result.status == .checking {
                    ProgressView().controlSize(.small).accessibilityLabel(result.detail)
                } else {
                    Image(systemName: result.status.symbol)
                        .foregroundStyle(result.status.color)
                        .accessibilityLabel(result.status.label)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("diagnostic-\(check.rawValue)")
            if !testingAudio && !askingPermission && result.status != .pending && result.status != .checking {
                permissionAction(check)
            }
        }
    }

    @ViewBuilder
    private func permissionAction(_ check: Check) -> some View {
        switch check {
        case .microphone:
            if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
                Button("Allow Microphone") { Task { await requestMicrophone() } }.buttonStyle(.bordered)
            } else if AVCaptureDevice.authorizationStatus(for: .audio) == .denied {
                permissionSettings
            }
        case .systemAudio:
            if canTestSystemAudio {
                Button("Test System Audio") { audioRun += 1 }.buttonStyle(.bordered)
            }
            #if os(macOS)
            // Every yes can be taken back here, also that of a workspace that is not open.
            ForEach(audioYes, id: \.self) { origin in
                let consent = SystemAudioConsent(origin: origin)
                Button("Stop Sharing with " + (consent.onThisMac ? "This Mac" : origin.host(percentEncoded: false) ?? origin.absoluteString)) {
                    consent.withdraw()
                    audioYes = Self.systemAudioYes()
                }.buttonStyle(.bordered)
            }
            #endif
        case .notifications:
            if results[.notifications]?.status == .optional {
                Button("Enable Notifications") { Task { await requestNotifications() } }.buttonStyle(.bordered)
            } else if results[.notifications]?.status == .off {
                Button("Open Notification Settings") { openURL(Self.notificationSettingsURL) }.buttonStyle(.bordered)
            }
        default:
            EmptyView()
        }
    }

    @ViewBuilder
    private var permissionSettings: some View {
        #if os(iOS)
        if let settings = URL(string: UIApplication.openSettingsURLString) {
            Button("Open App Settings") { openURL(settings) }.buttonStyle(.bordered)
        }
        #else
        Text("Change permissions in System Settings.").font(.footnote).foregroundStyle(.secondary)
        #endif
    }

    private func runDiagnostics() async {
        checking = true
        results = Dictionary(uniqueKeysWithValues: Check.allCases.map { ($0, Result(.checking, "Checking…")) })
        defer { checking = false }
        let session = Endpoint.probeSession()
        defer { session.invalidateAndCancel() }
        results[.microphone] = Self.microphone
        results[.cloud] = Self.cloudStatus(WorkspaceCloudDirectory(WorkspaceKeychain.workspaces()).access)
        results[.systemAudio] = systemAudio
        async let device: Void = record(.device, await Self.deviceStatus())
        async let internet: Void = record(.internet, await Self.internetStatus(using: session))
        async let workspace: Void = record(.workspace, await workspaceStatus(using: session))
        async let alerts: Void = record(.notifications, await Self.notificationStatus(for: activeWorkspace))
        _ = await (device, internet, workspace, alerts)
    }

    private func record(_ check: Check, _ result: Result) {
        guard !Task.isCancelled else { return }
        results[check] = result
        if check == .workspace { AccessibilityNotification.Announcement(result.detail).post() }
    }

    fileprivate static func deviceStatus() async -> Result {
        let monitor = NWPathMonitor()
        defer { monitor.cancel() }
        var updates = monitor.makeAsyncIterator()
        guard let path = await updates.next() else { return Result(.unavailable, "Device network status unavailable") }
        switch path.status {
        case .satisfied: return Result(.passed, "Connected to a network")
        case .unsatisfied: return Result(.failed, "Device offline. Check your network connection.")
        case .requiresConnection: return Result(.action, "Connect to a network and check again")
        @unknown default: return Result(.unavailable, "Device network status unavailable")
        }
    }

    private func requestMicrophone() async {
        askingPermission = true
        defer { askingPermission = false }
        _ = await AVCaptureDevice.requestAccess(for: .audio)
        results[.microphone] = Self.microphone
    }

    fileprivate static func cloudStatus(_ access: WorkspaceCloudDirectory.Access) -> Result {
        #if os(macOS)
        let buildEnabled = CloudSignInCapability.enabled(Bundle.main.infoDictionary)
        #else
        let buildEnabled = true // iOS apps always carry their own Keychain group.
        #endif
        let summary = CloudSignInCapability.summary(buildEnabled: buildEnabled, access: access)
        let status: Status = switch summary {
        case .checking: .checking
        case .notInBuild: .off
        case .unavailable: .unavailable
        case .empty: .optional
        case .available: .passed
        }
        return Result(status, CloudSignInCapability.detail(summary))
    }

    fileprivate static func audioAvailability(for workspace: Endpoint?) -> Result {
        #if os(macOS)
        return SystemAudio.available ? Result(.optional, "System audio is available to test with your permission")
                                     : Result(.unavailable, "System audio capture is unavailable on this Mac")
        #elseif canImport(ScreenCaptureKit) && !targetEnvironment(simulator)
        if #available(iOS 27, *), SystemAudio.available {
            return Result(.optional, "Choose what to share in the system audio picker")
        }
        return Result(.unavailable, "System audio sharing picker unavailable")
        #else
        return Result(.unavailable, "System audio sharing unavailable on this device")
        #endif
    }

    fileprivate static func notificationStatus(for workspace: Endpoint?) async -> Result {
        notificationStatus(await WorkspaceNotifications.shared.alertAccess(for: workspace))
    }

    fileprivate static var notificationSettingsURL: URL {
        #if os(iOS)
        URL(string: UIApplication.openNotificationSettingsURLString)!
        #else
        URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension")!
        #endif
    }

    fileprivate static func requestDeviceNotifications() async -> Result {
        guard !Task.isCancelled else { return await notificationStatus(for: nil) }
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert])
        return await notificationStatus(for: nil)
    }

    fileprivate static func notificationStatus(_ access: WorkspaceAlertAccess) -> Result {
        switch access {
        case .denied: Result(.off, "Access is off in Settings")
        case .deliveryDisabled: Result(.off, "Turn on alerts in Settings")
        case .permissionNeeded: Result(.optional, "Notification permission is needed for workspace alerts")
        case .appAllowed: Result(.passed, "Notifications are allowed on this device")
        case .workspaceOff: Result(.optional, "Turn on alerts for this workspace")
        case .workspaceOn: Result(.passed, "Workspace alerts on")
        case .unknown: Result(.failed, "Notification permission could not be read")
        }
    }

    private func requestNotifications() async {
        askingPermission = true
        defer { askingPermission = false }
        if let activeWorkspace {
            _ = await WorkspaceNotifications.shared.setEnabled(
                true, for: activeWorkspace, workspaceIsCurrent: { workspaceIsCurrent(activeWorkspace) }, confirm: { true }
            )
            results[.notifications] = await Self.notificationStatus(for: activeWorkspace)
        } else {
            results[.notifications] = await Self.requestDeviceNotifications()
        }
    }

    private func testSystemAudio() async {
        guard canTestSystemAudio else { return }
        testingAudio = true
        defer { testingAudio = false }
        results[.systemAudio] = Result(.checking, "Checking system audio access…")
        let result = await Self.performAudioTest()
        if !Task.isCancelled { results[.systemAudio] = result }
    }

    fileprivate static func performAudioTest() async -> Result {
        #if os(macOS) || (canImport(ScreenCaptureKit) && !targetEnvironment(simulator))
        if #available(iOS 27, *) {
            let capture = SystemAudio()
            defer { capture.stop() }
            #if os(macOS)
            guard !Task.isCancelled, let window = NSApp.keyWindow else {
                return Result(.off, "System audio sharing is off. Try again.")
            }
            let confirmed = await withTaskCancellationHandler {
                await capture.confirm(SystemAudio.testQuestion, in: window)
            } onCancel: {
                Task { @MainActor in capture.stop() }
            }
            guard confirmed else { return Result(.off, "System audio sharing is off. Try again.") }
            #endif
            guard !Task.isCancelled else { return Result(.off, "System audio sharing didn’t start. Try again.") }
            #if os(macOS)
            let started = await capture.start(.levels)
            #else
            let started = await capture.start()
            #endif
            guard started else {
                return Result(.off, "System audio sharing didn’t start. Try again.")
            }
            for _ in 0..<20 {
                guard !Task.isCancelled, capture.read() != nil else {
                    return Result(.off, "System audio sharing stopped. Try again.")
                }
                if capture.hasReceivedSamples { break }
                try? await Task.sleep(for: .milliseconds(100))
            }
            return capture.hasReceivedSamples ? Result(.passed, "Test received audio samples. Test sharing has ended.")
                : Result(.optional, "Sharing started, but no audio samples arrived. Try playing sound and test again.")
        }
        #endif
        return Result(.unavailable, "System audio sharing is unavailable on this device")
    }

    fileprivate static func internetStatus(using session: URLSession) async -> Result {
        guard let url = URL(string: "https://heinzel.team/") else { return Result(.failed, "Check unavailable") }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4)
        request.httpMethod = "HEAD"
        do {
            let route = RefuseRedirects()
            let (_, response) = try await session.data(for: request, delegate: route)
            if let response = response as? HTTPURLResponse, (200..<400).contains(response.statusCode) {
                return Result(.passed, "Public website reachable", clientAddress: route.connectionAddresses.withLock { $0.client })
            }
            return Result(.failed, "Public website did not answer as expected")
        } catch {
            return Result(.failed, "Can’t reach heinzel.team")
        }
    }

    private func workspaceStatus(using session: URLSession) async -> Result {
        guard let origin else { return Result(.action, "Enter a workspace link first") }
        if let issue = await Endpoint.connectionIssue(at: origin, using: session) {
            return Result(.failed, issue.title)
        }
        if needsSignIn { return Result(.action, "Reachable · Sign-in required") }
        if activeWorkspace != nil { return Result(.passed, "Connected") }
        return Result(.passed, "Reachable")
    }
}

#if os(macOS)
// The delegate's menu bar hooks live here: the probes compile `LocalService.swift` and the menu bar files on their own.
extension LocalService {
    /// The Dock menu: the icon's verb and Settings, above the Dock's own items. The Dock icon is there whenever the
    /// menu bar icon is hidden, so this route back never disappears with the icon.
    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        let menu = MenuBarContextMenu.shared
        menu.iconShown = { MenuBarVisibility.shown }
        menu.dockPerform = { MenuBarContextMenu.dockAction($0) }
        return menu.dockMenu()
    }

    /// Before the first attach: offer hz this app's bridge for the person's Chrome cookie import, which this app alone
    /// does (ADR 0189), and one for the tabs of agents (ADR 0162), and take out what an import left behind that nobody acknowledged before the app ended.
    func applicationWillFinishLaunching(_ notification: Notification) {
        let bridge = ChromeCookieBridge(store: { IntegratedBrowser.guestStore() })
        let socket = bridge.socket
        browserBridge = ({ socket.offer() }, { socket.connect(origin: $0) }, { socket.isOpen })
        let taker = BrowserAgentTaker()
        let agents = ChromeCookieSocket(place: "tabs", taker: { taker })
        agentsBridge = ({ agents.offer() }, { agents.connect(origin: $0) }, { agents.isOpen })
        bridge.recoverAtLaunch()
        AreaScreenshot.clear()
    }

    /// Started from Finder or Spotlight with the icon hidden: Settings opens once with the icon's row marked.
    func applicationDidFinishLaunching(_ notification: Notification) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
            MenuBarVisibility.remindIfDue(loginLaunch: MacLoginLaunch.isLoginItem)
        }
    }

    /// A click on the Dock icon while the app runs: SwiftUI reopens the window as before; the reminder is due once.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        MenuBarVisibility.remindIfDue(loginLaunch: false)
        return true
    }
}
#endif
