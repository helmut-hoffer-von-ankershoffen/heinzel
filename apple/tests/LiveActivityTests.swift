import CryptoKit
import Foundation

// Standalone probe of Live Activities (ADR 0182): a state sealed by Python opens here, anything else shows the generic
// line, the display key is a file made once, and the views' words and tap routes are what they claim. No app, no network.
@main
struct LiveActivityTests {
    struct Fixture: Decodable {
        let label: String
        let scope: String
        let id: String
        let content: MeetingContent
        let state: LiveSealedState
    }

    static func main() throws {
        let path = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "apple/tests/fixtures/live-sealed.json"
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(contentsOf: URL(fileURLWithPath: path)))
        let key = SymmetricKey(data: SHA256.hash(data: Data(fixture.label.utf8)))
        let identity = LiveIdentity(kind: .meeting, id: fixture.id, scope: fixture.scope)
        try theSealedFixtureOpens(fixture, key: key, identity: identity)
        try theDisplayKeyIsAFileMadeOnce()
        meetingWords(fixture.content)
        workWords()
        tapRoutes(fixture)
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
