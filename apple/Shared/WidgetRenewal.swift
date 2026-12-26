import Foundation

/// The widget "From my Heinzels" renews its own reading credential (hz: `widget-renew`). The page gives one for a day
/// whenever it is open; a widget is there to be looked at without opening the app.
///
/// It is the page's recorded operation (WidgetFencedEnrollment) over another way: this device makes the new secret, keeps
/// it in the keychain, sends its SHA-256 with the credential it holds, and reads with that one until hz said yes. A lost
/// answer sends the same attempt again. hz alone sets the end, and refuses once the app was not opened for long. The
/// app's and the widget's process take turns at each step (ActivityCatalog's lock), and an operation the page began is
/// left to the page.
@MainActor struct WidgetRenewal {
    enum Answer {
        case yes(Data)
        /// hz answered, but not with a yes: an older hz, or one that ended this.
        case no
        case unreachable
    }

    nonisolated static let route = "widget-renew"
    /// Renewed once less than this is left; hz takes it no earlier.
    static let early: TimeInterval = 2 * 86_400
    /// How often hz is asked by when the app must be opened, and how often near that day.
    static let askedAgain: TimeInterval = 24 * 3600, askedNear: TimeInterval = 3600
    static let status = Data(#"{"operation":"status"}"#.utf8)

    let store: WidgetCredentialStore
    let cards: HeinzelCardStore
    let ask: (_ credential: WidgetCredential, _ body: Data) async -> Answer
    var clock: () -> Date = { .now }

    private var url: URL { store.catalogURL }
    private var enrollment: WidgetFencedEnrollment { WidgetFencedEnrollment(store: store, follows: true) }

    /// true when a new credential is in use.
    @discardableResult func renew() async -> Bool {
        guard let known = cards.renewal else { return false }
        if let pending = ActivityCatalog.pendingEnrollment(url: url) {
            guard pending.id == known.began, enrollment.canResume(pending) else { return false }
            return await carryOn(pending, status: nil)
        }
        guard let held = store.capture(now: clock()), held.activation.scope == cards.folder.lastPathComponent else { return false }
        let left = held.credential.expiresAt.timeIntervalSince(clock())
        let near = known.openBy.map { $0.timeIntervalSince(clock()) < HeinzelCardStore.Renewal.told + 86_400 } ?? false
        let since = known.asked.map { abs(clock().timeIntervalSince($0)) } ?? .infinity
        guard left < Self.early || since >= (near ? Self.askedNear : Self.askedAgain) else { return false }
        // Asked first: nothing is begun that hz would refuse, and the other widgets keep reading meanwhile.
        let status: Data
        switch await ask(held.credential, Self.status) {
        case .unreachable: return false
        case .no:
            // Without this renewal there is no day to name either.
            cards.change(known.fingerprint) { ($0.openBy, $0.asked) = (nil, clock()) }
            return false
        case .yes(let data): status = data
        }
        guard let openBy = Self.openBy(status, now: clock()) else { return false }
        cards.change(known.fingerprint) { ($0.openBy, $0.asked) = (openBy, clock()) }
        // Close to that day hz would only set the same end again.
        guard left < Self.early, openBy.timeIntervalSince(held.credential.expiresAt) > 60,
              let begun = enrollment.prepare(expected: held.activation, pairingFingerprint: known.fingerprint) else { return false }
        cards.change(known.fingerprint) { $0.began = begun.id }
        return await carryOn(begun, status: status)
    }

    /// The same attempt until hz answered it; it is never made anew here.
    private func carryOn(_ pending: ActivityCatalog.Enrollment, status: Data?) async -> Bool {
        if let receipt = ActivityCatalog.savedEnrollmentReceipt(url: url, expected: pending) { return finish(receipt, pending) }
        // Once the one before is over, only the new one can ask what became of it.
        guard let held = store.replaced(now: clock())?.credential ?? enrollment.candidate(pending, until: clock().addingTimeInterval(60)) else { return false }
        var known = status
        if known == nil, case .yes(let data) = await ask(held, Self.status) { known = data }
        guard let known, ActivityCatalog.pendingEnrollment(url: url) == pending else { return false }
        switch enrollment.bind(known, reservation: pending) {
        case .conflict, .unavailable: return false
        case .identityMismatch(let cleared): return ended(cleared)
        case .ready(let request):
            switch ActivityCatalog.admitEnrollmentIssue(url: url, expected: pending, request: request) {
            case nil: return false
            case .receipt(let receipt)?: return finish(receipt, pending)
            case .issue(let admitted)?:
                guard case .yes(let receipt) = await ask(held, admitted) else { return false }
                return finish(receipt, pending)
            }
        }
    }

    private func finish(_ receipt: Data, _ pending: ActivityCatalog.Enrollment) -> Bool {
        switch enrollment.complete(receipt, reservation: pending, now: clock(), clock: clock) {
        case .installed(let new):
            guard let known = cards.renewal else { return true }
            cards.change(known.fingerprint) {
                $0.began = nil
                $0.follow(pending.previous.id, by: new.id)
                if let openBy = Self.openBy(receipt, now: clock()) { ($0.openBy, $0.asked) = (openBy, clock()) }
            }
            return true
        case .identityMismatch(let cleared): return ended(cleared)
        case .rejected: return false
        }
    }

    private func ended(_ cleared: ActivityCatalog.ClearResult) -> Bool {
        if cleared.revoked { ActivityWidgetData.didInvalidate(); ActivityWidgetData.reload() }
        return false
    }

    private struct Wire: Decodable { let open_by: String }

    /// The day by which the app must be opened, as hz says it; a day too far away to be meant is none.
    static func openBy(_ data: Data, now: Date) -> Date? {
        guard data.count <= 4096, let wire = try? JSONDecoder().decode(Wire.self, from: data),
              let day = WidgetFencedEnrollment.moment(wire.open_by), day < now.addingTimeInterval(31 * 86_400) else { return nil }
        return day
    }

    /// The renewal this process has under way; several widgets ask at once, and one of them does it.
    private static var running: Task<Bool, Never>?

    static func keepUp() async {
        if let running { _ = await running.value; return }
        guard let store = WidgetCredentialStore.configured(), let cards = HeinzelCardStore.current() else { return }
        let task = Task { await WidgetRenewal(store: store, cards: cards) { await HeinzelCardClient(credential: $0).renew($1) }.renew() }
        running = task
        _ = await task.value
        running = nil
    }
}

extension HeinzelCardStore {
    /// What this device knows of keeping the reading credential up. No secret is in it.
    struct Renewal: Codable, Equatable, Sendable {
        /// From here on the widget asks for the app to be opened.
        static let told: TimeInterval = 3 * 86_400

