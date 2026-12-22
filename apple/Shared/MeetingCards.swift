import Foundation

// The Swift twin of the server's meeting answer (`GET /api/org/meetings`, `MeetingCards`): the same names, decoded from
// the same fixtures as the Python and web tests. In 0.9.73 the app draws no card from it; it only speaks the state for
// the menu bar item's VoiceOver label ("In Quarterly planning, 12 minutes left"). Every field the contract made
// optional decodes to a default, so an older or newer server never breaks the read.

struct MeetingPerson: Decodable, Equatable, Sendable {
    var name: String?
    var email: String?
}

struct MeetingInvitee: Decodable, Equatable, Sendable {
    var name: String?
    var email: String?
    /// accepted, declined, tentative, pending; nil when the vendor does not say.
    var response: String?
    var optional = false

    private enum Keys: String, CodingKey { case name, email, response, optional }
    init(name: String? = nil, email: String? = nil, response: String? = nil, optional: Bool = false) {
        self.name = name; self.email = email; self.response = response; self.optional = optional
    }
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        name = try values.decodeIfPresent(String.self, forKey: .name)
        email = try values.decodeIfPresent(String.self, forKey: .email)
        response = try values.decodeIfPresent(String.self, forKey: .response)
        optional = try values.decodeIfPresent(Bool.self, forKey: .optional) ?? false
    }
}

struct MeetingEvent: Decodable, Equatable, Sendable {
    var id: String
    var title: String
    var start: Date
    var end: Date
    var allDay = false
    var organizer: MeetingPerson?
    var conferenceURL: String?
    var url: String?
    var location: String?
    var response: String?
    var organizedByUser = false
    var attendees: [MeetingInvitee] = []
    var rooms: [String] = []
    var description: String?
    var isPrivate = false
    var withheld: [String] = []

    private enum Keys: String, CodingKey {
        case id, title, start, end, allDay, organizer, conferenceUrl, url, location, response, organizedByUser
        case attendees, rooms, description, isPrivate = "private", withheld
    }

    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        id = try values.decodeIfPresent(String.self, forKey: .id) ?? ""
        title = try values.decode(String.self, forKey: .title)
        start = try values.decode(Date.self, forKey: .start)
        end = try values.decode(Date.self, forKey: .end)
        allDay = try values.decodeIfPresent(Bool.self, forKey: .allDay) ?? false
        organizer = try values.decodeIfPresent(MeetingPerson.self, forKey: .organizer)
        conferenceURL = try values.decodeIfPresent(String.self, forKey: .conferenceUrl)
        url = try values.decodeIfPresent(String.self, forKey: .url)
        location = try values.decodeIfPresent(String.self, forKey: .location)
        response = try values.decodeIfPresent(String.self, forKey: .response)
        organizedByUser = try values.decodeIfPresent(Bool.self, forKey: .organizedByUser) ?? false
        attendees = try values.decodeIfPresent([MeetingInvitee].self, forKey: .attendees) ?? []
        rooms = try values.decodeIfPresent([String].self, forKey: .rooms) ?? []
        description = try values.decodeIfPresent(String.self, forKey: .description)
        isPrivate = try values.decodeIfPresent(Bool.self, forKey: .isPrivate) ?? false
        withheld = try values.decodeIfPresent([String].self, forKey: .withheld) ?? []
    }
}

struct GuestGroups: Decodable, Equatable, Sendable {
    var accepted: [String] = []
    var tentative: [String] = []
    var pending: [String] = []
    var declined: [String] = []
    var unknown: [String] = []
    var you: Int?

    private enum Keys: String, CodingKey { case accepted, tentative, pending, declined, unknown, you }
    init() {}
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        accepted = try values.decodeIfPresent([String].self, forKey: .accepted) ?? []
        tentative = try values.decodeIfPresent([String].self, forKey: .tentative) ?? []
        pending = try values.decodeIfPresent([String].self, forKey: .pending) ?? []
        declined = try values.decodeIfPresent([String].self, forKey: .declined) ?? []
        unknown = try values.decodeIfPresent([String].self, forKey: .unknown) ?? []
        you = try values.decodeIfPresent(Int.self, forKey: .you)
    }
}

struct MeetingCard: Decodable, Equatable, Sendable {
    /// now, next, ended or then.
    var kind: String
    var event: MeetingEvent
    var late = false
    /// back_to_back or overlap, on a `then` card.
    var relation: String?
    var guests = GuestGroups()
    /// join, late, decline, extend, ended, gonext: the countdown's offer.
    var can: [String] = []

