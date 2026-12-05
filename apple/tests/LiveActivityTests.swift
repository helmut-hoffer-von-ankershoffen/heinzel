import CryptoKit
import Foundation

// Standalone probe of Live Activities (ADR 0182): a state sealed by Python opens here, anything else shows the generic
// line, the display key is a file made once, and the views' words and tap routes are what they claim. No app, no network.
@main
struct LiveActivityTests {
    final class Center: AttentionNoticeCenter, @unchecked Sendable {
        var pending: [String: AttentionNotice] = ["other.notice": AttentionNotice(
            identifier: "other.notice", date: .now, title: "", body: "", sound: .none, category: nil, object: "o")]
        func pendingNotices() async -> [String] { Array(pending.keys) }
        func removeNotices(_ identifiers: [String], delivered: Bool) { identifiers.forEach { pending[$0] = nil } }
        func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws {
            precondition(seconds >= 1)
            pending[notice.identifier] = notice
        }
    }

    static let target = 1_796_637_600

    static func object(_ mode: AttentionMode, muted: Bool = false, skip: Bool = false,
                       can: [String]? = nil, done: AttentionObject.Done? = nil) -> AttentionObject {
        AttentionObject(
            id: "a1", rev: 1, mode: mode, target: target, nextStart: mode == .meetNone ? nil : target,
            current: mode == .free || mode == .going ? nil : .init(title: "Roadmap sync"),
            next: mode == .meetNone ? nil : .init(title: "Supplier review", join: "https://meet.example.com/x"),
            speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: muted, skip: skip, done: done,
            can: can ?? (mode == .free ? ["late", "decline", "mute", "skip"]
                : mode == .meetNone ? ["ended", "extend", "mute", "skip"]
                : mode == .going ? ["mute", "skip"] : ["gonext", "extend", "mute", "skip"]))
    }

    static func at(_ minute: Int) -> Date { Date(timeIntervalSince1970: TimeInterval(target + minute * 60)) }

    static func countdownViews() throws {
        func shown(_ object: AttentionObject, _ minute: Int) -> CountdownPresentation {
            CountdownPresentation(object, now: at(minute), time: { _ in "11:00" })
        }
        func titles(_ countdown: CountdownPresentation) -> [String] { countdown.buttons.map(\.title) }
        let free = shown(object(.free), -10)
        precondition(free.headline == "Mina · Supplier review at 11:00." && titles(free) == ["Running late", "Can't attend"])
        precondition(free.clock == .down(at(0)) && free.buttons.allSatisfy { !$0.inPlace } && free.muted == false)
        precondition(titles(shown(object(.free), -1)) == ["Join", "Running late", "Can't attend"])
        precondition(shown(object(.free), 1).clock == .up(at(0)) && shown(object(.free), 1).shown.colour == .red)
        let alone = shown(object(.meetNone), -2)
        precondition(titles(alone) == ["Ended", "Extend"] && alone.buttons.map(\.inPlace) == [true, false])
        precondition(alone.shown.colour == .amber && alone.heinzelSize == 36)
        let follow = shown(object(.meetFollow, muted: true), -5)
        precondition(titles(follow) == ["Go to next", "Stay longer"] && follow.buttons[0].inPlace && follow.muted == true)
        precondition(titles(shown(object(.meetFollow, can: ["ended", "extend"]), -5)) == ["Ended", "Stay longer"])
        let going = shown(object(.going), -5)
        precondition(going.buttons.isEmpty && going.waiting == "Join opens at 11:00" && going.clock == .at("11:00"))
        precondition(titles(shown(object(.going), -1)) == ["Join"] && shown(object(.going), -1).waiting == nil)
        precondition(CountdownPresentation.redraw(object(.going)) == at(-1))
        precondition(CountdownPresentation.redraw(object(.free)) == at(0))
        let done = shown(object(.meetNone, done: .init(kind: .ended, at: target)), 0)
        precondition(done.buttons.isEmpty && done.clock == .none && done.detail == nil && done.muted == nil)
        precondition(done.headline == "Roadmap sync ended 11:00.")
        let missed = shown(object(.free), 5)
        precondition(missed.headline == "Missed: Supplier review. Recorded." && missed.buttons.isEmpty)
        // The object travels sealed inside the activity's state.
        let key = SymmetricKey(size: .bits256)
        let identity = LiveIdentity(kind: .meeting, id: "countdown-a1", scope: String(repeating: "e", count: 64))
        let content = MeetingContent(title: "Supplier review", start: Double(target), attention: object(.meetFollow))
        let state = try LiveSeal.seal(content, for: identity, key: key)
        precondition(LiveSeal.open(MeetingContent.self, state, for: identity, key: key) == content)
        precondition(!state.e.contains("Supplier"))
        for act in [AttentionAct.join, .late, .extend, .decline] {
            let route = LiveRoute.attentionAct(LiveRoute.attention(id: "a1", act: act)!)
            precondition(route?.id == "a1" && route?.act == act)
        }
        // No link ever acts by itself.
        for act in [AttentionAct.mute, .skip, .gonext, .ended] {
            precondition(LiveRoute.attention(id: "a1", act: act) == nil)
            precondition(LiveRoute.attentionAct(URL(string: "heinzel://app/attention/a1/\(act.rawValue)")!) == nil)
        }
    }

