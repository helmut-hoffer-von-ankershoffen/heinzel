#if os(macOS)
import AppKit
import Foundation
import Combine
import Synchronization

/// Attach to this Mac's one owned web service (the launchd job) through `hz ui attach`; never serve.
///
/// `hz ui attach` installs or starts the service when needed, prints one session link and exits. The app keeps no
/// hz process of its own, so quitting, crashing or updating the app leaves the service running, and a second server
/// with its own auto-updater on old code can't exist.
@MainActor
final class LocalService: NSObject, NSApplicationDelegate, ObservableObject {
    private var installation: ManagedInstallation?
    private var attached: (executable: String, environment: [String: String])?
    // Keep only the owned loopback session in memory when the client leaves its workspace.
    @Published private(set) var localSession: Endpoint?
    private var pending: Task<Endpoint, Error>?
    /// What the person sees while the workspace starts or restarts, and why it gave up.
    @Published private(set) var startState = WorkspaceStartState.idle
    var startPolicy = WorkspaceStartPolicy.standard
    var startWait: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    /// The version this app was built with; a running service older than it is restarted.
    var expectedBackendVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String

    func runningBackend() async -> Endpoint.Lifecycle? {
        guard let localSession else { return nil }
        return try? await localSession.readLifecycle()
    }
    private var monitor: Task<Void, Never>?
    enum Recovery: Equatable {
        case reconnecting, unavailable, paused, stopped, signIn, denied

        var retries: Bool { self == .reconnecting || self == .unavailable }

        var detail: String {
            switch self {
            case .reconnecting, .unavailable: "Reconnecting…"
            case .paused: "Paused"
            case .stopped: "Not running"
            case .signIn: "Online · Sign in"
            case .denied: "Access denied"
            }
        }
    }

    @Published private(set) var recovery: Recovery?
    // A selected tab can remain signed in after the service rotates its launch token.
    @Published private var pageAuthenticatedSession: Endpoint?
    private enum SessionAuthority { case launch, page }
    private var selected: Endpoint?
    private var foreground = true
    private var sleeping = false
    var onLost: (() -> Void)?
    var verifyRecoveredPage: ((Endpoint) async throws -> Void)?
    var onRecovered: ((Endpoint) -> Void)?
    /// Give the retained page this Mac's new session, without a reload: the service that restarted knows no older one.
    var renewPageSession: ((Endpoint, String) async throws -> Void)?
    var probeInterval: Duration = .seconds(5)
    /// Behind other apps or a locked screen the service is only asked whether it still knows this session. The page's
    /// own requests are what updates this app, so a session lost there may not wait for the person to come back.
    var backgroundInterval: Duration = .seconds(60)
    var lostAfter = 3
    var probe: (Endpoint) async throws -> Endpoint.Lifecycle = { try await $0.readLifecycle() }
    var wait: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    var retryDelay: (Int) -> Duration = { attempt in
        let seconds = [5.0, 10.0, 20.0, 40.0][min(attempt, 3)]
        return .seconds(min(40, seconds * Double.random(in: 0.9...1.1)))
    }

    /// The exact arguments: the app only ever attaches. Tests check that `serve` never appears.
    static let attachArguments = ["ui", "attach"]
    /// Added when the app has a browser bridge to offer: the token then goes to the command on stdin, never in
    /// arguments or the environment. hz keeps it for the import of Chrome sign-ins alone (ADR 0189). The option is this
    /// app's own: an hz from before it refuses it as unknown, and the app then attaches without it, so it never takes
    /// the browser from a desktop app at an hz that has one place for both.
    static let bridgeArgument = "--cookie-bridge-token-stdin"
    /// The app's end of Core's browser bridge (`ChromeCookieSocket`): the token for one attach, and how to serve the
    /// service at an origin once that attach offered it, and whether hz serves it now. The app sets it at launch; nil
    /// offers no bridge.
    var browserBridge: (offer: () -> String, connect: (URL) -> Void, isOpen: () -> Bool)?
    /// Added to the bridge option when the app also runs the tabs of agents (`BrowserAgentTaker`): a token of its own, on
    /// a second line. An hz from before it refuses the option, and the app then attaches with the first one alone.
    static let tabsArgument = "--tabs-bridge-token-stdin"
    /// The app's end of the bridge for agents; nil leaves them without this app's browser.
    var agentsBridge: (offer: () -> String, connect: (URL) -> Void, isOpen: () -> Bool)?
    /// This hz does not know the second option; asked again as `bridgeUnknown` is.
    private var tabsUnknown = false
    /// The desktop app runs the tabs of agents. It keeps them, and is asked for them again every `keptLooks` looks: it
    /// may have been quit for good.
    private var tabsKept = false
    var keptLooks = 20
    /// This hz refused the bridge option as unknown: it is not offered again before another one answers (`keepBridge`).
    private var bridgeUnknown = false
    /// The session the last attach got, and the task that attaches again while hz doesn't know the app's bridge.
    private var bridgeSession: Endpoint?
    /// What the last attach gave hz on stdin and hz took: it also proves who says where this Mac is.
    private var bridgeToken: String?
    private var bridgeKeeper: Task<Void, Never>?
    /// How often the app looks whether its bridge is open; so it attaches for it twice a minute at most.
    var bridgeInterval: Duration = .seconds(30)
    private struct BridgeOptionUnknown: Error {}

