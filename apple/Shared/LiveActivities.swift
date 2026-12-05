import CryptoKit
import Foundation
#if os(iOS)
import ActivityKit
#endif

/// Live Activities (ADR 0182): the next meeting and a Heinzel at work. The system decodes an activity's state itself,
/// and no extension of ours runs first, so the state is `{e, k}` only: one blob sealed with the workspace's display key
/// and a hint of that key. The attributes carry an opaque id and the workspace's random activity scope, nothing more.
enum LiveKind: String, Sendable { case meeting, work }

struct LiveSealedState: Codable, Hashable, Sendable {
    let e: String
    let k: String
}

/// What an activity is: sealed state is bound to all three, so a blob opens only in the activity it was made for.
struct LiveIdentity: Hashable, Sendable {
    let kind: LiveKind
    let id: String
    let scope: String
}

struct MeetingContent: Codable, Equatable, Sendable {
    let title: String
    let start: Double
    var place: String? = nil
    var join: String? = nil

    var startDate: Date { Date(timeIntervalSince1970: start) }

    /// Only a plain https address is ever offered as a link to join.
    var joinURL: URL? {
        guard let join, join.utf8.count <= 1000, let url = URL(string: join), url.scheme == "https",
              url.host?.isEmpty == false, url.user == nil, url.password == nil else { return nil }
        return url
    }
}

struct WorkContent: Codable, Equatable, Sendable {
    enum Phase: String, Codable, Sendable { case working, done, waiting }

    let name: String
    /// The chat of the Heinzel shown, where a tap goes.
    var session: String? = nil
    var others: Int? = nil
    var doing: String? = nil
    let since: Double
    let phase: Phase
    var result: String? = nil
}

enum LiveSeal {
    /// ActivityKit bounds an activity's state at 4 KB.
    static let maxSealed = 3000

    static func hint(for key: SymmetricKey) -> String {
        var hash = SHA256()
        hash.update(data: Data("heinzel-live-hint\0".utf8))
        key.withUnsafeBytes { hash.update(bufferPointer: $0) }
        return Data(hash.finalize().prefix(12)).base64URL
    }

    private static func context(_ identity: LiveIdentity) -> Data {
        Data(["heinzel-live-v1", identity.kind.rawValue, identity.scope, identity.id].joined(separator: "\0").utf8)
    }

    static func seal(_ content: some Encodable, for identity: LiveIdentity, key: SymmetricKey) throws -> LiveSealedState {
        let box = try ChaChaPoly.seal(JSONEncoder().encode(content), using: key, authenticating: context(identity))
        let sealed = box.combined.base64URL
        guard sealed.utf8.count <= maxSealed else { throw PushError.malformed }
        return LiveSealedState(e: sealed, k: hint(for: key))
    }

    /// The content, or nil when this device cannot open it: the view then shows its generic line, never the blob.
    static func open<Content: Decodable>(_ type: Content.Type, _ state: LiveSealedState, for identity: LiveIdentity,
                                         key: SymmetricKey?) -> Content? {
        guard let key, state.k == hint(for: key), state.e.utf8.count <= maxSealed,
              let data = Data(base64URL: state.e), let box = try? ChaChaPoly.SealedBox(combined: data),
              let plain = try? ChaChaPoly.open(box, using: key, authenticating: context(identity)) else { return nil }
        return try? JSONDecoder().decode(type, from: plain)
    }
}

/// What the meeting activity says. `stale` is set by the system at the meeting's start (its stale date).
struct MeetingPresentation: Equatable {
    let title: String
    let detail: String?
    /// The start to count down to; nil once the meeting is on, or when the start is not known.
    let countdownTo: Date?
    let isNow: Bool
    let join: Bool
    let spoken: String

