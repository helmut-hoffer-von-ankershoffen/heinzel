import CryptoKit
import Foundation

// The widget's own renewal against an hz made here, on made-up names; nothing leaves this process.
private let endpoint = "https://example.test"
private let workspaceID = String(repeating: "a", count: 64)
private let fingerprint = String(repeating: "f", count: 64)
private let day: TimeInterval = 86_400

private final class FakeKeychain: WidgetCredentialKeychain {
    var data: Data?
    var pending: [String: Data] = [:]
    /// Called as the new one is written: whether the old one is still there.
    var writing: (() -> Void)?
    func preflight() -> Bool { true }
    func read() -> Data? { data }
    func readStatus() -> WidgetKeychainRead { data.map(WidgetKeychainRead.data) ?? .missing }
    func write(_ data: Data) -> Bool { writing?(); self.data = data; return true }
    func delete() -> Bool { data = nil; return true }
    func readPending(_ attempt: String) -> Data? { pending[attempt] }
    func readPendingStatus(_ attempt: String) -> WidgetKeychainRead { pending[attempt].map(WidgetKeychainRead.data) ?? .missing }
    func createPending(_ data: Data, attempt: String) -> Bool { guard pending[attempt] == nil else { return false }; pending[attempt] = data; return true }
    func updatePending(_ data: Data, attempt: String) -> Bool { guard pending[attempt] != nil else { return false }; pending[attempt] = data; return true }
    func deletePending(_ attempt: String) -> Bool { pending[attempt] = nil; return true }
}

private func digest(_ token: String) -> String { SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined() }
private func hex(_ count: Int = 32) -> String { String((0..<count).map { _ in "0123456789abcdef".randomElement()! }) }
private func wire(_ date: Date) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime]
    // As Python writes it.
    return formatter.string(from: date).replacingOccurrences(of: "Z", with: ".250000+00:00")
}

/// What `Devices.widget_renew` does, as far as a device can see it.
private final class FakeHz {
    struct Key { let sha: String; let ends: Date }
    let epoch = hex()
    var revision = hex(), now: Date, opened: Date
    var key: Key?, replaced: Key?, receipt: (attempt: String, sha: String, before: String)?
    var lost = 0, offline = false, unknown = false
    var asked: [String] = []
    /// Called while the device waits for an answer.
    var during: (() -> Void)?

    init(now: Date) { (self.now, opened) = (now, now) }

    func byPage(_ token: String) {
        (key, replaced, revision, opened) = (Key(sha: digest(token), ends: now + day), nil, hex(), now)
        receipt = (hex(), digest(token), "")
    }

    func reads(_ token: String) -> Bool {
        let sha = digest(token)
        if let key, key.sha == sha, now < key.ends { replaced = nil; return true }
        if let replaced, replaced.sha == sha, now < replaced.ends { return true }
        return false
    }

    func answer(_ credential: WidgetCredential, _ body: Data) -> WidgetRenewal.Answer {
        let said = try! JSONSerialization.jsonObject(with: body) as! [String: String]
        asked.append(said["operation"]!)
        if offline { return .unreachable }
        guard !unknown, credential.workspaceID == workspaceID, reads(credential.token), now < opened + 14 * day else { return .no }
        let openBy = wire(opened + 14 * day)
        if said["operation"] == "status" {
            return .yes(try! JSONSerialization.data(withJSONObject: ["epoch": epoch, "revision": revision, "workspace_id": workspaceID, "last_attempt": receipt!.attempt, "open_by": openBy]))
        }
        precondition(said["epoch"] == epoch && !String(decoding: body, as: UTF8.self).contains("hzw_"), "no secret is ever sent in it")
        if let receipt, receipt.attempt == said["attempt"] {
            guard receipt.sha == said["commitment"], receipt.before == said["revision"] else { return .no }
        } else {
            guard said["revision"] == revision, digest(credential.token) == key!.sha, key!.ends.timeIntervalSince(now) <= 2 * day else { return .no }
            receipt = (said["attempt"]!, said["commitment"]!, revision)
            (replaced, key, revision) = (key, Key(sha: said["commitment"]!, ends: min(now + 3 * day, opened + 14 * day)), hex())
        }
        during?()
        if lost > 0 { lost -= 1; return .unreachable }
        return .yes(try! JSONSerialization.data(withJSONObject: ["epoch": epoch, "revision": revision, "workspace_id": workspaceID, "attempt": receipt!.attempt,
                                                                 "operation": "issue", "expires_at": wire(key!.ends), "open_by": openBy]))
    }
}

