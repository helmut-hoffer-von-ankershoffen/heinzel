import AppKit

@main
struct LocalServiceProbe {
    @MainActor static func main() async throws {
        let service = LocalService()
        service.startPolicy = .once  // each case counts its attaches; retrying is WorkspaceStarterTests' subject
        guard LocalService.attachArguments == ["ui", "attach"] else { throw ProbeFailure.spawnsAServer }
        if let mode = CommandLine.arguments.last, mode.hasPrefix("bridge-update") {
            try await bridgeAfterUpdate(service, attaches: mode == "bridge-update-service" ? 2 : 4)
            return
        }
        if let mode = CommandLine.arguments.last, mode.hasPrefix("agents-") {
            try await agentsBridge(service, mode: mode)
            return
        }
        if let mode = CommandLine.arguments.last, mode.hasPrefix("bridge-") {
            // The app offers its browser bridge with an option of its own. An hz that does not know the option
            // refuses it as a usage error: the app attaches plainly then and never serves the bridge there.
            guard LocalService.bridgeArgument == "--cookie-bridge-token-stdin",
                  LocalService.optionUnknown(status: 2, stderr: Data("No such option: --x".utf8)),
                  !LocalService.optionUnknown(status: 1, stderr: Data("No such option: --x".utf8)),
                  !LocalService.optionUnknown(status: 2, stderr: Data()), !LocalService.bridgeRefused(stderr: Data()) else { throw ProbeFailure.unexpectedStartup }
            var served: [URL] = []
            service.browserBridge = ({ String(repeating: "t", count: 43) }, { served.append($0) }, { false })
            let endpoint = try await service.start()
            guard served == (mode == "bridge-new" ? [endpoint.origin] : []) else { throw ProbeFailure.unexpectedStartup }
            try await expectFixture(endpoint)
            service.selectWorkspace(nil)
            return
        }
        if CommandLine.arguments.last == "continuity" {
            let first = try await service.start()
            let instance = try await first.readLifecycle().instance
            let pid = try String(contentsOfFile: "service.pid", encoding: .utf8)
            let remote = Endpoint("https://wren.example")!
            for destination: Endpoint? in [nil, remote] {
                service.selectWorkspace(destination)
                guard await service.runningBackend()?.instance == instance else { throw ProbeFailure.serviceStopped }
                let next = try await service.start(monitoring: false)
                guard next == first, try await next.readLifecycle().instance == instance,
                      try String(contentsOfFile: "service.pid", encoding: .utf8) == pid,
                      let process = Int32(pid), kill(process, 0) == 0 else { throw ProbeFailure.serviceStopped }
                service.selectWorkspace(next)
            }
            service.selectWorkspace(nil)
            return
        }
        if CommandLine.arguments.last == "page-authorization" {
            let endpoint = try await service.start()
            var losses = 0
            service.onLost = { losses += 1 }
            service.reportPageIssue(.serviceUnavailable, for: endpoint)
            guard losses == 0, service.recovery == nil else { throw ProbeFailure.falseLoss }
            for (issue, state) in [(WorkspaceProblem.signIn, LocalService.Recovery.signIn), (.denied, .denied)] {
                service.selectWorkspace(endpoint)
                let before = losses
                service.reportPageIssue(issue, for: endpoint)
                service.reportPageIssue(issue, for: endpoint)
                guard losses == before + 1, service.recovery == state,
                      service.publishingSession == nil else { throw ProbeFailure.lossUnnoticed }
            }
            service.selectWorkspace(nil)
            service.reportPageIssue(.signIn, for: endpoint)
            guard losses == 2, service.recovery == nil else { throw ProbeFailure.falseLoss }
            try await expectFixture(endpoint)
            return
        }
        if CommandLine.arguments.last == "lifecycle-errors" {
            let endpoint = try await service.start()
            let expected: [ConnectionError] = [.authentication, .accessDenied, .unverifiedWorkspace, .unverifiedWorkspace]
            for refusal in expected {
                do {
                    try await endpoint.verify()
                    throw ProbeFailure.unexpectedLifecycle
                } catch let error as ConnectionError where error == refusal {
                    continue
                }
            }
            try await expectFixture(endpoint)
            service.selectWorkspace(nil)
            return
        }
        if CommandLine.arguments.last == "prepare" {
            service.probeInterval = .milliseconds(25)
            let endpoint = try await service.start(monitoring: false)
            let count = { try String(contentsOfFile: "probes", encoding: .utf8).split(separator: "\n").count }
            try await Task.sleep(for: .milliseconds(160))
            guard try count() == 1 else { throw ProbeFailure.unexpectedLifecycle }
            service.selectWorkspace(endpoint)
            let deadline = ContinuousClock.now + .seconds(2)
            while try count() == 1 {
                guard ContinuousClock.now < deadline else { throw ProbeFailure.unexpectedLifecycle }
                try await Task.sleep(for: .milliseconds(10))
            }
            service.selectWorkspace(nil)
            try await expectFixture(endpoint)
            return
        }
        if CommandLine.arguments.last == "flaky" {
            // The service fails two probes, then answers again: below the threshold of three, so no loss.
            service.probeInterval = .milliseconds(100)
            var lost = false
            service.onLost = { lost = true }
            let endpoint = try await service.start()
            try await Task.sleep(for: .milliseconds(1500))
            guard !lost else { throw ProbeFailure.falseLoss }
            try await expectFixture(endpoint)
            service.selectWorkspace(nil)
            return
        }
        if CommandLine.arguments.last == "overlap" {
            // A re-attach and the person's click at once share one attach.
            async let first = service.start()
            async let second = service.start()
            let (a, b) = try await (first, second)
            guard a.origin == b.origin else { throw ProbeFailure.unexpectedLifecycle }
            service.selectWorkspace(nil)
            return
        }
        if CommandLine.arguments.last == "backoff" {
            try await exerciseRecovery(service)
            return
        }
        if CommandLine.arguments.last == "renew" {
            try await renewBehindLockedScreen(service)
            return
        }
        if CommandLine.arguments.last == "follow" {
            try await asksAboutItsOwnUpdate(service)
            return
        }
        if CommandLine.arguments.last == "lost" {
            try await reattachAfterLoss(service)
            return
        }
        if CommandLine.arguments.last == "refuse" {
            do {
                _ = try await service.start()
            } catch is WorkspaceStartError {
                return
            }
            throw ProbeFailure.unexpectedStartup
        }
        let endpoint: Endpoint
        do {
            endpoint = try await service.start()
            try await expectFixture(endpoint)
        } catch {
            throw ProbeFailure.unexpectedLifecycle
        }
        // Leaving the workspace never ends the owned service: it still answers afterwards.
        service.selectWorkspace(nil)
        // A copy that hz did not install, as this one, never asks for its own update.
        guard !service.asksForItself else { throw ProbeFailure.follows }
        do {
            try await expectFixture(endpoint)
        } catch {
            throw ProbeFailure.serviceStopped
        }
    }

