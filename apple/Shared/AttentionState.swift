import Foundation

/// The meeting countdown as hz serves it (`GET /api/_web/attention`) and what a client shows for it at a given
/// instant. hz keeps the object with absolute times; stage, line, colour and sound come from this device's clock, so
/// no per-step push is needed. Lines and the sound table are the ones of the attention prototype.
enum AttentionMode: String, Codable, Sendable {
    case free, going
    case meetNone = "meet-none"
    case meetFollow = "meet-follow"
}

enum AttentionAct: String, Codable, Sendable, CaseIterable {
    case join, late, decline, ended, gonext, extend, mute, skip
    /// On the way to a meeting somewhere: going, no longer counted down; its organiser is told after a draft.
    case onmyway
    /// I'm there; not going yet after all; tell them I'm coming (a draft first); accept or maybe an invitation.
    case arrived, back, tell, accept, tentative
    /// The device's own act: opens the way to the next meeting's address. Never sent to hz.
    case directions
    /// Of several meetings at one time: go to this one; leave one set aside as it is.
    case choose, leave
    /// A short break until it is time to go; the focus time that follows; staying in the running meeting to its own end.
    case `break`, focus, stay
    /// Puts invitations away; they stay in the calendar's list.
    case later
    /// Sends a draft the person was shown; never listed in `can`.
    case approve
}

/// How loud the display is, as hz decided it: everything as for an accepted meeting; softly at the top for a maybe;
/// small and silent for an invitation not answered and for a block of one's own.
enum AttentionLevel: String, Sendable { case full, soft, silent }

/// One act of the row, as hz decided it: which acts, their order, the one filled button and what is behind More.
struct AttentionChoice: Codable, Equatable, Sendable, Identifiable {
    /// The act and the word as hz names them; one this app does not know is left out of the row.
    let act: String
    let word: String
    var more = false
    var primary = false
    /// False for a quiet note in the act's place: there is no video link.
    var enabled = true
    /// Whether it first shows what someone would be told, and sends it only after approval.
    var tells = false
    /// Whether it also accepts the invitation.
    var accept = false

    var id: String { word }
    var known: AttentionAct? { AttentionAct(rawValue: act) }

    init(_ act: AttentionAct, _ word: String, more: Bool = false, primary: Bool = false, enabled: Bool = true,
         tells: Bool = false, accept: Bool = false) {
        (self.act, self.word, self.more, self.primary) = (act.rawValue, word, more, primary)
        (self.enabled, self.tells, self.accept) = (enabled, tells, accept)
    }

    private enum Keys: String, CodingKey { case act, word, more, primary, enabled, tells, accept }

    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        act = try values.decode(String.self, forKey: .act)
        word = try values.decode(String.self, forKey: .word)
        more = try values.decodeIfPresent(Bool.self, forKey: .more) ?? false
        primary = try values.decodeIfPresent(Bool.self, forKey: .primary) ?? false
        enabled = try values.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        tells = try values.decodeIfPresent(Bool.self, forKey: .tells) ?? false
        accept = try values.decodeIfPresent(Bool.self, forKey: .accept) ?? false
    }

    /// Only what differs from the default, which is how it is read: a Live Activity's state is small.
    func encode(to encoder: any Encoder) throws {
        var values = encoder.container(keyedBy: Keys.self)
        try values.encode(act, forKey: .act)
        try values.encode(word, forKey: .word)
        for (value, key) in [(more, Keys.more), (primary, .primary), (tells, .tells), (accept, .accept)] where value {
            try values.encode(true, forKey: key)
        }
        if !enabled { try values.encode(false, forKey: .enabled) }
    }
}

/// The text of each word hz names; the web app has the same ones (`calendar.act.*`). The app's Localizable.strings holds
/// them; the English text here serves the widget extension and the probes.
enum AttentionWords {
    static func text(_ word: String) -> String? {
        switch word {
        case "join": String(localized: "ATTENTION_JOIN", defaultValue: "Join")
        case "no_link": String(localized: "ATTENTION_NO_LINK", defaultValue: "No video link")
        case "onmyway": String(localized: "ATTENTION_ONMYWAY", defaultValue: "On my way")
        case "start": String(localized: "ATTENTION_START", defaultValue: "Start")
        case "late": String(localized: "ATTENTION_LATE", defaultValue: "Running late…")
        case "stay": String(localized: "ATTENTION_STAY", defaultValue: "Stay longer…")
        case "extend": String(localized: "ATTENTION_EXTEND", defaultValue: "Extend…")
        case "ended": String(localized: "ATTENTION_ENDED", defaultValue: "End meeting")
        case "decline": String(localized: "ATTENTION_DECLINE", defaultValue: "Decline…")
        case "mute": String(localized: "ATTENTION_MUTE", defaultValue: "Mute")
        case "hide": String(localized: "ATTENTION_HIDE", defaultValue: "Hide")
        case "directions": String(localized: "ATTENTION_DIRECTIONS", defaultValue: "Directions")
        case "arrived": String(localized: "ATTENTION_ARRIVED", defaultValue: "I’m there")
        case "tell": String(localized: "ATTENTION_TELL", defaultValue: "Tell them I’m coming…")
        case "back": String(localized: "ATTENTION_BACK", defaultValue: "Not going yet")
        case "accept": String(localized: "ATTENTION_ACCEPT", defaultValue: "Accept")
        case "maybe": String(localized: "ATTENTION_MAYBE", defaultValue: "Maybe")
        case "decline_invitation":
            String(localized: "ATTENTION_DECLINE_INVITATION", defaultValue: "Decline…")
        case "accept_join": String(localized: "ATTENTION_ACCEPT_JOIN", defaultValue: "Accept and join")
        case "accept_onmyway": String(localized: "ATTENTION_ACCEPT_ONMYWAY", defaultValue: "Accept, on my way")
        case "choose": String(localized: "ATTENTION_CHOOSE", defaultValue: "I’ll go")
        case "which": String(localized: "ATTENTION_WHICH", defaultValue: "Choose…")
        case "choose_instead": String(localized: "ATTENTION_CHOOSE_INSTEAD", defaultValue: "I’ll go to this one instead")
        case "join_late": String(localized: "ATTENTION_JOIN_LATE", defaultValue: "Tell them I join late…")
        case "leave": String(localized: "ATTENTION_LEAVE", defaultValue: "Leave as it is")
        case "break": String(localized: "ATTENTION_BREAK", defaultValue: "Short break")
        case "break_late": String(localized: "ATTENTION_BREAK_LATE", defaultValue: "Break, 5 min late…")
        case "focus": String(localized: "ATTENTION_FOCUS", defaultValue: "Start focus")
        case "stay_here": String(localized: "ATTENTION_STAY_HERE", defaultValue: "Stay here")
        case "rejoin": String(localized: "ATTENTION_REJOIN", defaultValue: "Join again")
        case "join_still": String(localized: "ATTENTION_JOIN_STILL", defaultValue: "Join late")
        default: nil
        }
    }

