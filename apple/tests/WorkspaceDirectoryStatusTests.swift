import Foundation
import WebKit

/// A prober whose answers the test flips: reachable, then the host goes away, then it comes back.
private final class FakeProber: @unchecked Sendable {
    private let lock = NSLock()
    private var reachable = true
    private(set) var calls = 0

    func set(_ value: Bool) { lock.withLock { reachable = value } }

    func probe(_ origin: URL) async -> WorkspaceHostProbe {
        lock.withLock {
            calls += 1
            return reachable ? WorkspaceHostProbe(.online, nil) : WorkspaceHostProbe(.offline, .unavailable)
        }
    }
}

/// A test clock the slow fake hosts move forward, as their real timeouts would.
private final class TestClock: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Date
    init(_ start: Date) { value = start }
    var now: Date { lock.withLock { value } }
    func advance(_ seconds: TimeInterval) { lock.withLock { value += seconds } }
}

@main struct WorkspaceDirectoryStatusTests {
    static func row(_ name: String, _ host: String) -> RecentWorkspace {
        RecentWorkspace(address: "https://\(host).example", hostName: name, lastUsed: .now, source: .iCloud)
    }

    static func verifyOrder() {
        let rows = [row("Wren", "w1"), row("Alder", "a"), row("Wren", "w0"), row("Birch 10", "b10"), row("birch 2", "b2")]
        let expected = ["https://a.example", "https://b2.example", "https://b10.example", "https://w0.example", "https://w1.example"]
        for _ in 0..<20 {
            let order = WorkspaceDirectoryOrder.sorted(rows.shuffled()).map(\.address)
            precondition(order == expected, "Unstable or unsorted order: \(order)")
        }
        print("PASS: the directory sorts by name, locale-aware and stable, ties by address")
    }

    @MainActor static func verifyLiveReachability() async {
        let origin = URL(string: "https://wren.example")!
        let prober = FakeProber()
        var ledger = WorkspaceReachabilityLedger()
        var clock = Date(timeIntervalSince1970: 1_000_000)
        precondition(WorkspaceRowStatus.text(network: true, fresh: ledger.fresh(origin, now: clock),
                                             needsSignIn: false) == "Checking…")
        func round() async {
            ledger.begin([origin])
            precondition(ledger.probing.contains(origin))
            precondition(WorkspaceRowStatus.text(network: true, fresh: nil, needsSignIn: false) == "Checking…")
            await WorkspaceReachabilityLedger.probeAll([origin], now: { clock }, prober: { await prober.probe($0) },
                                                      isCurrent: { true }) { origin, probe, at in
                ledger.record(probe, for: origin, at: at)
            }
        }
        func status() -> String {
            WorkspaceRowStatus.text(network: true, fresh: ledger.fresh(origin, now: clock),
                                    needsSignIn: false)
        }
        await round()
        precondition(status() == "Online" && ledger.isReachable(origin, now: clock))
        ledger.recordVersion("0.9.57", for: origin, at: clock)
        precondition(ledger.liveVersion(origin, now: clock) == "0.9.57")
        // A past success alone never stays Online.
        clock += WorkspaceReachabilityLedger.freshness + 1
        precondition(status() == "Checking…", "Stale success: \(status())")
        precondition(!ledger.isReachable(origin, now: clock) && ledger.liveVersion(origin, now: clock) == nil)
        await round()
        precondition(status() == "Online")
        prober.set(false)
        clock += WorkspaceReachabilityLedger.interval
        await round()
        precondition(status() == "Not reachable", "After the host went away: \(status())")
        precondition(ledger.liveVersion(origin, now: clock) == nil, "A live version must not outlive reachability")
        prober.set(true)
        clock += WorkspaceReachabilityLedger.interval
        await round()
        precondition(status() == "Online" && prober.calls == 4)
        print("PASS: Online comes only from a fresh live probe and turns Not reachable when the host goes away")
    }

