import Foundation
import SQLite3

private final class Received: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [WidgetClearFailure] = []
    private var completion: Notification?
    func finish(_ note: Notification) { lock.withLock { completion = note } }
    func resolved(_ failure: WidgetClearFailure) -> Bool {
        lock.withLock { completion.map(failure.resolved(by:)) == true }
    }
    func add(_ note: Notification) {
        lock.withLock { items.append(note.object as! WidgetClearFailure) }
    }
    func take() -> [WidgetClearFailure] { lock.withLock { defer { items = [] }; return items } }
    func one() -> WidgetClearFailure {
        let failures = take()
        precondition(failures.count == 1)
        return failures[0]
    }
}

@main struct WidgetClearProbe {
    static func checkWorkspaceHints() {
        let suite = "widget-test-" + UUID().uuidString
        let storage = UserDefaults(suiteName: suite)!
        defer { storage.removePersistentDomain(forName: suite) }
        let first = ActivityCatalog.Activation(id: "first", endpoint: "https://desk.invalid",
                                               workspaceID: "one", credentialGeneration: "one")
        let second = ActivityCatalog.Activation(id: "second", endpoint: "https://laptop.invalid",
                                                workspaceID: "two", credentialGeneration: "two")
        let name = "Desk"
        let names = [first.endpoint: name, second.endpoint: "Laptop"]
        for active in [first, second] {
            ActivityWidgetData.updateWorkspaceNames(names, activation: active, storage: storage)
        }
        let scope = first.scope!
        let choice = scope + "/card"
        precondition(ActivityWidgetData.otherWorkspace(choice, current: scope) == nil)
        precondition(ActivityWidgetData.otherWorkspace(choice, current: nil) == nil)
        precondition(ActivityWidgetData.otherWorkspace("place/1", current: second.scope) == nil)
        precondition(ActivityWidgetData.otherWorkspace("bad/id", current: second.scope) == nil)
        precondition(ActivityWidgetData.otherWorkspace(choice, current: second.scope) == scope)
        precondition(ActivityWidgetData.workspaceName(for: scope, storage: storage) == name)
        precondition(NativeRoute(url: NativeRoute.workspaces.url) == .workspaces)
        precondition(NativeRoute(url: URL(string: "heinzel://app/workspaces?switch=desk")!) == nil)
        // Forgetting a Mac removes its caption. It must never be reassigned to the other Mac.
        ActivityWidgetData.updateWorkspaceNames([second.endpoint: "Laptop"], activation: second, storage: storage)
        precondition(ActivityWidgetData.workspaceName(for: scope, storage: storage) == nil)
        precondition(ActivityWidgetData.workspaceName(for: second.scope!, storage: storage) == "Laptop")
    }

