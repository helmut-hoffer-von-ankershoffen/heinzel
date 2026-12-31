import CryptoKit
import Foundation

// Standalone probe of the meeting countdown on Apple devices: hz's fixture decodes, every step of the prototype gives
// its line, colour and sound, a signed action matches the Python fixture and the client reads each answer. No app, no
// network.
@main
struct AttentionStateTests {
    struct Signed: Decodable {
        let label, public_key, device, method, path, nonce, body, canonical: String
        let timestamp: Int
        let headers: [String: String]
    }

    static let boundary = 1_796_637_600
    static let time: @Sendable (Date) -> String = { date in
        let minutes = 660 + (Int(date.timeIntervalSince1970) - boundary) / 60
        return "\(minutes / 60):" + String(format: "%02d", minutes % 60)
    }

    static func main() async throws {
        let fixtures = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "apple/tests/fixtures"
        let data = try Data(contentsOf: URL(fileURLWithPath: fixtures + "/attention-state.json"))
        let object = theFixtureDecodes(data)
        theWidgetReadsButOnlyTheAppAnswers()
        everyStepOfThePrototype()
        toldGoingDoneMutedAndSkipped()
        theRowOfAnOlderHz()
        emptyCalendarStatus(object)
        try theSignedFixtureVerifies(Data(contentsOf: URL(fileURLWithPath: fixtures + "/device-action-signed.json")))
        try await theClientReadsAndActs(object, data)
        await whatARefusalMeans(data)
        print("attention probe passed")
    }