/// One phone: its shared folder and keychain, an hz, and a clock of its own.
@MainActor private final class Phone {
    let folder = FileManager.default.temporaryDirectory.appending(path: "widget-renewal-" + UUID().uuidString)
    let keychain = FakeKeychain(), hz: FakeHz
    var now: Date { didSet { hz.now = now + skew } }
    /// How far hz's clock is ahead of this one.
    var skew: TimeInterval = 0 { didSet { hz.now = now + skew } }
    var url: URL { folder.appending(path: "catalog.sqlite") }
    var store: WidgetCredentialStore { WidgetCredentialStore(catalogURL: url, keychain: keychain) }
    var cards: HeinzelCardStore { HeinzelCardStore(root: folder.appending(path: "cards"), scope: scope)! }
    private(set) var scope = ""

    init() {
        now = Date(timeIntervalSince1970: 1_800_000_000)
        hz = FakeHz(now: now)
        try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        _ = ActivityCatalog(url: url)!
        open()
        cards.opened(fingerprint)
    }

    deinit { try? FileManager.default.removeItem(at: folder) }

    /// The page is open and gives a new credential for a day.
    func open() {
        let token = "hzw_" + hex(43)
        hz.byPage(token)
        let before = ActivityCatalog.activation(url: url) ?? ActivityCatalog.activate(url: url, endpoint: endpoint)!
        let new = WidgetCredential(endpoint: endpoint, workspaceID: workspaceID, generation: UUID().uuidString, token: token, expiresAt: now + day)
        let installed = ActivityCatalog.installCredential(url: url, expected: before, workspaceID: workspaceID, generation: new.generation,
                                                          install: { self.keychain.write(try! JSONEncoder().encode(new)) })!
        scope = installed.scope!
    }

    var credential: WidgetCredential? { store.capture(now: now)?.credential }
    /// What a widget would ask with: the one in use, or while a renewal has no answer the one before.
    var held: WidgetCredential? { credential ?? store.replaced(now: now)?.credential }
    var active: ActivityCatalog.Activation? { ActivityCatalog.activation(url: url) }

    func renewal() -> WidgetRenewal {
        WidgetRenewal(store: store, cards: cards, ask: { credential, body in
            await Task.yield()
            return self.hz.answer(credential, body)
        }, clock: { self.now })
    }

    @discardableResult func renew() async -> Bool { await renewal().renew() }
}

@main @MainActor struct WidgetRenewalTests {
    static func main() async {
        await itRenews()
        await itEnds()
        await answersGetLost()
        await somethingHappensMeanwhile()
        await clocksAreWrong()
        await others()
        lines()
        print("PASS: the widget keeps its reading credential up, and no longer than hz says")
    }

    static func itRenews() async {
        let phone = Phone(), first = phone.credential!, before = phone.active!
        phone.keychain.writing = { precondition(phone.keychain.data != nil, "the new one is written over the old one, never after a gap") }
        let renewed = await phone.renew(), second = phone.credential!
        precondition(renewed && second.token != first.token && abs(second.expiresAt.timeIntervalSince(phone.now) - 3 * day) < 1)
        precondition(phone.hz.reads(second.token) && !phone.hz.reads(first.token))
        precondition(phone.keychain.pending.isEmpty && phone.cards.renewal?.began == nil)
        precondition(phone.active!.scope == before.scope, "the kept cards stay where they are")
        precondition(HeinzelCardStore.renewed(before, into: phone.active!, root: phone.folder.appending(path: "cards")), "an open page goes on")
        // Then nothing until less than two days are left.
        let asked = phone.hz.asked.count
        phone.now += 0.9 * day
        let early = await phone.renew()
        precondition(!early && phone.hz.asked.count == asked)
        phone.now += 0.2 * day
        let later = await phone.renew()
        precondition(later)
        precondition(HeinzelCardStore.renewed(before, into: phone.active!, root: phone.folder.appending(path: "cards")), "also over two renewals")
        let text = try! String(contentsOf: phone.cards.folder.appending(path: "renewal.json"), encoding: .utf8)
        precondition(!text.contains("hzw_") && !text.contains(phone.credential!.token))
    }