    private enum Event: Sendable {
        case wait(Duration, CheckedContinuation<Void, Never>)
        case probe(CheckedContinuation<Endpoint.Lifecycle, any Error>)
    }

    /// Drive the production monitor one suspension at a time, including deliberately late completions.
    @MainActor private static func exerciseRecovery(_ service: LocalService) async throws {
        let endpoint = try await service.start(monitoring: false)
        let healthy = try await endpoint.readLifecycle()
        let events = AsyncStream<Event>.makeStream()
        var iterator = events.stream.makeAsyncIterator()
        service.wait = { duration in
            await withCheckedContinuation { events.continuation.yield(.wait(duration, $0)) }
        }
        service.probe = { target in
            guard target == endpoint else { throw ProbeFailure.unexpectedLifecycle }
            return try await withCheckedThrowingContinuation { events.continuation.yield(.probe($0)) }
        }
        service.retryDelay = { .seconds([5, 10, 20, 40][min($0, 3)]) }
        var pageChecks = 0
        service.verifyRecoveredPage = { target in
            precondition(target == endpoint)
            pageChecks += 1
        }
        var losses = 0
        var recoveries = 0
        service.onLost = { losses += 1 }
        service.onRecovered = { target in
            precondition(target == endpoint)
            recoveries += 1
        }
        func clock(_ expected: Duration) async throws -> CheckedContinuation<Void, Never> {
            guard case .wait(let time, let completion) = await iterator.next(isolation: MainActor.shared),
                  time == expected else { throw ProbeFailure.backoff }
            return completion
        }
        func nextProbe() async throws -> CheckedContinuation<Endpoint.Lifecycle, any Error> {
            guard case .probe(let completion) = await iterator.next(isolation: MainActor.shared) else {
                throw ProbeFailure.unexpectedLifecycle
            }
            return completion
        }
        func miss() async throws {
            try await nextProbe().resume(throwing: URLError(.cannotConnectToHost))
        }

        service.selectWorkspace(endpoint)
        for _ in 0..<3 {
            let tick = try await clock(.seconds(5))
            guard losses == 0 else { throw ProbeFailure.falseLoss }
            tick.resume()
            try await miss()
        }
        let stale = try await nextProbe() // No second grace interval after confirmed loss.
        guard losses == 1, service.recovery == .reconnecting, service.publishingSession == nil,
              !service.shouldAttachOnSelection() else { throw ProbeFailure.lossUnnoticed }
        service.pauseRecovery()
        service.setSleeping(true)
        service.setForeground(false)
        stale.resume(returning: healthy)
        service.setSleeping(false)
        service.setForeground(true)
        await Task.yield()
        guard service.recovery == .paused, service.publishingSession == nil, recoveries == 0 else { throw ProbeFailure.backoff }

        guard !service.shouldAttachOnSelection() else { throw ProbeFailure.backoff }
        try await miss()
        for seconds in [5, 10, 20] {
            try await clock(.seconds(seconds)).resume()
            try await miss()
        }
        let delayed = try await clock(.seconds(40))
        service.setSleeping(true)
        delayed.resume()
        service.setSleeping(false)
        try await nextProbe().resume(returning: healthy)
        let normal = try await clock(.seconds(5))
        guard service.recovery == nil, service.publishingSession == endpoint, recoveries == 1, losses == 1, pageChecks == 1 else { throw ProbeFailure.backoff }

        // Cancellation must also win after the HTTP read succeeds, while WebKit is answering.
        service.lostAfter = 1
        normal.resume()
        try await miss()
        let pageReply = AsyncStream<CheckedContinuation<Void, Never>>.makeStream()
        var pages = pageReply.stream.makeAsyncIterator()
        service.verifyRecoveredPage = { _ in
            await withCheckedContinuation { pageReply.continuation.yield($0) }
        }
        try await nextProbe().resume(returning: healthy)
        guard let reply = await pages.next(isolation: MainActor.shared) else { throw ProbeFailure.backoff }
        service.selectWorkspace(Endpoint("https://wren.example"))
        reply.resume()
        await Task.yield()
        guard recoveries == 1 else { throw ProbeFailure.backoff }

        // A missing retained view is retryable, and a late page result cannot restore a deselected workspace.
        service.verifyRecoveredPage = nil
        service.selectWorkspace(endpoint)
        try await clock(.seconds(5)).resume()
        try await nextProbe().resume(throwing: ConnectionError.authentication)
        let retry = try await nextProbe()
        guard service.recovery == .unavailable else { throw ProbeFailure.lossUnnoticed }
        service.verifyRecoveredPage = { _ in
            await withCheckedContinuation { pageReply.continuation.yield($0) }
        }
        retry.resume(throwing: ConnectionError.authentication)
        guard let latePairing = await pages.next(isolation: MainActor.shared) else { throw ProbeFailure.backoff }
        service.selectWorkspace(nil)
        latePairing.resume()
        await Task.yield()
        guard recoveries == 1, service.publishingSession == endpoint else { throw ProbeFailure.backoff }

        service.verifyRecoveredPage = { _ in throw ConnectionError.authentication }
        for (error, phase) in [(ConnectionError.authentication, LocalService.Recovery.signIn), (.accessDenied, .denied)] {
            service.selectWorkspace(endpoint)
            try await clock(.seconds(5)).resume()
            try await nextProbe().resume(throwing: error)
            while service.recovery == nil { await Task.yield() }
            guard service.recovery == phase else { throw ProbeFailure.backoff }
        }
        service.selectWorkspace(endpoint)
        try await clock(.seconds(5)).resume()
        try await miss()
        let signedOut = try await nextProbe()
        service.selectWorkspace(nil)
        signedOut.resume(returning: healthy)
        await Task.yield()
        guard recoveries == 1, service.recovery == nil else { throw ProbeFailure.backoff }

        // A fast rotation needs no chooser. The retained tab then owns regular checks
        // and its authority never becomes a native publishing credential.
        let previousLosses = losses
        var pairedReads = 0
        service.verifyRecoveredPage = { target in
            precondition(target == endpoint)
            pairedReads += 1
        }
        service.selectWorkspace(endpoint)
        try await clock(.seconds(5)).resume()
        try await nextProbe().resume(throwing: ConnectionError.authentication)
        try await clock(.seconds(5)).resume()
        let next = try await clock(.seconds(5))
        guard losses == previousLosses, recoveries == 2, pairedReads == 2,
              service.publishingSession == nil, service.recovery == nil else { throw ProbeFailure.backoff }
        service.selectWorkspace(nil)
        next.resume()
        let renewed = try await service.start(monitoring: false)
        guard renewed.origin == endpoint.origin, renewed != endpoint, service.publishingSession == renewed
            else { throw ProbeFailure.unexpectedLifecycle }
        try await expectFixture(renewed)
    }