    static func countdownNotices() async {
        let plan = AttentionNotifications.plan(object(.free), now: at(-10), time: { _ in "11:00" })
        precondition(plan.map(\.date) == [-5, -2, -1, 0, 2].map(at))
        precondition(plan.map(\.body) == ["Supplier review in 5 minutes.", "2 minutes. Time to get up.",
                                         "One minute. They are waiting.", "Now.", "2 min late."])
        precondition(plan.map(\.sound) == [.standard, .standard, .standard, .tap, .standard])
        precondition(plan.map(\.category) == ["free", "free", "join", "join", "join"].map { "heinzel.attention." + $0 })
        let follow = AttentionNotifications.plan(object(.meetFollow), now: at(-3), time: { _ in "11:00" })
        precondition(follow.count == 4 && follow.allSatisfy { $0.sound == .tap && $0.category == AttentionNotifications.followCategory })
        precondition(AttentionNotifications.plan(object(.free, muted: true), now: at(-10)).allSatisfy { $0.sound == .none })
        for silent in [object(.meetNone), object(.going), object(.free, skip: true),
                       object(.free, done: .init(kind: .declined, at: target))] {
            precondition(AttentionNotifications.plan(silent, now: at(-10)).isEmpty)
        }
        var invited = object(.free)
        invited.quiet = true
        precondition(AttentionNotifications.plan(invited, now: at(-10)).isEmpty, "an unanswered invitation never notifies")
        let center = Center()
        await AttentionNotifications.sync(object(.meetFollow), center: center, now: at(-10))
        precondition(center.pending.count == 6)
        // Go to next cancels what was scheduled and leaves everyone else's alone.
        await AttentionNotifications.sync(object(.going), center: center, now: at(-4))
        precondition(Array(center.pending.keys) == ["other.notice"])
        let identifier = plan[0].identifier
        let pressed = AttentionNotifications.response(
            identifier: identifier, action: AttentionNotifications.actionIdentifier(.gonext), object: "a1")
        precondition(pressed?.id == "a1" && pressed?.act == .gonext)
        let tapped = AttentionNotifications.response(identifier: identifier, action: "default", object: "a1")
        precondition(tapped != nil && tapped?.act == nil)
        precondition(AttentionNotifications.response(identifier: "other.notice", action: "default", object: "a1") == nil)
    }

    struct Fixture: Decodable {
        let label: String
        let scope: String
        let id: String
        let content: MeetingContent
        let state: LiveSealedState
    }