    /// A refresh never empties the list, changes a row's identity or blanks its words while probes are in flight.
    static func verifyRefreshKeepsRows() {
        let rows = ["https://attic.example", "https://lab.example", "https://wren.example"].map {
            RecentWorkspace(address: $0, hostName: "Studio", lastUsed: .distantPast, source: .iCloud)
        }
        let origins = rows.map { URL(string: $0.address)! }
        var ledger = WorkspaceReachabilityLedger()
        var cloud = WorkspaceCloudDirectory(rows)
        var clock = Date(timeIntervalSince1970: 1_000_000)
        var network = WorkspaceNetworkPath()
        var revisions = 0
        let online = WorkspaceHostProbe(.online, nil, address: "192.0.2.7")
        let offline = WorkspaceHostProbe(.offline, .unavailable)
        let recorded = ["https://attic.example": WorkspaceVersionObservation(version: "0.9.60", observedAt: clock)]
        func pathUpdate(_ available: Bool?, _ interfaces: [String] = ["en0"]) {
            let change = network.observe(available: available, interfaces: interfaces)
            if change.forgetResults { ledger.reset() }
            if change.probeAgain { revisions += 1 }
        }
        func list(_ available: Bool? = true) -> [WorkspaceDirectoryEntry] {
            WorkspaceDirectoryEntry.list(cloud.workspaces, ledger: ledger, network: available, recorded: recorded,
                                         now: clock, needsSignIn: { _, _ in false }, session: { _ in nil })
        }
        pathUpdate(true)
        ledger.begin(origins)
        for (origin, probe) in zip(origins, [online, online, offline]) {
            ledger.record(probe, for: origin, at: clock)
        }
        for origin in origins.prefix(2) { ledger.recordVersion("0.9.67", for: origin, at: clock) }
        let baseline = list()
        precondition(baseline.map(\.state) == [.online, .online, .notReachable], "\(baseline.map(\.state))")
        precondition(baseline.map(\.version) == ["0.9.67", "0.9.67", nil] && baseline[0].versionNote == nil)
        func unchanged(_ step: String) {
            precondition(list() == baseline, "\(step): \(list().map { "\($0.id) \($0.state) \($0.version ?? "-")" })")
        }
        pathUpdate(true)
        precondition(revisions == 1, "A repeated path report is no change")
        unchanged("repeated path report")
        pathUpdate(true, ["en0", "utun3"])
        precondition(revisions == 2, "A new interface probes again")
        unchanged("new interface")
        // The next round starts late: every result is older than 30 s until its own successor lands.
        clock += WorkspaceReachabilityLedger.freshness + 8
        ledger.begin(origins)
        unchanged("round started")
        for (origin, probe) in zip(origins, [online, online, offline]) {
            ledger.record(probe, for: origin, at: clock)
            if probe.reachability == .online {
                precondition(ledger.needsVersionRead(origin, now: clock))
                ledger.recordVersion("0.9.67", for: origin, at: clock)
            }
            unchanged("recorded \(origin)")
            clock += 5
        }
        cloud.update(nil)
        unchanged("unreadable Keychain")
        cloud.update(rows)
        unchanged("same Keychain read")
        // Real changes still show.
        precondition(!WorkspaceReachabilityLedger().freshResults(now: clock).keys.contains(origins[0]))
        clock += WorkspaceReachabilityLedger.freshness + 1
        precondition(list().allSatisfy { $0.state == .checking }, "Without a probe in flight a result expires")
        ledger.begin(origins)
        clock += WorkspaceReachabilityLedger.heldWhileProbing
        precondition(list().allSatisfy { $0.state == .checking }, "A probe that never answers holds nothing forever")
        pathUpdate(false, [])
        precondition(ledger.entries.isEmpty && list(false).allSatisfy { $0.state == .noNetwork })
        cloud.update(Array(rows.dropFirst()))
        precondition(list().map(\.id) == Array(rows.dropFirst()).map(\.address), "Only the removed row leaves")
        print("PASS: a refresh updates rows in place and never empties or blanks the list")
    }

    static func verifyRowStatus() {
        func state(_ probe: WorkspaceHostProbe?, network: Bool? = true, signIn: Bool = false) -> WorkspaceRowState {
            WorkspaceRowStatus.state(network: network, fresh: probe, needsSignIn: signIn)
        }
        precondition(state(nil) == .checking && state(nil, network: nil) == .checking)
        precondition(state(nil, network: false) == .noNetwork)
        precondition(WorkspaceRowStatus.text(network: false, fresh: nil, needsSignIn: false) == "No network")
        precondition(state(WorkspaceHostProbe(.online, nil)) == .online)
        precondition(state(WorkspaceHostProbe(.online, nil), signIn: true) == .onlineSignIn)
        precondition(state(WorkspaceHostProbe(.offline, .unavailable)) == .notReachable)
        precondition(state(WorkspaceHostProbe(.offline, .slow)) == .notReachable)
        precondition(state(WorkspaceHostProbe(.unknown, nil)) == .notReachable)
        // A host that answered says what it answered, never "Not reachable · ...".
        for (issue, expected) in [(WorkspaceProblem.serviceUnavailable, WorkspaceRowState.serviceUnavailable),
                                  (.denied, .accessDenied), (.signIn, .onlineSignIn), (.wrongAddress, .checkAddress),
                                  (.insecure, .certificateProblem), (.offline, .noNetwork)] {
            let actual = state(WorkspaceHostProbe(.online, issue))
            precondition(actual == expected, "\(issue): \(actual)")
            precondition(!actual.text.contains("Not reachable"))
        }
        precondition(WorkspaceRowStatus.text(network: true, fresh: WorkspaceHostProbe(.online, .denied),
                                             needsSignIn: false) == "Access denied")
        print("PASS: the row status shows live reachability and the problem, never Current")
    }