    /// Whether a failed attach is hz refusing an option it does not know (a usage error), not a failed attach.
    nonisolated static func optionUnknown(status: Int32?, stderr: Data) -> Bool {
        status == 2 && String(decoding: stderr, as: UTF8.self).contains("No such option")
    }
    /// Whether hz attached but kept its place for the app's own open connection, or for another program: the token of
    /// this attach is worth nothing then, and what is connected stays. hz says so in one line (`BRIDGE_REFUSED`).
    nonisolated static func bridgeRefused(stderr: Data) -> Bool {
        String(decoding: stderr, as: UTF8.self).contains("holds the browser bridge")
    }
    /// Whether hz attached, and the desktop app has the tabs of agents (`_TABS_KEPT` in `heads/_compose.py`).
    nonisolated static func tabsKept(stderr: Data) -> Bool {
        String(decoding: stderr, as: UTF8.self).contains("keeps the browser agents use")
    }
    /// The supported restart of the owned service; never `serve`.
    static let restartArguments = ["ui", "restart"]

    /// Attach, or wait for the attach already running (a re-attach and the person's click share one).
    func start(monitoring: Bool = true) async throws -> Endpoint {
        let endpoint: Endpoint
        if let pending {
            endpoint = try await pending.value
        } else {
            let task = Task {
                if let localSession, localSession != pageAuthenticatedSession, await runningBackend() != nil {
                    return localSession
                }
                // Explicit reattachment obtains a verified native token when only the tab is signed in.
                let endpoint = try await startWorkspace()
                localSession = endpoint
                pageAuthenticatedSession = nil
                return endpoint
            }
            pending = task
            defer { pending = nil }
            endpoint = try await task.value
        }
        // A staged page starts its monitor when the chooser selects it.
        if monitoring { selectWorkspace(endpoint) }
        return endpoint
    }

    /// Attach until the workspace is ready: start it when it is not running, restart it when it is stale or
    /// unresponsive, wait out an installer, and say what is happening (`startState`) and why it gave up.
    private func startWorkspace() async throws -> Endpoint {
        let starter = WorkspaceStarter<Endpoint>(
            driver: .init(
                attach: { [unowned self] in await attemptAttach() },
                restart: { [unowned self] in await restartService() }),
            policy: startPolicy)
        starter.wait = startWait
        starter.onState = { [weak self] state in self?.startState = state }
        defer { if startState != .ready, !startState.isFailure { startState = .idle } }
        return try await starter.run()
    }

    private func attemptAttach() async -> Result<Endpoint, WorkspaceStartFailure> {
        do {
            let endpoint = try await attach()
            if let expected = expectedBackendVersion, let running = ClientIdentity.backendVersion,
               WorkspaceVersion.isOlder(running, than: expected) {
                return .failure(.stale(running: running, expected: expected))
            }
            return .success(endpoint)
        } catch let failure as WorkspaceStartFailure {
            return .failure(failure)
        } catch ConnectionError.missingCLI {
            return .failure(.missingCLI)
        } catch ConnectionError.startup {
            return .failure(.notRunning("no answer from hz ui attach within 60 seconds"))
        } catch is CancellationError {
            return .failure(.notRunning(nil))
        } catch {
            return .failure(.failed(error.localizedDescription))
        }
    }