    /// Nobody opens the app: the last one ends with the fourteenth day, and that day is known days before.
    static func itEnds() async {
        let phone = Phone(), start = phone.now
        while phone.now < start + 13.9 * day {
            await phone.renew()
            precondition(phone.credential != nil, "reads on day \(phone.now.timeIntervalSince(start) / day)")
            phone.now += 6 * 3600
        }
        precondition(abs(phone.credential!.expiresAt.timeIntervalSince(start) - 14 * day) < 1)
        precondition(abs(phone.cards.renewal!.openBy!.timeIntervalSince(start) - 14 * day) < 1)
        phone.now = start + 14.1 * day
        let over = await phone.renew()
        precondition(!over && phone.credential == nil && phone.active != nil, "over, but the kept cards still have their place")
        phone.open()
        let again = await phone.renew()
        precondition(again && phone.cards.renewal!.openBy! > phone.now + 13 * day, "opening it once is enough")
    }

    static func answersGetLost() async {
        let phone = Phone(), first = phone.credential!
        phone.hz.lost = 1
        let lost = await phone.renew()
        precondition(!lost && phone.credential == nil && phone.held == first && phone.hz.reads(first.token), "the old one still works")
        let sent = phone.hz.receipt!.attempt
        phone.now += 1800
        let found = await phone.renew()
        precondition(found && phone.hz.receipt!.attempt == sent && phone.hz.reads(phone.credential!.token), "the same attempt, one credential")
        // Lost for so long that the old one is over: the new one asks for itself.
        let slow = Phone()
        slow.hz.lost = 1
        await slow.renew()
        slow.now += 1.5 * day
        precondition(slow.held == nil)
        let late = await slow.renew()
        precondition(late && slow.hz.reads(slow.credential!.token))
        // No network at all: nothing is begun.
        let alone = Phone()
        alone.hz.offline = true
        let none = await alone.renew()
        precondition(!none && alone.credential != nil && alone.keychain.pending.isEmpty)
        // An hz without this renewal: once a day it is asked, and nothing else changes.
        let old = Phone()
        old.hz.unknown = true
        let no = await old.renew()
        precondition(!no && old.credential != nil && old.cards.renewal?.openBy == nil && old.keychain.pending.isEmpty)
    }

    static func somethingHappensMeanwhile() async {
        // Signed out while hz answers: the answer is thrown away.
        let left = Phone()
        left.hz.during = { precondition(left.store.clearCurrent().revoked) }
        let gone = await left.renew()
        precondition(!gone && left.credential == nil && left.keychain.data == nil, "nothing comes back after signing out")
        // Another workspace was opened while hz answers.
        let moved = Phone()
        moved.hz.during = { _ = moved.store.clearCurrent(); _ = ActivityCatalog.activate(url: moved.url, endpoint: "https://other.test") }
        let other = await moved.renew()
        precondition(!other && moved.active?.endpoint != endpoint && moved.credential == nil)
        // The page took it back while the widget waited: hz refuses, nothing new is begun.
        let revoked = Phone()
        await revoked.renew()
        revoked.now += 1.5 * day
        revoked.hz.key = nil
        let refused = await revoked.renew()
        precondition(!refused && revoked.keychain.pending.isEmpty)
        // The app and a widget at the same moment: one new credential, and both go on with it.
        let both = Phone(), one = both.renewal(), two = both.renewal()
        async let app = one.renew()
        async let widget = two.renew()
        let done = await [app, widget]
        precondition(done.contains(true) && both.hz.reads(both.credential!.token) && both.keychain.pending.isEmpty, "\(done)")
        // No lock is held while hz is asked: another process could work.
        let free = Phone()
        free.hz.during = {
            for lock in [free.url.appendingPathExtension("lock"), free.cards.folder.appending(path: "renewal.lock")] {
                let file = open(lock.path, O_RDWR)
                precondition(file < 0 || flock(file, LOCK_EX | LOCK_NB) == 0, lock.lastPathComponent)
                if file >= 0 { close(file) }
            }
        }
        let worked = await free.renew()
        precondition(worked)
    }