    /// 22 December, 02:53: launchd restarted the service without its session while the screen was locked. The open page
    /// was refused from then on, so it never learned of the update. The app hands it the new session, unasked.
    @MainActor static func renewBehindLockedScreen(_ service: LocalService) async throws {
        let endpoint = try await service.start(monitoring: false)
        var page = endpoint
        var losses = 0
        var recoveries = 0
        service.verifyRecoveredPage = { _ in _ = try await page.readLifecycle() }
        service.renewPageSession = { target, token in
            guard target == endpoint else { throw ProbeFailure.unexpectedLifecycle }
            page = Endpoint(target.origin.absoluteString + "/#token=" + token, loopback: true)!
        }
        service.onLost = { losses += 1 }
        service.onRecovered = { _ in recoveries += 1 }
        service.backgroundInterval = .milliseconds(50)
        service.probeInterval = .milliseconds(50)
        service.setForeground(false)
        service.selectWorkspace(endpoint)
        try await Task.sleep(for: .milliseconds(300))
        guard page == endpoint, recoveries == 0 else { throw ProbeFailure.falseLoss }

        try Data().write(to: URL(fileURLWithPath: "rotation"))
        for _ in 0..<100 where recoveries == 0 { try await Task.sleep(for: .milliseconds(50)) }
        guard recoveries == 1, losses == 0, service.recovery == nil, page != endpoint else {
            throw ProbeFailure.lossUnnoticed
        }
        try await expectFixture(page)
        // The person comes back: the same page goes on, without a sign-in.
        service.setForeground(true)
        try await Task.sleep(for: .milliseconds(300))
        guard losses == 0, recoveries == 1, service.recovery == nil else { throw ProbeFailure.falseLoss }
        // Behind the locked screen it is lost a second time: the page itself is the signed-in side by now.
        service.setForeground(false)
        page = Endpoint(endpoint.origin.absoluteString + "/#token=" + String(repeating: "z", count: 43), loopback: true)!
        for _ in 0..<100 where recoveries == 1 { try await Task.sleep(for: .milliseconds(50)) }
        try await expectFixture(page)
        // And a third time in front.
        service.setForeground(true)
        page = endpoint
        for _ in 0..<100 where recoveries == 2 { try await Task.sleep(for: .milliseconds(50)) }
        try await expectFixture(page)
        guard recoveries == 3, losses == 0, service.recovery == nil else { throw ProbeFailure.lossUnnoticed }
        service.selectWorkspace(nil)
    }

