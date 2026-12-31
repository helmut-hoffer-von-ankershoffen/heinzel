import Foundation

/// One entry per machine, and the reason a workspace is out of reach.
@main struct WorkspaceDirectoryMergeTests {
    static func row(_ name: String?, _ host: String, _ source: RecentWorkspace.Source?,
                    used: TimeInterval = 0) -> RecentWorkspace {
        RecentWorkspace(address: "https://\(host)", hostName: name, lastUsed: Date(timeIntervalSince1970: used),
                        source: source)
    }

    /// The four rows of a fresh iPad: three iCloud items and an old address of the Air, named by its tailnet label.
    static let fourRows = [
        row("Helmut’s Mac Mini", "mac-mini.tail0.ts.net", .iCloud),
        row("Helmut's Mac Mini Pro", "mac-mini-pro.tail0.ts.net", .iCloud),
        row("Helmut’s MacBook Air", "macbook-air.tail0.ts.net", .iCloud),
        row(nil, "helmuts-macbook-air.tail0.ts.net", .pasted, used: 10),
    ]

    static func verifyNameKey() {
        let key = WorkspaceDirectoryMerge.nameKey
        precondition(key("Helmut’s MacBook Air") == key("Helmuts MacBook Air"))
        precondition(key("Helmut's MacBook Air") == key("helmut’s macbook-air"))
        precondition(key("Helmut’s Mac Mini") != key("Helmut's Mac Mini Pro"))
        precondition(fourRows[3].name == "Helmuts MacBook Air", fourRows[3].name)
        print("PASS: the merge key ignores case, apostrophes, spaces and punctuation, never words")
    }

    static func verifyMerge() {
        let merged = WorkspaceDirectoryMerge.merge(fourRows, reachable: [])
        precondition(merged.rows.map(\.address) == fourRows.prefix(3).map(\.address), "\(merged.rows.map(\.address))")
        precondition(merged.members[fourRows[2].address] == [fourRows[2].address, fourRows[3].address])

        // The live one wins, whichever it is.
        let live = WorkspaceDirectoryMerge.merge(fourRows, reachable: [fourRows[3].address])
        precondition(live.rows.map(\.address).contains(fourRows[3].address))
        precondition(!live.rows.map(\.address).contains(fourRows[2].address))

        // Two iCloud items are two Macs, even with one name.
        let twins = [row("Studio", "studio.tail0.ts.net", .iCloud), row("Studio", "studio-1.tail0.ts.net", .iCloud),
                     row("Studio", "old-studio.tail0.ts.net", .pasted)]
        precondition(WorkspaceDirectoryMerge.merge(twins, reachable: []).rows.count == 3)

        // An old port of one host is the same Mac; two live workspaces of one host stay two.
        let ports = [row("Helmut’s MacBook Air", "air.tail0.ts.net", .iCloud), row(nil, "air.tail0.ts.net:8443", nil)]
        precondition(WorkspaceDirectoryMerge.merge(ports, reachable: [ports[0].address]).rows.map(\.address)
            == [ports[0].address])
        precondition(WorkspaceDirectoryMerge.merge(ports, reachable: Set(ports.map(\.address))).rows.count == 2)

        // Two rows that both answer are two live workspaces.
        let both = [row("Lab", "lab.tail0.ts.net", .pasted), row("Lab", "lab-2.tail0.ts.net", .pasted)]
        precondition(WorkspaceDirectoryMerge.merge(both, reachable: Set(both.map(\.address))).rows.count == 2)
        precondition(WorkspaceDirectoryMerge.merge(both, reachable: [both[1].address]).rows.map(\.address)
            == [both[1].address])

        // The newest sighting wins among stale rows, and the shown row keeps the newest last-seen version.
        let stale = [row("Lab", "lab.tail0.ts.net", .pasted), row("Lab", "lab-old.tail0.ts.net", .pasted)]
        let seen = [stale[1].address: Date(timeIntervalSince1970: 50)]
        precondition(WorkspaceDirectoryMerge.merge(stale, reachable: [], seen: seen).rows.map(\.address)
            == [stale[1].address])
        // What the owner's iPad shows with Tailscale on: three iCloud Macs online, the old Air address folded away.
        let online = WorkspaceDirectoryMerge.merge(fourRows, reachable: Set(fourRows.prefix(3).map(\.address)))
        precondition(online.rows.map(\.address) == fourRows.prefix(3).map(\.address))
        precondition(WorkspaceDirectoryMerge.sameMachine(fourRows[2], fourRows[3]))
        precondition(!WorkspaceDirectoryMerge.sameMachine(fourRows[0], fourRows[1]))
        precondition([fourRows[0].sourceLabel, fourRows[3].sourceLabel, row(nil, "x.example", nil).sourceLabel]
            == ["iCloud", "Added manually", "Last opened on this device"])
        // Two Macs with one name in different places (outside one tailnet) stay two, whichever answers.
        let minis = [row("Mac mini", "office-mini.example", .iCloud), row("Mac mini", "home-mini.example", .pasted)]
        for reachable in [Set<String>(), [minis[1].address], [minis[0].address]] {
            precondition(WorkspaceDirectoryMerge.merge(minis, reachable: reachable).rows.count == 2, "\(reachable)")
        }
        let tailnets = [row("Mac mini", "mac-mini.tail0.ts.net", .iCloud), row("Mac mini", "mac-mini.tail9.ts.net", nil)]
        precondition(WorkspaceDirectoryMerge.merge(tailnets, reachable: []).rows.count == 2)
        precondition(!WorkspaceDirectoryMerge.sameMachine(minis[0], minis[1]))

        // The workspace you are in keeps its own row.
        let pinned = WorkspaceDirectoryMerge.merge(fourRows, reachable: [], pinned: [fourRows[3].address])
        precondition(pinned.rows.count == 4)
        print("PASS: one entry per machine, the live one wins, iCloud twins and one host's ports stay apart")
    }

