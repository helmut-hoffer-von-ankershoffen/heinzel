import Foundation

/// Why the local workspace (the `hz` service) is not usable yet. Each case names one exact cause.
enum WorkspaceStartFailure: Error, Equatable, Sendable {
    /// `hz ui attach` found no ready service, or its answer never came.
    case notRunning(String?)
    /// Another Heinzel app or the installer holds the installation's use lock.
    case installationBusy
    /// An interrupted install left its journal behind.
    case installationPending
    /// The installer's record of the owned `hz` is missing or unreadable.
    case installationUnreadable
    /// The running service is older than this app.
    case stale(running: String, expected: String)
    case missingCLI
    /// `hz` ran and said why it could not attach.
    case failed(String)

    /// Everything but a missing CLI can pass by itself (a service starting, an installer finishing).
    var retryable: Bool { self != .missingCLI }

    /// One short phrase for the progress line.
    var cause: String {
        switch self {
        case .notRunning: "The local workspace is not running yet"
        case .installationBusy: "Another Heinzel app or installer is using the installation"
        case .installationPending: "An earlier install is not finished"
        case .installationUnreadable: "The installed service record cannot be read"
        case .stale(let running, let expected): "The local workspace runs \(running), this app is \(expected)"
        case .missingCLI: "Heinzel is not installed"
        case .failed(let reason): reason
        }
    }

    /// The exact cause of a failed `hz ui attach`, from its exit and the one reason it printed.
    static func fromAttach(status: Int32?, stderr: Data) -> WorkspaceStartFailure {
        let text = String(decoding: stderr, as: UTF8.self)
            .replacingOccurrences(of: "\u{1B}\\[[0-9;]*m", with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let line = text.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
        let reason = line.replacingOccurrences(of: "Can't attach:", with: "").trimmingCharacters(in: .whitespaces)
        guard !reason.isEmpty else {
            return .notRunning(status.map { "hz ui attach exited with status \($0) and no message" })
        }
        let lowered = reason.lowercased()
        if lowered.contains("ready") || lowered.contains("not loaded") || lowered.contains("disappeared") {
            return .notRunning(reason)
        }
        return .failed(reason)
    }

    /// The final, exact explanation once starting is given up.
    func explanation(attempts: Int) -> String {
        let tried = attempts == 1 ? "after 1 attempt" : "after \(attempts) attempts"
        switch self {
        case .notRunning(let detail):
            let why = detail.map { " It said: \($0)" } ?? ""
            return "The local Heinzel service did not become ready \(tried).\(why) Run hz ui status in Terminal to see why."
        case .installationBusy:
            return "Another Heinzel app or an installer kept the installed service in use \(tried) (the lock ~/.config/heinzel/desktop-use.lock stayed held). Quit the other Heinzel app or wait for hz to finish, then reopen this app."
        case .installationPending:
            return "An interrupted Heinzel install left ~/.config/heinzel/desktop-installation-journal.json behind, and it did not clear \(tried). Run hz app install --flavor=swift to finish it."
        case .installationUnreadable:
            return "The installed service record ~/.config/heinzel/desktop-owned-cli.json is missing or unreadable (\(tried)). Run hz app install --flavor=swift to write it again."
        case .stale(let running, let expected):
            return "The local Heinzel service still runs \(running) while this app is \(expected), after restarting it. Run hz ui restart in Terminal, then hz ui status."
        case .missingCLI:
            return "Install Heinzel with uvx heinzel@latest, or connect to an existing server."
        case .failed(let reason):
            return "The local Heinzel service could not start \(tried): \(reason)"
        }
    }
}

/// What the person sees while the workspace starts.
enum WorkspaceStartState: Equatable, Sendable {
    case idle
    case attaching(attempt: Int, of: Int)
    case waiting(WorkspaceStartFailure, attempt: Int, of: Int, retryIn: Duration)
    case restarting(WorkspaceStartFailure)
    case ready
    case failed(WorkspaceStartFailure, attempts: Int)

    var isFailure: Bool { if case .failed = self { true } else { false } }