    static func role(_ role: String) -> String? {
        switch role {
        case "organise": String(localized: "ATTENTION_ROLE_ORGANISE", defaultValue: "You organize it")
        case "required": String(localized: "ATTENTION_ROLE_REQUIRED", defaultValue: "Required")
        case "optional": String(localized: "ATTENTION_ROLE_OPTIONAL", defaultValue: "Optional")
        default: nil
        }
    }

    static func why(_ reason: String) -> String? {
        switch reason {
        case "organise": String(localized: "ATTENTION_WHY_ORGANISE", defaultValue: "First, because you organize it")
        case "required": String(localized: "ATTENTION_WHY_REQUIRED", defaultValue: "First, because you are required")
        case "smaller": String(localized: "ATTENTION_WHY_SMALLER", defaultValue: "First, because the group is smaller")
        default: nil
        }
    }
}

struct AttentionObject: Codable, Equatable, Sendable {
    struct Current: Codable, Equatable, Sendable {
        var title: String
        /// The calendar marks it private; see `veiled`.
        var `private`: Bool? = nil
        /// meeting, own (a block of one's own) or focus (focus time started here); nil from an older hz.
        var kind: String? = nil
    }

    struct Next: Codable, Equatable, Sendable {
        /// hz's name for this meeting's start: another one with the same title and time has another. Nil from an older hz.
        var id: String? = nil
        var title: String
        var `private`: Bool? = nil
        /// The location in full, as the calendar has it: the tooltip and the accessibility label.
        var place: String? = nil
        /// Where it is as one short line, from hz's one formatter (`where`); nil from an hz before .79.
        var placeLine: String? = nil
        var join: String? = nil
        /// `place` when it is somewhere to travel to (directions, "On my way"); nil from an hz before "On my way".
        var address: String? = nil

        enum CodingKeys: String, CodingKey { case id, title, `private`, place, placeLine = "where", join, address }

        /// The line under the title: hz's short line; from an older hz its full place, or "Video call" for a link.
        var shownPlace: String? {
            let line = placeLine ?? place ?? (joinURL != nil ? "Video call" : nil)
            return line?.isEmpty == true ? nil : line  // veiled
        }

        /// Only a plain https address is ever offered as a link to join.
        var joinURL: URL? {
            guard let join, let url = URL(string: join), url.scheme == "https",
                  url.host?.isEmpty == false, url.user == nil, url.password == nil else { return nil }
            return url
        }
    }

    struct Speaker: Codable, Equatable, Sendable {
        let name: String
        let hat: String
        /// The speaking Heinzel's session id; nil from an hz that does not say (then the look is not known).
        var session: String? = nil
    }

    struct Done: Codable, Equatable, Sendable {
        enum Kind: String, Codable, Sendable { case joined, declined, ended, missed }
        let kind: Kind
        let at: Int
    }

    let id: String
    let rev: Int
    /// As hz names it for every app; see `mode`.
    private let served: AttentionMode
    /// A meeting comes after this one with a gap before it: hz then serves `meet-none`, which an app from before the gap
    /// shows without calling anybody late.
    var follows: Bool? = nil
    var mode: AttentionMode { follows == true ? .meetFollow : served }
    /// Epoch seconds the clock counts to.
    let target: Int
    var nextStart: Int? = nil
    var current: Current? = nil
    var next: Next? = nil
    let speaker: Speaker
    let told: Bool
    let muted: Bool
    let skip: Bool
    /// Nobody waits: an invitation not yet answered or a block of one's own. Small, without sound. Nil from an older hz.
    var quiet: Bool? = nil
    var done: Done? = nil
    /// The acts hz offers now, as it names them; see `allows`.
    let can: [String]
    /// `AttentionLevel` as hz names it; nil from an older hz.
    var level: String? = nil
    /// The person's answer to the next meeting: accepted, tentative or pending; nil for one's own and from an older hz.
    var answer: String? = nil
    /// Who asks, while the invitation is unanswered.
    var organizer: String? = nil
    /// The row hz decided; nil from an hz before it (see `row`).
    var choices: [AttentionChoice]? = nil
    /// Another meeting at the same time, or an unanswered invitation after the running one.
    var also: Also? = nil
    /// `level` once the running meeting is over; nil when it stays the same.
    var levelAfter: String? = nil
    /// The running meeting's own end while the next one starts before it: `target` is then when to leave.
    var runsUntil: Int? = nil
    /// What follows the running meeting when no meeting starts right after it.
    var after: After? = nil
    /// A short break: silent until `goAt`; `level` is the one from then on, so the steps after it are planned.
    var pause: Bool? = nil
    var goAt: Int? = nil
    /// A block of my own that begins while a meeting runs: one soft line at its start, though it is silent.
    var nudge: Bool? = nil
    /// For a minute after a stay-longer that needed no preview: what goes to whom, and what moves.
    var followed: String? = nil
    /// How often the running meeting was made longer.
    var extended: Int? = nil
    /// What each stay-longer costs.
    var prices: [Price]? = nil
    /// Set while two accepted meetings start then and the person has not chosen: neither is named alone.
    var either: [AttentionChoice]? = nil

