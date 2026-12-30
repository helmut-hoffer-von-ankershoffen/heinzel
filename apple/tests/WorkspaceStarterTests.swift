import Foundation

/// A fake local service. Each attach answers from `script`, one entry per call; the last entry repeats.
/// `restart` flips the service to what `afterRestart` says (a stale service becomes current).
@MainActor
private final class FakeService {
    enum Answer { case ready, notRunning, recovering, busy, pending, unreadable, stale, missingCLI, failed }
    var script: [Answer]
    var afterRestart: Answer?
    var restartResult: Result<Void, WorkspaceStartFailure> = .success(())
    private(set) var attaches = 0
    private(set) var restarts = 0
    private(set) var delays: [Duration] = []
    private(set) var states: [WorkspaceStartState] = []

    init(_ script: [Answer], afterRestart: Answer? = nil) {
        self.script = script
        self.afterRestart = afterRestart
    }

    func record(delay: Duration) { delays.append(delay) }
    func record(state: WorkspaceStartState) { states.append(state) }

    func attach() -> Result<String, WorkspaceStartFailure> {
        let answer = script[min(attaches, script.count - 1)]
        attaches += 1
        switch answer {
        case .ready: return .success("session")
        case .notRunning: return .failure(.notRunning("the service did not become ready"))
        case .recovering:
            let reason = Data("Can't attach: Waiting for an update or its recovery".utf8)
            return .failure(.fromAttach(status: 1, stderr: reason))
        case .busy: return .failure(.installationBusy)
        case .pending: return .failure(.installationPending)
        case .unreadable: return .failure(.installationUnreadable)
        case .stale: return .failure(.stale(running: "0.9.60", expected: "0.9.74"))
        case .missingCLI: return .failure(.missingCLI)
        case .failed: return .failure(.failed("port 8765 is taken"))
        }
    }

    func restart() -> Result<Void, WorkspaceStartFailure> {
        restarts += 1
        if let afterRestart { script = [afterRestart]; attaches = 0 }
        return restartResult
    }

    func starter(policy: WorkspaceStartPolicy = .standard) -> WorkspaceStarter<String> {
        let starter = WorkspaceStarter<String>(
            driver: .init(attach: { self.attach() }, restart: { self.restart() }), policy: policy)
        starter.wait = { delay in self.record(delay: delay) }
        starter.onState = { state in self.record(state: state) }
        return starter
    }
}

private func expect(_ condition: Bool, _ message: String) {
    guard condition else { print("FAIL: \(message)"); exit(1) }
}

@main struct WorkspaceStarterTests {
    @MainActor static func main() async {
        await ready()
        await notRunningThenStarting()
        await notRunningNeedsRestart()
        await recoveryIsNotRestarted()
        await staleVersionIsRestarted()
        await staleVersionThatSurvivesRestart()
        await inUseWaitsThenReady()
        await pendingJournalNamesItself()
        await unreadableRecordNamesItself()
        await neverReady()
        await missingCLIGivesUpAtOnce()
        await failedKeepsTheReason()
        await oneShotPolicy()
        versions()
        attachOutput()
        print("PASS: the workspace starter")
    }