    private nonisolated static func readReason(_ file: URL) -> Data {
        guard let handle = try? FileHandle(forReadingFrom: file) else { return Data() }
        defer { try? handle.close() }
        return (try? handle.read(upToCount: 2048)) ?? Data()
    }

    private func cliEnvironment(home: URL) -> [String: String] {
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = [
            home.appending(path: ".local/bin").path, "/opt/homebrew/bin", "/usr/local/bin",
            environment["PATH"] ?? "/usr/bin:/bin",
        ].joined(separator: ":")
        return environment
    }

    /// Whether `endpoint` is this Mac's own service, the one the app attached to.
    func isLocal(_ endpoint: Endpoint) -> Bool {
        endpoint.origin.scheme == "http" && endpoint.origin == localSession?.origin
    }

    /// Runs one command of this Mac's hz. `input` goes to its standard input and nowhere else; what the command says on
    /// stderr is dropped, so that nothing of either can reach a log. Nil when hz can't be run or takes too long.
    func command(_ arguments: [String], input: Data? = nil) async -> (status: Int32, output: Data)? {
        let home = FileManager.default.homeDirectoryForCurrentUser
        guard let executable = try? attached?.executable ?? resolveExecutable(home: home) else { return nil }
        let child = Process()
        let stdin = Pipe(), stdout = Pipe()
        child.executableURL = URL(fileURLWithPath: executable)
        child.arguments = arguments
        child.standardInput = input == nil ? FileHandle.nullDevice : stdin
        child.standardOutput = stdout
        child.standardError = FileHandle.nullDevice
        child.environment = attached?.environment ?? cliEnvironment(home: home)
        do { try child.run() } catch { return nil }
        if let input {
            // A command that ended before it read must not end the app with SIGPIPE.
            _ = fcntl(stdin.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            try? stdin.fileHandleForWriting.write(contentsOf: input)
            try? stdin.fileHandleForWriting.close()
        }
        let reader = stdout.fileHandleForReading
        let limit = Task { try? await Task.sleep(for: .seconds(60)); if !Task.isCancelled { child.interrupt() } }
        defer { limit.cancel() }
        let output = await Task.detached { (try? reader.readToEnd()) ?? Data() }.value
        await Task.detached { child.waitUntilExit() }.value
        return child.terminationReason == .exit ? (child.terminationStatus, output) : nil
    }

    private func resolveExecutable(home: URL) throws -> String {
        if Bundle.main.object(forInfoDictionaryKey: "HeinzelManagedInstall") as? String == "YES" {
            let binding = try installation ?? ManagedInstallation(home: home)
            installation = binding
            return binding.executable
        }
        return try developmentCLI(home: home)
    }

    /// The supported restart of the owned service, the same one `hz ui restart` gives a person.
    private func restartService() async -> Result<Void, WorkspaceStartFailure> {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let executable: String
        do { executable = try resolveExecutable(home: home) } catch {
            return .failure((error as? WorkspaceStartFailure) ?? .missingCLI)
        }
        let child = Process()
        child.executableURL = URL(fileURLWithPath: executable)
        child.arguments = Self.restartArguments
        child.standardInput = FileHandle.nullDevice
        child.standardOutput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        child.environment = cliEnvironment(home: home)
        let exited = AsyncStream<Int32>.makeStream()
        child.terminationHandler = { process in
            exited.continuation.yield(process.terminationReason == .exit ? process.terminationStatus : -1)
            exited.continuation.finish()
        }
        do { try child.run() } catch { return .failure(.failed(error.localizedDescription)) }
        let status = await withTaskGroup(of: Int32?.self) { group in
            group.addTask {
                var iterator = exited.stream.makeAsyncIterator()
                return await iterator.next()
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(30))
                return nil
            }
            defer { group.cancelAll() }
            return await group.next() ?? nil
        }
        if status == nil, child.isRunning { child.interrupt() }
        return status == 0 ? .success(()) : .failure(.failed("hz ui restart did not finish"))
    }