    init(id: String, rev: Int, mode: AttentionMode, target: Int, nextStart: Int? = nil, current: Current? = nil,
         next: Next? = nil, speaker: Speaker, told: Bool, muted: Bool, skip: Bool, quiet: Bool? = nil, done: Done? = nil,
         can: [String], level: String? = nil, answer: String? = nil, organizer: String? = nil,
         choices: [AttentionChoice]? = nil, also: Also? = nil, levelAfter: String? = nil) {
        (self.id, self.rev, served, self.target, self.nextStart) = (id, rev, mode, target, nextStart)
        (self.current, self.next, self.speaker, self.told, self.muted) = (current, next, speaker, told, muted)
        (self.skip, self.quiet, self.done, self.can, self.level) = (skip, quiet, done, can, level)
        (self.answer, self.organizer, self.choices, self.also) = (answer, organizer, choices, also)
        self.levelAfter = levelAfter
    }

    struct Price: Codable, Equatable, Sendable {
        let minutes: Int
        /// nothing, waits, focus, own or away.
        let costs: String
        var title: String? = nil
        var takes: Int = 0
        var people: Int = 0
        var late: Int? = nil
        /// What goes to whom at once, by the person's standing yes; empty: nobody is told. Nil from an hz before it.
        var says: String? = nil
        /// Which calendars can't be read, and what stays as it is for that. Nil from an older hz.
        var without: String? = nil
        /// The new end and hz's digest of what goes out and moves with it: sent back with a stay-longer that shows no
        /// preview, so that it does nothing else. Nil, or 0 and empty, where a preview comes and from an older hz.
        var until: Int? = nil
        var key: String? = nil

        var line: String {
            let name = AttentionPresentation.short(title ?? "a private entry")
            return switch costs {
            case "waits": "\(name) waits \(takes) min\(people > 0 ? ", \(people) \(people == 1 ? "person" : "people")" : "")."
                + ((late ?? 1) > 1 ? " It makes \(late!) meetings late." : "")
            case "focus": "Takes \(takes) min of your focus time."
            case "own": "Takes \(takes) min of \(name)."
            case "away": "Takes \(takes) min of your time off."
            default: "Costs nothing."
            }
        }
    }

    struct After: Codable, Equatable, Sendable {
        /// `back` and `still`: another meeting is still on, with its link; the rest as hz names them.
        let kind: String
        var title: String? = nil
        var start: Int? = nil
        var end: Int? = nil
        var join: String? = nil

        var joinURL: URL? { Next(title: "", join: join).joinURL }
    }

    struct Also: Codable, Equatable, Sendable {
        var title: String
        var `private`: Bool? = nil
        let start: Int
        var placeLine: String? = nil
        var join: String? = nil
        var unanswered: Bool? = nil
        var maybe: Bool? = nil
        /// A block of my own that begins during the meeting.
        var own: Bool? = nil
        /// The person goes to another one: this one is not meant by a button that names no meeting.
        var aside: Bool? = nil

        enum CodingKeys: String, CodingKey { case title, `private`, start, placeLine = "where", join, unanswered, maybe, own, aside }

        var joinURL: URL? { Next(title: title, join: join).joinURL }
    }

    enum CodingKeys: String, CodingKey {
        case id, rev, served = "mode", follows, levelAfter = "level_after", target, nextStart = "next_start", current, next, speaker, told, muted, skip, quiet, done, can
        case level, answer, organizer, choices, also, runsUntil = "runs_until", after, followed, extended, prices, either, pause, goAt = "go_at", nudge
    }

    /// The minutes a stay-longer may take: the ones hz names a price for.
    var longer: [Int] {
        let priced = prices?.map(\.minutes) ?? []
        return priced.isEmpty ? [5, 10] : priced
    }

    /// When the meeting ends after a stay-longer: as hz announced it, else counted from `now`.
    func end(longer minutes: Int, now: Date) -> Date {
        if let until = prices?.first(where: { $0.minutes == minutes })?.until, until > 0 {
            return Date(timeIntervalSince1970: Double(until))
        }
        return Date(timeIntervalSince1970: max(Double(target), now.timeIntervalSince1970) + Double(minutes * 60))
    }

    /// What a stay-longer without a preview does for others: a heading and a line. Never "nobody" when hz does not say.
    func aside(longer minutes: Int, end: String) -> (heading: String, line: String) {
        let price = prices?.first { $0.minutes == minutes }
        let without = price?.without.flatMap { $0.isEmpty ? nil : "\n\($0)" } ?? ""
        if let says = price?.says, !says.isEmpty { return ("Goes out at once", "\(says)\nNew end \(end).\(without)") }
        let known = price.map { $0.says != nil || $0.costs != "waits" } ?? (mode == .meetNone)
        return (known ? "Nobody is told" : "Stay longer", "New end \(end). The countdown starts again.\(without)")
    }

    /// The row to draw: hz's, without what this app does not know.
    var row: [AttentionChoice] {
        (choices ?? olderRow).filter { $0.known != nil && AttentionWords.text($0.word) != nil }
    }

    func choice(_ act: AttentionAct) -> AttentionChoice? { row.first { $0.known == act } }

    var loudness: AttentionLevel { level.flatMap(AttentionLevel.init) ?? (quiet == true ? .silent : .full) }
    var unanswered: Bool { answer == "pending" }