    static func verifyRemoval() {
        // Removing one of two rows kept apart removes only that row.
        let both = [row("Lab", "lab.tail0.ts.net", .pasted), row("Lab", "lab-2.tail0.ts.net", .pasted)]
        let apart = WorkspaceDirectoryMerge.merge(both, reachable: Set(both.map(\.address)))
        precondition(WorkspaceDirectoryMerge.removal(of: both[0].address, in: apart) == [both[0].address])
        let minis = [row("Mac mini", "office-mini.example", .iCloud), row("Mac mini", "home-mini.example", .pasted)]
        let places = WorkspaceDirectoryMerge.merge(minis, reachable: [])
        precondition(WorkspaceDirectoryMerge.removal(of: minis[1].address, in: places) == [minis[1].address])

        // Removing a merged row removes its hidden twin too, an iCloud one included, so it does not come back.
        let merged = WorkspaceDirectoryMerge.merge(fourRows, reachable: [fourRows[3].address])
        precondition(Set(WorkspaceDirectoryMerge.removal(of: fourRows[3].address, in: merged))
            == [fourRows[3].address, fourRows[2].address])
        let stale = WorkspaceDirectoryMerge.merge(fourRows, reachable: [])
        precondition(Set(WorkspaceDirectoryMerge.removal(of: fourRows[2].address, in: stale))
            == [fourRows[2].address, fourRows[3].address])
        precondition(WorkspaceDirectoryMerge.removal(of: fourRows[0].address, in: stale) == [fourRows[0].address])
        print("PASS: removing a row removes exactly what it stands for")
    }