    /// The workspace you are in: its session decides the row; a blocked session is an ordinary row again.
    static func verifySelectedRow() {
        func selected(_ recovery: WorkspaceRemoteRecovery?, failure: WorkspaceProblem? = nil, confirmed: Bool = true,
                      network: Bool? = true) -> WorkspaceRowState {
            WorkspaceRowStatus.selected(recovery: recovery, loadFailure: failure, confirmed: confirmed, network: network)
        }
        precondition(selected(nil) == .connected)
        precondition(selected(nil, confirmed: false) == .connecting)
        var lost = WorkspaceRemoteRecovery(issue: .unavailable)
        precondition(selected(lost) == .reconnecting && selected(lost, network: false) == .waitingForNetwork)
        precondition(selected(WorkspaceRemoteRecovery(issue: .serviceUnavailable)) == .reconnecting)
        lost.togglePause()
        precondition(selected(lost) == .paused && selected(lost, network: false) == .paused)
        precondition(selected(nil, failure: .unavailable, confirmed: false) == .reconnecting)
        precondition(selected(nil, failure: .offline, confirmed: false, network: false) == .waitingForNetwork)
        for (issue, expected) in [(WorkspaceProblem.signIn, WorkspaceRowState.onlineSignIn), (.denied, .accessDenied),
                                  (.wrongAddress, .checkAddress), (.insecure, .certificateProblem)] {
            precondition(issue.blocksSession && !issue.canReconnectAutomatically)
            // Even with a stale confirmation: no checkmark, no tint, no disconnect; Remove like any other row.
            for state in [selected(WorkspaceRemoteRecovery(issue: issue)), selected(nil, failure: issue),
                          selected(nil, failure: issue, confirmed: false)] {
                precondition(state == expected && !state.isCurrent, "\(issue): \(state)")
                precondition(state.action(removable: true) == .remove)
            }
            // The recovery label uses the row's words.
            precondition(WorkspaceRemoteRecovery(issue: issue).label(network: true) == expected.text)
        }
        for issue in [WorkspaceProblem.offline, .unavailable, .serviceUnavailable, .slow] {
            precondition(!issue.blocksSession)
        }
        var recovery = WorkspaceRemoteRecovery(issue: .serviceUnavailable)
        precondition(recovery.label(network: true) == WorkspaceRowState.reconnecting.text)
        precondition(recovery.label(network: false) == WorkspaceRowState.waitingForNetwork.text)
        recovery.togglePause()
        precondition(recovery.label(network: true) == WorkspaceRowState.paused.text)
        print("PASS: a blocked session loses its checkmark and tint and can be removed; recovery uses the row's words")
    }

    /// Pause, then resume, after a first load that failed: the workspace loads again instead of staying
    /// "Reconnecting…" with no verified page to watch. A confirmed session resumes its recovery in place.
    static func verifyPauseAfterFailedFirstLoad() {
        var recovery: WorkspaceRemoteRecovery?
        var loadFailure: WorkspaceProblem? = .unavailable
        var reloads = 0
        func row() -> WorkspaceRowState {
            WorkspaceRowStatus.selected(recovery: recovery, loadFailure: loadFailure, confirmed: false, network: true)
        }
        func tap() {
            switch WorkspaceRecoveryToggle.step(recovery: recovery, loadFailure: loadFailure, confirmed: false) {
            case .startPaused:
                recovery = WorkspaceRemoteRecovery(issue: loadFailure!)
                recovery?.togglePause()
            case .pause, .resume: recovery?.togglePause()
            case .reload:
                recovery = nil
                loadFailure = nil
                reloads += 1
            case .none: preconditionFailure("The pause button did nothing")
            }
        }
        precondition(row() == .reconnecting && row().action(removable: true) == .pause)
        tap()
        precondition(row() == .paused && row().action(removable: true) == .resume, "\(row())")
        tap()
        precondition(reloads == 1 && recovery == nil && row() == .connecting, "Resume left \(row())")
        // A confirmed session that lost its host resumes its recovery in place.
        var lost = WorkspaceRemoteRecovery(issue: .unavailable)
        precondition(WorkspaceRecoveryToggle.step(recovery: lost, loadFailure: nil, confirmed: true) == .pause)
        lost.togglePause()
        precondition(WorkspaceRecoveryToggle.step(recovery: lost, loadFailure: nil, confirmed: true) == .resume)
        precondition(WorkspaceRecoveryToggle.step(recovery: lost, loadFailure: nil, confirmed: false) == .reload)
        precondition(WorkspaceRecoveryToggle.step(recovery: nil, loadFailure: .signIn, confirmed: false) == .none)
        precondition(WorkspaceRecoveryToggle.step(recovery: nil, loadFailure: nil, confirmed: true) == .none)
        print("PASS: pause and resume after a failed first load loads the workspace again")
    }

