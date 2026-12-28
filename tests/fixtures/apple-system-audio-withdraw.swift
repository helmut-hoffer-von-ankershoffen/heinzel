import Foundation

// `finishPendingSwitch` as it stands in the app, with stand-ins for the state of its view (the test puts it below).

@MainActor let kept = MemoryDefaults()
typealias Consent = SystemAudioConsent

/// Keeps the yes in memory: macOS writes a probe's own preferences to the person's real folder, whatever HOME says.
final class MemoryDefaults: UserDefaults {
    private var values: [String: Any] = [:]
    override func object(forKey key: String) -> Any? { values[key] }
    override func bool(forKey key: String) -> Bool { values[key] as? Bool ?? false }
    override func stringArray(forKey key: String) -> [String]? { values[key] as? [String] }
    override func set(_ value: Any?, forKey key: String) { values[key] = value }
    override func set(_ value: Bool, forKey key: String) { values[key] = value }
    override func removeObject(forKey key: String) { values[key] = nil }
}

enum WorkspaceProblem {
    case offline, slow, signIn, denied
    var revokesAccess: Bool { self == .signIn || self == .denied }
    func detail(at origin: URL) -> String { "no" }
}

struct Endpoint: Equatable { let origin: URL }
struct WorkspacePage { let endpoint: Endpoint; let id: Int }
struct PendingSwitch {
    let page: WorkspacePage
    var previousEndpoint: Endpoint?
    var previousRevision = 0
    var startsLocal = false
}
enum WorkspaceEntry { case add, signIn(URL) }

@MainActor final class Host {
    var pendingSwitch: PendingSwitch?
    var endpoint: Endpoint?
    var loadRevision = 0
    var showConnection = false, choosingWorkspace = false
    var needsSignIn: Set<URL> = []
    var workspaceEntry: WorkspaceEntry?
    var error: String?
    var link = ""

    func endConnectionAttempt(succeeded: Bool = false) { pendingSwitch = nil }
    func chooseAnotherWorkspace() { choosingWorkspace = true }
    func workspaceName(_ origin: URL) -> String { "Studio" }
    func installWorkspace(_ selection: PendingSwitch, staged: Bool) { endpoint = selection.page.endpoint }

    func finish(_ origin: URL, _ issue: WorkspaceProblem?, local: Bool = false) {
        pendingSwitch = PendingSwitch(page: WorkspacePage(endpoint: Endpoint(origin: origin), id: 7), previousEndpoint: endpoint,
                                      startsLocal: local)
        finishPendingSwitch(7, issue: issue)
    }

    /// In place of the type for the app's functions below: the same, with the yes in memory.
    func SystemAudioConsent(origin: URL) -> Consent { Consent(origin: origin, defaults: kept) }

    // THE APP'S OWN FUNCTIONS
}

@main struct Withdraw {
    @MainActor static func main() {
        let studio = Consent(origin: URL(string: "https://studio.example")!, defaults: kept)
        let attic = Consent(origin: URL(string: "https://attic.example")!, defaults: kept)
        let mac = Consent(origin: URL(string: "http://127.0.0.1:8737")!, defaults: kept)
        [studio, attic, mac].forEach { $0.record() }
        let front = SystemAudioWindow(onScreen: true, inFront: true)
        for (issue, kept) in [(WorkspaceProblem.signIn, false), (.denied, false), (.offline, true), (.slow, true)] {
            studio.record()
            Host().finish(studio.origin, issue)
            precondition(studio.allowed == kept, "after \(issue)")
            precondition(studio.step(resume: true, window: front) == (kept ? .capture : .awaitClick), "after \(issue)")
        }
        studio.record()
        Host().finish(studio.origin, nil)
        precondition(studio.allowed, "a switch that works keeps the yes")
        Host().finish(mac.origin, .signIn, local: true)
        precondition(mac.allowed && attic.allowed, "only the workspace that refused loses its yes")
        print("PASS: a refused switch leaves no yes")
    }
}