    static func verifyListCarriesLastSeen() {
        let clock = Date(timeIntervalSince1970: 1_000_000)
        let recorded = [fourRows[3].address: WorkspaceVersionObservation(version: "0.9.76",
                                                                          observedAt: clock.addingTimeInterval(-6 * 86_400))]
        let entries = WorkspaceDirectoryEntry.list(fourRows, ledger: WorkspaceReachabilityLedger(), network: true,
                                                   recorded: recorded, now: clock, needsSignIn: { _, _ in false },
                                                   session: { _ in nil })
        precondition(entries.count == 3)
        let air = entries.first { $0.id == fourRows[2].address }!
        precondition(air.version == "0.9.76" && air.versionNote?.hasPrefix("last seen") == true, "\(air)")
        print("PASS: the merged row shows the newest last-seen version of its machine")
    }

    static func verifyReasons() {
        typealias Reason = WorkspaceUnreachableReason
        let tailnet = "macbook-air.tail0.ts.net"
        precondition(Reason.classify(host: tailnet, failure: .noAnswer, deviceOnTailnet: false) == .deviceOffTailnet)
        precondition(Reason.classify(host: tailnet, failure: .nameNotFound, deviceOnTailnet: nil) == .deviceOffTailnet)
        precondition(Reason.classify(host: tailnet, failure: .nameNotFound, deviceOnTailnet: true) == .hostNotOnTailnet)
        precondition(Reason.classify(host: tailnet, failure: .noAnswer, deviceOnTailnet: true) == .hostAsleep)
        precondition(Reason.classify(host: tailnet, failure: .refused, deviceOnTailnet: true) == .heinzelNotRunning)
        precondition(Reason.classify(host: tailnet, failure: .badGateway, deviceOnTailnet: true) == .heinzelNotRunning)
        precondition(Reason.classify(host: tailnet, failure: nil, deviceOnTailnet: true) == .unknown)
        precondition(Reason.classify(host: "lab.example", failure: .nameNotFound, deviceOnTailnet: false) == .unknown)
        precondition(Reason.classify(host: "lab.example", failure: .noAnswer, deviceOnTailnet: false) == .hostAsleep)
        precondition(Reason.deviceOffTailnet.advice(device: "iPad")
            == "This iPad is not connected to Tailscale. Open the Tailscale app and sign in.")
        precondition(Reason.hostNotOnTailnet.advice(device: "iPad")?.hasPrefix("Its name was not found") == true,
                     "One failed lookup never says the computer is off the tailnet")
        precondition(WorkspaceRowState.notOnTailnet.text == "Name not found on your tailnet")
        for reason in Reason.allCases where reason != .unknown {
            precondition(reason.advice(device: "iPad") != nil && reason.rowState != .notReachable, "\(reason)")
        }

        // Errors as URLSession reports them.
        precondition(WorkspaceProbeFailure(error: URLError(.cannotFindHost)) == .nameNotFound)
        precondition(WorkspaceProbeFailure(error: URLError(.dnsLookupFailed)) == .nameNotFound)
        precondition(WorkspaceProbeFailure(error: URLError(.timedOut)) == .noAnswer)
        precondition(WorkspaceProbeFailure(error: URLError(.cannotConnectToHost)) == .noAnswer)
        let refused = URLError(.cannotConnectToHost, userInfo: [
            NSUnderlyingErrorKey: NSError(domain: NSPOSIXErrorDomain, code: Int(ECONNREFUSED))])
        precondition(WorkspaceProbeFailure(error: refused) == .refused)
        let stream = URLError(.cannotConnectToHost, userInfo: ["_kCFStreamErrorDomainKey": 1,
                                                               "_kCFStreamErrorCodeKey": Int(ECONNREFUSED)])
        precondition(WorkspaceProbeFailure(error: stream) == .refused)
        precondition(WorkspaceProbeFailure(error: URLError(.badURL)) == nil)
        precondition(WorkspaceProbeFailure(status: 502) == .badGateway && WorkspaceProbeFailure(status: 503) == nil)

        // The row says the reason; without one it stays "Not reachable".
        func state(_ error: URLError, onTailnet: Bool?) -> WorkspaceRowState {
            WorkspaceRowStatus.state(network: true, fresh: WorkspaceHostProbe(error: error), needsSignIn: false,
                                     host: tailnet, deviceOnTailnet: onTailnet)
        }
        precondition(state(URLError(.cannotFindHost), onTailnet: false) == .tailscaleOff)
        precondition(state(URLError(.timedOut), onTailnet: true) == .asleep)
        precondition(state(refused, onTailnet: true) == .heinzelNotRunning)
        precondition(state(URLError(.cannotFindHost), onTailnet: true) == .notOnTailnet)
        precondition(WorkspaceRowStatus.state(network: true, fresh: WorkspaceHostProbe(.offline, .unavailable),
                                              needsSignIn: false) == .notReachable)
        var gateway = WorkspaceHostProbe(.online, .serviceUnavailable)
        gateway.failure = .badGateway
        precondition(WorkspaceRowStatus.state(network: true, fresh: gateway, needsSignIn: false, host: tailnet,
                                              deviceOnTailnet: true) == .heinzelNotRunning)
        precondition(WorkspaceRowStatus.state(network: true, fresh: WorkspaceHostProbe(.online, .serviceUnavailable),
                                              needsSignIn: false, host: tailnet,
                                              deviceOnTailnet: true) == .serviceUnavailable)

        // The banner says the same reason.
        let origin = URL(string: "https://" + tailnet)!
        let probe = WorkspaceHostProbe(error: URLError(.cannotFindHost))
        precondition(WorkspaceProblem.unavailable.failureText(at: origin, probe: probe, deviceOnTailnet: false,
                                                              device: "iPad")
            == "Workspace out of reach. This iPad is not connected to Tailscale. Open the Tailscale app and sign in.")
        precondition(WorkspaceProblem.unavailable.failureText(at: origin, probe: nil, deviceOnTailnet: true, device: "iPad")
            == WorkspaceProblem.unavailable.failureText(at: origin))
        precondition(WorkspaceProblem.denied.failureText(at: origin, probe: probe, deviceOnTailnet: false, device: "iPad")
            == WorkspaceProblem.denied.failureText(at: origin))
        precondition(WorkspaceTailnetCard.shows([.online, .tailscaleOff]) && !WorkspaceTailnetCard.shows([.asleep]))
        precondition(WorkspaceTailnetCard.title(device: "iPad") == "This iPad is not connected to Tailscale")
        precondition(WorkspaceTailnetCard.appStore.host() == "apps.apple.com")
        print("PASS: an unreachable workspace says why: Tailscale off here, not on the tailnet, asleep, Heinzel not running")
    }