    static func clocksAreWrong() async {
        for skew in [-20 * 3600, 20 * 3600] as [TimeInterval] {
            let phone = Phone()
            phone.skew = skew
            phone.hz.byPage(phone.credential!.token)
            _ = await phone.renew()
            precondition(phone.held.map { phone.hz.reads($0.token) } == true, "hz is \(skew / 3600) hours ahead")
            phone.skew = 0
            _ = await phone.renew()
            precondition(phone.hz.reads(phone.held!.token))
        }
        // So wrong that the answer cannot be true: it is not taken, and once the clock is right the same attempt goes on.
        let phone = Phone()
        phone.skew = 5 * day
        phone.hz.byPage(phone.credential!.token)
        let wrong = await phone.renew()
        precondition(!wrong && phone.credential == nil && phone.held != nil)
        phone.now += 5 * day
        phone.skew = 0
        let right = await phone.renew()
        precondition(right && phone.hz.reads(phone.credential!.token))
    }

    static func others() async {
        // An operation the page began is the page's.
        let page = Phone()
        precondition(WidgetFencedEnrollment(store: page.store).prepare(expected: page.active!, pairingFingerprint: fingerprint) != nil)
        let left = await page.renew()
        precondition(!left && page.hz.asked.isEmpty && page.held != nil)
        // The app was never opened since it can do this: the pairing is not known, so nothing is begun.
        let unknown = Phone()
        try! FileManager.default.removeItem(at: unknown.cards.folder)
        let none = await unknown.renew()
        precondition(!none && unknown.hz.asked.isEmpty)
        // Another pairing: nothing known of the one before stays, and a late answer of it changes nothing.
        let paired = Phone()
        await paired.renew()
        paired.cards.opened(String(repeating: "e", count: 64))
        precondition(paired.cards.renewal == .init(fingerprint: String(repeating: "e", count: 64)))
        paired.cards.change(fingerprint) { $0.openBy = .now }
        precondition(paired.cards.renewal?.openBy == nil)
    }

    static func lines() {
        func active(_ id: String, _ workspace: String = workspaceID) -> ActivityCatalog.Activation {
            ActivityCatalog.Activation(id: id, endpoint: endpoint, workspaceID: workspace, credentialGeneration: UUID().uuidString)
        }
        let phone = Phone(), root = phone.folder.appending(path: "cards")
        phone.cards.change(fingerprint) { $0.follow("a", by: "b"); $0.follow("b", by: "c") }
        precondition(HeinzelCardStore.renewed(active("a"), into: active("c"), root: root) && !HeinzelCardStore.renewed(active("c"), into: active("a"), root: root))
        precondition(!HeinzelCardStore.renewed(active("x"), into: active("c"), root: root) && !HeinzelCardStore.renewed(active("a"), into: active("b"), root: root))
        precondition(!HeinzelCardStore.renewed(active("a", String(repeating: "d", count: 64)), into: active("c"), root: root))
        phone.cards.change(fingerprint) { $0.follow("y", by: "z") }
        precondition(!HeinzelCardStore.renewed(active("a"), into: active("z"), root: root), "a new line knows nothing of the one before")
        let now = Date.now
        func said(_ day: String) -> Date? { WidgetRenewal.openBy(Data(#"{"open_by":"\#(day)"}"#.utf8), now: now) }
        precondition(said(wire(now)) != nil && said("2999-01-01T00:00:00+00:00") == nil && said("soon") == nil && said("2026-12-26T10:00:00+05:00") == nil)
    }
}