    private func attach() async throws -> Endpoint {
        if let bridge = browserBridge, !bridgeUnknown {
            if let agentsBridge, !tabsUnknown {
                do { return try await attach(offering: bridge, agents: agentsBridge) } catch is BridgeOptionUnknown { tabsUnknown = true }
            }
            do { return try await attach(offering: bridge) } catch is BridgeOptionUnknown { bridgeUnknown = true }
        }
        return try await attach(offering: nil)
    }

    /// hz may not know this app's bridge: the service of the attach was from before it, or another process took its
    /// place since. While the bridge is not open, attach again with a new token, once for each process of the service
    /// that answers and three times if that fails; the page and its session stay as they are. The desktop app does the
    /// same (`renew` in `desktop/src/owned-cli.js`).
    private func keepBridge() async {
        var process: String?, tries = 0, looks = 0
        while true {
            do { try await wait(bridgeInterval) } catch { return }
            looks += 1
            guard let bridgeSession, !bridgesOpen else { continue }
            var answering = ""  // one that refuses this session is another process than the one that gave it
            do {
                answering = try await probe(bridgeSession).instance
            } catch ConnectionError.authentication {
            } catch { continue }
            if answering != process { (process, tries) = (answering, 3) }
            if tries == 0, tabsKept, looks.isMultiple(of: keptLooks) { tries = 1 }
            guard tries > 0, pending == nil, !bridgesOpen, !Task.isCancelled else { continue }
            tries -= 1
            (bridgeUnknown, tabsUnknown) = (false, false)
            if (try? await attach()) != nil { tries = 0 }
        }
    }

    private var bridgesOpen: Bool { browserBridge?.isOpen() != false && agentsBridge?.isOpen() != false }

    // MARK: The app's own update

    /// Whether the app refuses the quit it is asked for now (`AppFollower.staysOpen`).
    var staysOpen: () -> Bool = { false }

    /// Whether the app has to ask about its update itself: hz installed it, its service answered once, and the window
    /// does not show this Mac's own workspace, whose page asks.
    var asksForItself: Bool { followsHz && selected == nil && bridgeSession != nil }

    private var followsHz: Bool {
        #if DEBUG
        if ProcessInfo.processInfo.environment["HZ_SPIKE_FOLLOW"] == "1" { return true }
        #endif
        return installation != nil
    }

    /// What this Mac's hz says of this app; nil when hz does not run or is too old to say, or means another copy.
    func appStatus(saying word: String?) async -> Endpoint.AppStatus? {
        guard let status = try? await asking({ try await $0.readAppStatus(saying: word) }), status.mayRestart != nil,
              status.variant == "native", status.version == expectedBackendVersion else { return nil }
        return status
    }

    /// Whether hz takes this app's restart on. A request it may have got, and whose answer was lost, counts as taken:
    /// the app must not be surprised by the quit.
    func restartApp() async -> Bool {
        do {
            try await asking { try await $0.restartApp() }
            return true
        } catch let error as URLError {
            return [.timedOut, .networkConnectionLost, .cancelled].contains(error.code)
        } catch { return false }
    }

    // MARK: Where this Mac is

    /// Only the installed app asks macOS where this Mac is, never one a developer or a test built.
    var knowsPlace: Bool { installation != nil }

    /// Hands this Mac's hz where the Mac is, with a proof that it is the app that says so: a browser here has the same
    /// kind of session. Whether hz wants to know it; nil when it was not reached.
    func tellPlace(_ body: Data, device: [String: String]) async -> Bool? {
        guard knowsPlace, let bridgeToken else { return nil }
        return try? await asking { try await $0.tellPlace(body, secret: bridgeToken, device: device) }
    }

    /// Hands this Mac's hz on which side of the lines around the person's places the Mac is, with the same proof.
    func tellNamedPlaces(_ body: Data, device: [String: String]) async -> NamedPlaces.Reply {
        guard knowsPlace, let bridgeToken,
              let (data, code) = try? await asking({ try await $0.tellNamedPlaces(body, secret: bridgeToken, device: device) })
        else { return .unreachable }
        return .answered(code, data)
    }

    /// Asks the service with the session of the last attach. It is never started for this: only one that has just
    /// refused the session, and so runs, is attached to again for its new link.
    private func asking<T: Sendable>(_ question: (Endpoint) async throws -> T) async throws -> T {
        guard let bridgeSession, bridgeSession.token != nil else { throw ConnectionError.startup }
        do { return try await question(bridgeSession) } catch ConnectionError.authentication {
            guard pending == nil, !Task.isCancelled else { throw ConnectionError.authentication }
            return try await question(attach())
        }
    }