    static func verifyTailnetDevice() {
        let on: ([(name: String, address: String)]) -> Bool = WorkspaceTailnet.deviceConnected
        precondition(on([("utun4", "100.91.102.103")]))
        precondition(!on([("utun4", "100.101.102.103")]), "Without the IPv6 address, 100.96/12 is left to other VPNs")
        precondition(on([("utun4", "fd7a:115c:a1e0::1234%utun4")]))
        precondition(!on([("pdp_ip0", "100.70.1.2")]), "A carrier's shared address is not a tailnet")
        precondition(!on([("utun4", "100.128.0.1"), ("en0", "192.168.1.5")]))
        precondition(!on([("utun3", "100.96.0.2")]), "Cloudflare WARP's tunnel is not a tailnet")
        precondition(on([("utun3", "100.96.0.2"), ("utun5", "fd7a:115c:a1e0::9")]), "Tailscale's IPv6 address wins")
        precondition(!on([]))
        precondition(WorkspaceTailnet.isTailnetHost("Mac-Mini.tail0.TS.NET") && !WorkspaceTailnet.isTailnetHost("ts.net.example"))
        print("PASS: this device counts as on the tailnet only with a Tailscale address")
    }

    static func verifyBrandSpacing() {
        precondition(WorkspaceStartMetrics.brandTop(regularWidth: true, compactHeight: false) == 48)
        precondition(WorkspaceStartMetrics.brandTop(regularWidth: false, compactHeight: false) == 24)
        precondition(WorkspaceStartMetrics.brandTop(regularWidth: false, compactHeight: true) == 8)
        precondition(WorkspaceStartMetrics.brandTop(regularWidth: false, compactHeight: false, controls: 42) == 50, "below the window's buttons")
        precondition(WorkspaceStartMetrics.brandTop(regularWidth: true, compactHeight: false, controls: 30) == 48)
        print("PASS: the start screen's logo sits lower on phones and more on iPads, not in short windows")
    }