    /// The row for an hz that serves none, from its `can`: what that hz offered, in the order of the row.
    private var olderRow: [AttentionChoice] {
        var row: [AttentionChoice] = []
        func offer(_ act: AttentionAct, _ word: String, more: Bool = false, primary: Bool = false, tells: Bool = false) {
            if allows(act) { row.append(AttentionChoice(act, word, more: more, primary: primary, tells: tells)) }
        }
        switch mode {
        case .free, .going:
            if next?.joinURL == nil { row.append(AttentionChoice(.join, "no_link", enabled: false)) }
            offer(.join, "join", primary: true)
            offer(.onmyway, "onmyway", primary: !allows(.join))
            offer(.late, "late", tells: true)
            offer(.decline, "decline", more: true, tells: true)
        case .meetNone, .meetFollow:
            offer(.gonext, "onmyway", primary: true)
            offer(.ended, "ended", primary: !allows(.gonext))
            offer(.extend, mode == .meetFollow ? "stay" : "extend", tells: allows(.gonext))
        }
        offer(.skip, "hide", more: true)
        return row
    }

    /// The object at `now` between two reads: the running meeting is over and the next one has not begun, so the clock
    /// runs to that start and nobody is late. hz says the same with its next answer.
    func at(_ now: Date) -> AttentionObject {
        if resting(at: now) {
            var quiet = self
            quiet.level = AttentionLevel.silent.rawValue
            return quiet
        }
        guard done == nil, mode == .meetFollow, let nextStart, nextStart > target,
              now.timeIntervalSince1970 > Double(target) else { return self }
        return between
    }

    /// On a short break that is not over yet.
    func resting(at now: Date) -> Bool { pause == true && now.timeIntervalSince1970 < Double(goAt ?? 0) }

    /// Before the next meeting, the running one over.
    var between: AttentionObject {
        var next = AttentionObject(
            id: id, rev: rev, mode: .free, target: nextStart ?? target, nextStart: nextStart, next: next,
            speaker: speaker, told: told, muted: muted, skip: skip, quiet: levelAfter.map { $0 == "silent" } ?? quiet,
            done: done, can: can, level: levelAfter ?? level, answer: answer, organizer: organizer, choices: choices, also: also)
        // Which of several is still open; what was about the running one is not.
        next.either = either?.filter { ![.ended, .extend].contains($0.known) }
        return next
    }

    /// Whole minutes between the running meeting's end and the next start; 0 when they touch.
    var gap: Int {
        guard mode == .meetFollow, let nextStart, nextStart > target else { return 0 }
        return (nextStart - target + 59) / 60
    }

    func allows(_ act: AttentionAct) -> Bool { can.contains(act.rawValue) }
}

/// Who may be looking at a window: only the person, or an audience too.
enum AttentionAudience: Sendable {
    case alone, shared

    /// Whether a meeting has no title there: before an audience none has, alone a private one until a click opened it.
    func hides(_ isPrivate: Bool?, opened: Bool) -> Bool { self == .shared || (isPrivate == true && !opened) }
}

/// What a window that opens by itself may say while others could see it. A private meeting has no title in it until the
/// person opened it with a click; before an audience nothing has a title, a place or people, and a click changes nothing.
/// How old it is ("as of 09:40", while its calendar can't be read) is no secret: that stays.
extension AttentionObject {
    static let nextMeeting = String(localized: "ATTENTION_VEIL_NEXT", defaultValue: "Next meeting")
    static let thisMeeting = String(localized: "ATTENTION_VEIL_THIS", defaultValue: "This meeting")
    static let otherMeeting = String(localized: "ATTENTION_VEIL_OTHER", defaultValue: "Another meeting")
    static let privateMeeting = String(localized: "ATTENTION_VEIL_PRIVATE", defaultValue: "Private meeting")

    func veiled(_ audience: AttentionAudience, opened: Bool) -> AttentionObject {
        func hides(_ isPrivate: Bool?) -> Bool { audience.hides(isPrivate, opened: opened) }
        func name(_ neutral: String) -> String { audience == .shared ? neutral : Self.privateMeeting }
        var veiled = self
        if hides(current?.private) {
            veiled.current?.title = name(Self.thisMeeting) + AttentionPresentation.age(current?.title ?? "")
        }
        if hides(next?.private) {
            veiled.next?.title = name(Self.nextMeeting)
            veiled.next?.place = nil
            veiled.next?.placeLine = AttentionPresentation.age(place: next?.placeLine) ?? ""
            veiled.organizer = nil
        }
        if hides(also?.private) {
            veiled.also?.title = name(Self.otherMeeting) + AttentionPresentation.age(also?.title ?? "")
            veiled.also?.placeLine = nil
        }
        if audience == .shared {
            veiled.after?.title = nil
        }
        if veiled != self {
            // What went to others and what longer costs name meetings too.
            veiled.followed = followed.map { _ in "The next meeting was told." }
            veiled.prices = prices?.map { price in
                var price = price
                price.title = price.title.map { _ in name(Self.nextMeeting) }
                price.people = 0
                price.says = price.says.map { $0.isEmpty ? "" : "The next meeting is told." }
                price.without = price.without.map { $0.isEmpty ? "" : "Without a calendar that can't be read." }
                return price
            }
        }
        return veiled
    }
}

extension AttentionOverlap {
    func veiled(_ audience: AttentionAudience, opened: Bool) -> AttentionOverlap {
        var veiled = self
        for index in options.indices where audience.hides(options[index].private, opened: opened) {
            veiled.options[index].title = audience == .shared ? AttentionObject.otherMeeting : AttentionObject.privateMeeting
            veiled.options[index].placeLine = AttentionPresentation.age(place: options[index].placeLine)
            (veiled.options[index].people, veiled.options[index].role, veiled.options[index].why) = (0, nil, nil)
        }
        return veiled
    }
}