    init(_ content: MeetingContent?, stale: Bool, now: Date = .now,
         time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) {
        guard let content else {
            title = stale ? "Meeting" : "Meeting soon"
            detail = "Open Heinzel to see it"
            countdownTo = nil
            isNow = stale
            join = false
            spoken = stale ? "A meeting is starting now" : "A meeting is starting soon"
            return
        }
        title = String(content.title.prefix(120))
        let place = content.place.map { String($0.prefix(80)) }.flatMap { $0.isEmpty ? nil : $0 }
        let at = time(content.startDate)
        detail = place.map { "\(at) · \($0)" } ?? at
        isNow = stale || content.startDate <= now
        countdownTo = isNow ? nil : content.startDate
        join = content.joinURL != nil
        let when = isNow ? "now" : "at \(at)"
        spoken = "Meeting \(title), \(when)" + (place.map { ", \($0)" } ?? "")
    }
}

/// What the Heinzel at work activity says.
struct WorkPresentation: Equatable {
    let name: String
    let status: String
    let detail: String?
    /// Elapsed time is shown only while working.
    let since: Date?
    let phase: WorkContent.Phase?
    let spoken: String

    init(_ content: WorkContent?, stale: Bool) {
        guard let content else {
            name = "Heinzel"
            status = "Heinzel at work"
            detail = "Open Heinzel to see it"
            since = nil
            phase = nil
            spoken = "A Heinzel is at work"
            return
        }
        let base = String(content.name.prefix(40))
        let others = max(0, content.others ?? 0)
        name = others > 0 ? "\(base) +\(others)" : base
        phase = content.phase
        let who = others > 0 ? "\(base) and \(others) more" : base
        switch content.phase {
        case .working:
            // A state nothing renewed in time must not keep claiming that work goes on.
            status = stale ? "Open to refresh" : "Working"
            detail = content.doing.map { String($0.prefix(120)) }
            since = stale ? nil : Date(timeIntervalSince1970: content.since)
        case .done:
            status = "Done"
            detail = content.result.map { String($0.prefix(120)) }
            since = nil
        case .waiting:
            status = "Waiting for you"
            detail = content.result.map { String($0.prefix(120)) }
            since = nil
        }
        spoken = "\(who), \(status.lowercased())" + (detail.map { ", \($0)" } ?? "")
    }
}

/// Where a tap on an activity goes. Join carries only the activity's id: the app reads the address from the sealed
/// state, so no link outside it can make the app open anything.
enum LiveRoute {
    /// `workspace` is the widgets' scope of the activity's workspace, from its display key entry.
    static func work(_ content: WorkContent?, workspace: String?) -> URL {
        guard let session = content?.session, NativeRoute.isSessionID(session), let workspace
        else { return NativeRoute.workspace.url }
        return NativeRoute.chat(workspace: workspace, id: session).url
    }

    static func join(id: String) -> URL? {
        guard validID(id) else { return nil }
        return URL(string: "heinzel://app/join/\(id)")
    }

    static func joinID(_ url: URL) -> String? {
        guard url.scheme == "heinzel", url.host == "app", url.query == nil, url.fragment == nil,
              url.pathComponents.count == 3, url.pathComponents[1] == "join",
              validID(url.pathComponents[2]) else { return nil }
        return url.pathComponents[2]
    }

    static func validID(_ id: String) -> Bool { id.wholeMatch(of: /[A-Za-z0-9_-]{1,64}/) != nil }
}

#if os(iOS)
struct MeetingActivity: ActivityAttributes {
    typealias ContentState = LiveSealedState
    let id: String
    let scope: String

    var identity: LiveIdentity { LiveIdentity(kind: .meeting, id: id, scope: scope) }

    func open(_ state: LiveSealedState, keys: LiveDisplayKeyStore? = .current) -> MeetingContent? {
        LiveSeal.open(MeetingContent.self, state, for: identity, key: keys?.load(scope: scope)?.key)
    }
}

struct WorkActivity: ActivityAttributes {
    typealias ContentState = LiveSealedState
    let id: String
    let scope: String

    var identity: LiveIdentity { LiveIdentity(kind: .work, id: id, scope: scope) }

    func open(_ state: LiveSealedState, keys: LiveDisplayKeyStore? = .current) -> WorkContent? {
        LiveSeal.open(WorkContent.self, state, for: identity, key: keys?.load(scope: scope)?.key)
    }

    /// The widgets' scope of this activity's workspace, known only to this device.
    var workspace: String? { LiveDisplayKeyStore.current?.load(scope: scope)?.workspace }
}
#endif