    static func verifyImmediateReadd() {
        let origin = URL(string: "https://air.example")!
        let sibling = URL(string: "https://mini.example")!
        let now = Date(timeIntervalSince1970: 1_000_000)
        var ledger = WorkspaceReachabilityLedger()
        for host in [origin, sibling] {
            ledger.record(WorkspaceHostProbe(.online, nil), for: host, at: now)
            ledger.recordVersion("0.9.57", for: host, at: now)
        }
        // The host restarts before the next scheduled read. Add it back with a fresh link.
        ledger.forget(origin)
        precondition(ledger.needsVersionRead(origin, now: now + 1), "Re-adding must probe immediately")
        ledger.record(WorkspaceHostProbe(.online, nil), for: origin, at: now + 1)
        precondition(ledger.liveVersion(origin, now: now + 1) == nil)
        precondition(ledger.liveVersion(sibling, now: now + 1) == "0.9.57")
        let answer = Endpoint.publicVersion(from: Data(#"{"version":"0.9.58"}"#.utf8))
        ledger.recordVersion(answer!, for: origin, at: now + 1)
        precondition(ledger.liveVersion(origin, now: now + 1) == "0.9.58")
        print("PASS: re-adding a workspace reads its restarted host's version immediately")
    }

    /// Removal: an iCloud entry leaves iCloud Keychain first; a failed delete keeps the row. Fake Keychain only.
    static func verifyRemoval() {
        let address = "https://attic.example"
        let deviceToken = "hzd_" + String(repeating: "a", count: 40)
        var deleted: [String] = []
        let removed = WorkspaceRemoval.removeSynced(address: address, token: { _ in deviceToken },
                                                    delete: { deleted.append($0); return true })
        precondition(removed == .removed(revoke: deviceToken) && deleted == [address])
        // Only a named device token is revoked, always (fire and forget); no item at all still removes the row.
        precondition(WorkspaceRemoval.removeSynced(address: address, token: { _ in "session-token" },
                                                   delete: { _ in true }) == .removed(revoke: nil))
        precondition(WorkspaceRemoval.removeSynced(address: address, token: { _ in nil },
                                                   delete: { _ in true }) == .removed(revoke: nil))
        precondition(WorkspaceRemoval.removeSynced(address: address, token: { _ in deviceToken },
                                                   delete: { _ in false }) == .keychainFailed)
        // The Mac that shares this address: the sync switch is the way, not Remove (it would only rotate the token).
        precondition(!WorkspaceRemoval.removable(address: address, publishedOrigin: address, syncOn: true))
        precondition(WorkspaceRemoval.removable(address: address, publishedOrigin: address, syncOn: false))
        precondition(WorkspaceRemoval.removable(address: address, publishedOrigin: "https://lab.example", syncOn: true))
        precondition(WorkspaceRemoval.removable(address: address, publishedOrigin: "", syncOn: true))
        precondition(WorkspaceRowState.online.action(removable: false) == nil)
        let cloud = WorkspaceRemoval.message(name: "Attic Mini", iCloud: true)
        precondition(cloud.contains("all your devices") && cloud.contains("still sharing its sign-in"), cloud)
        precondition(WorkspaceRemoval.message(name: "Lab Server", iCloud: false) == "Remove Lab Server from this device?")
        precondition(WorkspaceRemoval.keychainFailure.contains("stays"))
        print("PASS: removing an iCloud workspace deletes its synced item and keeps the row on failure")
    }

    static func verifyVersionLabel() {
        var recorded = WorkspaceVersionObservation(version: "0.9.50", observedAt: Date(timeIntervalSince1970: 1_763_000_000))
        recorded.installedVersion = nil
        precondition(WorkspaceVersionLabel.text(live: "0.9.57", recorded: recorded) == "v0.9.57")
        let seen = WorkspaceVersionLabel.text(live: nil, recorded: recorded)
        precondition(seen.hasPrefix("v0.9.50 · last seen "), seen)
        precondition(WorkspaceVersionLabel.text(live: nil, recorded: nil) == "Version unknown")
        precondition(WorkspaceVersionLabel.accessibility(live: nil, recorded: recorded).contains("last seen"))
        let threeDaysLater = recorded.observedAt.addingTimeInterval(3 * 86_400)
        let ago = WorkspaceVersionLabel.text(live: nil, recorded: recorded, now: threeDaysLater)
        precondition(ago == "v0.9.50 · last seen 3 days ago", ago)
        precondition(WorkspaceVersionLabel.note(recorded, now: recorded.observedAt.addingTimeInterval(-5)) == "last seen just now")
        print("PASS: a live version wins; a recorded one is labelled last seen")
    }

    /// The owner's report: a listed, online, not-signed-in workspace showed a recorded version as if it were current.
    static func verifyOnlineRowReadsItsVersionLive() {
        let origin = URL(string: "https://mini.tailnet.ts.net")!
        var clock = Date(timeIntervalSince1970: 1_800_000_000)
        var ledger = WorkspaceReachabilityLedger()
        let recorded = WorkspaceVersionObservation(version: "0.9.50", observedAt: clock.addingTimeInterval(-3 * 86_400))
        ledger.record(WorkspaceHostProbe(.online, nil), for: origin, at: clock)
        // Online with no live read yet: the recorded version is never shown plainly.
        precondition(ledger.liveVersion(origin, now: clock) == nil)
        let before = WorkspaceVersionLabel.text(live: ledger.liveVersion(origin, now: clock), recorded: recorded, now: clock)
        precondition(before == "v0.9.50 · last seen 3 days ago", before)
        precondition(ledger.needsVersionRead(origin, now: clock))
        // The public route answers without a sign-in; that is the version the row shows.
        let answer = Endpoint.publicVersion(from: Data(#"{"version":"0.9.58"}"#.utf8))
        precondition(answer == "0.9.58")
        ledger.recordVersion(answer!, for: origin, at: clock)
        precondition(WorkspaceVersionLabel.text(live: ledger.liveVersion(origin, now: clock), recorded: recorded) == "v0.9.58")
        // Within the interval no new read, unless the list appears again or is pulled to refresh.
        clock += 10
        ledger.record(WorkspaceHostProbe(.online, nil), for: origin, at: clock)
        precondition(!ledger.needsVersionRead(origin, now: clock))
        precondition(ledger.needsVersionRead(origin, now: clock, force: true))
        clock += WorkspaceReachabilityLedger.versionInterval
        ledger.record(WorkspaceHostProbe(.online, nil), for: origin, at: clock)
        precondition(ledger.needsVersionRead(origin, now: clock))
        // Unreachable: the live read is dropped and only the marked record remains.
        ledger.record(WorkspaceHostProbe(.offline, .unavailable), for: origin, at: clock)
        precondition(ledger.liveVersion(origin, now: clock) == nil)
        for bad in [#"{"version":""}"#, #"{"version":7}"#, "<html>", #"{"other":"0.9.58"}"#] {
            precondition(Endpoint.publicVersion(from: Data(bad.utf8)) == nil, bad)
        }
        // A live read becomes the newest sighting, so an unreachable row later says the version it last answered.
        var records = ["https://mini.tailnet.ts.net": recorded]
        precondition(WorkspaceVersionObservation.seen("0.9.58", origin: "https://mini.tailnet.ts.net", at: clock, into: &records))
        precondition(records["https://mini.tailnet.ts.net"]?.version == "0.9.58")
        precondition(!WorkspaceVersionObservation.seen("0.9.58", origin: "https://mini.tailnet.ts.net", at: clock + 5, into: &records))
        precondition(WorkspaceVersionLabel.text(live: ledger.liveVersion(origin, now: clock),
                                                recorded: records["https://mini.tailnet.ts.net"], now: clock + 3_600)
                     == "v0.9.58 · last seen 1 hour ago")
        print("PASS: an online row shows the version read live without a sign-in, a record only as last seen")
    }

    /// The owner's report (yusl3): the Pro ran 0.9.99rc7 and its row said "Online" with "v0.9.98 · last seen 1 hour
    /// ago", the Air said "Checking…". The version was read only after the whole probe pass, and only for rows whose
    /// probe was still under 30 s old; slow hosts (the Air, old addresses) aged the Pro's probe out first.
    @MainActor static func verifyReleaseFollowsItsOwnProbe() async {
        let pro = URL(string: "https://pro.tailnet.ts.net")!
        let slow = (1...6).map { URL(string: "https://old\($0).tailnet.ts.net")! }
        let origins = [pro] + slow
        let clock = TestClock(Date(timeIntervalSince1970: 1_900_000_000))
        let rc7 = WorkspacePublicVersion(version: "0.9.99rc7", installed: "0.9.99rc7", channel: "edge")
        let prober: @Sendable (URL) async -> WorkspaceHostProbe = { origin in
            if origin == pro { return WorkspaceHostProbe(.online, nil) }
            try? await Task.sleep(for: .milliseconds(20))
            clock.advance(12)  // A host that does not answer costs its timeout.
            return WorkspaceHostProbe(.offline, .unavailable)
        }
        let reads = TestClock(.distantPast)
        let reader: @Sendable (URL) async -> WorkspacePublicVersion? = { origin in
            reads.advance(1)
            return origin == pro ? rc7 : nil
        }

        // The old order: probe everything, then read the rows still reachable. The Pro is out of the window by then.
        var before = WorkspaceReachabilityLedger()
        before.begin(origins)
        await WorkspaceReachabilityLedger.probeAll(origins, width: 3, now: { clock.now }, prober: prober,
                                                   isCurrent: { true }) { origin, probe, at in
            before.record(probe, for: origin, at: at)
        }
        precondition(!before.isReachable(pro, now: clock.now), "the race this test guards needs the Pro aged out")

        // Now: each row's release is read right after its own probe, so it lands while the row is Online.
        var ledger = WorkspaceReachabilityLedger()
        var records: [String: WorkspaceVersionObservation] = [:]
        var shownAtRecord: String?
        ledger.begin(origins)
        await WorkspaceReachabilityLedger.checkAll(origins, width: 3, now: { clock.now }, needsRead: Set(origins),
                                                   prober: prober, reader: reader,
                                                   isCurrent: { true }) { origin, probe, release, at in
            ledger.record(probe, for: origin, at: at)
            if let release {
                ledger.recordVersion(release, for: origin, at: at)
                _ = WorkspaceVersionObservation.seen(release, origin: origin.absoluteString, at: at, into: &records)
            }
            if origin == pro {
                shownAtRecord = WorkspaceDirectoryEntry.list(
                    [RecentWorkspace(address: pro.absoluteString, hostName: "Pro", lastUsed: at, source: .iCloud)],
                    ledger: ledger, network: true, recorded: records, now: at, needsSignIn: { _, _ in false },
                    session: { _ in nil }).first?.versionText
            }
        }
        precondition(shownAtRecord == "v0.9.99rc7 · Dev", shownAtRecord ?? "-")
        precondition(reads.now == Date.distantPast + 1, "only the online row is read")
        precondition(records[pro.absoluteString]?.release == rc7, "the sighting keeps the channel and installed release")
        // The probe keeps succeeding but the release read fails. Do not refresh its timestamp.
        let observed = records[pro.absoluteString]!.observedAt
        let expires = ledger.nextVersionExpiry(after: observed)!
        precondition(expires == observed + 45)
        precondition(ledger.needsVersionRead(pro, now: observed + 30))
        ledger.record(WorkspaceHostProbe(.online, nil), for: pro, at: observed + 30)
        precondition(ledger.liveRelease(pro, now: expires - 1) == rc7)
        precondition(ledger.nextVersionExpiry(after: expires) == nil)
        precondition(ledger.isReachable(pro, now: expires) && ledger.liveRelease(pro, now: expires) == nil)
        let stale = WorkspaceDirectoryEntry.list(
            [RecentWorkspace(address: pro.absoluteString, hostName: "Pro", lastUsed: expires, source: .iCloud)],
            ledger: ledger, network: true, recorded: records, now: expires, needsSignIn: { _, _ in false },
            session: { _ in nil }).first!
        precondition(stale.versionText.hasPrefix("v0.9.99rc7 · Dev · last seen "), stale.versionText)
        let next = WorkspacePublicVersion(version: "0.9.99rc7", installed: "0.9.99rc8", channel: "edge")
        ledger.recordVersion(next, for: pro, at: expires)
        precondition(ledger.liveRelease(pro, now: expires) == next)
        precondition(ledger.liveRelease(pro, now: expires - 1) == nil)
        precondition(ledger.needsVersionRead(pro, now: expires - 1))
        // Later, out of reach: the recorded release, its channel, and an honest "last seen".
        let later = clock.now + 3_600
        let entry = WorkspaceDirectoryEntry.list(
            [RecentWorkspace(address: pro.absoluteString, hostName: "Pro", lastUsed: later, source: .iCloud)],
            ledger: ledger, network: true, recorded: records, now: later, needsSignIn: { _, _ in false },
            session: { _ in nil }).first!
        precondition(entry.versionText.hasPrefix("v0.9.99rc7 · Dev · last seen "), entry.versionText)
        // A row that need not be read again this pass is not read.
        let again = TestClock(.distantPast)
        await WorkspaceReachabilityLedger.checkAll([pro], now: { clock.now }, needsRead: [],
                                                   prober: prober, reader: { _ in again.advance(1); return nil },
                                                   isCurrent: { true }) { _, _, _, _ in }
        precondition(again.now == .distantPast)
        print("PASS: a row's release is read right after its own probe, with its channel, never waiting for slow hosts")
    }

    static func verifyPublicRelease() {
        let full = Endpoint.publicRelease(from: Data(#"{"version":"0.9.99rc7","installed":"0.9.99rc7","channel":"edge"}"#.utf8))
        precondition(full == WorkspacePublicVersion(version: "0.9.99rc7", installed: "0.9.99rc7", channel: "edge"))
        // An older Mac answers the version alone; an unknown channel is not shown.
        precondition(Endpoint.publicRelease(from: Data(#"{"version":"0.9.98"}"#.utf8)) == WorkspacePublicVersion(version: "0.9.98"))
        let odd = Endpoint.publicRelease(from: Data(#"{"version":"0.9.98","installed":null,"channel":"nightly"}"#.utf8))
        precondition(odd == WorkspacePublicVersion(version: "0.9.98"))
        precondition(Endpoint.publicVersion(from: Data(#"{"version":"0.9.99rc7","channel":"edge"}"#.utf8)) == "0.9.99rc7")
        print("PASS: the public answer carries the exact release, the installed one and the channel")
    }

    static func verifyConnectFlow() {
        // Recovery shows `detail(at:)`; the connect sheet shows it after the title.
        let tailnet = URL(string: "https://studio.example-net.ts.net")!
        let other = URL(string: "https://studio.example")!
        let advice = "Check Tailscale and make sure the host computer is awake. Heinzel will try again."
        precondition(WorkspaceProblem.unavailable.detail(at: tailnet) == advice)
        precondition(WorkspaceProblem.unavailable.failureText(at: tailnet) == "Workspace out of reach. " + advice)
        precondition(WorkspaceProblem.unavailable.detail(at: other) == WorkspaceProblem.unavailable.detail)
        precondition(WorkspaceProblem.unavailable.failureText(at: other) == "Workspace out of reach")
        precondition(WorkspaceProblem.denied.detail(at: tailnet) == WorkspaceProblem.denied.detail)
        print("PASS: an unreachable tailnet host gets the Tailscale advice on both failure screens")
        let flow = WorkspaceConnectFlow(address: "https://wren.example", name: "Wren")
        precondition(WorkspaceConnectFlow.finished(flow, address: flow.address, connected: true, error: nil) == nil)
        let failed = WorkspaceConnectFlow.finished(flow, address: flow.address, connected: false, error: "Timed out")
        precondition(failed?.phase == .failed("Timed out"))
        precondition(WorkspaceConnectFlow.finished(flow, address: "https://other.example", connected: false, error: "x") == flow)
        let retry = WorkspaceConnectFlow.choose(.retry, in: failed!)
        precondition(retry.flow?.phase == .connecting && retry.retries && retry.clearsError)
        precondition(WorkspaceConnectFlow.choose(.chooseAnother, in: failed!).flow == nil)
        precondition(WorkspaceConnectFlow.choose(.chooseAnother, in: failed!).clearsError)
        let close = WorkspaceConnectFlow.choose(.close, in: failed!)
        precondition(close.flow == nil && !close.clearsError && !close.retries)
        precondition(WorkspaceConnectFlow.choose(.cancel, in: flow).flow == nil)
        print("PASS: the connect sheet offers Retry, Choose another workspace and Close and ends on success")
    }

    @MainActor static func verifyRecoveryRestart() async {
        let origin = URL(string: "https://wren.example")!
        let prober = FakeProber()
        var ledger = WorkspaceReachabilityLedger()
        var restart = WorkspaceRecoveryRestart()
        var clock = Date(timeIntervalSince1970: 2_000_000)
        var recovering = false
        var reloads = 0
        func tick() async {
            await WorkspaceReachabilityLedger.probeAll([origin], now: { clock }, prober: { await prober.probe($0) },
                                                      isCurrent: { true }) { origin, probe, at in
                ledger.record(probe, for: origin, at: at)
            }
            if restart.observe(reachable: ledger.isReachable(origin, now: clock), recovering: recovering, now: clock) {
                reloads += 1
                // The app drops the stale recovery and reloads the page; the monitor then confirms it.
                recovering = false
            }
            clock += WorkspaceReachabilityLedger.interval
        }
        await tick()
        precondition(reloads == 0, "A healthy workspace must not reload")
        prober.set(false)
        recovering = true
        await tick()
        await tick()
        precondition(reloads == 0, "An unreachable host must not be reloaded")
        prober.set(true)
        await tick()
        precondition(reloads == 1 && !recovering, "The workspace must reconnect without user action")
        await tick()
        precondition(reloads == 1)
        // Reachable but the page still fails: retry, but no more than once a minute.
        recovering = true
        await tick()
        precondition(reloads == 1)
        for _ in 0..<4 { await tick() }
        precondition(reloads == 2, "Reloads: \(reloads)")
        print("PASS: reachable, unreachable, reachable reconnects without user action")
    }

    /// The app starts with the workspace used last; the list only where there is none, and then it says why.
    static func verifyWhatTheAppStartsWith() {
        let studio = "https://studio.example", attic = "https://attic.example"
        func opens(_ last: String, _ known: [String], asked: String? = nil, left: WorkspaceLeft? = nil, rows: [String]? = nil) -> String? {
            WorkspaceStart.opens(asked: asked, last: last, left: left, known: known, rows: rows ?? known)
        }
        func left(_ reason: WorkspaceLeft.Reason) -> WorkspaceLeft { WorkspaceLeft(address: studio, name: "Studio", reason: reason) }
        precondition(opens(studio, [attic, studio]) == studio && opens(studio, [studio]) == studio)
        precondition(opens(studio, [attic, studio], asked: attic) == attic, "a notification of another workspace wins")
        precondition(opens(studio, [studio], asked: attic) == studio, "one it does not know changes nothing")
        precondition(opens("", [studio]) == studio, "with one workspace the list never shows by itself")
        precondition(opens(studio, [attic, studio], rows: [attic]) == studio, "an older address of one Mac is still the one used last")
        precondition(opens("", [attic, studio], rows: [attic]) == attic, "two addresses of one Mac are one workspace")
        precondition(opens("", [attic, studio]) == nil && opens("", []) == nil, "nobody chose yet")
        for reason in [WorkspaceLeft.Reason.signedOut, .removed] {
            precondition(opens("", [studio], left: left(reason)) == nil && opens("", [attic], left: left(reason)) == nil, "\(reason)")
            precondition(opens("", [attic], asked: attic, left: left(reason)) == attic)
        }
        precondition(left(.signedOut).note == "You signed out of Studio." && left(.removed).note.contains("removed Studio"))
        precondition(WorkspaceLeft.refused("Studio").contains("signed this device out"))
        precondition(ConnectionError.authentication.refuses && ConnectionError.accessDenied.refuses)
        precondition(!ConnectionError.unverifiedWorkspace.refuses, "not there now: it is opened all the same and goes on trying")
        print("PASS: the app starts with the workspace used last")
    }

    /// Offline is no reason to leave the page: it stays, says how old it is, and is never loaded again over a text.
    static func verifyOfflineKeepsThePage() {
        func lost(_ issue: WorkspaceProblem) -> WorkspaceRemoteRecovery { WorkspaceRemoteRecovery(issue: issue) }
        for issue in [WorkspaceProblem.offline, .slow, .unavailable, .serviceUnavailable] {
            precondition(WorkspaceLoss.keepsPage(lost(issue)) && !WorkspaceLoss.showsList(lost(issue), after: nil), "\(issue)")
            precondition(WorkspaceLoss.showsList(lost(.signIn), after: lost(issue)), "refused after \(issue): the page goes")
        }
        for issue in [WorkspaceProblem.signIn, .denied, .wrongAddress, .insecure, .interrupted] {
            precondition(!WorkspaceLoss.keepsPage(lost(issue)) && WorkspaceLoss.showsList(lost(issue), after: nil), "\(issue)")
            precondition(!WorkspaceLoss.showsList(lost(issue), after: lost(.denied)), "only once: the person may have gone on")
            precondition(WorkspaceLoss.notice(lost(issue), lastAnswer: .now, now: .now) == nil)
        }
        precondition(!WorkspaceLoss.keepsPage(nil) && WorkspaceLoss.notice(nil, lastAnswer: .now, now: .now) == nil)

        let noon = Calendar.current.date(bySettingHour: 12, minute: 0, second: 0, of: .now)!
        func says(_ recovery: WorkspaceRemoteRecovery, _ answer: Date?) -> String? {
            WorkspaceLoss.notice(recovery, lastAnswer: answer, now: noon) { _, today in today ? "11:58" : "21 Dec, 11:58" }
        }
        precondition(says(lost(.unavailable), noon - 120) == "Offline · as of 11:58 · reconnecting…")
        precondition(says(lost(.unavailable), noon - 86_400) == "Offline · as of 21 Dec, 11:58 · reconnecting…")
        var paused = lost(.offline)
        paused.togglePause()
        precondition(says(paused, nil) == "Offline · paused")

        precondition(WorkspaceLoss.comeBack(asked: false, unsentText: false) == .ask, "the page is still good")
        precondition(WorkspaceLoss.comeBack(asked: true, unsentText: true) == .ask, "a text is never loaded away")
        precondition(WorkspaceLoss.comeBack(asked: true, unsentText: false) == .reload)
        precondition(WorkspaceLoss.comeBack(asked: false, unsentText: nil) == .reload, "a dead page")
        print("PASS: offline keeps the page and what is written in it")
    }

    static func verifySiteDataRemoval() {
        let records = ["air.tail0.ts.net", "tail0.ts.net", "studio.example", "example"]
        precondition(WorkspaceSiteData.recordsToRemove(host: "air.tail0.ts.net", keeping: ["studio.example"], records: records)
                     == ["air.tail0.ts.net", "tail0.ts.net"])
        // Another workspace on the same tailnet keeps the shared record; only the exact one goes.
        precondition(WorkspaceSiteData.recordsToRemove(host: "air.tail0.ts.net", keeping: ["mini.tail0.ts.net"], records: records)
                     == ["air.tail0.ts.net"])
        precondition(WorkspaceSiteData.recordsToRemove(host: "AIR.tail0.ts.net", keeping: ["air.tail0.ts.net"], records: records)
                     == ["air.tail0.ts.net", "tail0.ts.net"], "The removed host itself is not a workspace to keep")
        print("PASS: removing a workspace clears its WebKit data and keeps other workspaces' data")
    }

    static func verifyThisMacIsListedOnce() {
        func item(_ address: String, _ name: String, _ source: RecentWorkspace.Source) -> RecentWorkspace {
            RecentWorkspace(address: address, hostName: name, lastUsed: .now, source: source)
        }
        let own = "https://studio.tail0.ts.net", pasted = "https://studio.local:8443"
        let namesake = "https://studio-2.tail0.ts.net", mini = "https://attic.tail0.ts.net"
        let rows = [item(own, "Studio", .iCloud), item(pasted, "Studio", .pasted),
                    item(namesake, "Studio", .iCloud), item(mini, "Attic Mini", .iCloud)]
        precondition(ThisMacIdentity().others(rows).count == 4, "A name alone never merges two machines")
        var mac = ThisMacIdentity(publishedOrigin: own)
        precondition(mac.others(rows).map(\.address) == [mini, namesake, pasted])
        mac.observe(pasted, remoteAddress: "100.64.0.7", local: ["100.64.0.7"])
        mac.observe(namesake, remoteAddress: "100.64.0.9", local: ["100.64.0.7"])
        precondition(mac.others(rows).map(\.address) == [mini, namesake])
        mac.observe(pasted, remoteAddress: nil, local: ["100.64.0.7"])
        precondition(mac.contains(pasted), "A silent probe keeps the earlier answer")
        mac.observe(pasted, remoteAddress: "100.64.0.9", local: ["100.64.0.7"])
        precondition(!mac.contains(pasted) && !mac.contains(""))
        precondition(ThisMacIdentity(ownOrigin: own).contains(own), "Sync off: the backend's own report still counts")
        precondition(!ThisMacIdentity.interfaceAddresses().contains("127.0.0.1"))

        func reported(_ status: Int, _ state: String?, _ desired: Bool?, _ origin: String?) -> String {
            CloudSharingPlan.ownOrigin(previous: mini, httpStatus: status, state: state, desiredEnabled: desired,
                                      origin: origin)
        }
        precondition(reported(200, "ready", true, own + "/") == own)
        precondition(reported(200, "off", false, nil).isEmpty)
        precondition(reported(200, "off", true, nil) == mini && reported(503, "off", false, nil) == mini)
        precondition(reported(200, "ready", true, "http://127.0.0.1:1") == mini)

        let labels = RecentWorkspace.disambiguatingAddresses(for: [rows[2]], probes: [:], taken: "studio")
        precondition(labels[namesake] != nil, "A namesake of this Mac shows its address")
        precondition(RecentWorkspace.disambiguatingAddresses(for: [rows[3]], probes: [:], taken: "Studio").isEmpty)
        print("PASS: this Mac is listed once and never matched by name")
    }

    @MainActor static func verifyOriginStorageRemoval() async {
        let store = WKWebsiteDataStore.nonPersistent()
        let removed = URL(string: "https://air.tail0.ts.net")!
        let sibling = URL(string: "https://mini.tail0.ts.net")!
        func run(_ origin: URL, _ script: String) async -> String? {
            let view = await WorkspaceOriginStorage.page(origin, in: store)
            return try! await view.callAsyncJavaScript(script, contentWorld: .page) as? String
        }
        for origin in [removed, sibling] {
            _ = await run(origin, "localStorage.setItem('hz.device', 'hzd_old'); return null;")
        }
        let before = await run(removed, "return localStorage.getItem('hz.device');")
        precondition(before == "hzd_old", "The probe must keep storage between pages")
        precondition(WorkspaceOriginStorage.allows(removed, within: removed), "The empty page itself must load")
        precondition(!WorkspaceOriginStorage.allows(sibling, within: removed), "Another origin must be refused")
        await WorkspaceOriginStorage.clear(removed, in: store)
        let cleared = await run(removed, "return localStorage.getItem('hz.device');")
        let kept = await run(sibling, "return localStorage.getItem('hz.device');")
        precondition(cleared == nil, "The removed workspace's device token survived")
        precondition(kept == "hzd_old", "A sibling on the same domain must stay signed in")
        print("PASS: removing a workspace clears its own web storage even on a shared domain")
    }

    @MainActor static func main() async {
        verifySiteDataRemoval()
        verifyThisMacIsListedOnce()
        await verifyOriginStorageRemoval()
        verifyOrder()
        await verifyLiveReachability()
        verifyRowStatus()
        verifyRefreshKeepsRows()
        verifySelectedRow()
        verifyRemoval()
        verifyImmediateReadd()
        verifyPauseAfterFailedFirstLoad()
        verifyVersionLabel()
        verifyOnlineRowReadsItsVersionLive()
        await verifyReleaseFollowsItsOwnProbe()
        verifyPublicRelease()
        verifyConnectFlow()
        await verifyRecoveryRestart()
        verifyOfflineKeepsThePage()
        verifyWhatTheAppStartsWith()
    }
}