    /// Another computer is in the window: the app asks this Mac's hz about its own update, with no page between them.
    @MainActor static func asksAboutItsOwnUpdate(_ service: LocalService) async throws {
        func answers(_ status: Int, _ body: String) throws {
            try "\(status) \(body)".write(toFile: "answer", atomically: true, encoding: .utf8)
        }
        func app(_ version: String = "1.0", _ variant: String = "native", _ rest: String = #","may_restart":true"#) -> String {
            #"{"current":"2.0","desktop":{"version":"\#(version)","variant":"\#(variant)","behind":true\#(rest)}}"#
        }
        func asks(_ word: String? = nil) async -> Bool? { await service.appStatus(saying: word)?.mayRestart }
        func expect(_ holds: Bool, line: UInt = #line) throws {
            guard !holds else { return }
            FileHandle.standardError.write(Data("line \(line)\n".utf8))
            throw ProbeFailure.follows
        }
        service.expectedBackendVersion = "1.0"
        try answers(200, app())
        let early = await asks()
        try expect(early == nil && !service.asksForItself)  // hz never answered this app: it is not started for this
        let endpoint = try await service.start()
        try expect(!service.asksForItself)  // the page of this Mac's own workspace asks
        service.selectWorkspace(Endpoint("https://wren.example"))
        try expect(service.asksForItself)
        let may = await asks("away")
        try expect(may == true)
        for answer in [app("0.9"), app("1.0", "electron"), app("1.0", "native", ""), #"{"desktop":null}"#, "{}", "no"] {
            try answers(200, answer)  // another copy of the app, or an hz that leaves the restart to a page
            let other = await asks()
            try expect(other == nil)
        }
        for status in [403, 422, 500] {
            try answers(status, app())
            let refused = await asks()
            try expect(refused == nil)
        }
        try answers(409, "{}")
        let busy = await service.restartApp()
        try expect(!busy)
        // hz restarted without its session: it runs, so one attach reads the new one.
        try answers(200, app())
        try Data().write(to: URL(fileURLWithPath: "rotation"))
        let again = await asks()
        try expect(again == true)
        try answers(202, "{}")
        let accepted = await service.restartApp()
        try expect(accepted)
        try answers(0, "")  // hz has the request, and its answer is lost: the quit may come all the same
        let unanswered = await service.restartApp()
        try expect(unanswered)
        // While the app stays for whoever came back, a quit is refused and nothing of the app is let go.
        service.staysOpen = { true }
        try expect(service.applicationShouldTerminate(.shared) == .terminateCancel && service.asksForItself)
        service.staysOpen = { false }
        try answers(202, "{}")
        // A key never leaves this Mac: another computer is not even asked.
        let key = String(repeating: "k", count: 43)
        for address in ["https://wren.example/#token=" + key, "https://127.0.0.1:\(endpoint.origin.port ?? 0)/#token=" + key] {
            do {
                _ = try await Endpoint(address)!.readAppStatus(saying: nil)
                throw ProbeFailure.follows
            } catch ConnectionError.unverifiedWorkspace {}
            do {
                try await Endpoint(address)!.restartApp()
                throw ProbeFailure.follows
            } catch ConnectionError.unverifiedWorkspace {}
        }
        // hz stops: the app leaves it so (the test counts the attaches).
        guard let pid = Int32(try String(contentsOfFile: "service.pid", encoding: .utf8)) else { throw ProbeFailure.follows }
        kill(pid, SIGKILL)
        try FileManager.default.removeItem(atPath: "service.pid")  // no longer the test's to end
        try await Task.sleep(for: .milliseconds(200))
        let gone = await asks(), restarted = await service.restartApp()
        try expect(gone == nil && !restarted)
        try expect(service.applicationShouldTerminate(.shared) == .terminateNow)
    }