    static func emptyCalendarStatus(_ object: AttentionObject) {
        let payload = Data(#"{"v":1,"object":null,"unread":{"since":null,"every":false}}"#.utf8)
        let unread = AttentionResponse.decode(payload)!
        var held = AttentionHeld()
        held.read(unread)
        precondition(held.emptyCalendarUnread?.line() == "Can't read one of your calendars.")
        precondition(held.object == nil, "A read failure must never become a countdown")

        let coming = AttentionRunning(title: "Upcoming", start: 1200, end: 2400)
        held.read(AttentionResponse(v: 1, coming: coming, unread: unread.unread))
        precondition(held.emptyCalendarUnread == unread.unread && held.object == nil,
                     "An upcoming meeting with no phone countdown must not hide a partial outage")
        precondition(AttentionResponse(v: 1, coming: coming, unread: unread.unread).macCalendarUnread == nil,
                     "The Mac already has an upcoming meeting row")

        let since = 1_796_633_400
        let now = Date(timeIntervalSince1970: TimeInterval(since + 60))
        let reading = AttentionUnread(since: since, every: true)
        let time = Date(timeIntervalSince1970: TimeInterval(since)).formatted(.dateTime.hour().minute())
        precondition(reading.line(now: now) == "Can't read your calendar since \(time).")
        held.read(AttentionResponse(v: 1, object: object, unread: reading))
        precondition(held.emptyCalendarUnread == nil && held.object == object, "A meeting keeps its place and choices")
        held.read(unread)
        held.read(AttentionResponse(v: 1))
        precondition(held.emptyCalendarUnread == nil, "Fresh or older healthy answers remove the status")
    }

    static func theWidgetReadsButOnlyTheAppAnswers() {
        let home = URL(string: "https://home.example.com")!
        let away = URL(string: "https://away.example.com")!
        func signed(_ origin: URL, scope: String = "current") -> AttentionLink {
            AttentionLink(client: AttentionClient(origin: origin)!, token: "hzd_test", workspaceID: "", scope: scope, signedIn: true)
        }
        let widget = AttentionLink(client: AttentionClient(origin: home)!, token: "hzw_test", workspaceID: "id", scope: "current")
        let page = signed(home)
        precondition(AttentionLink.forAction([page], hasSigner: false)?.signedIn == true)
        precondition(AttentionLink.forAction([widget, page], hasSigner: false)?.token == page.token)
        precondition(AttentionLink.forAction([widget, page], hasSigner: true)?.token == widget.token)
        precondition(AttentionLink.forAction([widget], hasSigner: false) == nil)
        precondition(AttentionLink.forAction([widget, signed(away)], hasSigner: false) == nil)
        precondition(AttentionLink.forAction([widget, signed(home, scope: "formerly")], hasSigner: false) == nil)
        let body = Data("one press".utf8)
        precondition(widget.cardPress(body, at: home, scope: "current") == nil)
        precondition(page.cardPress(body, at: away, scope: "current") == nil)
        precondition(page.cardPress(body, at: home, scope: "formerly") == nil)
        let request = page.cardPress(body, at: home, scope: "current")!
        precondition(request.url?.absoluteString == "https://home.example.com/api/_web/my-widget-press")
        precondition(request.httpMethod == "POST" && request.httpBody == body && !request.httpShouldHandleCookies)
        precondition(request.value(forHTTPHeaderField: "Authorization") == "Bearer " + page.token)
    }

    static func theFixtureDecodes(_ data: Data) -> AttentionObject {
        let response = AttentionResponse.decode(data)!
        let object = response.object!
        precondition(response.draft == nil && object.id == "f6d3f0142af40ce4" && object.rev == 0)
        precondition(object.mode == .meetFollow && object.target == boundary && object.nextStart == boundary)
        precondition(object.current?.title == "Roadmap sync" && object.next?.place == "Room Linde")
        precondition(object.next?.joinURL?.absoluteString == "https://meet.example.com/x")
        precondition(object.speaker.session == "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", "the speaker's session decodes")
        precondition(object.speaker.name == "Mina" && object.done == nil && !object.muted && !object.skip && !object.told)
        precondition(object.allows(.gonext) && object.allows(.extend) && object.allows(.join))
        precondition(object.row.filter { !$0.more }.map(\.word) == ["join", "onmyway", "stay"] && object.loudness == .full)
        let empty = AttentionResponse.decode(Data(#"{"v":1,"object":null}"#.utf8))!
        precondition(empty.object == nil)
        precondition(AttentionResponse.decode(Data(#"{"v":2,"object":null}"#.utf8)) == nil)
        let drafted = #"{"v":1,"object":null,"draft":{"id":"d-41","to":"organiser","text":"t","effect":"decline"}}"#
        precondition(AttentionResponse.decode(Data(drafted.utf8))!.draft?.effect == .decline)
        return object
    }

    static func make(_ mode: AttentionMode, told: Bool = false, muted: Bool = false, skip: Bool = false,
                     done: AttentionObject.Done? = nil, target: Int = boundary) -> AttentionObject {
        AttentionObject(
            id: "a1", rev: 1, mode: mode, target: target, nextStart: mode == .meetNone ? nil : boundary,
            current: mode == .meetNone || mode == .meetFollow ? .init(title: "Roadmap sync") : nil,
            next: mode == .meetNone ? nil : .init(title: "Supplier review", join: "https://meet.example.com/x"),
            speaker: .init(name: "Mina", hat: "#0f766e"), told: told, muted: muted, skip: skip, done: done, can: [])
    }

    /// An hz from before the row: the buttons come from its `can`, with Join or the reason for its absence.
    static func theRowOfAnOlderHz() {
        func words(_ mode: AttentionMode, _ can: [String], join: String? = "https://meet.example.com/x") -> [String] {
            var object = make(mode)
            if mode != .meetNone { object.next = .init(title: "Supplier review", join: join) }
            return AttentionObject(id: "a1", rev: 1, mode: mode, target: boundary, next: object.next, speaker: object.speaker,
                                   told: false, muted: false, skip: false, can: can).row.map { ($0.primary ? "*" : "") + $0.word }
        }
        precondition(words(.free, ["join", "late", "decline", "mute", "skip"]) == ["*join", "late", "decline", "hide"])
        precondition(words(.free, ["onmyway", "late", "decline", "mute", "skip"], join: "http://meet.example.com/x")
            == ["no_link", "*onmyway", "late", "decline", "hide"], "only an https link is one")
        precondition(words(.meetFollow, ["gonext", "extend", "mute", "skip"]) == ["*onmyway", "stay", "hide"])
        precondition(words(.meetNone, ["ended", "extend", "mute", "skip"]) == ["*ended", "extend", "hide"])
        precondition(words(.going, ["join", "mute", "skip"]) == ["*join", "hide"])
        precondition(AttentionWords.text("beam") == nil)
    }

    static func at(_ minute: Int, _ object: AttentionObject, locked: Bool = false) -> AttentionPresentation {
        AttentionPresentation(object, now: Date(timeIntervalSince1970: TimeInterval(boundary + minute * 60)),
                              macLocked: locked, time: time)
    }

    static func everyStepOfThePrototype() {
        typealias Row = (Int, String, AttentionColour, AttentionMacSound, AttentionPhoneSound, AttentionPhoneSound)
        // minute from the boundary, line, colour, Mac sound, iPhone sound, iPhone sound while the Mac is locked
        let table: [(AttentionMode, [Row])] = [
            (.free, [
                (-10, "Supplier review at 11:00.", .none, .silent, .silent, .silent),
                (-5, "Supplier review in 5 minutes.", .none, .chime, .sound, .sound),
                (-2, "2 minutes. Time to get up for Supplier review.", .amber, .chime, .soundAndHaptic, .soundAndHaptic),
                (-1, "One minute to Supplier review. They are waiting.", .amber, .ringRepeating, .sound, .sound),
                (0, "Supplier review now.", .red, .ringOnce, .haptic, .haptic),
                (1, "1 min late for Supplier review.", .red, .silent, .silent, .silent),
                (2, "2 min late for Supplier review.", .red, .ringOnce, .sound, .sound),
                (5, "Missed: Supplier review. Recorded.", .none, .silent, .silent, .silent),
            ]),
            (.meetNone, [
                (-10, "Roadmap sync ends at 11:00.", .none, .silent, .silent, .silent),
                (-5, "5 minutes left. Decide, and who does what.", .none, .silent, .haptic, .haptic),
                (-2, "2 minutes. Wrap up.", .amber, .silent, .haptic, .haptic),
                (-1, "One minute left.", .amber, .silent, .silent, .silent),
                (0, "Time is up.", .red, .silent, .sound, .sound),
                (1, "1 min over time.", .red, .silent, .silent, .silent),
                (2, "2 min over time.", .red, .silent, .silent, .silent),
                (5, "5 min over time.", .red, .silent, .silent, .silent),
            ]),
            (.meetFollow, [
                (-10, "Ends at 11:00, then Supplier review.", .none, .silent, .silent, .silent),
                (-5, "5 minutes left. Decide, and who does what. Supplier review is next.", .none, .silent, .haptic, .haptic),
                (-2, "2 minutes. Wrap up, then Supplier review.", .amber, .silent, .haptic, .haptic),
                (-1, "One minute, then Supplier review.", .amber, .silent, .haptic, .haptic),
                (0, "Supplier review now. Roadmap sync is over time.", .red, .silent, .sound, .sound),
                (1, "1 min late for Supplier review.", .red, .ringOnce, .silent, .silent),
                (2, "2 min late for Supplier review.", .red, .silent, .haptic, .haptic),
                (5, "5 min late for Supplier review.", .red, .silent, .silent, .silent),
            ]),
        ]
        for (mode, rows) in table {
            for (minute, line, colour, mac, phone, lockedPhone) in rows {
                let shown = at(minute, make(mode))
                precondition(shown.line == line, shown.line)
                precondition(shown.colour == colour && shown.macSound == mac && shown.phoneSound == phone, line)
                let locked = at(minute, make(mode), locked: true)
                precondition(locked.macSound == .nothing && locked.phoneSound == lockedPhone, line)
            }
        }
        precondition([-10, -5, -2, -1, 0, 1].map { at($0, make(.free)).stage } == [0, 1, 2, 3, 4, 5])
        precondition(at(-5, make(.free)).countdown == "5:00" && at(0, make(.free)).countdown == "Now")
        precondition(at(0, make(.meetNone)).countdown == "0:00" && at(2, make(.meetNone)).countdown == "+2:00")
        // Late for the next meeting somebody waits: it rings once in the first late minute, never again.
        precondition(at(1, make(.meetFollow)).macSound == .ringOnce && at(2, make(.meetFollow)).macSound == .silent)
        precondition(at(5, make(.meetFollow)).macSound == .silent && at(1, make(.meetNone)).macSound == .silent)
        precondition(at(1, make(.meetFollow, muted: true)).macSound == .muted)
        precondition(at(1, make(.meetFollow, skip: true)).macSound == .silent)
        var waiting = make(.meetFollow)
        waiting.quiet = true
        precondition(at(1, waiting).macSound == .silent)
        precondition(at(1, make(.meetFollow, done: .init(kind: .joined, at: boundary))).macSound == .silent)
        // One cue per step, not one per minute inside a step.
        precondition(at(-5, make(.free)).cue == at(-3, make(.free)).cue)
        precondition(at(1, make(.free)).cue != at(2, make(.free)).cue)
    }

    /// The next meeting's place is a line of its own under the detail, in every mode that names the next meeting.
    static func placeLines() {
        let rooms = "Lisbon-5-5.10 Room-X (7) [ZOOM Room], Porto-2-2.04 Room-Y (9) [ZOOM Room]"
        let served = #"{"title":"Planning","place":"\#(rooms)","where":"Porto-2-2.04 Room-Y +1","join":"https://meet.example.com/x"}"#
        let next = try! JSONDecoder().decode(AttentionObject.Next.self, from: Data(served.utf8))
        precondition(next.placeLine == "Porto-2-2.04 Room-Y +1" && next.place == rooms)
        for mode in [AttentionMode.meetFollow, .free, .going] {
            var object = make(mode)
            object.next = next
            let shown = at(-2, object)
            precondition(shown.place == "Porto-2-2.04 Room-Y +1" && shown.placeFull == rooms, "\(mode)")
            precondition(!shown.detail.contains("Room"), shown.detail)
        }
        precondition(at(0, make(.meetNone)).place == nil)
        // Online only, from an hz before .79 (no `where`): the link says it is a video call.
        precondition(at(0, make(.free)).place == "Video call")
        var bare = make(.free)
        bare.next = .init(title: "Supplier review")
        precondition(at(0, bare).place == nil && at(0, bare).placeFull == nil)
        let coming = try! JSONDecoder().decode(
            AttentionRunning.self, from: Data(#"{"title":"Planning","start":1,"end":2,"where":"Zoom"}"#.utf8))
        precondition(coming.placeLine == "Zoom")
    }

    static func toldGoingDoneMutedAndSkipped() {
        let later = boundary + 600
        precondition(at(0, make(.free, told: true, target: later)).line == "They know: you join at 11:10.")
        precondition(at(0, make(.meetFollow, told: true)).line == "Time is up. They expect you in Supplier review now.")
        precondition(at(0, make(.meetFollow, told: true)).detail == "Next: Supplier review · 11:00 · told: you join 11:00")
        precondition(at(0, make(.meetNone)).detail == "Roadmap sync · nothing after")
        precondition(at(0, make(.free)).detail == "Supplier review · 11:00")
        placeLines()
        headlines()
        severalAtOnce()
        let going = at(-2, make(.going))
        precondition(going.line == "You are on your way to Supplier review." && going.countdown == "11:00")
        precondition(going.colour == .none && going.macSound == .silent && going.phoneSound == .silent)
        precondition(at(0, make(.going)).line == "Supplier review has started.")
        for (kind, line) in [(AttentionObject.Done.Kind.joined, "Joined Supplier review."),
                             (.declined, "Declined Supplier review."), (.ended, "Roadmap sync ended 10:58."),
                             (.missed, "Missed: Supplier review. Recorded.")] {
            let shown = at(0, make(.meetFollow, done: .init(kind: kind, at: boundary - 120)))
            precondition(shown.line == line && !shown.live && shown.phoneSound == .silent, shown.line)
        }
        // A long title is cut in the line and the detail, so the window keeps its size and the minutes stay in view.
        let long = "Quarterly cross-functional supplier and logistics alignment review (EMEA)"
        let cut = "Quarterly cross-functional supplier and…"
        // The time an old read was made stays in view behind a long title.
        let old = " · as of 09:40"
        precondition(AttentionPresentation.short(String(cut.dropLast()) + " more words" + old) == cut + old)
        // A title that speaks of an age itself is all title, and hidden as a whole.
        precondition(AttentionPresentation.plain("Divorce · as of March") == "Divorce · as of March")
        precondition(AttentionPresentation.age("Standup · as of Mon 09:40") == " · as of Mon 09:40")
        precondition(AttentionPresentation.age(place: "Room 1 · as of 09:40") == nil)
        // Hidden titles and places hide no age: that is no secret.
        let aged = AttentionObject(
            id: "a1", rev: 1, mode: .meetFollow, target: boundary, nextStart: boundary,
            current: .init(title: "Doctor" + old, private: true),
            next: .init(title: "Lawyer", private: true, place: "Room 1", placeLine: "as of 09:40 · Room 1"),
            speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: false, skip: false, can: [],
            also: .init(title: "Bank" + old, private: true, start: boundary))
        for (audience, names) in [(AttentionAudience.alone, ["Private meeting", "Private meeting", "Private meeting"]),
                                  (.shared, ["This meeting", "Next meeting", "Another meeting"])] {
            let hidden = aged.veiled(audience, opened: false)
            precondition(hidden.current?.title == names[0] + old && hidden.also?.title == names[2] + old)
            precondition(hidden.next?.title == names[1] && hidden.next?.shownPlace == "as of 09:40" && hidden.next?.place == nil)
            let shown = at(-2, hidden)
            precondition(shown.also?.contains(names[2] + old) == true && shown.place == "as of 09:40", shown.also ?? "nil")
        }
        precondition(AttentionPresentation.short("Standup" + old) == "Standup" + old && AttentionPresentation.plain("Standup" + old) == "Standup")
        let wordy = AttentionObject(
            id: "a1", rev: 1, mode: .meetFollow, target: boundary, nextStart: boundary, current: .init(title: long),
            next: .init(title: long), speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: false,
            skip: false, can: [])
        precondition(at(-2, wordy).line == "2 minutes. Wrap up, then \(cut).", at(-2, wordy).line)
        precondition(at(0, wordy).line == "\(cut) now. \(cut) is over time.")
        precondition(at(-2, wordy).detail == "Next: \(cut) · 11:00")
        precondition(at(0, make(.free)).line == "Supplier review now." && at(-5, make(.free)).line == "Supplier review in 5 minutes.")
        var invited = make(.free)
        invited.quiet = true
        precondition((-10...2).allSatisfy { at($0, invited).macSound == .silent && at($0, invited).phoneSound == .silent })
        precondition((-10...2).allSatisfy { at($0, invited).colour == .none }, "no amber or red for an unanswered one")
        precondition(at(-1, invited, locked: true).macSound == .nothing)
        precondition(at(-1, make(.free)).line == "One minute to Supplier review. They are waiting."
            && at(-2, make(.free)).line == "2 minutes. Time to get up for Supplier review.")
        precondition(at(-1, invited).line == "Supplier review in 1 minute." && at(-2, invited).line == "Supplier review in 2 minutes.",
                     "nobody waits for an unanswered invitation or a block of one's own: it does not press")
        precondition(at(-5, invited).line == at(-5, make(.free)).line && at(0, invited).line == "Supplier review now.")
        let muted = at(-2, make(.free, muted: true))
        precondition(muted.macSound == .muted && muted.phoneSound == .muted)
        let skipped = at(-2, make(.free, skip: true))
        precondition(skipped.macSound == .silent && skipped.phoneSound == .silent && skipped.live)
    }

    /// Two meetings at once: when to leave the running one, and both names while the person has not chosen.
    static func severalAtOnce() {
        var leaving = make(.meetFollow)
        leaving.runsUntil = boundary + 900
        precondition([-10, -5, -2, -1, 0, 2].map { at($0, leaving).line } == [
            "Leave at 11:00 for Supplier review.", "Leave in 5 minutes for Supplier review.",
            "2 minutes. Say goodbye, then Supplier review.", "One minute, then Supplier review.",
            "Supplier review now. Roadmap sync is still on.", "2 min late for Supplier review."])
        precondition(at(-5, leaving).headline == "Leave in 5 minutes." && at(0, leaving).headline == "Time to leave.")
        // A break is silent until it is time to go; the steps after it are planned.
        var resting = make(.free)
        (resting.pause, resting.goAt) = (true, boundary - 120)
        precondition(at(-5, resting).phoneSound == .silent && at(-5, resting).colour == .none)
        precondition(at(-2, resting).phoneSound == .soundAndHaptic && at(0, resting).colour == .red)
        var either = make(.free)
        either.also = .init(title: "Budget round", start: boundary)
        either.either = []
        precondition(at(-5, either).line == "Supplier review or Budget round in 5 minutes.")
        var focus = make(.meetNone)
        focus.current = .init(title: "Deep work", kind: "focus")
        precondition(at(0, focus).line == "Focus time is over.")
    }

    /// The first line of a surface that also shows the sub line: it never names what the sub line names.
    static func headlines() {
        let steps = [-10, -5, -2, -1, 0, 1]
        let table: [(AttentionMode, [String])] = [
            (.meetFollow, ["Ends at 11:00.", "5 minutes left. Decide, and who does what.", "2 minutes. Wrap up.", "One minute left.", "Time is up.",
                           "1 min late."]),
            (.meetNone, ["Ends at 11:00.", "5 minutes left. Decide, and who does what.", "2 minutes. Wrap up.", "One minute left.", "Time is up.",
                         "1 min over time."]),
            (.free, ["Up next.", "Starts in 5 minutes.", "2 minutes. Time to get up.", "One minute. They are waiting.",
                     "Now.", "1 min late."]),
        ]
        for (mode, lines) in table {
            precondition(steps.map { at($0, make(mode)).headline } == lines, "\(mode)")
            // The sub line names the next meeting, so the headline never does.
            precondition(steps.allSatisfy { !at($0, make(mode)).headline.contains("Supplier review") }, "\(mode)")
        }
        precondition(at(0, make(.meetFollow, told: true)).headline == "Time is up. They expect you now.")
        precondition(at(0, make(.meetNone, told: true)).headline == "Time is up.")
        precondition(at(0, make(.free, told: true, target: boundary + 600)).headline == "They know: you join at 11:10.")
        var invited = make(.free)
        invited.quiet = true
        precondition(at(-2, invited).headline == "Starts in 2 minutes." && at(-1, invited).headline == "Starts in 1 minute.")
        precondition(at(-2, make(.going)).headline == "You are on your way.")
        precondition(at(0, make(.going)).headline == "It has started.")
        precondition(at(-2, make(.going)).detail == "Supplier review" && at(-2, make(.going)).place == "Video call")
        // The one-line surfaces keep the full sentence, which the server's `_spoken` repeats.
        precondition(at(-5, make(.meetFollow)).line == "5 minutes left. Decide, and who does what. Supplier review is next.")
        precondition(at(-5, make(.meetFollow)).headline != at(-5, make(.meetFollow)).line)
        let done = at(0, make(.meetFollow, done: .init(kind: .joined, at: boundary)))
        precondition(done.headline == done.line && done.headline == "Joined Supplier review.")
    }

    static func theSignedFixtureVerifies(_ data: Data) throws {
        let fixture = try JSONDecoder().decode(Signed.self, from: data)
        let key = try Curve25519.Signing.PrivateKey(
            rawRepresentation: Data(SHA256.hash(data: Data(fixture.label.utf8))))
        let signer = DeviceActionSigner(device: fixture.device, signing: key)
        precondition(signer.publicKey == fixture.public_key)
        let message = DeviceActionSigner.canonical(
            device: fixture.device, method: fixture.method.lowercased(), path: fixture.path,
            timestamp: fixture.timestamp, nonce: fixture.nonce, body: Data(fixture.body.utf8))
        precondition(message == Data(fixture.canonical.utf8))
        let theirs = Data(base64URL: fixture.headers["Heinzel-Signature"]!)!
        precondition(key.publicKey.isValidSignature(theirs, for: message))
        // CryptoKit salts Ed25519 signatures: ours differs in bytes and still verifies.
        var headers = try signer.headers(
            method: fixture.method, path: fixture.path, body: Data(fixture.body.utf8),
            now: Date(timeIntervalSince1970: TimeInterval(fixture.timestamp)), nonce: fixture.nonce)
        let ours = headers.removeValue(forKey: "Heinzel-Signature")!
        precondition(ours.count == 86 && key.publicKey.isValidSignature(Data(base64URL: ours)!, for: message))
        precondition(headers == fixture.headers.filter { $0.key != "Heinzel-Signature" })
        let nonce = DeviceActionSigner.nonce()
        precondition(nonce.count == 22 && nonce != DeviceActionSigner.nonce())
    }

    static func answering(_ status: Int, _ body: Data) -> AttentionClient.Perform {
        { request in
            (body, HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
        }
    }

    /// Only a refusal of hz ends the countdown on this phone, or a sign-in that is gone for sure. No answer, an answer that
    /// takes too long and one that says nothing change nothing, also while the widgets' credential is being renewed.
    @MainActor static func whatARefusalMeans(_ body: Data) async {
        enum Answer { case status(Int), offline, late }
        final class Phone {
            /// What each look finds, the last one again.
            var looks: [[(token: String, answer: Answer, renewing: Bool)]]
            var gone = false, refused: [String] = []
            init(_ looks: [[(String, Answer, Bool)]]) { self.looks = looks.map { $0.map { (token: $0.0, answer: $0.1, renewing: $0.2) } } }
        }
        func reads(_ phone: Phone) async -> String {
            let standing = await AttentionStanding.read(gone: { phone.gone }, find: {
                let look = phone.looks.count > 1 ? phone.looks.removeFirst() : phone.looks.first ?? []
                return look.map { found in
                    let client = AttentionClient(origin: URL(string: "https://hz.example")!, perform: { request in
                        switch found.answer {
                        case .status(let code): try await answering(code, body)(request)
                        case .offline: throw URLError(.notConnectedToInternet)
                        case .late: throw URLError(.timedOut)
                        }
                    })!
                    return AttentionLink(client: client, token: found.token, workspaceID: "w", scope: "s", renewing: found.renewing,
                                         refused: { phone.refused.append(found.token) })
                }
            })
            return switch standing {
            case .served(let response, let link): "\(link.token) \(response == nil ? "none" : "served")"
            case .unknown: "unknown"
            case .ended: "ended"
            }
        }
        let table: [(String, [[(String, Answer, Bool)]], String)] = [
            ("answered", [[("a", .status(200), false)]], "a served"), ("off", [[("a", .status(404), false)]], "a none"),
            ("no answer", [[("a", .offline, false)]], "unknown"), ("timeout", [[("a", .late, false)]], "unknown"),
            ("503", [[("a", .status(503), false)]], "unknown"), ("refused", [[("a", .status(401), false)]], "ended"),
            ("renewed meanwhile", [[("a", .status(401), false)], [("b", .status(200), false)]], "b served"),
            ("the other sign-in counts", [[("a", .status(401), false), ("b", .status(200), false)]], "b served"),
            ("refused, then no answer", [[("a", .status(401), false), ("b", .status(503), false)]], "unknown"),
            ("both refused", [[("a", .status(401), false), ("b", .status(401), false)]], "ended"),
            ("during a renewal the old one still reads", [[("a", .status(200), true)]], "a served"),
            ("during a renewal, no answer", [[("a", .offline, true)]], "unknown"),
            ("during a renewal, timeout", [[("a", .late, true)]], "unknown"),
            ("during a renewal, 503", [[("a", .status(503), true)]], "unknown"),
            ("hz took the new one, its answer was lost", [[("a", .status(401), true)]], "unknown"),
            ("refused as its renewal began", [[("a", .status(401), false)], [("a", .status(401), true)]], "unknown"),
            ("another one is renewed", [[("a", .status(401), false)], [("b", .status(401), true)]], "ended"),
            ("no sign-in, nobody knows why", [[]], "unknown"),
        ]
        for (name, looks, expected) in table {
            let got = await reads(Phone(looks))
            precondition(got == expected, "\(name): \(got)")
        }
        let taken = Phone([[]]), out = Phone([[("a", .status(401), false)]]), renewed = Phone([[("a", .status(401), true)]])
        taken.gone = true
        let left = await (reads(taken), reads(out), reads(renewed))
        precondition(left == ("ended", "ended", "unknown") && out.refused == ["a"] && renewed.refused.isEmpty,
                     "the widgets' data goes with a refused credential, never with one that is being renewed")

        // A paired phone is never gone by itself, whatever is missing; the iCloud phone is once the Mac took the sign-in back.
        func gone(_ workspace: String?, shared: Bool, _ inKeychain: Bool?, renewing: Bool = false) -> Bool {
            AttentionStanding.gone(workspace: workspace, shared: shared, inKeychain: inKeychain, renewing: renewing)
        }
        precondition(gone("", shared: false, nil) && gone(nil, shared: true, true), "signed out")
        for inKeychain in [true, false, nil] {
            for renewing in [true, false] { precondition(!gone("https://a", shared: false, inKeychain, renewing: renewing)) }
        }
        precondition(gone("https://a", shared: true, false))
        precondition(!gone("https://a", shared: true, nil) && !gone("https://a", shared: true, true), "locked, or still there")
        precondition(!gone("https://a", shared: true, false, renewing: true))
    }

    static func theClientReadsAndActs(_ object: AttentionObject, _ body: Data) async throws {
        let origin = URL(string: "https://hz.example")!
        for refused in ["http://hz.example", "https://a@hz.example", "https://hz.example/x", "file:///x"] {
            precondition(AttentionClient(origin: URL(string: refused)!) == nil, refused)
        }
        precondition(AttentionClient(origin: URL(string: "http://127.0.0.1:8000")!) != nil)
        precondition(AttentionClient.pollInterval(object) == 15 && AttentionClient.pollInterval(nil) == 60)
        let client = AttentionClient(origin: origin)!
        let read = client.readRequest(token: "t", workspaceID: "w")
        precondition(read.url?.absoluteString == "https://hz.example/api/_web/attention")
        precondition(read.value(forHTTPHeaderField: "Authorization") == "Bearer t")
        precondition(read.value(forHTTPHeaderField: "X-Hz-Workspace-Id") == "w")

        let signer = DeviceActionSigner(device: "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f", signing: .init())
        let acted = try client.actRequest(.mute(object, on: true), signer: signer)
        precondition(acted.url?.path == "/api/_web/device-action/attention" && acted.httpMethod == "POST")
        precondition(acted.value(forHTTPHeaderField: "Authorization") == nil)
        precondition(String(decoding: acted.httpBody!, as: UTF8.self)
            == #"{"act":"mute","id":"f6d3f0142af40ce4","on":true,"rev":0}"#)
        let extended = try client.actRequest(.extend(object, minutes: 5), signer: signer)
        precondition(String(decoding: extended.httpBody!, as: UTF8.self)
            == #"{"act":"extend","id":"f6d3f0142af40ce4","minutes":5,"rev":0}"#)
        var priced = object
        priced.prices = [.init(minutes: 5, costs: "nothing", until: 1_796_637_900, key: "ab"), .init(minutes: 10, costs: "nothing", key: "")]
        let held = try AttentionClient.body(.extend(priced, minutes: 5))
        precondition(String(decoding: held, as: UTF8.self)
            == #"{"act":"extend","id":"f6d3f0142af40ce4","key":"ab","minutes":5,"rev":0,"until":1796637900}"#, "the line it was announced with")
        precondition(AttentionAction.extend(priced, minutes: 10).until == nil, "a preview comes first: nothing to hold it to")

        let draft = AttentionDraft(id: "d-0123456789ab", to: "organiser", subject: "s", text: "t", effect: .message)
        let approving = try client.actRequest(.approve(object, draft), signer: signer)
        precondition(String(decoding: approving.httpBody!, as: UTF8.self)
            == #"{"act":"approve","draft":"d-0123456789ab","id":"f6d3f0142af40ce4","rev":0}"#)
        precondition(approving.timeoutInterval == 30)
        let refusal = Data(#"{"v":1,"object":null,"sent":false,"error":"Not done: x"}"#.utf8)
        let failed = AttentionClient(origin: origin, perform: answering(502, refusal))!
        let notSent = await failed.act(.approve(object, draft), signer: signer)
        precondition(notSent == .notSent(AttentionResponse.decode(refusal)!))
        precondition(!AttentionResponse.decode(refusal)!.confirms(draft))
        precondition(AttentionResponse(v: 1, sent: true).confirms(draft) && !AttentionResponse(v: 1).confirms(draft))
        let declining = AttentionDraft(id: draft.id, to: "organiser", text: "t", effect: .decline)
        precondition(AttentionResponse(v: 1, declined: true).confirms(declining))
        precondition(!AttentionResponse(v: 1, sent: true).confirms(declining))

        let response = AttentionResponse.decode(body)!
        func make(_ status: Int) -> AttentionClient {
            AttentionClient(origin: origin, perform: answering(status, body))!
        }
        for (status, outcome) in [(200, AttentionReadOutcome.received(response)), (401, .rejected), (404, .off),
                                  (500, .unavailable)] {
            let got = await make(status).read(token: "t", workspaceID: "w")
            precondition(got == outcome, "\(status)")
        }
        for (status, outcome) in [(200, AttentionActOutcome.done(response)), (409, .stale(response)), (404, .unknown),
                                  (401, .refused(401))] {
            let got = await make(status).act(.goNext(object), signer: signer)
            precondition(got == outcome, "\(status)")
        }
        let offline = AttentionClient(origin: origin, perform: { _ in throw URLError(.notConnectedToInternet) })!
        let lost = await offline.act(.ended(object), signer: signer)
        precondition(lost == .unreachable)
        let garbled = await AttentionClient(origin: origin, perform: answering(200, Data("{".utf8)))!
            .act(.ended(object), signer: signer)
        precondition(garbled == .unconfirmed)
        try await theICloudSignInAnswersToo(object, response, body)
    }

    /// A phone signed in only through iCloud has no action key: it sends what the web app sends, and understands it.
    static func theICloudSignInAnswersToo(_ object: AttentionObject, _ response: AttentionResponse, _ body: Data) async throws {
        let origin = URL(string: "https://hz.example")!
        let sent = try AttentionClient(origin: origin)!.actRequest(.mute(object, on: true), signIn: "hzd_x")
        precondition(sent.url?.path == "/api/org/attention-web-act" && sent.httpMethod == "POST")
        precondition(sent.value(forHTTPHeaderField: "Authorization") == "Bearer hzd_x")
        let wrapped = try JSONDecoder().decode([String: String].self, from: sent.httpBody!)
        precondition(wrapped == ["body": #"{"act":"mute","id":"f6d3f0142af40ce4","on":true,"rev":0}"#])
        for (http, status, outcome) in [(200, 200, AttentionActOutcome.done(response)), (200, 409, .stale(response)),
                                        (200, 404, .unknown), (401, 200, .refused(401))] {
            let answer = try JSONSerialization.data(withJSONObject: ["status": status, "body": JSONSerialization.jsonObject(with: body)])
            let got = await AttentionClient(origin: origin, perform: answering(http, answer))!.act(.goNext(object), signIn: "hzd_x")
            precondition(got == outcome, "\(http) \(status)")
        }
        let garbled = await AttentionClient(origin: origin, perform: answering(200, Data("{".utf8)))!
            .act(.ended(object), signIn: "hzd_x")
        precondition(garbled == .unconfirmed)
        let offline = await AttentionClient(origin: origin, perform: { _ in throw URLError(.notConnectedToInternet) })!
            .act(.ended(object), signIn: "hzd_x")
        precondition(offline == .unreachable)
    }
}
