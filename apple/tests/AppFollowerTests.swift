// The Mac app's own question to this Mac's hz about its update, minute by minute on a clock of the test.
import AppKit
import Foundation

@MainActor final class TestClock {
    /// The Mac sleeps, so the app waits for nothing.
    var asleep = false
    private(set) var now = Date(timeIntervalSince1970: 1_800_000_000)
    private var sleepers: [(id: UUID, due: Date, wake: CheckedContinuation<Void, any Error>)] = []

    func wait(_ time: Duration) async throws {
        let id = UUID(), due = now.addingTimeInterval(time / .seconds(1))
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (wake: CheckedContinuation<Void, any Error>) in
                if Task.isCancelled { wake.resume(throwing: CancellationError()) } else { sleepers.append((id, due, wake)) }
            }
        } onCancel: {
            MainActor.assumeIsolated {  // at once, so whoever is on the list is still waiting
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

    /// Until the app waits for this clock again, however long a busy Mac takes over that. The turns after it are for
    /// what else the app does at once, such as a look after a visit.
    func settle() async {
        let end = ContinuousClock.now + .seconds(20)
        while sleepers.isEmpty, !asleep {
            AppFollowerTests.check(ContinuousClock.now < end, "the app does not wait for its next look")
            await Task.yield()
        }
        for _ in 0..<60 { await Task.yield() }
    }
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
    var slept: TimeInterval = 0
    var times: [TimeInterval] { questions.map(\.at) }
    private var time: TimeInterval { clock.now.timeIntervalSince(start) }

    init() {
        start = clock.now
        follower.wait = { [clock] in try await clock.wait($0) }
        follower.clock = { [clock] in clock.now }
        follower.awake = { self.time - self.slept }
        follower.asks = { self.remote }
        follower.seen = { self.seen }
        follower.update = { word in self.questions.append((self.time, word)); return self.hz }
        follower.own = { self.seen ? .seen : nil }
        follower.use = { self.looks += 1; return self.seen ? .seen : self.use }
        follower.restart = { self.restarts.append(self.time); return self.accepts }
        follower.leave = { self.notes += 1 }
        follower.start()
    }

    func show(_ shown: Bool) { seen = shown; follower.windowsChanged() }

    func setSleeping(_ sleeping: Bool) {
        clock.asleep = sleeping
        follower.setSleeping(sleeping)
    }

    /// The Mac sleeps for so long, after the restart was accepted.
    func sleep(_ seconds: TimeInterval) async {
        setSleeping(true)
        slept += seconds
        await clock.pass(seconds)
        setSleeping(false)
    }

    /// Asked to quit, by hz's installer or by a person; whether the app ends.
    func quits(installer: Bool) -> Bool {
        guard !follower.staysOpen(installer: installer) else { return false }
        follower.closing()
        return true
    }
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
        await isWaitedFor()
        await restarts()
        await refusesTheInstallersQuit()
        knowsTheInstaller()
        await staysInUse()
        await staysForWhoeverComesBack()
        await takesNoForAnAnswer()
        await looksInOrder()
        await holdsItself()
        returnsOnce()
        notesTheWindow()
        await goesBack()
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
        desk.setSleeping(true)
        desk.show(true)
        desk.show(false)  // the screen goes dark
        await desk.clock.pass(8 * 3600)
        check(desk.questions.isEmpty && desk.restarts.isEmpty, "asked while the Mac slept: \(desk.times)")
        desk.setSleeping(false)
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

    /// On a busy Mac a look takes longer than any number of turns: the test's clock must not run on without the app.
    @MainActor static func isWaitedFor() async {
        let desk = Desk()
        let answer = desk.follower.update
        desk.follower.update = { word in
            try? await Task.sleep(for: .milliseconds(20))
            return await answer(word)
        }
        desk.hz = nil
        await desk.clock.pass(3600)
        check(desk.times == stride(from: 120, through: 3600, by: 300).map(TimeInterval.init), "asked at \(desk.times)")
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
        check(desk.quits(installer: true) && desk.notes == 1, "the place of the window was not noted")
        // hz did not do it after all: the app looks again, and whoever quits it then only quits it.
        await desk.clock.pass(299)
        desk.hz = AppUpdate(behind: true, mayRestart: false)
        await desk.clock.pass(2)
        check(desk.quits(installer: true) && desk.notes == 1 && desk.times.count == 2,
              "\(desk.notes) notes, asked at \(desk.times)")

        let quit = Desk()
        await quit.clock.pass(130)
        check(quit.quits(installer: true) && quit.notes == 0, "someone ran the installer, the app had asked for nothing")
    }

    /// hz prepares the new app for a while before it asks the old one to quit.
    @MainActor static func refusesTheInstallersQuit() async {
        func accepted() async -> Desk {
            let desk = Desk()
            await desk.clock.pass(150)
            check(desk.restarts == [150], "restarted at \(desk.restarts)")
            return desk
        }
        let person = await accepted()
        person.show(true)
        check(person.quits(installer: false) && person.notes == 0, "a person, the Dock or a logout quits the app at once")

        let back = await accepted()
        back.show(true)
        await back.clock.pass(20)
        check(!back.quits(installer: true) && back.notes == 0, "it closed in front of somebody")
        check(back.quits(installer: true) && back.notes == 0, "that restart is over: the next one is somebody else's")

        let playing = await accepted()  // from a desktop widget, with no window at all
        playing.follower.own = { .sound }
        check(!playing.quits(installer: true), "the music stopped")

        let left = await accepted()
        left.show(true)
        left.use = .draft
        await left.clock.pass(5)
        left.show(false)
        check(!left.follower.staysOpen(installer: false), "a person quits it")
        await left.clock.pass(5)
        check(!left.quits(installer: true), "what somebody just wrote is lost")

        let unsure = await accepted()
        unsure.show(true)
        unsure.show(false)
        check(!unsure.quits(installer: true), "nobody knows yet what was left there")

        let glance = await accepted()
        glance.show(true)
        await glance.clock.pass(5)
        glance.show(false)
        await glance.clock.pass(1)
        check(glance.quits(installer: true) && glance.notes == 1, "somebody only looked")

        let slow = await accepted()  // the first visit's answer comes after the second began
        slow.follower.use = { slow.show(true); slow.show(false); slow.follower.use = { .draft }; return .free }
        slow.show(true)
        slow.show(false)
        await slow.clock.pass(1)
        check(!slow.quits(installer: true), "an answer about the visit before counted")

        let asleep = await accepted()
        await asleep.sleep(8 * 3600)
        asleep.show(true)
        check(!asleep.quits(installer: true), "the Mac slept between the request and the quit")
        let noted = await accepted()
        await noted.sleep(8 * 3600)
        await noted.clock.pass(300)
        check(noted.times.count == 1, "asked beside a restart under way: \(noted.times)")
        check(noted.quits(installer: true) && noted.notes == 1, "the place of the window was not noted after a sleep")
    }

    /// hz's installer quits the app through osascript; nobody else's quit is taken for it.
    @MainActor static func knowsTheInstaller() {
        let installer = Process()
        installer.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        installer.arguments = ["-e", "delay 60"]
        do { try installer.run() } catch { check(false, "\(error)") }
        let known = AppFollower.runsScripts(installer.processIdentifier)
        installer.terminate()
        installer.waitUntilExit()
        check(known, "the installer was not recognised")
        check(!AppFollower.runsScripts(installer.processIdentifier), "a sender that is gone")
        check(!AppFollower.runsScripts(ProcessInfo.processInfo.processIdentifier), "another app's quit")
        check(!AppFollower.installerQuits(), "Cmd-Q sends no event")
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
        await held.clock.pass(3600)
        check(held.restarts.isEmpty && held.questions.last?.word == .free, "restarted although hz waits")
        let ends = Desk()  // in use at the first look, free at the second: not unused for 30 seconds
        ends.use = .typing
        await ends.clock.pass(140)
        ends.use = .free
        await ends.clock.pass(60)
        check(ends.restarts.isEmpty, "in use 10 seconds before: restarted at \(ends.restarts)")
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

        let during = Desk()  // while the page answers for the second time, which takes seconds
        during.follower.use = {
            during.looks += 1
            if during.looks == 2 { during.show(true); during.show(false) }
            return .free
        }
        await during.clock.pass(200)
        check(during.looks == 2 && during.restarts.isEmpty, "somebody was there at the last look: \(during.restarts)")
        await during.clock.pass(80)
        check(during.restarts == [270], "asked again at 240: \(during.restarts)")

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
        check(desk.quits(installer: true) && desk.restarts == [150] && desk.notes == 0, "hz refused, nothing closes")
        await desk.clock.pass(599)
        check(desk.times.count == 1, "asked again at \(desk.times)")
        await desk.clock.pass(31)
        check(desk.restarts == [150, 780], "tried at \(desk.restarts)")
    }

    @MainActor static func looksInOrder() async {
        var asked: [String] = []
        func answer(own: AppUse? = nil, surfaces: Bool = false, page: AppUse? = .free, known: Bool = true,
                    signsIn: Bool = true) async -> AppUse {
            asked = []
            return await AppUseQuestions(own: { asked.append("own"); return own },
                                         surfaces: { asked.append("surfaces"); return surfaces },
                                         page: { asked.append("page"); return page },
                                         known: { asked.append("known"); return known },
                                         signsIn: { asked.append("signsIn"); return signsIn }).answer()
        }
        let call = await answer(own: .call)
        check(call == .call && asked == ["own"], "\(call), asked \(asked)")
        let typed = await answer(surfaces: true)
        check(typed == .desktop && asked == ["own", "surfaces"], "\(typed), asked \(asked)")
        let silent = await answer(page: .silent)
        check(silent == .silent && asked == ["own", "surfaces", "page"], "\(silent), asked \(asked)")
        let forgotten = await answer(known: false), away = await answer(signsIn: false)
        check(forgotten == .away && away == .away, "\(forgotten), \(away)")
        let none = await answer(page: nil, known: false, signsIn: false)
        check(none == .free, "no workspace in the window: \(none)")
        let free = await answer()
        check(free == .free && asked == ["own", "surfaces", "page", "known", "signsIn", "own"], "\(free), asked \(asked)")

        for word in ["free", "typing", "sound", "text", "draft", "dialog"] {
            check(AppUse.page(word) == AppUse(rawValue: word), "the page's word \(word)")
        }
        check(AppUse.page(nil) == .silent, "a page that says nothing")
        for word in ["", "restart", "seen", "away", "FREE", "free "] {
            check(AppUse.page(word) == .unknown, "a page can't say \(word)")
        }
    }

    /// Everything the app knows of itself holds the restart off, whatever another computer's page says.
    @MainActor static func holdsItself() async {
        let none = AppFacts(seen: false, opening: false, dialog: false, microphone: false, plays: false, meeting: false,
                            downloads: false, received: false, unsent: false)
        check(none.use == nil, "nothing is in use: \(String(describing: none.use))")
        let facts: [(WritableKeyPath<AppFacts, Bool>, AppUse)] = [
            (\.seen, .seen), (\.opening, .unknown), (\.dialog, .dialog), (\.microphone, .call), (\.plays, .sound),
            (\.meeting, .meeting), (\.downloads, .download), (\.received, .draft), (\.unsent, .draft),
        ]
        check(facts.count == Mirror(reflecting: none).children.count, "a fact without a test")
        for (fact, word) in facts {
            var app = none
            app[keyPath: fact] = true
            for page in [AppUse.free, nil] {  // another computer's page that says "free", or no page at all
                let said = await AppUseQuestions(own: { app.use }, surfaces: { false }, page: { page }, known: { true },
                                                 signsIn: { true }).answer()
                check(said == word, "\(fact) gave \(said)")
            }
        }
        for (lost, records, says, word) in [(true, true, "free", AppUse.away), (false, true, "free", .call),
                                            (false, false, "sound", .sound), (false, false, "free", .free)] {
            let said = await AppUse.page(lost: lost, records: records, says: { says })
            check(said == word, "a page that says \(says), lost \(lost), records \(records): \(said)")
        }
    }

    @MainActor static func notesTheWindow() {
        let wren = URL(string: "https://wren.example")!, here = URL(string: "http://127.0.0.1:8737")!
        func note(_ origin: URL? = wren, open: Bool = false, hidden: Bool = false, menuBarItem: Bool = true) -> WorkspaceReturn {
            .note(origin: origin, open: open, hidden: hidden, menuBarItem: menuBarItem)
        }
        check(note().address == "https://wren.example" && note(here).address == nil && note(nil).address == nil,
              "only another computer's address")
        check(note().closed && !note(open: true).closed, "a closed window stays closed")
        check(!note(hidden: true).closed, "hidden with Cmd-H: its window is there")
        check(!note(menuBarItem: false).closed, "without a menu bar item nobody would find it")
    }

    @MainActor static func goesBack() async {
        let link = UUID()
        final class Window { var opened: [String] = [], waits: [Duration] = [], pending: UUID?, page = 0, arrives = 9, seen = false }
        func go(_ window: Window, during: @escaping (Window) -> Void = { _ in }) async {
            await WayBack(
                open: { address, keeping in
                    window.opened.append(address)
                    if keeping != window.pending { window.pending = nil }  // as `connectRecent`: what is not named is dropped
                    window.page += 1
                },
                link: { window.pending },
                arrived: { window.opened.count >= window.arrives },
                place: { [window.page] },
                taken: { window.seen },
                wait: { window.waits.append($0); during(window) }
            ).go(to: "https://wren.example")
        }
        let first = Window()
        (first.arrives, first.pending) = (1, link)
        await go(first)
        check(first.opened == ["https://wren.example"] && first.waits.isEmpty, "opened \(first.opened)")
        check(first.pending == link, "a link somebody clicked meanwhile was dropped")
        let never = Window()
        await go(never)
        check(never.opened.count == 3 && never.waits == [.seconds(20), .seconds(60)], "\(never.opened), \(never.waits)")
        let elsewhere = Window(), looked = Window()
        await go(elsewhere) { $0.page += 1 }
        await go(looked) { $0.seen = true }
        check(elsewhere.opened.count == 1 && looked.opened.count == 1, "taken away from somebody")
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
