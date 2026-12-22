// Probe for the Swift twin of the server's meeting answer. Compile with Shared/MeetingCards.swift; run with the
// folder of the shared fixtures as its argument (tests/fixtures/meetings): every file there must decode. The inline
// cases below pin the shapes of the design, so the probe also runs where that folder does not exist yet.
import Foundation

func expect(_ condition: @autoclosure () -> Bool, _ message: @autoclosure () -> String) {
    precondition(condition(), message())
}

let base = """
"now": "2026-12-07T13:00:00+01:00", "timezone": "Europe/Berlin", "web_label": "Google Calendar",
"web_today": "https://calendar.example/day", "countdown_target": 1796644800
"""

func event(_ title: String, _ start: String, _ end: String, extra: String = "") -> String {
    """
    {"id": "e-\(title)", "title": "\(title)", "start": "\(start)", "end": "\(end)", "all_day": false\(extra)}
    """
}

func card(_ kind: String, _ event: String, extra: String = "") -> String {
    """
    {"kind": "\(kind)", "event": \(event), "guests": {"accepted": ["You", "Mira Chen"], "tentative": [], "pending": ["Sam"], "declined": ["Lee"], "unknown": [], "you": 0}\(extra)}
    """
}

func decode(_ json: String) -> MeetingCards { try! MeetingCards.decode(Data(json.utf8)) }

@main
struct MeetingCardsTests {
    static func main() {
        let now = ISO8601DateFormatter().date(from: "2026-12-07T13:12:00+01:00")!
        let running = event("Quarterly planning", "2026-12-07T12:57:00+01:00", "2026-12-07T13:24:00+01:00",
                            extra: #", "rooms": ["Spree"], "description": "Bring numbers", "private": false, "withheld": [], "attendees": [{"name": "Mira", "email": "m@example.org", "response": "accepted", "optional": false}], "conference_url": "https://zoom.example/j/1", "organized_by_user": true"#)
        let then = card("then", event("Design review", "2026-12-07T15:00:00+01:00", "2026-12-07T15:30:00+01:00"),
                        extra: #", "relation": "back_to_back""#)
        let onTime = decode("{\(base), \"first\": \(card("now", running, extra: #", "can": ["join", "late"]"#)), \"then\": \(then)}")
        expect(onTime.first?.kind == "now" && onTime.then?.relation == "back_to_back", "kinds")
        expect(onTime.first?.event.rooms == ["Spree"] && onTime.first?.event.attendees.first?.response == "accepted", "event fields")
        expect(onTime.first?.event.conferenceURL == "https://zoom.example/j/1", "join link")
        expect(onTime.first?.guests.you == 0 && onTime.first?.guests.declined == ["Lee"], "guests")
        expect(onTime.webLabel == "Google Calendar" && onTime.countdownTarget == 1_796_644_800, "web and countdown")
        print("PASS decode full")

        let next = event("Standup", "2026-12-07T14:00:00.000+01:00", "2026-12-07T14:15:00+01:00")
        let old = decode("{\(base), \"first\": \(card("next", next))}")
        expect(old.first?.event.rooms.isEmpty == true && old.first?.event.description == nil && old.first?.can.isEmpty == true
               && old.first?.event.isPrivate == false, "an old connector's event decodes with defaults")
        let bare = decode("{\"now\": \"2026-12-07T13:00:00Z\"}")
        expect(bare.first == nil && bare.v == 1, "nothing")
        let problem = decode("{\"now\": \"2026-12-07T13:00:00Z\", \"problem\": \"Sign-in expired\", \"fix\": \"Open Heinzel\"}")
        expect(problem.problem == "Sign-in expired", "problem")
        let secret = event("Review", "2026-12-07T14:00:00+01:00", "2026-12-07T15:00:00+01:00",
                           extra: #", "private": true, "withheld": ["description"]"#)
        let hidden = decode("{\(base), \"first\": \(card("next", secret))}")
        expect(hidden.first?.event.isPrivate == true && hidden.first?.event.withheld == ["description"], "private event")
        print("PASS decode old and private")

        expect(onTime.spoken(now: now) == "In Quarterly planning, 12 minutes left", "spoken now: \(onTime.spoken(now: now) ?? "nil")")
        let late = decode("{\(base), \"first\": \(card("now", running, extra: #", "late": true"#))}")
        expect(late.spoken(now: now) == "In Quarterly planning, started 15 minutes ago, you are late", "spoken late: \(late.spoken(now: now) ?? "nil")")
        let over = event("Quarterly planning", "2026-12-07T12:00:00+01:00", "2026-12-07T13:10:00+01:00")
        let ended = decode("{\(base), \"first\": \(card("ended", over))}")
        expect(ended.spoken(now: now) == "Quarterly planning ended 2 minutes ago", "spoken ended: \(ended.spoken(now: now) ?? "nil")")
        expect(old.spoken(now: now) == "Next: Standup in 48 minutes", "spoken next: \(old.spoken(now: now) ?? "nil")")
        expect(bare.spoken(now: now) == nil, "spoken nothing")
        expect(hidden.spoken(now: now)?.contains("Review") == false, "a private meeting is not named aloud")
        print("PASS spoken")

        if let folder = CommandLine.arguments.dropFirst().first, FileManager.default.fileExists(atPath: folder) {
            let files = try! FileManager.default.contentsOfDirectory(atPath: folder).filter { $0.hasSuffix(".json") }.sorted()
            for name in files {
                let raw = try! Data(contentsOf: URL(fileURLWithPath: folder).appendingPathComponent(name))
                // A fixture wraps the answer under "expected" next to the inputs that make it.
                let root = try! JSONSerialization.jsonObject(with: raw) as! [String: Any]
                let data = try! JSONSerialization.data(withJSONObject: root["expected"] ?? root)
                do { _ = try MeetingCards.decode(data) } catch { preconditionFailure("\(name) does not decode: \(error)") }
            }
            print("PASS shared fixtures \(files.count)")
        } else {
            print("PASS shared fixtures 0")
        }
        print("PASS meeting cards")
    }
}