    @MainActor static func ready() async {
        let fake = FakeService([.ready])
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.attaches == 1 && fake.restarts == 0 && fake.delays.isEmpty, "ready: one attach")
        expect(fake.states == [.attaching(attempt: 1, of: 8), .ready], "ready states: \(fake.states)")
    }

    @MainActor static func notRunningThenStarting() async {
        let fake = FakeService([.notRunning, .ready])
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.attaches == 2 && fake.restarts == 0, "starting service is waited for")
        expect(fake.delays == [.seconds(1)], "first backoff is 1 s: \(fake.delays)")
        let shown = fake.states.compactMap(\.progressText)
        expect(shown.contains { $0.contains("Trying again in 1 s (attempt 1 of 8)") }, "visible waiting state: \(shown)")
    }

    @MainActor static func notRunningNeedsRestart() async {
        let fake = FakeService([.notRunning, .notRunning, .ready])
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.restarts == 1, "an unresponsive service is restarted once")
        expect(fake.states.contains { if case .restarting = $0 { true } else { false } }, "restart is visible")
    }

    @MainActor static func recoveryIsNotRestarted() async {
        let fake = FakeService([.recovering, .recovering, .ready])
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.restarts == 0, "recovery finishes without a restart")
        let shown = fake.states.compactMap(\.progressText)
        expect(shown.contains { $0.contains("Waiting for an update or its recovery") }, "visible recovery")
    }

    @MainActor static func staleVersionIsRestarted() async {
        let fake = FakeService([.stale], afterRestart: .ready)
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.restarts == 1 && fake.delays.isEmpty, "stale: restart, no pause")
        let shown = fake.states.compactMap(\.progressText).joined(separator: "|")
        expect(shown.contains("runs 0.9.60, this app is 0.9.74"), "stale text names both versions: \(shown)")
    }

    @MainActor static func staleVersionThatSurvivesRestart() async {
        let fake = FakeService([.stale])
        do {
            _ = try await fake.starter().run()
            expect(false, "stale that never updates must fail")
        } catch let error as WorkspaceStartError {
            expect(fake.restarts == 2 && error.failure == .stale(running: "0.9.60", expected: "0.9.74"), "stale gives up after 2 restarts")
            expect(error.localizedDescription.contains("0.9.60") && error.localizedDescription.contains("hz ui restart"), "text: \(error.localizedDescription)")
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func inUseWaitsThenReady() async {
        let fake = FakeService([.busy, .busy, .busy, .ready])
        let session = try? await fake.starter().run()
        expect(session == "session" && fake.restarts == 0, "an installer in use is waited for, never restarted")
        expect(fake.delays == [.seconds(1), .seconds(2), .seconds(4)], "bounded backoff grows: \(fake.delays)")
    }

    @MainActor static func pendingJournalNamesItself() async {
        let fake = FakeService([.pending])
        do { _ = try await fake.starter().run(); expect(false, "must fail") } catch let error as WorkspaceStartError {
            let text = error.localizedDescription
            expect(text.contains("desktop-installation-journal.json") && text.contains("hz app install --flavor=swift"), text)
            expect(!text.contains("in use"), "no misleading in-use text: \(text)")
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func unreadableRecordNamesItself() async {
        let fake = FakeService([.unreadable])
        do { _ = try await fake.starter().run(); expect(false, "must fail") } catch let error as WorkspaceStartError {
            expect(error.localizedDescription.contains("desktop-owned-cli.json"), error.localizedDescription)
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func neverReady() async {
        let fake = FakeService([.notRunning])
        do { _ = try await fake.starter().run(); expect(false, "must fail") } catch let error as WorkspaceStartError {
            expect(fake.attaches == 8 && error.attempts == 8, "bounded at 8 attempts: \(fake.attaches)")
            expect(fake.restarts == 2, "at most two restarts: \(fake.restarts)")
            expect(fake.delays.allSatisfy { $0 <= .seconds(15) }, "no delay beyond 15 s")
            expect(error.localizedDescription.contains("after 8 attempts") && error.localizedDescription.contains("hz ui status"), error.localizedDescription)
            expect(fake.states.last == .failed(.notRunning("the service did not become ready"), attempts: 8), "final state is the error")
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func missingCLIGivesUpAtOnce() async {
        let fake = FakeService([.missingCLI])
        do { _ = try await fake.starter().run(); expect(false, "must fail") } catch let error as WorkspaceStartError {
            expect(fake.attaches == 1 && fake.delays.isEmpty && error.failure == .missingCLI, "no retry without an hz")
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func failedKeepsTheReason() async {
        let fake = FakeService([.failed])
        do { _ = try await fake.starter().run(); expect(false, "must fail") } catch let error as WorkspaceStartError {
            expect(error.localizedDescription.contains("port 8765 is taken"), error.localizedDescription)
        } catch { expect(false, "unexpected \(error)") }
    }

    @MainActor static func oneShotPolicy() async {
        let fake = FakeService([.notRunning, .ready])
        do { _ = try await fake.starter(policy: .once).run(); expect(false, "once must not retry") } catch {
            expect(fake.attaches == 1 && fake.restarts == 0, "one attach")
        }
    }

    static func versions() {
        expect(WorkspaceVersion.isOlder("0.9.60", than: "0.9.74"), "older")
        expect(WorkspaceVersion.isOlder("0.9.9", than: "0.9.10"), "numeric, not textual")
        expect(!WorkspaceVersion.isOlder("0.9.74", than: "0.9.74"), "equal")
        expect(!WorkspaceVersion.isOlder("0.10.0", than: "0.9.74"), "newer")
        expect(!WorkspaceVersion.isOlder("dev", than: "0.9.74"), "unknown is never stale")
        expect(!WorkspaceVersion.isOlder("0.9.74.dev1", than: "0.9.74"), "suffix is never stale")
    }

    static func attachOutput() {
        func failure(_ text: String, _ status: Int32? = 1) -> WorkspaceStartFailure {
            .fromAttach(status: status, stderr: Data(text.utf8))
        }
        expect(failure("Can't attach: The owned job has not reported a matching ready web server.")
            == .notRunning("The owned job has not reported a matching ready web server."), "not ready")
        expect(failure("\u{1B}[1mCan't attach:\u{1B}[0m port 8765 is taken") == .failed("port 8765 is taken"), "plain failure")
        expect(failure("", 1) == .notRunning("hz ui attach exited with status 1 and no message"), "silent exit")
        let pending = failure("Can't attach: The web launcher transition is incomplete (the port 8737 is still taken); "
            + "its exact recovery fences and user data were kept. Retry `hz ui install --port 8737`.")
        let shown = pending.explanation(attempts: 8)
        expect(shown.contains("hz ui install --port 8737") && !shown.contains("Run hz ui attach"),
               "an interrupted launcher change names its exact command: \(shown)")
    }
}