/// Accepted meetings at one time: which one does the person go to? hz decides whether it asks, the order and the acts.
struct AttentionOverlap: Codable, Equatable, Sendable {
    struct Option: Codable, Equatable, Sendable, Identifiable {
        let id: String
        var rev: Int = 0
        var title: String
        var `private`: Bool? = nil
        let start: Int
        let end: Int
        var placeLine: String? = nil
        var join: String? = nil
        /// organise, required or optional; nil when not known.
        var role: String? = nil
        var people: Int = 0
        /// Minutes of it that overlap with another one.
        var minutes: Int = 0
        /// Why it stands first; nil when nothing speaks for it.
        var why: String? = nil
        var chosen: Bool = false
        var aside: Bool = false
        /// When it is left for the later one, in epoch seconds.
        var leaveAt: Int? = nil
        /// How late one could still join it after the chosen one, in minutes.
        var late: Int? = nil
        var choices: [AttentionChoice] = []

        enum CodingKeys: String, CodingKey {
            case id, rev, title, `private`, start, end, placeLine = "where", join, role, people, minutes, why, chosen, aside, leaveAt = "leave_at", late, choices
        }

        var joinURL: URL? { AttentionObject.Next(title: title, join: join).joinURL }
        /// The acts this app has words for, the ones in sight first.
        var row: [AttentionChoice] { choices.filter { $0.known != nil && AttentionWords.text($0.word) != nil } }
        /// Set aside, and nothing said about it yet.
        var unsettled: Bool { aside && choices.contains { $0.known == .leave } }

        /// "You organize it · 4 people · overlaps 30 min"
        var facts: String {
            [role.flatMap(AttentionWords.role), people > 0 ? "\(people) \(people == 1 ? "person" : "people")" : nil,
             minutes > 0 ? "overlaps \(minutes) min" : nil].compactMap { $0 }.joined(separator: " · ")
        }
    }

    /// What to ask beside `object`: which one while hz asks, then what about the ones set aside; nil when nothing is open.
    func question(_ object: AttentionObject?) -> AttentionOverlap? {
        guard let object, object.done == nil else { return nil }
        if object.either != nil, ask == "now" { return self }
        return decided && options.contains(where: \.unsettled) ? self : nil
    }

    /// now: the window shows them all; quiet: only a card asks; nil: nothing asks.
    var ask: String? = nil
    var decided: Bool = false
    /// The start it is about, in epoch seconds: a choice names it.
    var start: Int? = nil
    var options: [Option] = []
}

/// A message or calendar answer hz prepared; nothing is sent until it is approved.
struct AttentionDraft: Codable, Equatable, Sendable {
    enum Effect: String, Codable, Sendable { case message, decline }
    let id: String
    let to: String
    var subject: String? = nil
    let text: String
    let effect: Effect
}

/// The body of the read route and of every answered act.
/// The real meeting running now (`running` of the read), for the time left in it beside the Mac's menu bar icon.
struct AttentionRunning: Codable, Equatable, Sendable {
    let title: String
    let start: Int
    let end: Int
    /// Where it is as one short line, from hz's one formatter; nil when unknown and from an hz before .79.
    var placeLine: String? = nil

    /// On `asked` only: `pending` (not answered) or `tentative` (maybe).
    var answer: String? = nil

    enum CodingKeys: String, CodingKey { case title, start, end, placeLine = "where", answer }

    /// "1 h 12" or "38 min" (minutes round up), then "9:59" in the last ten minutes; nil once it has ended.
    func timeLeft(at now: Date) -> String? {
        let seconds = end - Int(now.timeIntervalSince1970.rounded(.down))
        guard seconds > 0 else { return nil }
        if seconds < 600 { return "\(seconds / 60):" + String(format: "%02d", seconds % 60) }
        let minutes = (seconds + 59) / 60
        if minutes < 60 { return "\(minutes) min" }
        return "\(minutes / 60) h " + String(format: "%02d", minutes % 60)
    }

    /// Until it starts: "4 min" or "1 h 05" (minutes round up); nil once it has begun.
    func timeUntil(at now: Date) -> String? {
        let seconds = start - Int(now.timeIntervalSince1970.rounded(.down))
        guard seconds > 0 else { return nil }
        let minutes = (seconds + 59) / 60
        if minutes < 60 { return "\(minutes) min" }
        return "\(minutes / 60) h " + String(format: "%02d", minutes % 60)
    }
}

/// What a device holds of the countdown, and what an answer of hz makes of it. No screen and no network: the rules the
/// iPhone and the Mac share are here, where the probes run them.
struct AttentionHeld: Equatable, Sendable {
    var object: AttentionObject?
    var overlap: AttentionOverlap?
    var emptyCalendarUnread: AttentionUnread?
    /// Whether hz's last answer to a read arrived.
    var heard = false

    /// hz answered a read; nil: the countdown is off there.
    mutating func read(_ response: AttentionResponse?) {
        (object, overlap, heard) = (response?.object, response?.overlap, true)
        // The phone presents a countdown object; a later meeting in the Mac's menu has no phone surface.
        emptyCalendarUnread = object == nil ? response?.unread : nil
    }

    /// hz answered an act on `id`: true when hz should be read again. An answer about another meeting that only shows
    /// a message, or refuses, carries that meeting: it never becomes the countdown.
    mutating func answered(_ response: AttentionResponse, to id: String, refused: Bool = false) -> Bool {
        if id != object?.id, response.draft != nil || refused { return true }
        object = response.object
        if response.draft == nil, !refused { overlap = response.overlap }
        return false
    }

    /// The copy to act on: the one hz made last, so a Lock Screen drawn before a change never wins.
    static func newest(_ copies: [AttentionObject?], id: String) -> AttentionObject? {
        copies.compactMap { $0 }.filter { $0.id == id }.enumerated()
            .max { ($0.element.rev, -$0.offset) < ($1.element.rev, -$1.offset) }?.element
    }
}