    var progressText: String? {
        switch self {
        case .idle, .ready: nil
        case .attaching(let attempt, let total):
            attempt == 1 ? "Starting the local workspace…" : "Starting the local workspace… (attempt \(attempt) of \(total))"
        case .waiting(let failure, let attempt, let total, let delay):
            "\(failure.cause). Trying again in \(Int(delay.components.seconds)) s (attempt \(attempt) of \(total))…"
        case .restarting(let failure): "\(failure.cause). Restarting the local workspace…"
        case .failed(let failure, let attempts): failure.explanation(attempts: attempts)
        }
    }
}

struct WorkspaceStartError: LocalizedError, Equatable {
    let failure: WorkspaceStartFailure
    let attempts: Int
    var errorDescription: String? { failure.explanation(attempts: attempts) }
}

struct WorkspaceStartPolicy: Sendable {
    /// Waits between attempts; the last one repeats.
    var delays: [Duration]
    var maxAttempts: Int
    /// A service restart is tried at most this often per start.
    var maxRestarts = 2
    /// Consecutive "not running" answers that justify a restart of a loaded but unresponsive service.
    var restartAfterNotRunning = 2

    static let standard = WorkspaceStartPolicy(
        delays: [.seconds(1), .seconds(2), .seconds(4), .seconds(8), .seconds(15)], maxAttempts: 8)
    static let once = WorkspaceStartPolicy(delays: [], maxAttempts: 1, maxRestarts: 0)
}

/// Dotted numeric versions ("0.9.72"); anything else compares as unknown, never as older.
enum WorkspaceVersion {
    static func isOlder(_ running: String, than expected: String) -> Bool {
        guard let left = parts(running), let right = parts(expected) else { return false }
        for index in 0..<max(left.count, right.count) {
            let a = index < left.count ? left[index] : 0
            let b = index < right.count ? right[index] : 0
            if a != b { return a < b }
        }
        return false
    }

    private static func parts(_ version: String) -> [Int]? {
        let numbers = version.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) }
        return numbers.isEmpty || numbers.contains(nil) ? nil : numbers.compactMap { $0 }
    }
}

/// Start, or restart, the local workspace and wait for it with bounded backoff. The app never needs a manual command:
/// a service that is not running is started by the attach, a stale or unresponsive one is restarted through the
/// supported `hz ui restart`, and an installer that is still busy is waited for.
@MainActor
final class WorkspaceStarter<Session> {
    struct Driver {
        /// One attach: the session, or the exact reason it failed.
        var attach: @MainActor () async -> Result<Session, WorkspaceStartFailure>
        /// The supported restart of the owned service.
        var restart: @MainActor () async -> Result<Void, WorkspaceStartFailure>
    }

    private(set) var state = WorkspaceStartState.idle { didSet { onState?(state) } }
    var onState: ((WorkspaceStartState) -> Void)?
    var policy: WorkspaceStartPolicy
    var wait: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    private let driver: Driver

    init(driver: Driver, policy: WorkspaceStartPolicy = .standard) {
        self.driver = driver
        self.policy = policy
    }

    func run() async throws -> Session {
        let total = max(1, policy.maxAttempts)
        var restarts = 0
        var notRunning = 0
        var last = WorkspaceStartFailure.notRunning(nil)
        var attempt = 0
        while attempt < total {
            attempt += 1
            try Task.checkCancellation()
            state = .attaching(attempt: attempt, of: total)
            switch await driver.attach() {
            case .success(let session):
                state = .ready
                return session
            case .failure(let failure):
                last = failure
            }
            try Task.checkCancellation()
            if !last.retryable { break }
            if case .stale = last, restarts >= policy.maxRestarts { break }
            guard attempt < total else { break }

            var restart = false
            switch last {
            case .stale: restart = true
            case .notRunning:
                notRunning += 1
                if notRunning >= max(1, policy.restartAfterNotRunning), restarts < policy.maxRestarts {
                    restart = true
                    notRunning = 0
                }
            default: notRunning = 0
            }
            if restart {
                restarts += 1
                state = .restarting(last)
                // A restart that fails changes nothing: the attach below installs or loads what is missing.
                _ = await driver.restart()
                // The next attach waits for the service itself; no extra pause after a restart.
                continue
            }
            let delay = policy.delays.isEmpty
                ? Duration.zero : policy.delays[min(attempt - 1, policy.delays.count - 1)]
            state = .waiting(last, attempt: attempt, of: total, retryIn: delay)
            try await wait(delay)
        }
        state = .failed(last, attempts: attempt)
        throw WorkspaceStartError(failure: last, attempts: attempt)
    }
}