    /// The app attached before hz's update reached the service: the bridge is not open. It attaches once more to that
    /// one, or three times if it fails (`attaches` commands in all, the first included), and then to the one after it.
    @MainActor static func bridgeAfterUpdate(_ service: LocalService, attaches: Int) async throws {
        var served: [URL] = [], offered = 0
        service.browserBridge = (
            { offered += 1; return String(repeating: "\(offered)", count: 43) }, { served.append($0) }, { !served.isEmpty }
        )
        service.bridgeInterval = .milliseconds(20)
        func commands() -> Int {
            ((try? String(contentsOfFile: "argv", encoding: .utf8)) ?? "").split(separator: "\n").count
        }
        let endpoint = try await service.start(monitoring: false)
        for _ in 0..<200 where commands() < attaches { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(500))
        guard commands() == attaches, served.isEmpty else { throw ProbeFailure.unexpectedStartup }
        try Data().write(to: URL(fileURLWithPath: "updated"))
        for _ in 0..<200 where served.isEmpty { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(300))
        guard served == [endpoint.origin], commands() == attaches + 1, service.localSession == endpoint
            else { throw ProbeFailure.unexpectedStartup }
    }

    /// The second bridge, for agents: each token goes to its own socket, an hz that doesn't know the option gets the first
    /// one alone, and a place another app keeps is asked for again until that app is gone.
    @MainActor static func agentsBridge(_ service: LocalService, mode: String) async throws {
        var imports: [URL] = [], agents: [URL] = []
        service.browserBridge = ({ String(repeating: "t", count: 43) }, { imports.append($0) }, { !imports.isEmpty })
        service.agentsBridge = ({ String(repeating: "a", count: 43) }, { agents.append($0) }, { !agents.isEmpty })
        service.bridgeInterval = mode == "agents-kept" ? .milliseconds(20) : .seconds(60)
        service.keptLooks = .max
        let endpoint = try await service.start(monitoring: false)
        guard imports == [endpoint.origin], agents == (mode == "agents-new" ? [endpoint.origin] : []) else {
            throw ProbeFailure.unexpectedStartup
        }
        guard mode == "agents-kept" else { return }
        func commands() -> Int {
            ((try? String(contentsOfFile: "argv", encoding: .utf8)) ?? "").split(separator: "\n").count
        }
        for _ in 0..<200 where commands() < 2 { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(500))
        guard commands() == 2, agents.isEmpty else { throw ProbeFailure.unexpectedStartup }
        try Data().write(to: URL(fileURLWithPath: "quit"))
        service.keptLooks = 3
        for _ in 0..<200 where agents.isEmpty { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(300))
        guard agents == [endpoint.origin], commands() == 3 else { throw ProbeFailure.unexpectedStartup }
    }

