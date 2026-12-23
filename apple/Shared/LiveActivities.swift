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
    /// The countdown object this activity counts for; the views then draw the countdown instead of the meeting.
    var attention: AttentionObject? = nil

    var startDate: Date { Date(timeIntervalSince1970: start) }

    /// Only a plain https address is ever offered as a link to join.
    var joinURL: URL? {
        guard let join = join ?? attention?.next?.join, join.utf8.count <= 1000, let url = URL(string: join), url.scheme == "https",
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

/// What the countdown's Live Activity says and offers (ADR 0182), from hz's object and this device's clock.
struct CountdownPresentation: Equatable {
    struct Button: Equatable, Identifiable {
        let title: String
        let act: AttentionAct
        /// Runs from the Lock Screen without unlocking; otherwise it opens the app on a preview.
        let inPlace: Bool
        /// hz's one filled button.
        var primary = false
        /// Whether it also accepts the invitation.
        var accept = false
        var id: String { act.rawValue }
    }

    /// The acts the system runs from the Lock Screen in the app's process; the others need the app: a link, minutes to
    /// pick or a message to approve.
    static let inPlace: Set<AttentionAct> = [.onmyway, .ended, .gonext, .arrived, .back, .accept, .tentative, .break, .focus, .stay]
    /// How many buttons of the row fit beside the sound on the narrowest iPhone.
    static let most = 3

    enum Clock: Equatable {
        case down(Date)
        /// Past the target: counts up from it.
        case up(Date)
        case at(String)
        case none
    }

    let shown: AttentionPresentation
    let headline: String
    /// Nil once the object is done or missed: then only the line shows.
    let detail: String?
    /// The end of `detail`: when it starts, and whether that is a maybe or not answered. A long title gives way to it.
    let detailEnd: String
    let clock: Clock
    let buttons: [Button]
    /// Said where Join will appear.
    let waiting: String?
    /// The mute state when hz offers muting.
    let muted: Bool?
    let spoken: String

    /// Points of the Heinzel per stage, on the Lock Screen and in the Dynamic Island's compact form.
    var heinzelSize: Double { counting ? [24, 30, 36, 44, 48, 48][shown.stage] : 22 }
    var compactSize: Double { counting ? [20, 22, 24, 26, 28, 28][shown.stage] : 20 }
    private let counting: Bool

    /// Join is offered from this long before the start, as hz offers it.
    static let joinLead = 600

    init(_ object: AttentionObject, now: Date = .now,
         time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) {
        // It stands on a locked screen: a private meeting has no title there.
        let object = object.veiled(.alone, opened: false)
        let shown = AttentionPresentation(object, now: now, time: time)
        let target = Date(timeIntervalSince1970: TimeInterval(object.target))
        let start = object.nextStart ?? object.target
        let before = object.mode == .free || object.mode == .going
        let joinable = shown.live && before && object.next?.joinURL != nil
        self.shown = shown
        counting = shown.live && object.mode != .going
        headline = shown.live
            ? "\(Self.named(object.speaker.name)) · \(Self.lasting(object, time) ?? shown.headline)" : shown.line
        detail = shown.live ? shown.detail : nil
        let when = " · " + time(Date(timeIntervalSince1970: TimeInterval(start)))
        detailEnd = detail.flatMap { line in line.range(of: when, options: .backwards).map { String(line[$0.lowerBound...]) } } ?? ""
        clock = !shown.live ? .none
            : object.mode == .going ? .at(time(Date(timeIntervalSince1970: TimeInterval(start))))
            : now < target ? .down(target) : .up(target)

        // hz's row in its order; what does not fit here is in the app. A message from an older hz needs the app too.
        let row = object.sight
        buttons = !shown.live ? [] : row.prefix(Self.most).compactMap { choice in
            guard let act = choice.known, let title = AttentionWords.text(choice.word) else { return nil }
            return Button(title: title, act: act, inPlace: Self.inPlace.contains(act), primary: choice.primary,
                          accept: choice.accept)
        }
        waiting = joinable && object.mode == .going && object.choice(.join)?.enabled != true && object.either == nil
            ? "Join opens at \(time(Date(timeIntervalSince1970: TimeInterval(start - Self.joinLead))))" : nil
        muted = shown.live && object.allows(.mute) ? object.muted : nil
        spoken = headline + (detail.map { ", \($0)" } ?? "")
    }

    /// The Heinzel's name, short enough to leave the time its place at every text size.
    static func named(_ name: String) -> String {
        name.count <= 16 ? name : name.prefix(15).trimmingCharacters(in: .whitespaces) + "…"
    }

    /// The line of a live countdown. The system draws it once and keeps that drawing until it is removed (see `grace`),
    /// so it names the time and holds before, at and after it: never the minutes left. The clock counts by itself.
    private static func lasting(_ object: AttentionObject, _ time: (Date) -> String) -> String? {
        let target = time(Date(timeIntervalSince1970: TimeInterval(object.target)))
        return switch object.mode {
        case .going: nil
        case .free where object.unanswered: "Not answered yet."
        case .free: object.told ? "They know: you join at \(target)." : "Start at \(target)."
        case .meetNone, .meetFollow: "Time is up at \(target)."
        }
    }

    /// The latest time hz can still serve the cached countdown (_attention.plan).
    /// A missed meeting keeps its normal window. An explicit answer has a shorter one.
    static func expiredOffline(_ object: AttentionObject, now: Date) -> Bool {
        let last = Double(object.target) + 15 * 60
        if let done = object.done, done.kind != .missed {
            return now.timeIntervalSince1970 >= min(last, Double(done.at) + 30)
        }
        return now.timeIntervalSince1970 >= last
    }

    /// How long a live countdown stays on the Lock Screen after its target. Its buttons work until then.
    static let grace: TimeInterval = 2 * 60
    /// How long an explicit answer (joined, declined, ended, missed) leaves it.
    static let answerGrace: TimeInterval = 30

    /// When the system removes a live countdown on its own: the grace after its target, on the way after the start.
    static func dismissal(_ object: AttentionObject, now: Date, grace: TimeInterval? = nil) -> Date {
        let last = object.mode == .going ? max(object.target, object.nextStart ?? object.target) : object.target
        return Date(timeIntervalSince1970: Double(last) + (grace ?? Self.grace))
    }

    /// The activity started last. One the person dismissed stays away; one the system removed at `dismissal` comes
    /// back when the countdown was made longer after that.
    struct Started: Equatable {
        let id: String
        let dismissal: Date

        init(id: String, dismissal: Date) {
            self.id = id
            self.dismissal = dismissal
        }

        init?(_ stored: String?) {
            guard let parts = stored?.split(separator: " "), parts.count == 2, let time = Double(parts[1]) else { return nil }
            self.init(id: String(parts[0]), dismissal: Date(timeIntervalSince1970: time))
        }

        var stored: String { "\(id) \(dismissal.timeIntervalSince1970)" }

        func allows(_ other: String, until: Date, now: Date) -> Bool {
            other != id || (now >= dismissal && until > dismissal)
        }
    }

    /// What to do with the activity for a newer object.
    enum Step: Equatable {
        case keep
        /// It still runs: give it this content and let the system remove it then.
        case update(until: Date)
        case start(until: Date)
        /// It was ended with a date, which the system never changes again: a new one takes its place. Where the system
        /// allows none (the app is not in front) the old one stays, or goes at once when `orRemove`.
        case replace(until: Date, orRemove: Bool)

        /// What to remember as started last once the step was made; `began`: the system took the new activity. An
        /// answered card went by our own hand, not the person's: undone later, the countdown may show again.
        func remembered(_ before: Started?, id: String, began: Bool) -> Started? {
            switch self {
            case .keep, .update: before
            case .replace(_, orRemove: true): nil
            case .start(let until), .replace(let until, orRemove: false): began ? Started(id: id, dismissal: until) : before
            }
        }
    }

    /// `ended` is the revision an ended activity still shows, nil when there is none.
    static func step(_ object: AttentionObject, id: String, running: Bool, ended: Int?, started: Started?, now: Date,
                     grace: TimeInterval? = nil) -> Step {
        let dismissal = dismissal(object, now: now, grace: grace)
        let live = AttentionPresentation(object, now: now).live && dismissal > now
        let until = live ? dismissal : now.addingTimeInterval(answerGrace)
        if running { return .update(until: until) }
        if let ended { return ended == object.rev ? .keep : .replace(until: until, orRemove: !live) }
        return live && started?.allows(id, until: dismissal, now: now) ?? true ? .start(until: dismissal) : .keep
    }

    /// The instant to draw for: a stale activity was last drawn before its target, so it is drawn as of the redraw
    /// time at the earliest and never reads as before it.
    static func drawn(_ object: AttentionObject, now: Date = .now, stale: Bool) -> Date {
        stale ? max(now, redraw(object)) : now
    }

    /// When the system should draw the activity once more without the app: at the target, or when Join opens.
    static func redraw(_ object: AttentionObject) -> Date {
        let epoch = object.mode == .going ? (object.nextStart ?? object.target) - joinLead : object.target
        return Date(timeIntervalSince1970: TimeInterval(epoch))
    }

    /// The redraw still to come; none once it is past. An activity that begins stale is never shown: On my way on the
    /// Lock Screen took the card away, with the room, the time and Join on it.
    static func staleDate(_ object: AttentionObject, now: Date) -> Date? {
        let next = redraw(object)
        return next > now ? next : nil
    }
}

extension AttentionObject {
    /// The buttons a Lock Screen or a notification shows, in order. While several meetings start then and nobody chose,
    /// none of them has a Join there: ending the running one, then "Choose…", which opens them all in the app.
    var sight: [AttentionChoice] {
        guard let either else { return row.filter { $0.enabled && !$0.more } }
        var open = either.filter { $0.enabled && !$0.more && $0.known != nil && AttentionWords.text($0.word) != nil }
            .map { AttentionChoice($0.known!, $0.word, tells: $0.tells) }
        open.insert(AttentionChoice(.choose, "which", primary: true), at: open.first?.known == .ended ? 1 : 0)
        return open
    }
}

extension LiveSeal {
    /// The countdown's state. A link may be long: rather a countdown without the other meeting's link, then without
    /// the way there, than none.
    static func countdown(_ object: AttentionObject, for identity: LiveIdentity, key: SymmetricKey) throws -> LiveSealedState {
        var packed = object.packed
        let smaller: [(inout AttentionObject) -> Void] = [
            { _ in }, { $0.also?.join = nil }, { $0.next?.place = nil; $0.next?.address = nil }, { $0.next?.join = nil },
        ]
        for (index, cut) in smaller.enumerated() {
            cut(&packed)
            let content = MeetingContent(title: "", start: Double(object.nextStart ?? object.target), attention: packed)
            do { return try seal(content, for: identity, key: key) } catch where index < smaller.count - 1 {}
        }
        throw PushError.malformed
    }
}

/// A meeting this device can open the link of without hz.
struct AttentionLinked: Codable, Equatable, Identifiable {
    let title: String
    let start: Int
    let url: URL
    let other: Bool
    var id: String { url.absoluteString }
}

extension AttentionObject {
    /// The next meeting as an opaque mark, hz's own name for it: a button made for one never opens another or goes to it.
    /// From an hz that names none, by its start and its link, else its title.
    var mark: String? {
        guard let next else { return nil }
        if let id = next.id, !id.isEmpty { return id }
        let name = next.joinURL?.absoluteString ?? AttentionPresentation.short(next.title)
        return SHA256.hash(data: Data("\(nextStart ?? target) \(name)".utf8)).prefix(8)
            .map { String(format: "%02x", $0) }.joined()
    }

    /// What this copy knows a link for: the next meeting, and the other one at its start.
    var links: [AttentionLinked] {
        guard done == nil else { return [] }
        let start = nextStart ?? target
        return [next.flatMap { next in next.joinURL.map { AttentionLinked(title: next.title, start: start, url: $0, other: false) } },
                also.flatMap { also in also.joinURL.map { AttentionLinked(title: also.title, start: also.start, url: $0, other: true) } }]
            .compactMap { $0 }
    }

    /// What an activity or a kept copy shows and its buttons need, nothing twice: titles as long as a line shows them,
    /// one place, and none of what only a window with room for it draws.
    var packed: AttentionObject {
        var packed = self
        packed.current?.title = AttentionPresentation.short(current?.title ?? "")
        packed.next?.title = AttentionPresentation.short(next?.title ?? "")
        packed.also?.title = AttentionPresentation.short(also?.title ?? "")
        if next?.placeLine != nil || next?.address != nil { packed.next?.place = nil }
        packed.also?.placeLine = nil
        (packed.prices, packed.after, packed.followed, packed.extended) = (nil, nil, nil, nil)
        packed.either = either?.filter { !$0.more }
        return packed
    }

    /// Whether a button for `act`, made for the meeting `mark`, still means this countdown. Ending, staying longer and
    /// muting are about the running one. Of the next one only hz's own name tells: without it nothing is done, for
    /// another meeting can have the same start, title and link.
    func means(_ act: AttentionAct, mark: String?) -> Bool {
        if [.ended, .extend, .mute, .skip].contains(act) { return true }
        guard let next else { return mark == nil }
        guard let id = next.id, !id.isEmpty else { return false }
        return mark == id
    }

    enum JoinTap: Equatable { case open(URL), choose }

    /// What a tapped Join does with the newest copy: it opens the meeting the button was made for (`mark`), else it asks.
    static func tapped(_ newest: AttentionObject?, mark: String?) -> JoinTap {
        guard let newest, newest.done == nil, newest.either == nil, let url = newest.next?.joinURL,
              mark == nil || mark == newest.mark else { return .choose }
        return .open(url)
    }
}

extension AttentionOverlap {
    /// Every one of them with a link: more than the countdown itself names when three begin together.
    var links: [AttentionLinked] {
        options.compactMap { option in
            option.joinURL.map { AttentionLinked(title: AttentionPresentation.short(option.title), start: option.start, url: $0, other: true) }
        }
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

    /// A countdown button that needs the app: it only ever opens a preview of the act, for the object it names and the
    /// next meeting (`mark`) it was drawn for.
    static func attention(id: String, act: AttentionAct, meeting: String?) -> URL? {
        guard validID(id), opensApp(act), meeting.map(validID) ?? true else { return nil }
        return URL(string: "heinzel://app/attention/\(id)/\(act.rawValue)" + (meeting.map { "/\($0)" } ?? ""))
    }

    static func attentionAct(_ url: URL) -> (id: String, act: AttentionAct, meeting: String?)? {
        let parts = url.pathComponents
        guard url.scheme == "heinzel", url.host == "app", url.query == nil, url.fragment == nil,
              (4...5).contains(parts.count), parts[1] == "attention", parts.dropFirst(4).allSatisfy(validID), validID(parts[2]),
              let act = AttentionAct(rawValue: parts[3]), opensApp(act) else { return nil }
        return (parts[2], act, parts.count == 5 ? parts[4] : nil)
    }

    private static func opensApp(_ act: AttentionAct) -> Bool { [.join, .late, .extend, .decline, .tell, .directions, .choose].contains(act) }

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