    static func widgetsSayWhatTheyNeed() {
        let studio = row("Studio", "studio.example", .iCloud)
        let sameName = row("Studio", "studio-2.example", .iCloud)
        let sameHost = row("Studio", "studio.example:8443", .iCloud)
        let pasted = row("Studio", "studio.example", .pasted)
        let selection = WorkspaceWidgetsNotice.Scope(origin: studio.address, revision: 1)
        let switched = WorkspaceWidgetsNotice.Scope(origin: sameName.address, revision: 2)
        let returned = WorkspaceWidgetsNotice.Scope(origin: studio.address, revision: 3)

        func entry(_ workspace: RecentWorkspace, _ state: WorkspaceRowState = .connected) -> WorkspaceDirectoryEntry {
            WorkspaceDirectoryEntry(workspace: workspace, state: state, version: nil, versionNote: nil, address: nil)
        }

        let waiting = WorkspaceWidgetsNotice(active: selection, pending: selection, backendUnsupported: false)
        precondition(waiting.forRow(entry(studio)) == .retry)
        precondition(waiting.forRow(entry(sameName, .online)) == nil)
        precondition(waiting.forRow(entry(sameName)) == nil, "matching names do not identify a workspace")
        precondition(waiting.forRow(entry(sameHost)) == nil, "a different port is a different origin")
        precondition(waiting.forRow(entry(studio, .asleep)) == nil)
        precondition(waiting.forRow(entry(studio, .reconnecting)) == nil)
        precondition(waiting.forRow(entry(pasted)) == nil)

        let afterSwitch = WorkspaceWidgetsNotice(active: switched, pending: selection, backendUnsupported: false)
        precondition(afterSwitch.forRow(entry(studio)) == nil)
        precondition(afterSwitch.forRow(entry(sameName)) == nil)
        let afterReturn = WorkspaceWidgetsNotice(active: returned, pending: selection, backendUnsupported: false)
        precondition(afterReturn.forRow(entry(studio)) == nil, "a previous connection's check is no longer current")

        let settled = WorkspaceWidgetsNotice(active: returned, pending: nil, backendUnsupported: false)
        precondition(settled.forRow(entry(studio)) == nil)
        let invalidated = WorkspaceWidgetsNotice(active: returned, pending: returned, backendUnsupported: false)
        precondition(invalidated.forRow(entry(studio)) == .retry)

        let incompatible = WorkspaceWidgetsNotice(active: returned, pending: returned, backendUnsupported: true)
        precondition(incompatible.forRow(entry(studio)) == .update)
        precondition(incompatible.forRow(entry(sameName)) == nil)
        // A workspace removed on this device: its shared sign-in no longer reads the countdown either.
        let defaults = UserDefaults(suiteName: "workspace-forgotten-\(UUID().uuidString)")!
        precondition(WorkspaceForgotten.dates(defaults).isEmpty)
        let removed = ["https://studio.example": Date(timeIntervalSinceReferenceDate: 800_000_000)]
        defaults.set(try! JSONEncoder().encode(removed), forKey: WorkspaceForgotten.key)
        precondition(WorkspaceForgotten.dates(defaults) == removed)
        print("PASS: only the current origin and selection can show a widget connection notice")
    }

    static func main() {
        widgetsSayWhatTheyNeed()
        verifyNameKey()
        verifyMerge()
        verifyRemoval()
        verifyListCarriesLastSeen()
        verifyReasons()
        verifyTailnetDevice()
        verifyBrandSpacing()
    }
}