        /// Names the pairing the page had, as a digest: the page can then take up what the widget began.
        let fingerprint: String
        /// The day by which hz wants the app opened; nil: hz did not say.
        var openBy: Date?
        var asked: Date?
        /// When the open page last gave a new one. It does so each time it is opened: that ends a copy of the one before.
        var issued: Date?
        /// The operation the widget began and that has no answer yet.
        var began: String?
        /// The widgets' sign-ins that followed each other within this pairing: a page finds its own among them, even
        /// one that stayed open over many renewals.
        var line: [String] = []

        mutating func follow(_ before: String, by new: String) {
            line = Array(((line.last == before ? line : [before]) + [new]).suffix(200))
        }
    }

    var renewal: Renewal? { read("renewal") }

    /// The page is open with this pairing. Of another pairing nothing is kept.
    func opened(_ fingerprint: String) {
        locked { if renewal?.fingerprint != fingerprint { try? write(Renewal(fingerprint: fingerprint), "renewal", secret: false) } }
    }

    /// Changes what is known, unless the page has another pairing by now.
    func change(_ fingerprint: String, _ change: (inout Renewal) -> Void) {
        locked {
            guard var known = renewal, known.fingerprint == fingerprint else { return }
            change(&known)
            try? write(known, "renewal", secret: false)
        }
    }

    /// Whether `new` followed `before`: the same pairing, workspace and rights, only a newer secret.
    static func renewed(_ before: ActivityCatalog.Activation, into new: ActivityCatalog.Activation, root: URL?) -> Bool {
        guard before.endpoint == new.endpoint, before.workspaceID == new.workspaceID, before.scope == new.scope,
              let line = HeinzelCardStore(root: root, scope: new.scope)?.renewal?.line, let place = line.firstIndex(of: before.id) else { return false }
        return line.last == new.id && place < line.count - 1
    }

    /// The app and the widget write this from two processes.
    private func locked(_ body: () -> Void) {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = open(folder.appending(path: "renewal.lock").path, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, S_IRUSR | S_IWUSR)
        guard file >= 0 else { return }
        defer { close(file) }
        guard flock(file, LOCK_EX) == 0 else { return }
        defer { flock(file, LOCK_UN) }
        body()
    }
}