    /// The service crashes (the probe kills the fixture's service); the app notices and attaches again.
    @MainActor static func reattachAfterLoss(_ service: LocalService) async throws {
        service.probeInterval = .milliseconds(100)
        var lost = false
        service.onLost = { lost = true }
        let first = try await service.start()
        try await expectFixture(first)
        guard let text = try? String(contentsOfFile: "service.pid", encoding: .utf8), let pid = Int32(text) else {
            throw ProbeFailure.unexpectedLifecycle
        }
        kill(pid, SIGKILL)
        for _ in 0..<50 where !lost { try await Task.sleep(for: .milliseconds(100)) }
        guard lost else { throw ProbeFailure.lossUnnoticed }
        let second = try await service.start()
        try await expectFixture(second)
        guard second.origin != first.origin else { throw ProbeFailure.unexpectedLifecycle }
        service.selectWorkspace(nil)
    }

    @MainActor static func expectFixture(_ endpoint: Endpoint) async throws {
        let state = try await endpoint.readLifecycle()
        guard state.instance == "fixture", state.version == "1.0", state.restartable == true else {
            throw ProbeFailure.unexpectedLifecycle
        }
    }

    enum ProbeFailure: Error {
        case spawnsAServer, unexpectedStartup, unexpectedLifecycle, serviceStopped, lossUnnoticed, falseLoss, backoff, follows
    }
}

/// Stands in for the app's push registration (ADR 0176), which `LocalService` forwards to; the probe tests the service.
@MainActor final class PushNotifications {
    static let shared = PushNotifications()
    func received(token: Data) {}
    func failed() {}
    func received(remote sealed: String, hint: String) async {}
}
