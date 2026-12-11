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
    /// Sends a draft the person was shown; never listed in `can`.
    case approve
}

struct AttentionObject: Codable, Equatable, Sendable {
    struct Current: Codable, Equatable, Sendable { let title: String }

    struct Next: Codable, Equatable, Sendable {
        let title: String
        /// The location in full, as the calendar has it: the tooltip and the accessibility label.
        var place: String? = nil
        /// Where it is as one short line, from hz's one formatter (`where`); nil from an hz before .79.
        var placeLine: String? = nil
        var join: String? = nil
        /// `place` when it is somewhere to travel to (directions, "On my way"); nil from an hz before "On my way".
        var address: String? = nil

        enum CodingKeys: String, CodingKey { case title, place, placeLine = "where", join, address }

        /// The line under the title: hz's short line; from an older hz its full place, or "Video call" for a link.
        var shownPlace: String? { placeLine ?? place ?? (joinURL != nil ? "Video call" : nil) }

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
    let mode: AttentionMode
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

    enum CodingKeys: String, CodingKey {
        case id, rev, mode, target, nextStart = "next_start", current, next, speaker, told, muted, skip, quiet, done, can
    }

    func allows(_ act: AttentionAct) -> Bool { can.contains(act.rawValue) }

    /// Seconds before the start from which hz offers Join: its `JOIN_OPENS`, the whole time the countdown is shown.
    static let joinLead = 600

    /// What stands where Join goes before a meeting: Join itself, when it opens, or that there is no link.
    enum JoinOffer: Equatable, Sendable {
        case join
        case opensAt(Int)
        case noLink
        case none
    }

    /// Before a meeting (free or on the way) there is always Join or a reason for its absence; otherwise nothing.
    func joinOffer(now: Date) -> JoinOffer {
        guard done == nil, mode == .free || mode == .going else { return .none }
        if allows(.join) { return .join }
        guard next?.joinURL != nil else { return .noLink }
        let opens = (nextStart ?? target) - Self.joinLead
        return now.timeIntervalSince1970 < Double(opens) ? .opensAt(opens) : .none
    }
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

    enum CodingKeys: String, CodingKey { case title, start, end, placeLine = "where" }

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

struct AttentionResponse: Codable, Equatable, Sendable {
    let v: Int
    var object: AttentionObject? = nil
    /// The meeting running now; nil between meetings and from an hz that doesn't send it.
    var running: AttentionRunning? = nil
    /// The meeting that starts next within hz's read window; nil if none does and from an hz that doesn't send it.
    var coming: AttentionRunning? = nil
    var draft: AttentionDraft? = nil
    /// Answers to `approve`: true only once the adapter confirmed the message or the decline.
    var sent: Bool? = nil
    var declined: Bool? = nil
    /// Why an approved draft was not carried out.
    var error: String? = nil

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
    /// Play a sound when this changes, not on every tick.
    let cue: String

    static func stage(minutes: Int) -> Int {
        minutes < 0 ? 5 : [5, 2, 1, 0].filter { minutes <= $0 }.count
    }