    private enum Keys: String, CodingKey { case kind, event, late, relation, guests, can }
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        kind = try values.decode(String.self, forKey: .kind)
        event = try values.decode(MeetingEvent.self, forKey: .event)
        late = try values.decodeIfPresent(Bool.self, forKey: .late) ?? false
        relation = try values.decodeIfPresent(String.self, forKey: .relation)
        guests = try values.decodeIfPresent(GuestGroups.self, forKey: .guests) ?? GuestGroups()
        can = try values.decodeIfPresent([String].self, forKey: .can) ?? []
    }
}

/// The countdown object the answer was made from, when the countdown feature is on.
struct MeetingCountdown: Decodable, Equatable, Sendable {
    var id: String
    var rev: Int
    var muted = false
    var skip = false

    private enum Keys: String, CodingKey { case id, rev, muted, skip }
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        id = try values.decode(String.self, forKey: .id)
        rev = try values.decodeIfPresent(Int.self, forKey: .rev) ?? 0
        muted = try values.decodeIfPresent(Bool.self, forKey: .muted) ?? false
        skip = try values.decodeIfPresent(Bool.self, forKey: .skip) ?? false
    }
}

struct MeetingCards: Decodable, Equatable, Sendable {
    var v = 1
    var now: Date
    var timezone: String?
    var first: MeetingCard?
    var then: MeetingCard?
    /// Not answered, or maybe, before the next settled one; nil from an older hz.
    var asked: MeetingCard?
    var webLabel: String?
    var webToday: String?
    var countdownTarget: Int?
    var countdown: MeetingCountdown?
    var problem: String?
    var fix: String?

    private enum Keys: String, CodingKey {
        case v, now, timezone, first, then, asked, webLabel, webToday, countdownTarget, countdown, problem, fix
    }
    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        v = try values.decodeIfPresent(Int.self, forKey: .v) ?? 1
        now = try values.decode(Date.self, forKey: .now)
        timezone = try values.decodeIfPresent(String.self, forKey: .timezone)
        first = try values.decodeIfPresent(MeetingCard.self, forKey: .first)
        then = try values.decodeIfPresent(MeetingCard.self, forKey: .then)
        asked = try values.decodeIfPresent(MeetingCard.self, forKey: .asked)
        webLabel = try values.decodeIfPresent(String.self, forKey: .webLabel)
        webToday = try values.decodeIfPresent(String.self, forKey: .webToday)
        countdownTarget = try values.decodeIfPresent(Int.self, forKey: .countdownTarget)
        countdown = try values.decodeIfPresent(MeetingCountdown.self, forKey: .countdown)
        problem = try values.decodeIfPresent(String.self, forKey: .problem)
        fix = try values.decodeIfPresent(String.self, forKey: .fix)
    }

    /// Reads the server's JSON as it is: snake_case keys, ISO 8601 dates with or without fractions.
    static func decode(_ data: Data) throws -> MeetingCards {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            let plain = ISO8601DateFormatter()
            let fractional = ISO8601DateFormatter()
            fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            guard let date = plain.date(from: text) ?? fractional.date(from: text) else {
                throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Bad date \(text)"))
            }
            return date
        }
        return try decoder.decode(MeetingCards.self, from: data)
    }

    private static func minutes(_ seconds: TimeInterval) -> String {
        let count = max(Int((seconds / 60).rounded(.up)), 0)
        return count == 1 ? "1 minute" : "\(count) minutes"
    }

    /// Spoken aloud, a private meeting has no title.
    private static func title(_ event: MeetingEvent) -> String { event.isPrivate ? "Private meeting" : event.title }

    /// The state in words, for VoiceOver on the status item. Nil when there is nothing to say.
    func spoken(now: Date) -> String? {
        if let asked, first?.kind != "now" {
            let word = asked.event.response == "tentative" ? "Maybe" : "Not answered"
            return "\(word): \(Self.title(asked.event)) in \(Self.minutes(asked.event.start.timeIntervalSince(now)))"
        }
        guard let first else { return nil }
        let title = Self.title(first.event)
        switch first.kind {
        case "now":
            let left = Self.minutes(first.event.end.timeIntervalSince(now))
            if first.late {
                return "In \(title), started \(Self.minutes(now.timeIntervalSince(first.event.start))) ago, you are late"
            }
            return "In \(title), \(left) left"
        case "ended":
            return "\(title) ended \(Self.minutes(now.timeIntervalSince(first.event.end))) ago"
        default:
            return "Next: \(title) in \(Self.minutes(first.event.start.timeIntervalSince(now)))"
        }
    }
}