/// One invitation without an answer, or a meeting that moved or was cancelled, as hz plans it (ADR 0190).
struct AttentionInvitation: Codable, Equatable, Sendable, Identifiable {
    struct Day: Codable, Equatable, Sendable {
        /// free, overlaps, focus, away, right_after, right_before or outside_hours.
        let kind: String
        var title: String? = nil
        var start: Int? = nil
        var end: Int? = nil
    }

    let id: String
    /// new, changed or cancelled.
    let kind: String
    /// Nil for a private one.
    var title: String? = nil
    let start: Int
    let end: Int
    var was: Int? = nil
    var who: String? = nil
    var placeLine: String? = nil
    var `repeats`: Bool? = nil
    let day: Day

    enum CodingKeys: String, CodingKey { case id, kind, title, start, end, was, who, placeLine = "where", `repeats`, day }

    var cancelled: Bool { kind == "cancelled" }
    /// Whether `other` is this one, as the person saw it: the same occurrence at the same time.
    func same(_ other: AttentionInvitation) -> Bool {
        id == other.id && start == other.start && end == other.end && kind == other.kind
    }
    var name: String { title.map(AttentionPresentation.short) ?? "Private invitation" }

    /// What the day looks like then, in one line.
    func dayLine(_ time: (Date) -> String) -> String {
        func at(_ epoch: Int?) -> String { epoch.map { time(Date(timeIntervalSince1970: TimeInterval($0))) } ?? "" }
        let other = day.title.map(AttentionPresentation.short) ?? "a private entry"
        return switch day.kind {
        case "overlaps": "Overlaps \(other), \(at(day.start)) to \(at(day.end))."
        case "focus": "In your focus time, \(at(day.start)) to \(at(day.end))."
        case "away": "You are out of office then."
        case "right_after": "Right after \(other), no break."
        case "right_before": "Right before \(other), no break."
        case "outside_hours": "Outside your working hours."
        default: "You are free then."
        }
    }
}

/// What pops up now: one invitation, several at once, or the morning's review.
struct AttentionInvitations: Codable, Equatable, Sendable {
    let id: String
    let shows: String
    var invitations: [AttentionInvitation] = []
    var overlaps: Int = 0

    /// Over more than one: "3 invitations, 1 with an overlap", in the morning "Open for today and tomorrow: 3".
    var heading: String? {
        guard invitations.count > 1 else { return nil }
        let count = shows == "morning" ? "Open for today and tomorrow: \(invitations.count)" : "\(invitations.count) invitations"
        return overlaps == 0 ? count : "\(count), \(overlaps) with an overlap"
    }
}

/// The server could not read one or more calendars. There is no meeting information in this status.
struct AttentionUnread: Codable, Equatable, Sendable {
    let since: Int?
    let every: Bool

    func line(now: Date = .now) -> String {
        let start = every ? "Can't read your calendar" : "Can't read one of your calendars"
        guard let since else { return start + "." }
        let read = Date(timeIntervalSince1970: TimeInterval(since))
        let style: Date.FormatStyle = Calendar.current.isDate(read, inSameDayAs: now)
            ? .dateTime.hour().minute() : .dateTime.weekday(.abbreviated).hour().minute()
        return start + " since " + read.formatted(style) + "."
    }
}

struct AttentionResponse: Codable, Equatable, Sendable {
    let v: Int
    var object: AttentionObject? = nil
    /// The meeting running now; nil between meetings and from an hz that doesn't send it.
    var running: AttentionRunning? = nil
    /// The meeting that starts next within hz's read window; nil if none does and from an hz that doesn't send it.
    var coming: AttentionRunning? = nil
    /// A meeting not answered, or answered maybe, no later than `coming`: named as such, never as the next one.
    var asked: AttentionRunning? = nil
    /// Accepted meetings at one time, to choose from or chosen; nil from an hz before the choice.
    var overlap: AttentionOverlap? = nil
    /// The person's setting "Hide titles in the pop-up"; nil in the answer to an act and from an older hz.
    var hideTitles: Bool? = nil
    /// Invitations to show while nothing is counted down; nil in the answer to an act on a countdown.
    var invitation: AttentionInvitations? = nil
    /// A calendar read failed. Absent on older servers and while all calendars can be read.
    var unread: AttentionUnread? = nil

    var macCalendarUnread: AttentionUnread? {
        guard object == nil, running == nil, coming == nil, asked == nil, invitation == nil, overlap?.ask == nil else { return nil }
        return unread
    }

    /// Answers to an act on an invitation: true only once the calendar confirmed it.
    var answered: Bool? = nil
    var draft: AttentionDraft? = nil
    /// Answers to `approve`: true only once the adapter confirmed the message or the decline.
    var sent: Bool? = nil
    var declined: Bool? = nil
    /// Why an approved draft was not carried out.
    var error: String? = nil
    /// It was handed over, and nobody knows whether it went out: no button sends it again by itself. Nil from an older hz.
    var unsure: Bool? = nil

    enum CodingKeys: String, CodingKey {
        case v, object, running, coming, asked, overlap, hideTitles = "hide_titles", invitation, unread, answered, draft, sent, declined, error, unsure
    }

    /// Whether this answer says `draft` was carried out. Nothing else may be shown as sent.
    func confirms(_ draft: AttentionDraft) -> Bool {
        (draft.effect == .decline ? declined : sent) == true
    }

    static func decode(_ data: Data) -> AttentionResponse? {
        guard let response = try? JSONDecoder().decode(Self.self, from: data), response.v == 1 else { return nil }
        return response
    }
}

enum AttentionColour: String, Sendable { case none, amber, red }

enum AttentionMacSound: String, Sendable {
    case silent
    /// The Mac is locked: its window is hidden too.
    case nothing
    case muted
    case chime = "one chime"
    case ringOnce = "rings once"
    /// Repeats every `AttentionPresentation.ringEvery` seconds until answered.
    case ringRepeating = "ring every 5 s"
}