    private func attach(
        offering bridge: (offer: () -> String, connect: (URL) -> Void, isOpen: () -> Bool)?,
        agents: (offer: () -> String, connect: (URL) -> Void, isOpen: () -> Bool)? = nil
    ) async throws -> Endpoint {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let executable = try resolveExecutable(home: home)

        let child = Process()
        let stdout = Pipe()
        // A file, not a pipe: a service this command leaves behind may still write to its stderr after it exits.
        let reasonFile = FileManager.default.temporaryDirectory.appending(path: "heinzel-attach-\(UUID().uuidString).log")
        guard FileManager.default.createFile(atPath: reasonFile.path, contents: nil, attributes: [.posixPermissions: 0o600]),
              let reasonHandle = try? FileHandle(forWritingTo: reasonFile) else {
            throw WorkspaceStartFailure.failed("a temporary file for hz's messages could not be created")
        }
        defer { try? reasonHandle.close(); try? FileManager.default.removeItem(at: reasonFile) }
        child.executableURL = URL(fileURLWithPath: executable)
        let stdin = Pipe()
        child.arguments = Self.attachArguments + (bridge == nil ? [] : [Self.bridgeArgument]) + (agents == nil ? [] : [Self.tabsArgument])
        child.standardInput = bridge == nil ? FileHandle.nullDevice : stdin
        child.standardOutput = stdout
        child.standardError = reasonHandle
        let environment = cliEnvironment(home: home)
        child.environment = environment
        let offered = bridge != nil
        let exited = AsyncStream<Int32>.makeStream()
        child.terminationHandler = { process in
            exited.continuation.yield(process.terminationReason == .exit ? process.terminationStatus : -1)
            exited.continuation.finish()
        }
        try child.run()
        var given: String?
        if let bridge {
            // A command that ended before it read must not end the app with SIGPIPE.
            _ = fcntl(stdin.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            let token = bridge.offer()
            given = token
            let tokens = [token, agents?.offer()].compactMap(\.self)
            try? stdin.fileHandleForWriting.write(contentsOf: Data((tokens.joined(separator: "\n") + "\n").utf8))
        }
        try? stdin.fileHandleForWriting.close()
        let output = startupLine(from: stdout.fileHandleForReading)

        do {
            let endpoint = try await withThrowingTaskGroup(of: Endpoint.self) { group in
                group.addTask {
                    // Installing the service and its bounded readiness wait take well under this.
                    try await Task.sleep(for: .seconds(60))
                    throw ConnectionError.startup
                }
                group.addTask {
                    var lines = output.makeAsyncIterator()
                    var statuses = exited.stream.makeAsyncIterator()
                    let line = await lines.next()
                    let status = await statuses.next()
                    guard status == 0, let line,
                          let value = String(data: line, encoding: .utf8),
                          let endpoint = Endpoint(value, loopback: true) else {
                        let reason = Self.readReason(reasonFile)
                        if offered, Self.optionUnknown(status: status, stderr: reason) { throw BridgeOptionUnknown() }
                        throw WorkspaceStartFailure.fromAttach(status: status, stderr: reason)
                    }
                    // The workspaces this app connects to list it with this backend version.
                    ClientIdentity.backendVersion = endpoint.token == nil ? nil : try await endpoint.readLifecycle().version
                    return endpoint
                }
                defer { group.cancelAll() }
                guard let endpoint = try await group.next() else { throw ConnectionError.startup }
                return endpoint
            }
            attached = (executable, environment)
            let said = Self.readReason(reasonFile)
            if !Self.bridgeRefused(stderr: said) {
                bridge?.connect(endpoint.origin)
                bridgeToken = given
            }
            if let agents {
                tabsKept = Self.tabsKept(stderr: said)
                if !tabsKept { agents.connect(endpoint.origin) }
            }
            bridgeSession = endpoint
            if browserBridge != nil, bridgeKeeper == nil { bridgeKeeper = Task { await keepBridge() } }
            return endpoint
        } catch {
            // Only the one-shot attach command is ours to end; the service it reached keeps running.
            if child.isRunning { child.interrupt() }
            throw error
        }
    }

    /// Whether the page needed a new session for it: what the old one was refused must then be read again.
    @discardableResult
    private func verifyPage(_ endpoint: Endpoint) async throws -> Bool {
        guard let verifyRecoveredPage else { throw ConnectionError.unverifiedWorkspace }
        do {
            try await verifyRecoveredPage(endpoint)
            return false
        } catch ConnectionError.authentication {
            try Task.checkCancellation()
            guard try await renewSession(for: endpoint) else { throw ConnectionError.authentication }
            try await verifyRecoveredPage(endpoint)
            return true
        }
    }

    /// The service was restarted without its session (launchd, a crash, `hz system update` in a terminal). It has just
    /// answered, so attaching again only reads its new link, as a click on "Sign in" does. A service that moved to
    /// another address meanwhile is left to the person.
    private func renewSession(for endpoint: Endpoint) async throws -> Bool {
        guard let renewPageSession, pending == nil, let fresh = try? await attach() else { return false }
        try Task.checkCancellation()
        guard selected == endpoint, fresh.origin == endpoint.origin, fresh != endpoint, let token = fresh.token
            else { return false }
        try await renewPageSession(endpoint, token)
        return true
    }

    private func verifySelectedSession(_ endpoint: Endpoint) async throws
        -> (authority: SessionAuthority, version: String?, renewed: Bool) {
        if pageAuthenticatedSession == endpoint && recovery == nil {
            return (.page, nil, try await verifyPage(endpoint))
        }
        // During an outage the native request can distinguish a stopped loopback listener.
        // Its 401 only rejects the launch token. WebKit verifies its own credentials in place.
        let version: String
        do {
            version = try await probe(endpoint).version
        } catch ConnectionError.authentication {
            try Task.checkCancellation()
            return (.page, nil, try await verifyPage(endpoint))
        }
        try Task.checkCancellation()
        if recovery != nil { try await verifyPage(endpoint) }
        return (.launch, version, false)
    }

    /// One task owns both observation and recovery. Each change of selection, user intent or
    /// activity cancels that task. A late HTTP or clock completion can never publish a result.
    private func watch(checkNow: Bool = false) {
        monitor?.cancel()
        monitor = nil
        guard let endpoint = selected, !sleeping, recovery == nil || recovery?.retries == true else { return }
        guard foreground else {
            if recovery == nil { monitor = Task { await keepSession(endpoint) } }
            return
        }
        monitor = Task {
            var misses = 0
            var retry = 0
            var immediate = checkNow || recovery != nil
            while !Task.isCancelled {
                if !immediate {
                    let delay = recovery == nil ? probeInterval : retryDelay(retry)
                    if recovery != nil { retry += 1 }
                    do { try await wait(delay) } catch { return }
                }
                immediate = false
                guard !Task.isCancelled else { return }
                do {
                    let (authority, version, renewed) = try await verifySelectedSession(endpoint)
                    guard !Task.isCancelled else { return }
                    if let version { ClientIdentity.backendVersion = version }
                    let adoptedPage = authority == .page && pageAuthenticatedSession != endpoint
                    if adoptedPage { pageAuthenticatedSession = endpoint }
                    if authority == .launch && pageAuthenticatedSession == endpoint { pageAuthenticatedSession = nil }
                    misses = 0
                    if recovery != nil || adoptedPage || renewed {
                        recovery = nil
                        onRecovered?(endpoint)
                    }
                } catch {
                    guard !Task.isCancelled else { return }
                    misses += 1
                    if recovery == nil {
                        guard misses >= max(1, lostAfter) else { continue }
                        recovery = .reconnecting
                        onLost?()
                        guard !Task.isCancelled else { return }
                        immediate = true
                        retry = 0
                    }
                    switch error {
                    case ConnectionError.authentication: recovery = .signIn; return
                    case ConnectionError.accessDenied: recovery = .denied; return
                    case ConnectionError.unverifiedWorkspace: recovery = .unavailable
                    default: recovery = .reconnecting
                    }
                    if retry >= 4, let failure = error as? URLError, failure.code == .cannotConnectToHost {
                        recovery = .stopped
                        return
                    }
                }
            }
        }
    }

    /// In the background nothing is shown and no loss is reported: the foreground check, which starts at once when the
    /// app is active again, decides that. Only a refused session is replaced.
    private func keepSession(_ endpoint: Endpoint) async {
        while !Task.isCancelled {
            do { try await wait(backgroundInterval) } catch { return }
            guard !Task.isCancelled else { return }
            guard let (authority, version, renewed) = try? await verifySelectedSession(endpoint),
                  !Task.isCancelled else { continue }
            if let version { ClientIdentity.backendVersion = version }
            if authority == .page, renewed || pageAuthenticatedSession != endpoint {
                pageAuthenticatedSession = endpoint
                onRecovered?(endpoint)
            }
        }
    }

    var publishingSession: Endpoint? { recovery == nil && pageAuthenticatedSession != localSession ? localSession : nil }

    /// The local row and both menus share this decision before starting an attach.
    func shouldAttachOnSelection() -> Bool {
        if recovery == .paused { resumeRecovery(); return false }
        return recovery == nil || recovery == .stopped || recovery == .signIn
    }

    /// The native monitor confirms transport failures. WebKit can also lose its own
    /// credentials while the launch credential used by the native monitor still works.
    func reportPageIssue(_ issue: WorkspaceProblem, for endpoint: Endpoint) {
        guard selected == endpoint, recovery == nil, issue.revokesAccess else { return }
        recovery = issue == .signIn ? .signIn : .denied
        monitor?.cancel()
        onLost?()
    }

    func pauseRecovery() {
        guard recovery?.retries == true else { return }
        recovery = .paused
        watch()
    }

    func resumeRecovery() {
        guard recovery == .paused else { return }
        recovery = .reconnecting
        watch(checkNow: true)
    }

    func setForeground(_ active: Bool) {
        guard active != foreground else { return }
        foreground = active
        watch(checkNow: active)
    }

    func setSleeping(_ asleep: Bool) {
        guard asleep != sleeping else { return }
        sleeping = asleep
        watch(checkNow: !asleep)
    }

    private func startupLine(from handle: FileHandle) -> AsyncStream<Data> {
        let pending = Mutex<Data?>(Data())
        let (line, result) = AsyncStream<Data>.makeStream()
        handle.readabilityHandler = { reader in
            let data = reader.availableData
            guard !data.isEmpty else {
                reader.readabilityHandler = nil
                result.finish()
                return
            }
            pending.withLock { buffer in
                guard let length = buffer?.count else { return }
                let newline = data.firstIndex(of: 10)
                let prefix = data.prefix(upTo: newline ?? data.endIndex)
                guard length + prefix.count <= 4096 else {
                    buffer = nil
                    result.finish()
                    return
                }
                buffer?.append(contentsOf: prefix)
                if newline != nil {
                    if let buffer { result.yield(buffer) }
                    buffer = nil
                    result.finish()
                }
            }
        }
        return line
    }

    private func developmentCLI(home: URL) throws -> String {
        #if DEBUG
        if let path = ProcessInfo.processInfo.environment["HZ_SPIKE_CLI"] {
            guard path.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: path) else {
                throw ConnectionError.missingCLI
            }
            return path
        }
        // "Heinzel Dev" (`make mac-dev`) only reads the backend its stand-in CLI names; it never runs the installed hz.
        if Bundle.main.bundleIdentifier == "team.heinzel.apple.dev" { throw ConnectionError.missingCLI }
        #endif
        let candidates = [home.appending(path: ".local/bin/hz").path, "/opt/homebrew/bin/hz", "/usr/local/bin/hz"]
        guard let executable = candidates.first(where: FileManager.default.isExecutableFile(atPath:)) else {
            throw ConnectionError.missingCLI
        }
        return executable
    }

