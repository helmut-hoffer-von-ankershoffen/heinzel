// The Mac app's own question to this Mac's hz about its update, minute by minute on a clock of the test.
import AppKit
import Foundation

@MainActor final class TestClock {
    private(set) var now = Date(timeIntervalSince1970: 1_800_000_000)
    private var sleepers: [(id: UUID, due: Date, wake: CheckedContinuation<Void, any Error>)] = []

    func wait(_ time: Duration) async throws {
        let id = UUID(), due = now.addingTimeInterval(time / .seconds(1))
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (wake: CheckedContinuation<Void, any Error>) in
                if Task.isCancelled { wake.resume(throwing: CancellationError()) } else { sleepers.append((id, due, wake)) }
            }
        } onCancel: {
            Task { @MainActor in
                guard let index = self.sleepers.firstIndex(where: { $0.id == id }) else { return }
                self.sleepers.remove(at: index).wake.resume(throwing: CancellationError())
            }
        }
    }

    func pass(_ seconds: TimeInterval) async {
        let end = now.addingTimeInterval(seconds)
        await settle()
        while let index = sleepers.indices.filter({ sleepers[$0].due <= end }).min(by: { sleepers[$0].due < sleepers[$1].due }) {
            let next = sleepers.remove(at: index)
            now = max(now, next.due)
            next.wake.resume()
            await settle()
        }
        now = end
    }

    func settle() async { for _ in 0..<60 { await Task.yield() } }
}

/// An app in the background with another computer in its window, whose hz has just been updated, unless a test says else.
@MainActor final class Desk {
    let clock = TestClock()
    let follower = AppFollower()
    let start: Date
    var remote = true, seen = false, accepts = true
    var hz: AppUpdate? = AppUpdate(behind: true, mayRestart: true)
    var use = AppUse.free
    var questions: [(at: TimeInterval, word: AppUse?)] = []
    var looks = 0
    var restarts: [TimeInterval] = []
    var notes = 0
    var times: [TimeInterval] { questions.map(\.at) }
    private var time: TimeInterval { clock.now.timeIntervalSince(start) }

    init() {
        start = clock.now
        follower.wait = { [clock] in try await clock.wait($0) }
        follower.clock = { [clock] in clock.now }
        follower.asks = { self.remote }
        follower.seen = { self.seen }
        follower.update = { word in self.questions.append((self.time, word)); return self.hz }
        follower.use = { self.looks += 1; return self.seen ? .seen : self.use }
        follower.restart = { self.restarts.append(self.time); return self.accepts }
        follower.leave = { self.notes += 1 }
        follower.start()
    }

    func show(_ shown: Bool) { seen = shown; follower.windowsChanged() }
}

@main struct AppFollowerTests {
    static func check(_ holds: Bool, _ what: @autoclosure () -> String, line: UInt = #line) {
        guard !holds else { return }
        FileHandle.standardError.write(Data("line \(line): \(what())\n".utf8))
        exit(1)
    }

    @MainActor static func main() async {
        await asksSeldom()
        await asksWhenHidden()
        await sleeps()
        await staysWithoutAnAnswer()
        await restarts()
        await staysInUse()
        await staysForWhoeverComesBack()
        await takesNoForAnAnswer()
        await looksInOrder()
        returnsOnce()
        print("PASS")
    }

    @MainActor static func asksSeldom() async {
        let desk = Desk()
        desk.hz = AppUpdate(behind: false, mayRestart: false)
        await desk.clock.pass(3600)
        check(desk.times == stride(from: 120, through: 3600, by: 300).map(TimeInterval.init), "asked at \(desk.times)")
        check(desk.looks == 0 && desk.restarts.isEmpty, "an app that is not old was looked at")

        // This Mac's own workspace is in the window: its page asks, and the app does not.
        let own = Desk()
        own.remote = false
        await own.clock.pass(3600)
        check(own.questions.isEmpty && own.restarts.isEmpty, "the app asked beside its own page")
        own.remote = true
        await own.clock.pass(300)
        check(own.questions.count == 1, "another computer came into the window: \(own.times)")
    }