    init(_ object: AttentionObject, now: Date = .now, macLocked: Bool = false,
         time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) {
        let instant = now.timeIntervalSince1970
        let seconds = Int((Double(object.target) - instant).rounded(.up))
        let minutes = Int(((Double(object.target) - instant) / 60).rounded(.up))
        let stage = Self.stage(minutes: minutes)
        let before = object.mode == .free
        let missed = before && object.done == nil && minutes <= -5
        let live = object.done == nil && !missed
        let counting = live && object.mode != .going
        let current = Self.short(object.current?.title ?? "(no title)")
        let next = Self.short(object.next?.title ?? "(no title)")
        func clock(_ epoch: Int) -> String { time(Date(timeIntervalSince1970: TimeInterval(epoch))) }
        let start = object.nextStart ?? object.target

        self.minutes = minutes
        self.stage = stage
        self.live = live
        colour = !counting || object.quiet == true ? .none : stage >= 4 ? .red : stage >= 2 ? .amber : .none

        if let done = object.done, done.kind != .missed {
            switch done.kind {
            case .joined: line = "Joined \(next)."
            case .declined: line = "Declined \(next)."
            case .ended, .missed: line = "\(current) ended \(clock(done.at))."
            }
        } else if !live {
            line = "Missed: \(next). Recorded."
        } else if object.mode == .going {
            line = instant >= Double(start) ? "\(next) has started." : "You are on your way to \(next)."
        } else if object.mode == .free {
            if object.told && stage == 0 {
                line = "They know: you join at \(clock(object.target))."
            } else if object.quiet == true && (stage == 2 || stage == 3) {
                // Nobody waits: it says when, and does not press.
                line = "\(next) in \(Self.plural(minutes))."
            } else {
                line = ["\(next) at \(clock(object.target)).", "\(next) in \(Self.plural(minutes)).",
                        "\(Self.plural(minutes)). Time to get up.", "One minute. They are waiting.", "Now.",
                        "\(-minutes) min late."][stage]
            }
        } else if object.mode == .meetNone {
            line = ["\(current) ends at \(clock(object.target)).", "\(Self.plural(minutes)) left here.",
                    "\(Self.plural(minutes)) left.", "One minute left.", "Time is up.",
                    "\(-minutes) min over time."][stage]
        } else {
            line = ["Ends at \(clock(object.target)), then \(next).",
                    "\(Self.plural(minutes)) left here. \(next) is next.", "\(Self.plural(minutes)), then \(next).",
                    "One minute, then \(next).",
                    object.told ? "Time is up. They expect you now." : "\(next) now. \(current) is over time.",
                    "\(-minutes) min late for \(next)."][stage]
        }

        let told = object.told
        let quiet = object.quiet == true
        if !live || object.done != nil {
            headline = line
        } else if object.mode == .going {
            headline = instant >= Double(start) ? "It has started." : "You are on your way."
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
            headline = ["Ends at \(clock(object.target)).", "\(Self.plural(minutes)) left here.",
                        "\(Self.plural(minutes)) left.", "One minute left.",
                        object.mode == .meetFollow && told ? "Time is up. They expect you now." : "Time is up.",
                        object.mode == .meetFollow ? "\(-minutes) min late." : "\(-minutes) min over time."][stage]
        }

        switch object.mode {
        case .meetNone: detail = "\(current) · nothing after"
        case .meetFollow:
            detail = "Next: \(next) · \(clock(start))"
                + (told ? " · told: you join \(clock(object.target))" : "")
        case .free:
            detail = "\(next) · \(clock(start))" + (told ? " · told" : "")
        case .going:
            // The big clock already shows the start.
            detail = next
        }
        // Wherever the detail names the next meeting, its place is the line under it.
        let shownPlace = object.mode == .meetNone ? nil : object.next?.shownPlace
        place = shownPlace
        placeFull = shownPlace == nil ? nil : object.next?.place ?? shownPlace

        if object.mode == .going {
            countdown = clock(start)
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
        if counting {
            switch object.mode {
            case .meetFollow:
                if (1...3).contains(stage) || minutes == -2 { phone = .haptic }
                // 00:00 is the one step that makes a sound: the next meeting starts now.
                if stage == 4 { phone = .sound }
                // Late for the next meeting, somebody waits: the first late minute rings once, as before a meeting.
                if minutes == -1 { mac = .ringOnce }
            case .meetNone:
                if stage == 4 { phone = .sound }
                else if macLocked && (stage == 1 || stage == 2) { phone = .haptic }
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
        if (object.skip && object.done == nil) || object.quiet == true {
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
        guard title.count > titleLimit else { return title }
        return title.prefix(titleLimit - 1).trimmingCharacters(in: .whitespaces) + "…"
    }

    private static func plural(_ minutes: Int) -> String { "\(minutes) minute\(minutes == 1 ? "" : "s")" }

    private static func digits(_ seconds: Int) -> String {
        "\(seconds / 60):" + String(format: "%02d", seconds % 60)
    }
}