    /// Only the selected local workspace needs automatic client reattachment.
    /// Leaving or selecting a remote workspace keeps the backend and its loopback session alive.
    func selectWorkspace(_ selected: Endpoint?) {
        self.selected = selected == localSession ? selected : nil
        recovery = nil
        watch()
    }

    func application(_ application: NSApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        PushNotifications.shared.received(token: token)
    }

    func application(_ application: NSApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {
        PushNotifications.shared.failed()
    }

    // A Mac opens its pushes itself (ADR 0176): a notice to post, or the notices seen elsewhere to remove.
    func application(_ application: NSApplication, didReceiveRemoteNotification userInfo: [String: Any]) {
        guard let sealed = userInfo["e"] as? String, let hint = userInfo["k"] as? String else { return }
        Task { @MainActor in await PushNotifications.shared.received(remote: sealed, hint: hint) }
    }

    /// Closing the window keeps Heinzel running: the menu bar item, widgets and the retained workspace live on.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if staysOpen() { return .terminateCancel }
        monitor?.cancel()
        bridgeKeeper?.cancel()
        let managed = installation != nil
        installation = nil  // Releases the installer's desktop-use gate before the refresh needs it.
        if managed, let attached { requestRefresh(executable: attached.executable, environment: attached.environment) }
        return .terminateNow
    }