    @MainActor static func asksWhenHidden() async {
        let desk = Desk()
        desk.hz = AppUpdate(behind: false, mayRestart: false)
        desk.show(true)
        await desk.clock.pass(200)  // asked at 120
        desk.show(false)
        await desk.clock.pass(39)
        check(desk.times == [120], "two questions within two minutes: \(desk.times)")
        await desk.clock.pass(1)
        check(desk.times == [120, 240], "asked at \(desk.times)")
        desk.show(true)
        await desk.clock.pass(200)
        desk.show(false)
        await desk.clock.pass(0)
        check(desk.times == [120, 240, 440], "hidden, and not asked at once: \(desk.times)")
        // Windows that come and go all the time cost no more than one question in two minutes.
        for _ in 0..<600 {
            desk.show(true)
            await desk.clock.pass(1)
            desk.show(false)
            await desk.clock.pass(1)
        }
        check(desk.times.count <= 3 + 10, "asked \(desk.times.count) times")
        check(zip(desk.times, desk.times.dropFirst()).allSatisfy { $1 - $0 >= 120 }, "asked at \(desk.times)")
    }

    @MainActor static func sleeps() async {
        let desk = Desk()
        await desk.clock.pass(60)
        desk.follower.setSleeping(true)
        desk.show(true)
        desk.show(false)  // the screen goes dark
        await desk.clock.pass(8 * 3600)
        check(desk.questions.isEmpty && desk.restarts.isEmpty, "asked while the Mac slept: \(desk.times)")
        desk.follower.setSleeping(false)
        await desk.clock.pass(119)
        check(desk.questions.isEmpty, "hz may be starting too")
        await desk.clock.pass(1)
        check(desk.questions.count == 1, "asked at \(desk.times)")
    }

    @MainActor static func staysWithoutAnAnswer() async {
        let desk = Desk()  // hz does not run, or is too old to say
        desk.hz = nil
        await desk.clock.pass(24 * 3600)
        check(desk.questions.count == 288 && desk.questions.allSatisfy { $0.word == nil }, "asked \(desk.questions.count) times")
        check(desk.looks == 0 && desk.restarts.isEmpty, "restarted on no answer")
    }

    @MainActor static func restarts() async {
        let desk = Desk()
        await desk.clock.pass(149)
        check(desk.restarts.isEmpty, "not unused for 30 seconds yet")
        await desk.clock.pass(1)
        check(desk.restarts == [150] && desk.looks == 2, "restarted at \(desk.restarts) after \(desk.looks) looks")
        desk.show(true)
        desk.show(false)
        await desk.clock.pass(300)
        check(desk.restarts.count == 1 && desk.times.count == 1, "asked again while hz closes the app: \(desk.times)")
        desk.follower.closing()
        check(desk.notes == 1, "the place of the window was not noted")
        // hz did not do it after all: the app looks again, and whoever quits it then only quits it.
        await desk.clock.pass(299)
        desk.hz = AppUpdate(behind: true, mayRestart: false)
        await desk.clock.pass(2)
        desk.follower.closing()
        check(desk.notes == 1 && desk.times.count == 2, "\(desk.notes) notes, asked at \(desk.times)")

        let quit = Desk()
        await quit.clock.pass(130)
        quit.follower.closing()
        check(quit.notes == 0, "a person quit the app")
    }

    @MainActor static func staysInUse() async {
        let words: [AppUse] = [.unknown, .typing, .sound, .text, .draft, .dialog, .desktop, .seen, .call, .meeting, .download,
                               .silent, .away]
        for word in words {
            let desk = Desk()
            desk.use = word
            await desk.clock.pass(3600)
            check(desk.restarts.isEmpty, "restarted over \(word)")
            check(desk.questions.dropFirst().allSatisfy { $0.word == word }, "hz was not told of \(word)")
            desk.use = .free
            await desk.clock.pass(330)
            check(desk.restarts.count == 1, "\(word) is over")

            let begins = Desk()
            await begins.clock.pass(140)  // free at the first look
            begins.use = word
            await begins.clock.pass(100)
            check(begins.restarts.isEmpty, "\(word) began within the 30 seconds")
        }
        let held = Desk()  // hz waits itself: for the download, a chat, a meeting, or because someone cancelled
        held.hz = AppUpdate(behind: true, mayRestart: false)
        held.use = .call
        await held.clock.pass(3600)
        check(held.restarts.isEmpty && held.questions.last?.word == .call, "restarted although hz waits")
    }