enum AttentionPhoneSound: String, Sendable {
    case silent, muted, sound, haptic
    case soundAndHaptic = "sound + haptic"
}

/// What one object looks and sounds like at `now`.
struct AttentionPresentation: Equatable, Sendable {
    /// Minutes from the target at which a step alerts: a hidden window returns, the phone notifies.
    static let alertOffsets = [-5, -2, -1, 0, 2]
    static let ringEvery: TimeInterval = 5

    /// Whole minutes left, rounded up; negative when overdue.
    let minutes: Int
    /// 0 to 5: more than 5, 2, 1 and 0 minutes left, then zero and overdue.
    let stage: Int
    /// False once the object is done or missed: then nothing counts, colours or sounds.
    let live: Bool
    let line: String
    /// `line` without what `detail` names, for a surface that shows both. A surface with one line shows `line`.
    let headline: String
    let detail: String
    /// Where the next meeting is, one short line under `detail`; nil when there is no next one or no place.
    let place: String?
    /// `place` in full, for the tooltip and the accessibility label.
    let placeFull: String?
    let countdown: String
    let colour: AttentionColour
    let macSound: AttentionMacSound
    let phoneSound: AttentionPhoneSound
    /// Another meeting at the same time, or an unanswered invitation after this one: one quiet line; else nil.
    let also: String?
    /// Play a sound when this changes, not on every tick.
    let cue: String

    static func stage(minutes: Int) -> Int {
        minutes < 0 ? 5 : [5, 2, 1, 0].filter { minutes <= $0 }.count
    }

    init(_ served: AttentionObject, now: Date = .now, macLocked: Bool = false,
         time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) {
        let object = served.at(now)
        let instant = now.timeIntervalSince1970
        let seconds = Int((Double(object.target) - instant).rounded(.up))
        let minutes = Int(((Double(object.target) - instant) / 60).rounded(.up))
        let stage = Self.stage(minutes: minutes)
        let before = object.mode == .free
        let level = object.loudness
        let asked = object.unanswered
        // Nobody misses what they never settled: hz takes it away without a word.
        let over = before && object.done == nil && minutes <= -5
        let missed = over && !asked && level != .soft
        let live = object.done == nil && !over
        let counting = live && object.mode != .going
        let current = Self.short(object.current?.title ?? "(no title)")
        let first = Self.short(object.next?.title ?? "(no title)")
        let next = object.either == nil || first == AttentionObject.nextMeeting ? first : object.also.map { "\(first) or \(Self.short($0.title))" } ?? first
        let leaving = object.mode == .meetFollow && object.runsUntil != nil && !object.told
        func clock(_ epoch: Int) -> String { time(Date(timeIntervalSince1970: TimeInterval(epoch))) }
        let start = object.nextStart ?? object.target

        self.minutes = minutes
        self.stage = stage
        self.live = live
        colour = !counting || level == .silent || asked ? .none
            : stage >= 4 ? (level == .soft ? .none : .red) : stage >= 2 ? .amber : .none

        if let done = object.done, done.kind != .missed {
            switch done.kind {
            case .joined: line = "Joined \(next)."
            case .declined: line = "Declined \(next)."
            case .ended, .missed: line = "\(current) ended \(clock(done.at))."
            }
        } else if !live {
            line = missed || object.done != nil ? "Missed: \(next). Recorded." : "\(next) has started."
        } else if object.mode == .going {
            line = instant >= Double(start) ? "\(next) has started." : "You are on your way to \(next)."
        } else if asked {
            line = "Not answered yet: \(next)."
        } else if level == .soft && before && stage >= 4 {
            line = stage == 4 ? "\(next) starts now. You said maybe." : "\(next) has started."
        } else if level == .soft && object.mode == .meetFollow && stage == 4 {
            line = "Time is up. \(next) is next, you said maybe."
        } else if object.mode == .free {
            if object.told && stage == 0 {
                line = "They know: you join at \(clock(object.target))."
            } else if object.quiet == true && (stage == 2 || stage == 3) {
                // Nobody waits: it says when, and does not press.
                line = "\(next) in \(Self.plural(minutes))."
            } else {
                line = ["\(next) at \(clock(object.target)).", "\(next) in \(Self.plural(minutes)).",
                        "\(Self.plural(minutes)). Time to get up for \(next).", "One minute to \(next). They are waiting.",
                        "\(next) now.", "\(-minutes) min late for \(next)."][stage]
            }
        } else if object.mode == .meetNone {
            line = ["\(current) ends at \(clock(object.target)).", "\(Self.plural(minutes)) left. Decide, and who does what.",
                    "\(Self.plural(minutes)). Wrap up.", "One minute left.",
                    object.current?.kind == "focus" ? "Focus time is over." : "Time is up.",
                    "\(-minutes) min over time."][stage]
        } else if leaving {
            line = ["Leave at \(clock(object.target)) for \(next).", "Leave in \(Self.plural(minutes)) for \(next).",
                    "\(Self.plural(minutes)). Say goodbye, then \(next).", "One minute, then \(next).",
                    "\(next) now. \(current) is still on.", "\(-minutes) min late for \(next)."][stage]
        } else {
            line = ["Ends at \(clock(object.target)), then \(next).",
                    "\(Self.plural(minutes)) left. Decide, and who does what. \(next) is next.",
                    "\(Self.plural(minutes)). Wrap up, then \(next).",
                    "One minute, then \(next).",
                    object.gap > 0 ? "Time is up. \(next) in \(Self.plural(object.gap))."
                        : object.told ? "Time is up. They expect you in \(next) now." : "\(next) now. \(current) is over time.",
                    "\(-minutes) min late for \(next)."][stage]
        }

        let told = object.told
        let quiet = level != .full
        if !live || object.done != nil {
            headline = line
        } else if object.mode == .going {
            headline = instant >= Double(start) ? "It has started." : "You are on your way."
        } else if asked {
            headline = "Not answered yet."
        } else if level == .soft && before && stage >= 4 {
            headline = stage == 4 ? "Starts now. You said maybe." : "It has started."
        } else if object.mode == .free {
            if told && stage == 0 {
                headline = "They know: you join at \(clock(object.target))."
            } else if quiet && (stage == 2 || stage == 3) {
                headline = "Starts in \(Self.plural(minutes))."
            } else {
                headline = ["Up next.", "Starts in \(Self.plural(minutes)).", "\(Self.plural(minutes)). Time to get up.",
                            "One minute. They are waiting.", "Now.", "\(-minutes) min late."][stage]
            }
        } else {
            headline = [leaving ? "Leave at \(clock(object.target))." : "Ends at \(clock(object.target)).",
                        leaving ? "Leave in \(Self.plural(minutes))." : "\(Self.plural(minutes)) left. Decide, and who does what.",
                        "\(Self.plural(minutes)). \(leaving ? "Say goodbye." : "Wrap up.")", "One minute left.",
                        leaving ? "Time to leave." : object.mode == .meetFollow && told && object.gap == 0
                            ? "Time is up. They expect you now." : "Time is up.",
                        object.mode == .meetFollow ? "\(-minutes) min late." : "\(-minutes) min over time."][stage]
        }

        switch object.mode {
        case .meetNone: detail = object.also == nil ? "\(current) · nothing after" : current
        case .meetFollow:
            detail = (next == AttentionObject.nextMeeting ? "" : "Next: ") + "\(next) · \(clock(start))"
                + (told ? " · told: you join \(clock(object.target))" : "")
        case .free:
            detail = "\(next) · \(clock(start))" + (told ? " · told" : "")
                + (asked ? object.organizer.map { " · \($0) asks" } ?? "" : level == .soft ? " · maybe" : "")
        case .going:
            // The big clock already shows the start.
            detail = next + (told ? " · told" : "")
        }
        also = !live ? nil : object.also.map {
            ($0.unanswered == true ? "Not answered: " : $0.maybe == true ? "Maybe: " : "Also: ") + "\(Self.short($0.title)) · \(clock($0.start))"
        }
        // Wherever the detail names the next meeting, its place is the line under it.
        let shownPlace = object.mode == .meetNone ? nil : object.next?.shownPlace
        place = shownPlace
        placeFull = shownPlace == nil ? nil : object.next?.place ?? shownPlace

        if object.mode == .going {
            countdown = clock(told ? object.target : start)
        } else if minutes > 0 {
            countdown = Self.digits(seconds)
        } else if minutes == 0 && before {
            countdown = "Now"
        } else {
            let over = max(0, -seconds)
            countdown = (over > 0 ? "+" : "") + Self.digits(over)
        }

        var mac = AttentionMacSound.silent
        var phone = AttentionPhoneSound.silent
        if counting && level == .soft {
            // One soft step, when it begins (or when the meeting before it is over).
            if stage == 4 { (mac, phone) = (object.mode == .free ? .chime : .silent, .haptic) }
        } else if counting {
            switch object.mode {
            case .meetFollow:
                if (1...3).contains(stage) || minutes == -2 { phone = .haptic }
                // 00:00 is the one step that makes a sound: the next meeting starts now.
                if stage == 4 { phone = .sound }
                // Late for the next meeting, somebody waits: the first late minute rings once, as before a meeting.
                if minutes == -1 { mac = .ringOnce }
            case .meetNone:
                if stage == 4 { phone = .sound }
                else if stage == 1 || stage == 2 { phone = .haptic }
            case .free:
                if stage == 1 { (mac, phone) = (.chime, .sound) }
                else if stage == 2 { (mac, phone) = (.chime, .soundAndHaptic) }
                else if stage == 3 { (mac, phone) = (.ringRepeating, .sound) }
                else if stage == 4 { (mac, phone) = (.ringOnce, .haptic) }
                else if minutes == -2 { (mac, phone) = (.ringOnce, .sound) }
            case .going: break
            }
        }
        if macLocked { mac = .nothing }
        if (object.skip && object.done == nil) || level == .silent {
            if mac != .nothing { mac = .silent }
            phone = .silent
        }
        if object.muted {
            if mac != .silent && mac != .nothing { mac = .muted }
            if phone != .silent { phone = .muted }
        }
        macSound = mac
        phoneSound = phone
        cue = "\(object.id)/\(object.target)/\(stage)\(minutes == -2 ? "/late" : "")"
    }