    @MainActor static func main() {
        checkWorkspaceHints()
        let received = Received()
        let observer = NotificationCenter.default.addObserver(forName: ActivityWidgetData.clearFailed, object: nil,
                                                              queue: nil) { received.add($0) }
        let completed = NotificationCenter.default.addObserver(forName: ActivityWidgetData.clearFinished, object: nil,
                                                               queue: nil) { received.finish($0) }
        defer {
            NotificationCenter.default.removeObserver(observer)
            NotificationCenter.default.removeObserver(completed)
        }

        // Without a container there is no safe target for a destructive retry.
        precondition(ActivityWidgetData.sharedCatalogURL() == nil)
        precondition(!ActivityWidgetData.clear())
        let missing = received.one()
        precondition(missing.message.contains("can’t reach widget storage") && !missing.blocked)
        precondition(!missing.automatic && missing.target == nil)
        let token = Data("fictional".utf8)
        precondition(!ActivityWidgetData.clear(expectedToken: token))
        let scoped = received.one()
        precondition(!scoped.automatic && scoped.target == .writer(token))
        ActivityWidgetData.reportClearFailure("an earlier widget sign-in on this device could not be deleted")
        let unbound = received.one()
        precondition(!unbound.automatic && unbound.target == nil && !unbound.blocked)

        let url = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent("catalog.sqlite")
        let endpoint = "https://example.test"
        let first = ActivityCatalog.activate(url: url, endpoint: endpoint)!
        let catalog = ActivityCatalog(url: url)!
        var lock: OpaquePointer?
        precondition(sqlite3_open(url.path, &lock) == SQLITE_OK)
        defer { sqlite3_close(lock) }
        func hold() { precondition(sqlite3_exec(lock, "BEGIN EXCLUSIVE", nil, nil, nil) == SQLITE_OK) }
        func release() { precondition(sqlite3_exec(lock, "ROLLBACK", nil, nil, nil) == SQLITE_OK) }

        // A busy catalog may recover on the credential pass. No earlier warning may escape.
        hold()
        precondition(ActivityWidgetData.clear(at: url, invalidate: {}) { path, expected in
            precondition(expected == first)
            release()
            return ActivityCatalog.invalidate(url: path, expected: expected) { true }
        })
        precondition(received.take().isEmpty && catalog.snapshot() == nil && received.resolved(missing))

        // A real deletion failure survives relaunch as a blocked activation. The single delayed
        // retry can fail again, but the next step must be a nonblocking, scoped manual retry.
        let old = ActivityCatalog.activate(url: url, endpoint: endpoint)!
        precondition(!ActivityWidgetData.clear(at: url, invalidate: {}) { path, expected in
            ActivityCatalog.invalidate(url: path, expected: expected) { false }
        })
        let delayed = received.one()
        precondition(delayed.blocked && delayed.automatic && delayed.message.contains("until they refresh"))
        precondition(ActivityCatalog.pendingCleanup(url: url) == old && ActivityCatalog.activation(url: url) == nil)
        guard case .authority(let authority) = delayed.target else { fatalError() }
        precondition(!ActivityWidgetData.clear(retryAuthority: authority, at: url,
            invalidate: { fatalError("Retry cleared shared cards") }) { path, expected in
                ActivityCatalog.invalidate(url: path, expected: expected) { false }
            })
        let manual = received.one()
        precondition(manual.blocked && !manual.automatic && manual.message.contains("couldn’t be deleted"))
        guard case .authority(let second) = manual.target else { fatalError() }
        ActivityWidgetData.finished(.activation(first))
        precondition(!received.resolved(manual))

        // Reopening, finishing and reopening again must preserve revocation. A successful retry is quiet.
        precondition(ActivityWidgetData.clear(retryAuthority: second, at: url,
            invalidate: { fatalError("Retry cleared shared cards") }) { path, expected in
                precondition(expected == old)
                return ActivityCatalog.invalidate(url: path, expected: expected) { true }
            })
        precondition(received.take().isEmpty && ActivityCatalog.activation(url: url) == nil)
        precondition(received.resolved(manual) && !received.resolved(scoped))

        // Retry even at the same endpoint cannot clear its replacement or any new sign-in.
        let replacement = ActivityCatalog.activate(url: url, endpoint: endpoint)!
        let writer = ActivityCatalog.refreshToken(url: url)!
        for captured in [authority, second] {
            precondition(!ActivityWidgetData.clear(retryAuthority: captured, at: url,
                invalidate: { fatalError("Stale retry cleared cards") }) { _, _ in fatalError("Stale retry deleted sign-in") })
            precondition(ActivityCatalog.activation(url: url) == replacement)
        }
        precondition(received.take().isEmpty)

        // SQLite unavailable while checking a scoped token: unknown revocation, never a global retry.
        hold()
        precondition(!ActivityWidgetData.clear(expectedToken: writer, at: url, invalidate: { fatalError() }))
        release()
        let unknown = received.one()
        precondition(!unknown.blocked && !unknown.automatic && unknown.target == .writer(writer))
        precondition(unknown.message.contains("couldn’t confirm"))
        let other = ActivityCatalog.activate(url: url, endpoint: "https://other.test")!
        precondition(!ActivityWidgetData.clear(expectedToken: writer, at: url, invalidate: { fatalError() }))
        precondition(ActivityCatalog.activation(url: url) == other && received.take().isEmpty)

        print("PASS: only the unscoped clear is retried silently; scoped and missing-container failures say why")
    }
}