    @MainActor static func staysForWhoeverComesBack() async {
        let desk = Desk()
        await desk.clock.pass(130)
        desk.show(true)
        await desk.clock.pass(5)
        desk.show(false)
        await desk.clock.pass(60)
        check(desk.restarts.isEmpty, "somebody had just looked")
        await desk.clock.pass(80)
        check(desk.restarts == [270], "hidden at 135, asked at 240: \(desk.restarts)")

        let watched = Desk()
        watched.show(true)
        await watched.clock.pass(3600)
        check(watched.restarts.isEmpty, "restarted in front of somebody")

        let switched = Desk()  // to this Mac's own workspace, whose page decides from then on
        await switched.clock.pass(130)
        switched.remote = false
        await switched.clock.pass(3600)
        check(switched.restarts.isEmpty, "restarted beside its own page")
    }

    @MainActor static func takesNoForAnAnswer() async {
        let desk = Desk()
        desk.accepts = false
        await desk.clock.pass(150)
        desk.follower.closing()
        check(desk.restarts == [150] && desk.notes == 0, "hz refused, nothing closes")
        await desk.clock.pass(599)
        check(desk.times.count == 1, "asked again at \(desk.times)")
        await desk.clock.pass(31)
        check(desk.restarts == [150, 780], "tried at \(desk.restarts)")
    }

    @MainActor static func looksInOrder() async {
        var asked: [String] = []
        func answer(own: AppUse? = nil, surfaces: Bool = false, page: AppUse? = .free, returns: Bool = true) async -> AppUse {
            asked = []
            return await AppUseQuestions(own: { asked.append("own"); return own },
                                         surfaces: { asked.append("surfaces"); return surfaces },
                                         page: { asked.append("page"); return page },
                                         returns: { asked.append("returns"); return returns }).answer()
        }
        let call = await answer(own: .call)
        check(call == .call && asked == ["own"], "\(call), asked \(asked)")
        let typed = await answer(surfaces: true)
        check(typed == .desktop && asked == ["own", "surfaces"], "\(typed), asked \(asked)")
        let silent = await answer(page: .silent)
        check(silent == .silent && asked == ["own", "surfaces", "page"], "\(silent), asked \(asked)")
        let away = await answer(returns: false)
        check(away == .away, "\(away)")
        let none = await answer(page: nil, returns: false)
        check(none == .free, "no workspace in the window: \(none)")
        let free = await answer()
        check(free == .free && asked == ["own", "surfaces", "page", "returns", "own"], "\(free), asked \(asked)")

        for word in ["free", "typing", "sound", "text", "draft", "dialog"] {
            check(AppUse.page(word) == AppUse(rawValue: word), "the page's word \(word)")
        }
        check(AppUse.page(nil) == .silent, "a page that says nothing")
        for word in ["", "restart", "seen", "away", "FREE", "free "] {
            check(AppUse.page(word) == .unknown, "a page can't say \(word)")
        }
    }

    @MainActor static func returnsOnce() {
        let suite = "team.heinzel.follower-test.\(ProcessInfo.processInfo.processIdentifier)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let note = WorkspaceReturn(address: "https://wren.example", closed: false, at: now)
        note.keep(in: defaults)
        check(WorkspaceReturn.take(from: defaults, now: now.addingTimeInterval(90)) == note, "the note was not there")
        check(WorkspaceReturn.take(from: defaults, now: now.addingTimeInterval(90)) == nil, "the note counted twice")
        for late in [3600.0, -1] {
            note.keep(in: defaults)
            check(WorkspaceReturn.take(from: defaults, now: now.addingTimeInterval(late)) == nil, "counted after \(late) s")
            check(defaults.data(forKey: WorkspaceReturn.key) == nil, "an old note stayed")
        }
    }
}