    static func main() async throws {
        let path = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "apple/tests/fixtures/live-sealed.json"
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(contentsOf: URL(fileURLWithPath: path)))
        let key = SymmetricKey(data: SHA256.hash(data: Data(fixture.label.utf8)))
        let identity = LiveIdentity(kind: .meeting, id: fixture.id, scope: fixture.scope)
        try theSealedFixtureOpens(fixture, key: key, identity: identity)
        try theDisplayKeyIsAFileMadeOnce()
        meetingWords(fixture.content)
        workWords()
        tapRoutes(fixture)
        try countdownViews()
        await countdownNotices()
        print("live activity probe passed")
    }

    static func theSealedFixtureOpens(_ fixture: Fixture, key: SymmetricKey, identity: LiveIdentity) throws {
        func open(_ state: LiveSealedState, _ identity: LiveIdentity, _ key: SymmetricKey?) -> MeetingContent? {
            LiveSeal.open(MeetingContent.self, state, for: identity, key: key)
        }
        precondition(LiveSeal.hint(for: key) == fixture.state.k)
        precondition(open(fixture.state, identity, key) == fixture.content)
        let own = try LiveSeal.seal(fixture.content, for: identity, key: key)
        precondition(open(own, identity, key) == fixture.content && !own.e.contains("Design"))
        // No key, another key, a bad blob, or another activity, kind or workspace: nothing opens.
        precondition(open(fixture.state, identity, nil) == nil)
        precondition(open(fixture.state, identity, SymmetricKey(size: .bits256)) == nil)
        for blob in ["", "not base64!", "AAAA", String(fixture.state.e.dropLast(4))] {
            precondition(open(LiveSealedState(e: blob, k: fixture.state.k), identity, key) == nil, blob)
        }
        for other in [
            LiveIdentity(kind: .work, id: identity.id, scope: identity.scope),
            LiveIdentity(kind: .meeting, id: "meeting-2", scope: identity.scope),
            LiveIdentity(kind: .meeting, id: identity.id, scope: String(repeating: "b", count: 64)),
        ] { precondition(open(fixture.state, other, key) == nil) }
        let huge = MeetingContent(title: String(repeating: "x", count: 4000), start: 0)
        precondition((try? LiveSeal.seal(huge, for: identity, key: key)) == nil)
        // The state is these two keys and nothing else.
        let wire = try JSONSerialization.jsonObject(with: JSONEncoder().encode(own)) as! [String: Any]
        precondition(Set(wire.keys) == ["e", "k"])
    }

    static func theDisplayKeyIsAFileMadeOnce() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = LiveDisplayKeyStore(directory: directory)
        let scope = String(repeating: "c", count: 64)
        precondition(store.find(workspace: scope) == nil)
        let entry = store.loadOrCreate(workspace: scope)!
        // The scope Apple and the relay read is random, not the workspace's guessable digest.
        precondition(entry.scope != scope && entry.workspace == scope && entry.scope.count == 64)
        precondition(store.loadOrCreate(workspace: scope)!.scope == entry.scope)
        let loaded = store.load(scope: entry.scope)!
        precondition(loaded.key == entry.key && loaded.workspace == scope)
        let second = store.loadOrCreate(workspace: String(repeating: "d", count: 64))!
        precondition(second.scope != entry.scope && second.key != entry.key)
        let excluded = try directory.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup
        precondition(excluded == true)
        precondition(store.loadOrCreate(workspace: "../escape") == nil && store.load(scope: "../escape") == nil)
        store.delete(workspace: scope)
        precondition(store.load(scope: entry.scope) == nil && store.load(scope: second.scope) != nil)
    }

    static func meetingWords(_ content: MeetingContent) {
        let time: (Date) -> String = { _ in "14:30" }
        let ahead = MeetingPresentation(content, stale: false, now: Date(timeIntervalSince1970: 400), time: time)
        precondition(ahead.title == "Design review" && ahead.detail == "14:30 · Room Linden" && ahead.join)
        precondition(ahead.countdownTo == content.startDate && !ahead.isNow)
        precondition(ahead.spoken == "Meeting Design review, at 14:30, Room Linden")
        // Stale, or past the start, reads "Now".
        for shown in [
            MeetingPresentation(content, stale: true, now: Date(timeIntervalSince1970: 400), time: time),
            MeetingPresentation(content, stale: false, now: Date(timeIntervalSince1970: 1001), time: time),
        ] { precondition(shown.isNow && shown.countdownTo == nil && shown.spoken.contains("now")) }
        let generic = MeetingPresentation(nil, stale: false)
        precondition(generic.title == "Meeting soon" && generic.countdownTo == nil && !generic.join)
        precondition(generic.spoken == "A meeting is starting soon")
        precondition(MeetingPresentation(nil, stale: true).isNow)
        for refused in ["http://meet.example.com/x", "heinzel://app/workspace", "https://a@evil.example", "https:///x"] {
            precondition(MeetingContent(title: "t", start: 0, join: refused).joinURL == nil, refused)
        }
    }

    static func workWords() {
        var content = WorkContent(name: "Ada", others: 2, doing: "Reading", since: 100, phase: .working)
        let working = WorkPresentation(content, stale: false)
        precondition(working.name == "Ada +2" && working.status == "Working" && working.detail == "Reading")
        precondition(working.since == Date(timeIntervalSince1970: 100))
        precondition(working.spoken == "Ada and 2 more, working, Reading")
        let old = WorkPresentation(content, stale: true)
        precondition(old.status == "Open to refresh" && old.since == nil)
        content = WorkContent(name: "Ada", since: 100, phase: .done, result: "Summary ready")
        let done = WorkPresentation(content, stale: false)
        precondition(done.name == "Ada" && done.status == "Done" && done.detail == "Summary ready" && done.since == nil)
        content = WorkContent(name: "Ada", since: 100, phase: .waiting)
        precondition(WorkPresentation(content, stale: false).spoken == "Ada, waiting for you")
        let generic = WorkPresentation(nil, stale: false)
        precondition(generic.status == "Heinzel at work" && generic.spoken == "A Heinzel is at work")
    }

    static func tapRoutes(_ fixture: Fixture) {
        let session = "hz-01J00000000000000000000000"
        let content = WorkContent(name: "Ada", session: session, since: 0, phase: .working)
        precondition(LiveRoute.work(content, workspace: fixture.scope) == NativeRoute.chat(workspace: fixture.scope, id: session).url)
        precondition(LiveRoute.work(nil, workspace: fixture.scope) == NativeRoute.workspace.url)
        precondition(LiveRoute.work(content, workspace: nil) == NativeRoute.workspace.url)
        precondition(LiveRoute.joinID(LiveRoute.join(id: "meeting-1")!) == "meeting-1")
        precondition(LiveRoute.join(id: "a/b") == nil)
        for other in ["heinzel://app/workspace", "heinzel://app/join/", "heinzel://app/join/a?u=https://x",
                      "https://app/join/a", "heinzel://app/join/a/b"] {
            precondition(LiveRoute.joinID(URL(string: other)!) == nil, other)
        }
    }
}