    /// A title as the line shows it: hz serves up to 120 characters, which would push the minutes out of view.
    static let titleLimit = 40

    static func short(_ title: String) -> String {
        let name = plain(title)
        guard name.count > titleLimit else { return title }
        return name.prefix(titleLimit - 1).trimmingCharacters(in: .whitespaces) + "…" + age(title)
    }

    /// The title without " · as of 09:40", which hz adds while the meeting's calendar can't be read.
    static func plain(_ title: String) -> String {
        title.range(of: " · \(ageForm)$", options: .regularExpression).map { String(title[..<$0.lowerBound]) } ?? title
    }

    /// That " · as of 09:40" behind a title; empty while its calendar can be read.
    static func age(_ title: String) -> String { String(title.dropFirst(plain(title).count)) }

    /// The "as of 09:40" in a place line, without the place.
    static func age(place line: String?) -> String? {
        line?.components(separatedBy: " · ").first.flatMap { $0.range(of: "^\(ageForm)$", options: .regularExpression) == nil ? nil : $0 }
    }

    /// A time, and the day before it when it was not today: a title that says "as of March" speaks of something else.
    private static let ageForm = #"as of (\w+ )?\d\d:\d\d"#

    private static func plural(_ minutes: Int) -> String { "\(minutes) minute\(minutes == 1 ? "" : "s")" }

    private static func digits(_ seconds: Int) -> String {
        "\(seconds / 60):" + String(format: "%02d", seconds % 60)
    }
}