    private func requestRefresh(executable: String, environment: [String: String]?) {
        let refresh = Process()
        refresh.executableURL = URL(fileURLWithPath: executable)
        refresh.arguments = ["app", "refresh"]
        refresh.environment = environment
        refresh.standardInput = FileHandle.nullDevice
        refresh.standardOutput = FileHandle.nullDevice
        refresh.standardError = FileHandle.nullDevice
        try? refresh.run()
    }
}
/// Read the installer’s private binding while holding its exclusive desktop-use gate.
final class ManagedInstallation {
    let executable: String
    private let lock: Int32

    init(home: URL) throws {
        var directories: [Int32] = []
        defer { for descriptor in directories.reversed() { Darwin.close(descriptor) } }
        let directoryFlags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC
        for component in [home.path, ".config", "heinzel"] {
            let descriptor = openat(directories.last ?? AT_FDCWD, component, directoryFlags)
            guard descriptor >= 0 else { throw WorkspaceStartFailure.installationUnreadable }
            directories.append(descriptor)
            var info = stat()
            guard fstat(descriptor, &info) == 0, info.st_uid == getuid(), info.st_mode & 0o022 == 0 else {
                throw WorkspaceStartFailure.installationUnreadable
            }
        }

        let directory = directories[2]
        let gate = try Self.openPrivate("desktop-use.lock", in: directory)
        var keepGate = false
        defer { if !keepGate { Darwin.close(gate) } }
        guard flock(gate, LOCK_EX | LOCK_NB) == 0 else { throw WorkspaceStartFailure.installationBusy }
        var journal = stat()
        guard fstatat(directory, "desktop-installation-journal.json", &journal, AT_SYMLINK_NOFOLLOW) < 0,
              errno == ENOENT else { throw WorkspaceStartFailure.installationPending }

        let receipt = try Self.openPrivate("desktop-owned-cli.json", in: directory)
        defer { Darwin.close(receipt) }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while data.count <= 4096 {
            let count = read(receipt, &buffer, buffer.count)
            if count == 0 { break }
            if count < 0 && errno == EINTR { continue }
            guard count > 0 else { throw WorkspaceStartFailure.installationUnreadable }
            data.append(contentsOf: buffer.prefix(count))
        }
        guard data.count <= 4096, let binding = try? JSONDecoder().decode(Binding.self, from: data),
              binding.version == 1, binding.executable.hasPrefix("/"),
              !binding.executable.contains("\0") else { throw WorkspaceStartFailure.installationUnreadable }
        var executableInfo = stat()
        guard stat(binding.executable, &executableInfo) == 0,
              executableInfo.st_mode & S_IFMT == S_IFREG,
              access(binding.executable, X_OK) == 0 else { throw WorkspaceStartFailure.installationUnreadable }

        executable = binding.executable
        lock = gate
        keepGate = true
    }

    deinit { Darwin.close(lock) }

    private static func openPrivate(_ name: String, in directory: Int32) throws -> Int32 {
        let descriptor = openat(directory, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard descriptor >= 0 else { throw WorkspaceStartFailure.installationUnreadable }
        var info = stat()
        guard fstat(descriptor, &info) == 0, info.st_uid == getuid(), info.st_nlink == 1,
              info.st_mode & S_IFMT == S_IFREG, info.st_mode & 0o077 == 0, info.st_size <= 4096 else {
            Darwin.close(descriptor)
            throw WorkspaceStartFailure.installationUnreadable
        }
        return descriptor
    }

    private struct Binding: Decodable {
        let version: Int
        let executable: String
    }
}
#endif
