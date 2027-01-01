import CryptoKit
import Foundation

// Standalone probe of Live Activities (ADR 0182): a state sealed by Python opens here, anything else shows the generic
// line, the display key is a file made once, and the views' words and tap routes are what they claim. No app, no network.
@main
struct LiveActivityTests {
    final class Center: AttentionNoticeCenter, @unchecked Sendable {
        var pending: [String: AttentionNotice] = ["other.notice": AttentionNotice(
            identifier: "other.notice", date: .now, title: "", body: "", sound: .none, category: nil, object: "o")]
        /// Shown ones: the name the system has for each, and what it carries.
        var shown: [String: [String: String]] = [:]
        func pendingNotices() async -> [String] { Array(pending.keys) }
        func shownNotices() async -> [String] { shown.filter { AttentionNotifications.isOurs($0.key, $0.value) }.map(\.key) }
        func removeNotices(_ identifiers: [String], delivered: Bool) {
            identifiers.forEach { pending[$0] = nil }
            if delivered { identifiers.forEach { shown[$0] = nil } }
        }
        func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws {
            precondition(seconds >= 1)
            pending[notice.identifier] = notice
        }
    }

    final class Claims: CountdownClaimStore, @unchecked Sendable {
        var held: [String: String] = [:]
        func add(_ key: String, _ value: String) -> Bool {
            guard held[key] == nil else { return false }
            held[key] = value
            return true
        }
        func value(_ key: String) -> String? { held[key] }
        func set(_ key: String, _ value: String) { held[key] = value }
        func remove(_ key: String) { held[key] = nil }
        func keys() -> [String] { Array(held.keys) }
    }

    struct Case: Decodable {
        struct Alert: Decodable {
            let identifier: String
            let due: Int
            let title: String
            let body: String
            let sound: PushCountdown.Sound
            var urgent: Bool? = nil
        }
        let object: AttentionObject
        let alerts: [Alert]
    }

    /// hz pushes the steps the phone schedules: same identifiers, times, lines and sounds.
    static func countdownPushesMatch(_ data: Data) throws {
        for expected in try JSONDecoder().decode([Case].self, from: data) {
            let early = Date(timeIntervalSince1970: TimeInterval(expected.object.target - 600))
            let plan = AttentionNotifications.plan(expected.object, now: early).filter {
                !$0.identifier.hasSuffix(AttentionNotifications.nextSuffix)
            }
            precondition(plan.count == expected.alerts.count)
            for (notice, alert) in zip(plan, expected.alerts) {
                precondition(notice.identifier == alert.identifier && Int(notice.date.timeIntervalSince1970) == alert.due)
                precondition(notice.title == alert.title && notice.body == alert.body, "\(notice.body) / \(alert.body)")
                precondition(notice.urgent == (alert.urgent ?? false), notice.identifier)
                precondition(notice.sound == (alert.sound == .tap ? .tap : .standard))
            }
        }
    }

    /// Signed out or removed: nothing rings any more and no title stays in the notification centre, pushed ones included.
    static func signedOutLeavesNothing() async {
        let center = Center(), claims = Claims()
        await AttentionNotifications.sync(object(.free), center: center, now: at(-3), claims: claims)
        precondition(center.pending.count == 5 && claims.held.count == 4)
        center.shown = ["heinzel.attention.a1.-5": ["attention": "a1"], "0f8c4f5e": ["notice": "countdown-a1--5", "path": "/"],
                        "11aa22bb": ["notice": "note-7", "path": "/"]]
        await AttentionNotifications.forget(center: center, now: at(-3), claims: claims)
        precondition(Set(center.pending.keys) == ["other.notice"], "still planned: \(center.pending.keys)")
        precondition(Set(center.shown.keys) == ["11aa22bb"], "still shown: \(center.shown.keys)")
        precondition(claims.held.isEmpty, "signed in again, the steps ring as before")
        await AttentionNotifications.sync(object(.free), center: center, now: at(-3), claims: claims)
        precondition(center.pending.count == 5 && claims.held.count == 4, "read again, everything is planned at once")
    }

    /// A step rings once, whether the push or the scheduled notification comes to it first.
    static func countdownRingsOnce() async {
        func push(_ offset: Int, due: Int? = nil) -> PushCountdown {
            PushCountdown(object: "a1", offset: offset, due: due ?? target + offset * 60, sound: .standard)
        }
        let identifier = "heinzel.attention.a1.-5"
        let scheduled = Claims()
        await AttentionNotifications.sync(object(.free), center: Center(), now: at(-10), claims: scheduled)
        precondition(push(-5).identifier == identifier && !push(-5).rings(scheduled, now: at(-5)), "scheduled here")
        precondition(!push(-5, due: target - 295).rings(scheduled, now: at(-5)), "the same alert, seconds apart")
        precondition(push(-5, due: target).rings(scheduled, now: at(0)), "a moved target is a new alert")

        // The next start's step, scheduled while the meeting before it runs, is not rung again by hz's push of it.
        var gap = object(.meetFollow)
        gap.nextStart = target + 600
        let ahead = Claims()
        await AttentionNotifications.sync(gap, center: Center(), now: at(-10), claims: ahead)
        precondition(!push(-5, due: target + 300).rings(ahead, now: at(5)), "rung by the phone already")

        let pushed = Claims()
        precondition(push(-5).rings(pushed, now: at(-5)) && !push(-5).rings(pushed, now: at(-5)), "once")
        let center = Center()
        await AttentionNotifications.sync(object(.free), center: center, now: at(-6), claims: pushed)
        precondition(center.pending[identifier] == nil && center.pending["heinzel.attention.a1.-2"] != nil)

        // Cancelled before it rang: the claim goes with it. One that rang stays claimed.
        let cancelled = Claims()
        let other = Center()
        await AttentionNotifications.sync(object(.free), center: other, now: at(-10), claims: cancelled)
        await AttentionNotifications.sync(object(.going), center: other, now: at(-4), claims: cancelled)
        precondition(cancelled.held[identifier] != nil && cancelled.held["heinzel.attention.a1.-2"] == nil)

        precondition(!push(0).rings(Claims(), now: at(2)), "a late push stays silent")
        precondition(!push(0).rings(nil, now: at(0)), "without a shared store a push stays silent")
        CountdownClaims.prune(cancelled, now: at(2000))
        precondition(cancelled.held.isEmpty)
    }

    static let target = 1_796_637_600
    static let situations = try! JSONDecoder().decode([String: AttentionObject].self, from: Data(contentsOf:
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("fixtures/attention-situations.json")))

    static func object(_ mode: AttentionMode, muted: Bool = false, skip: Bool = false,
                       can: [String]? = nil, done: AttentionObject.Done? = nil) -> AttentionObject {
        AttentionObject(
            id: "a1", rev: 1, mode: mode, target: target, nextStart: mode == .meetNone ? nil : target,
            current: mode == .free || mode == .going ? nil : .init(title: "Roadmap sync"),
            next: mode == .meetNone ? nil : .init(id: "supplier", title: "Supplier review", join: "https://meet.example.com/x"),
            speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: muted, skip: skip, done: done,
            can: can ?? (mode == .free ? ["join", "late", "decline", "mute", "skip"]
                : mode == .meetNone ? ["ended", "extend", "mute", "skip"]
                : mode == .going ? ["mute", "skip"] : ["gonext", "extend", "mute", "skip"]))
    }

    static let overlaps = try! JSONDecoder().decode([String: AttentionResponse].self, from: Data(contentsOf:
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("fixtures/attention-overlap.json")))

    /// Several at one start: no Join for one of them on the Lock Screen, but ending first and "Choose…", which opens the
    /// app. A private meeting has no title there, nor in a notification. The last minute is urgent, once.
    static func whichOne() throws {
        let free = CountdownPresentation(overlaps["asked"]!.object!, now: at(-4), time: { _ in "11:00" })
        precondition(free.buttons.map(\.title) == ["Choose…"] && free.buttons[0].primary && !free.buttons[0].inPlace)
        precondition(free.detail == "Roadmap sync or Budget round · 11:00", free.detail ?? "")
        let inside = overlaps["asked-in-a-meeting"]!.object!
        let running = CountdownPresentation(inside, now: at(-4))
        precondition(running.buttons.map(\.act) == [.ended, .choose, .extend] && running.buttons.filter(\.primary).map(\.act) == [.choose])
        precondition(CountdownPresentation(overlaps["chosen"]!.object!, now: at(-4)).buttons.first?.act == .join, "chosen: its own Join")
        for (name, answer) in overlaps {
            guard let object = answer.object, object.mode != .going, object.loudness != .silent else { continue }
            precondition(AttentionNotifications.category(object) != nil, "\(name): no category for its row")
        }
        precondition(AttentionNotifications.categories["heinzel.attention.row.ended-choose-extend"] == [.ended, .choose, .extend, .mute])
        precondition(!AttentionNotifications.inPlace.contains(.choose), "it needs the app")
        // The running one over: which one is still open, ending it is not.
        precondition(inside.between.either != nil && !inside.between.sight.contains { $0.known == .ended })
        let ask = overlaps["asked"]!, chosen = overlaps["chosen"]!, said = overlaps["all-said"]!
        precondition(ask.overlap!.question(ask.object)?.decided == false && chosen.overlap!.question(chosen.object)?.decided == true)
        precondition(said.overlap?.question(said.object) == nil && ask.overlap!.question(nil) == nil)

        var secret = object(.meetFollow)
        secret.current?.private = true
        secret.next?.private = true
        for minute in [-10, -4, 0, 1] {
            let shown = CountdownPresentation(secret, now: at(minute))
            for text in [shown.headline, shown.detail ?? "", shown.spoken] {
                precondition(!text.contains("Roadmap") && !text.contains("Supplier"), text)
            }
        }
        precondition(AttentionNotifications.plan(secret, now: at(-10)).allSatisfy { !$0.body.contains("Roadmap") && !$0.body.contains("Supplier") })
        // Every step names its meeting, a private one as that; its card has the time and Join all the same.
        var next = overlaps["chosen"]!.object!
        for (hidden, name) in [(false, AttentionPresentation.short(next.next!.title)), (true, "Private meeting")] {
            next.next?.private = hidden
            let start = Date(timeIntervalSince1970: TimeInterval(next.target))
            let plan = AttentionNotifications.plan(next, now: start - 600)
            precondition(plan.count == 5 && plan.allSatisfy { $0.body.contains(name) }, "\(plan.map(\.body))")
            let card = CountdownPresentation(next, now: start - 240, time: { _ in "11:00" })
            precondition(card.detail == "\(name) · 11:00" && card.buttons.first?.act == .join, "\(card.detail ?? "") \(card.buttons)")
        }

        for item in [object(.free), object(.meetFollow)] {
            precondition(AttentionNotifications.plan(item, now: at(-10)).filter(\.urgent).map(\.date) == [at(-1)])
        }
        precondition(AttentionNotifications.plan(object(.free, muted: true), now: at(-10)).allSatisfy { !$0.urgent })
        precondition(AttentionNotifications.plan(object(.meetNone), now: at(-10)).allSatisfy { !$0.urgent }, "nobody waits")
        precondition(AttentionNotifications.plan(object(.going), now: at(-4)).isEmpty, "a reaction on any device ends it")
    }

    /// The system keeps an ended activity until its date, whatever it is told later: an answer needs a new one, for 30
    /// seconds, or the old one goes at once.
    static func answers() {
        func step(_ object: AttentionObject, _ now: Date, running: Bool = false, ended: Int? = nil,
                  started: CountdownPresentation.Started? = nil) -> CountdownPresentation.Step {
            CountdownPresentation.step(object, id: "countdown-a1", running: running, ended: ended, started: started, now: now)
        }
        func answered(_ kind: AttentionObject.Done.Kind) -> AttentionObject {
            let done = object(.meetNone)
            return AttentionObject(id: done.id, rev: 2, mode: .meetNone, target: target, current: done.current, speaker: done.speaker,
                                   told: false, muted: false, skip: false, done: .init(kind: kind, at: target - 180), can: [])
        }
        let now = at(-3), soon = now.addingTimeInterval(30)
        precondition(step(object(.meetNone), now) == .start(until: at(2)))
        for kind in [AttentionObject.Done.Kind.ended, .joined, .declined] {
            precondition(step(answered(kind), now, ended: 1) == .replace(until: soon, orRemove: true), "not until two minutes after the target")
            precondition(step(answered(kind), now, running: true) == .update(until: soon))
            precondition(step(answered(kind), now, ended: 2) == .keep, "once")
            precondition(step(answered(kind), now) == .keep, "nothing to say it on")
        }
        // Declined, and accepted again a minute later: the card was not swiped away, so it comes back.
        let first = CountdownPresentation.Started(id: "countdown-a1", dismissal: at(2))
        for began in [true, false] {
            let after = step(answered(.declined), now, ended: 1).remembered(first, id: "countdown-a1", began: began)
            precondition(step(object(.free), at(-2), started: after) == .start(until: at(2)), "undone")
        }
        precondition(step(object(.free), now).remembered(nil, id: "countdown-a1", began: true) == first)
        precondition(step(object(.free), now).remembered(nil, id: "countdown-a1", began: false) == nil)
        precondition(CountdownPresentation.Step.keep.remembered(first, id: "countdown-a1", began: false) == first)
        // A change of a live one replaces it too, and without the app in front the old one stays.
        var longer = object(.meetFollow)
        longer.pause = nil
        let newer = AttentionObject(id: "a1", rev: 2, mode: .meetFollow, target: target + 300, nextStart: target, current: longer.current,
                                    next: longer.next, speaker: longer.speaker, told: true, muted: false, skip: false, can: ["ended"])
        precondition(step(newer, now, ended: 1) == .replace(until: at(7), orRemove: false))
        let kept = CountdownPresentation.Step.replace(until: at(7), orRemove: false)
        precondition(kept.remembered(first, id: "countdown-a1", began: true)?.dismissal == at(7)
            && kept.remembered(first, id: "countdown-a1", began: false) == first)
        precondition(step(object(.meetNone), now, started: .init(id: "countdown-a1", dismissal: at(2))) == .keep, "dismissed by the person")
    }

    /// The Lock Screen's second line is short: a long title gives way to the time and to "maybe", never the other way.
    static func theEndOfTheLineStays() {
        let clock: (Date) -> String = { _ in "11:00" }
        func line(_ mode: AttentionMode, _ title: String) -> CountdownPresentation {
            CountdownPresentation(AttentionObject(
                id: "a1", rev: 1, mode: mode, target: target, nextStart: target, current: .init(title: "Roadmap sync"), next: .init(title: title),
                speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: false, skip: false, can: []), now: at(-4), time: clock)
        }
        let long = "Rindfleischetikettierungsüberwachung · 11:00 und Folgen"
        for shown in [line(.meetFollow, long), line(.free, long), line(.free, "Supplier review")] {
            precondition(shown.detailEnd.hasPrefix(" · 11:00") && shown.detail!.hasSuffix(shown.detailEnd), shown.detailEnd)
            precondition(!shown.detailEnd.contains("Folgen"), "the last one is the time, not what the title says")
        }
        precondition(line(.meetNone, "x").detailEnd.isEmpty, "nothing after: no time")
        let maybe = CountdownPresentation(situations["maybe"]!, now: at(-4), time: clock)
        precondition(maybe.detailEnd == " · 11:00 · maybe", maybe.detailEnd)
        precondition(CountdownPresentation.named("Mina") == "Mina" && CountdownPresentation.named("Donaudampfschiff Ada") == "Donaudampfschif…")
    }

    /// What a tap does without hz, after a choice on another device, and while another meeting's message is shown.
    static func taps() throws {
        // (a) hz can't be reached: both links are on the phone, also in the copy kept for an app that was not running.
        let ask = overlaps["asked"]!
        precondition(ask.object!.packed.links.map(\.title) == ["Roadmap sync", "Budget round"], "\(ask.object!.links)")
        precondition(AttentionObject.tapped(ask.object, mark: ask.object!.mark) == .choose, "nobody chose: the sheet, never one of them")
        precondition(AttentionObject.tapped(nil, mark: nil) == .choose)

        // (b) Chosen elsewhere: the same countdown, a newer revision, another link.
        var alpha = object(.meetFollow), beta = object(.meetFollow)
        alpha.next?.join = "https://meet.example.com/alpha"
        beta = AttentionObject(id: beta.id, rev: 2, mode: beta.mode, target: beta.target, nextStart: beta.nextStart, current: beta.current,
                               next: .init(id: "budget", title: "Budget round", join: "https://meet.example.com/beta"), speaker: beta.speaker,
                               told: false, muted: false, skip: false, can: beta.can)
        precondition(AttentionHeld.newest([alpha, beta], id: "a1") == beta && AttentionHeld.newest([beta, nil, alpha], id: "a1") == beta)
        precondition(AttentionHeld.newest([alpha, beta], id: "b2") == nil)
        precondition(AttentionObject.tapped(beta, mark: alpha.mark) == .choose, "the button was made for the other one")
        precondition(AttentionObject.tapped(beta, mark: beta.mark) == .open(beta.next!.joinURL!))
        precondition(AttentionObject.tapped(beta, mark: nil) == .open(beta.next!.joinURL!))
        let planned = AttentionNotifications.plan(alpha, now: at(-10))
        precondition(planned.allSatisfy { $0.meeting == alpha.mark } && alpha.mark != nil && alpha.mark != beta.mark)
        precondition(!alpha.mark!.contains("meet"), "no link in it")
        // On my way from an old button: not to the meeting that took its place, with a link or in a room without one.
        var (room, moved, hall) = (alpha, alpha, beta)
        room.next?.join = nil
        moved.next?.join = nil
        hall.next?.join = nil
        moved.nextStart = target + 900
        moved.next?.id = "supplier-later"
        for (old, new) in [(alpha, beta), (room, hall), (room, moved)] {
            for act in [AttentionAct.onmyway, .gonext, .arrived, .accept, .tentative, .stay, .break] {
                precondition(!new.means(act, mark: old.mark) && old.means(act, mark: old.mark), "\(act)")
            }
            precondition(new.means(.ended, mark: old.mark) && new.means(.mute, mark: old.mark), "about the running one")
        }
        // One sent anew has the same title, time and link, and another name: an old button never means it.
        var first = alpha
        first.next?.id = "one"
        var anew = first
        anew.next?.id = "two"
        precondition(!anew.means(.onmyway, mark: first.mark) && AttentionObject.tapped(anew, mark: first.mark) == .choose)
        precondition(first.means(.onmyway, mark: first.packed.mark), "the Lock Screen's copy names it too")
        // Every act of the Lock Screen that opens the app carries its meeting, and opens nothing for another one.
        for act in [AttentionAct.late, .decline, .tell, .directions] {
            let route = LiveRoute.attentionAct(LiveRoute.attention(id: first.id, act: act, meeting: first.mark)!)!
            precondition(route.meeting == "one" && first.means(act, mark: route.meeting) && !anew.means(act, mark: route.meeting), "\(act)")
            precondition(!first.means(act, mark: nil), "a button from before names none")
        }
        precondition(anew.means(.extend, mark: "one"), "about the running one")
        // An older hz names no meeting: nothing is guessed from its start and link.
        var (unnamed, twin) = (first, anew)
        unnamed.next?.id = nil
        twin.next?.id = nil
        precondition(unnamed.mark == twin.mark && !twin.means(.onmyway, mark: unnamed.mark) && !unnamed.means(.late, mark: unnamed.mark))
        precondition(object(.meetNone).means(.focus, mark: nil), "nothing comes next")
        // A private one in a room: its title is hidden in the notification, and its button still means it.
        var secret = room
        secret.next?.private = true
        var apart = secret
        apart.nextStart = target + 600
        for item in [secret, apart] {
            let planned = AttentionNotifications.plan(item, now: at(-10))
            precondition(!planned.isEmpty && planned.allSatisfy { item.means(.onmyway, mark: $0.meeting) && !$0.body.contains("Supplier") })
        }
        precondition(room.packed.mark == room.mark && alpha.packed.mark == alpha.mark, "the Lock Screen's copy has the same mark")
        // Three at one time: every link is known.
        var three = ask.overlap!
        var third = three.options[1]
        third.join = "https://meet.example.com/third"
        three.options.append(third)
        precondition(three.links.count == 3 && Set(three.links.map(\.url)).count == 3)

        // (c) A message about the other meeting, shown or refused, is not my countdown.
        let mine = overlaps["chosen"]!
        var held = AttentionHeld()
        held.read(mine)
        let other = AttentionResponse(v: 1, object: object(.free), draft: AttentionDraft(id: "d-1", to: "organiser", text: "x", effect: .decline))
        precondition(held.answered(other, to: "other") && held.object == mine.object && held.overlap == mine.overlap)
        precondition(held.answered(AttentionResponse(v: 1, object: object(.free)), to: "other", refused: true) && held.object == mine.object)
        precondition(!held.answered(AttentionResponse(v: 1, object: mine.object), to: "other") && held.overlap == nil, "done: hz says what is true")
        held.read(mine)
        let own = AttentionResponse(v: 1, object: mine.object, draft: other.draft)
        precondition(!held.answered(own, to: mine.object!.id) && held.overlap == mine.overlap, "a message of my own keeps the question")

        // (d) A stay-longer that goes out at once says to whom; an hz that does not say is not quoted as "nobody".
        var longer = object(.meetFollow)
        func told(_ price: AttentionObject.Price?) -> String {
            longer.prices = price.map { [$0] }
            return longer.aside(longer: 5, end: "11:05").heading
        }
        precondition(told(.init(minutes: 5, costs: "waits", says: "Slack, to the organiser")) == "Goes out at once")
        precondition(told(.init(minutes: 5, costs: "waits", says: "")) == "Nobody is told")
        precondition(told(.init(minutes: 5, costs: "waits")) == "Stay longer" && told(nil) == "Stay longer")
        precondition(object(.meetNone).aside(longer: 5, end: "11:05").heading == "Nobody is told" && longer.longer == [5, 10])

        // One urgent notification for a meeting: with a gap the one before its start, not the one before the end.
        var gap = object(.meetFollow)
        gap.nextStart = target + 600
        precondition(AttentionNotifications.plan(gap, now: at(-10)).filter(\.urgent).map(\.date) == [at(9)])
    }

    /// Every countdown of a busy day fits into an activity, with room to spare (its limit is `LiveSeal.maxSealed`), and
    /// says and offers there what it did before.
    static func countdownFits(_ data: Data) throws {
        let key = SymmetricKey(size: .bits256), served = try JSONDecoder().decode([String: AttentionObject].self, from: data)
        let cases = served.merging(situations) { $1 }
        var largest = (0, "")
        for (name, object) in cases {
            let identity = LiveIdentity(kind: .meeting, id: "countdown-" + object.id, scope: String(repeating: "e", count: 64))
            let state = try LiveSeal.countdown(object, for: identity, key: key)
            if state.e.utf8.count > largest.0 { largest = (state.e.utf8.count, name) }
            precondition(state.e.utf8.count <= 2900, "\(name): \(state.e.utf8.count)")
            let content = LiveSeal.open(MeetingContent.self, state, for: identity, key: key)!, back = content.attention!
            precondition(content.joinURL == object.next?.joinURL && back.also?.joinURL == object.also?.joinURL, "\(name): the links")
            precondition(back.row == object.row && back.next?.address == object.next?.address, "\(name): the buttons")
            for minute in [-8, -1, 0, 1] {
                let now = Date(timeIntervalSince1970: TimeInterval(object.target + minute * 60))
                let (one, other) = (CountdownPresentation(back, now: now), CountdownPresentation(object, now: now))
                precondition(one.buttons == other.buttons && one.headline == other.headline && one.detail == other.detail, "\(name): \(one)")
            }
        }
        // A link longer than any known one costs the other meeting's link, never the activity.
        var long = cases.values.first { $0.also?.joinURL != nil }!
        long.also?.join = "https://meet.example.com/" + String(repeating: "x", count: 1900)
        let identity = LiveIdentity(kind: .meeting, id: "countdown-a1", scope: String(repeating: "e", count: 64))
        let cut = LiveSeal.open(MeetingContent.self, try LiveSeal.countdown(long, for: identity, key: key), for: identity, key: key)!
        precondition(cut.joinURL == long.next?.joinURL && cut.attention?.also?.joinURL == nil)
        print("largest activity state: \(largest.0) of \(LiveSeal.maxSealed) in \(served.count) countdowns, \(largest.1)")
    }

    static func at(_ minute: Int) -> Date { Date(timeIntervalSince1970: TimeInterval(target + minute * 60)) }

    static func countdownViews() throws {
        func shown(_ object: AttentionObject, _ minute: Int) -> CountdownPresentation {
            CountdownPresentation(object, now: at(minute), time: { _ in "11:00" })
        }
        func titles(_ countdown: CountdownPresentation) -> [String] { countdown.buttons.map(\.title) }
        let free = shown(object(.free), -10)
        precondition(free.headline == "Mina · Start at 11:00." && titles(free) == ["Join", "Running late…"])
        // The system draws the activity once and never again (xg8hm): the line must stay true until it is removed.
        for (mode, line) in [(AttentionMode.free, "Start at 11:00."), (.meetNone, "Time is up at 11:00."), (.meetFollow, "Time is up at 11:00.")] {
            for minute in [-10, -5, -2, -1, 0, 1, 2] {
                let words = shown(object(mode), minute)
                precondition(words.headline == "Mina · " + line && words.spoken.hasPrefix(words.headline), "\(mode) \(minute): \(words.headline)")
            }
        }
        precondition(free.clock == .down(at(0)) && free.buttons.allSatisfy { !$0.inPlace } && free.muted == false)
        // hz's row, in its order, with its filled button: what fits, the rest is in the app.
        let served = situations["in-meeting-next-after"]!
        let row = CountdownPresentation(served, now: at(-4))
        precondition(titles(row) == ["Join", "On my way", "Stay longer…"] && row.buttons.map(\.primary) == [true, false, false])
        precondition(row.buttons.map(\.inPlace) == [false, true, false], "On my way runs from the Lock Screen")
        let asked = CountdownPresentation(situations["unanswered"]!, now: at(-4))
        precondition(titles(asked) == ["Accept", "Maybe", "Decline…"] && asked.shown.colour == .none)
        precondition(asked.headline.hasSuffix("Not answered yet."), "true as long as it is drawn")
        for (name, item) in situations {
            precondition(item.mode == .going || AttentionNotifications.category(item) != nil || item.loudness == .silent,
                         "\(name): no category for its row")
        }
        precondition(shown(object(.free), 1).clock == .up(at(0)) && shown(object(.free), 1).shown.colour == .red)
        let alone = shown(object(.meetNone), -2)
        precondition(titles(alone) == ["End meeting", "Extend…"] && alone.buttons.map(\.inPlace) == [true, false])
        precondition(alone.shown.colour == .amber && alone.heinzelSize == 36)
        let follow = shown(object(.meetFollow, muted: true), -5)
        precondition(titles(follow) == ["On my way", "Stay longer…"] && follow.buttons[0].inPlace && follow.muted == true)
        precondition(titles(shown(object(.meetFollow, can: ["ended", "extend"]), -5)) == ["End meeting", "Stay longer…"])
        let going = shown(object(.going), -11)
        precondition(going.buttons.isEmpty && going.waiting == "Join opens at 11:00" && going.clock == .at("11:00"))
        precondition(titles(shown(object(.going, can: ["join"]), -5)) == ["Join"]
            && shown(object(.going, can: ["join"]), -5).waiting == nil)
        precondition(CountdownPresentation.redraw(object(.going)) == at(-10))
        precondition(CountdownPresentation.redraw(object(.free)) == at(0))
        // The system never shows an activity that is stale from its first moment: a redraw that is past is not asked for.
        precondition(CountdownPresentation.staleDate(object(.going), now: at(-20)) == at(-10))
        precondition(CountdownPresentation.staleDate(object(.going), now: at(-4)) == nil, "On my way, minutes before the start")
        precondition(CountdownPresentation.staleDate(object(.free), now: at(-4)) == at(0))
        precondition(CountdownPresentation.staleDate(object(.free), now: at(1)) == nil)
        precondition(CountdownPresentation.dismissal(object(.free), now: at(0)) == at(2), "gone two minutes after the target")
        precondition(CountdownPresentation.dismissal(object(.free), now: at(0), grace: 60) == at(1))
        var gap = object(.meetFollow)
        gap.nextStart = target + 600
        precondition(CountdownPresentation.dismissal(gap, now: at(0)) == at(2), "the running meeting's end counts, not the next start")
        var travelling = object(.going)
        travelling.nextStart = target + 600
        precondition(CountdownPresentation.dismissal(travelling, now: at(0)) == at(12), "on the way, the start counts")
        // Stay longer moves the removal, and brings back a countdown the system had removed at its old time.
        let longer = AttentionObject(
            id: "a1", rev: 2, mode: .meetFollow, target: target + 300, nextStart: target, current: .init(title: "Roadmap sync"),
            next: .init(title: "Supplier review"), speaker: .init(name: "Mina", hat: "#0f766e"), told: true, muted: false,
            skip: false, can: ["ended", "extend"])
        let started = CountdownPresentation.Started(id: "countdown-a1", dismissal: at(2))
        precondition(CountdownPresentation.dismissal(longer, now: at(1)) == at(7))
        precondition(started.allows("countdown-a1", until: at(7), now: at(3)), "extended after it was removed")
        precondition(!started.allows("countdown-a1", until: at(7), now: at(1)), "dismissed by the person: stays away")
        precondition(!started.allows("countdown-a1", until: at(2), now: at(3)), "over: does not come back")
        precondition(started.allows("countdown-b2", until: at(2), now: at(1)))
        precondition(CountdownPresentation.Started(started.stored) == started && CountdownPresentation.Started("countdown-a1") == nil)
        precondition(CountdownPresentation.drawn(object(.free), now: at(-1), stale: true) == at(0))
        precondition(CountdownPresentation.drawn(object(.free), now: at(-1), stale: false) == at(-1))
        precondition(CountdownPresentation.drawn(object(.free), now: at(3), stale: true) == at(3))
        var handoff = object(.meetFollow)
        handoff.nextStart = target + 300
        precondition(!CountdownPresentation.expiredOffline(handoff, now: at(15).addingTimeInterval(-1)))
        precondition(CountdownPresentation.expiredOffline(handoff, now: at(15)), "hz times out from the target")
        for kind in [AttentionObject.Done.Kind.joined, .declined, .ended] {
            let answered = object(.free, done: .init(kind: kind, at: target))
            precondition(!CountdownPresentation.expiredOffline(answered, now: at(0).addingTimeInterval(29)))
            precondition(CountdownPresentation.expiredOffline(answered, now: at(0).addingTimeInterval(30)))
        }
        let missedMeeting = object(.free, done: .init(kind: .missed, at: target + 300))
        precondition(!CountdownPresentation.expiredOffline(missedMeeting, now: at(6)))
        precondition(CountdownPresentation.expiredOffline(missedMeeting, now: at(15)))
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
        for act in [AttentionAct.join, .late, .extend, .decline, .tell, .directions, .choose] {
            for meeting in [nil, "f507185d58e88666"] {
                let route = LiveRoute.attentionAct(LiveRoute.attention(id: "a1", act: act, meeting: meeting)!)
                precondition(route?.id == "a1" && route?.act == act && route?.meeting == meeting)
            }
            precondition(LiveRoute.attentionAct(URL(string: "heinzel://app/attention/a1/\(act.rawValue)/one/two")!) == nil)
        }
        // No link ever acts by itself.
        for act in [AttentionAct.mute, .skip, .gonext, .ended, .onmyway, .arrived, .back, .accept, .tentative] {
            precondition(LiveRoute.attention(id: "a1", act: act, meeting: nil) == nil)
            precondition(LiveRoute.attentionAct(URL(string: "heinzel://app/attention/a1/\(act.rawValue)")!) == nil)
        }
    }

    static func countdownNotices() async {
        let plan = AttentionNotifications.plan(object(.free), now: at(-10), time: { _ in "11:00" })
        precondition(plan.map(\.date) == [-5, -2, -1, 0, 2].map(at))
        precondition(plan.map(\.body) == ["Supplier review in 5 minutes.", "2 minutes. Time to get up for Supplier review.",
                                         "One minute to Supplier review. They are waiting.", "Supplier review now.",
                                         "2 min late for Supplier review."])
        precondition(plan.map(\.sound) == [.standard, .standard, .standard, .tap, .standard])
        precondition(plan.allSatisfy { $0.category == "heinzel.attention.row.join-late" || $0.category == nil })
        let follow = AttentionNotifications.plan(object(.meetFollow), now: at(-3), time: { _ in "11:00" })
        precondition(follow.count == 4 && follow.allSatisfy { $0.category == "heinzel.attention.row.gonext-extend" })
        precondition(follow.map(\.sound) == [.tap, .tap, .standard, .tap], "00:00 rings, the other steps tap")
        // Ten minutes between the two: the end's steps, no late one, then the start's own steps under names of their own.
        var gap = object(.meetFollow)
        gap.nextStart = target + 600
        let both = AttentionNotifications.plan(gap, now: at(-10), time: { _ in "11:10" })
        precondition(both.map(\.date) == [-5, -2, -1, 0, 5, 8, 9, 10, 12].map(at), "\(both.map(\.body))")
        precondition(both[3].body == "Time is up. Supplier review in 10 minutes." && both[4].body == "Supplier review in 5 minutes.")
        // My own block after the gap is silent once the meeting is over: hz says so, and no step of it is scheduled.
        var block = gap
        block.levelAfter = "silent"
        let alone = AttentionNotifications.plan(block, now: at(-10), time: { _ in "11:10" })
        precondition(alone.map(\.date) == [-5, -2, -1, 0].map(at), "\(alone.map(\.body))")
        precondition(situations["in-meeting-next-in-15-minutes"]!.mode == .meetFollow, "`follows` tells it from `meet-none`")
        precondition(Set(both.map(\.identifier)).count == 9 && both.prefix(8).allSatisfy { !$0.body.contains("late") })
        // A short break keeps the steps from the time to go on; a block of my own is one soft line.
        var resting = object(.free)
        (resting.pause, resting.goAt) = (true, target - 120)
        precondition(AttentionNotifications.plan(resting, now: at(-10)).map(\.date) == [-2, -1, 0, 2].map(at))
        var beside = object(.meetNone)
        beside.also = .init(title: "Call the plumber", start: target - 240, own: true)
        let soft = AttentionNotifications.plan(beside, now: at(-10)).filter { $0.body.contains("plumber") }
        precondition(soft.map(\.date) == [at(-4)] && soft.map(\.sound) == [.tap] && soft[0].body == "Call the plumber starts now.")
        let ending = AttentionNotifications.plan(object(.meetNone), now: at(-10), time: { _ in "11:00" })
        precondition(ending.map(\.date) == [-5, -2, 0].map(at) && ending.map(\.sound) == [.tap, .tap, .standard]
            && ending.map(\.body) == ["5 minutes left. Decide, and who does what.", "2 minutes. Wrap up.", "Time is up."])
        precondition(AttentionNotifications.plan(object(.meetNone, muted: true), now: at(-10)).allSatisfy { $0.sound == .none })
        precondition(AttentionNotifications.plan(object(.free, muted: true), now: at(-10)).allSatisfy { $0.sound == .none })
        for silent in [object(.going), object(.free, skip: true),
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
        immediateWork()
        try firstChatBeforeCatalog()
        try observedWork()
        tapRoutes(fixture)
        try countdownViews()
        try whichOne()
        try taps()
        answers()
        theEndOfTheLineStays()
        await countdownNotices()
        await countdownRingsOnce()
        await signedOutLeavesNothing()
        let alerts = URL(fileURLWithPath: path).deletingLastPathComponent().appendingPathComponent("attention-alerts.json")
        try countdownPushesMatch(Data(contentsOf: alerts))
        if CommandLine.arguments.count > 2 { try countdownFits(Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[2]))) }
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

    static func immediateWork() {
        let scope = String(repeating: "a", count: 64)
        let other = String(repeating: "b", count: 64)
        let id = "hz-01J00000000000000000000000"
        var watch = WorkWatch()
        func at(_ seconds: Double) -> Date { Date(timeIntervalSince1970: seconds) }
        func turn(_ state: WorkWatch.Turn, _ request: String, _ seconds: Double, in workspace: String? = nil) -> Bool {
            watch.turn(state, session: id, request: request, workspace: workspace ?? scope,
                       requested: at(seconds), now: at(seconds))
        }
        func observed(_ activity: String, _ seconds: Double) -> WorkContent? {
            watch.observe([.init(id: id, state: "proposed", activity: activity)], workspace: scope,
                          requested: at(seconds), now: at(seconds), swiped: false)
        }
        precondition(!turn(.received, "../message", 1))
        precondition(!watch.turn(.working, session: "bad", request: "one", workspace: scope, requested: at(1), now: at(1)))
        precondition(!watch.turn(.working, session: id, request: "one", workspace: scope, requested: at(1), now: at(91)))
        precondition(turn(.received, "one", 10))
        let immediate = WorkPresentation(watch.snapshot(now: at(11)), stale: false)
        let received = LocalWorkCard(watch.shown, available: true)
        precondition(received.title == "Message received" && received.since == nil && received.action == "Open chat")
        precondition(immediate.status == "Message received" && immediate.since == nil)
        precondition(watch.keepsReceipt([.init(id: id, state: "proposed", activity: "idle")]))
        precondition(!watch.keepsReceipt([.init(id: id, state: "retired", activity: "idle")]))
        precondition(!watch.keepsReceipt([.init(id: id, state: "proposed", activity: "working")]))
        precondition(!watch.isNewer(at(9)))
        precondition(!turn(.received, "one", 11))
        precondition(observed("working", 12)?.since == 12)
        let locked = watch.snapshot(now: at(13))!
        precondition(locked.session == id && locked.phase == .working && locked.observedAt == 12)
        var privateFields = locked
        privateFields.doing = "PRIVATE ACTION"
        privateFields.result = "PRIVATE ANSWER"
        let dated = LocalWorkCard(privateFields, available: true)
        precondition(dated.title == "Working at last check" && dated.detail?.contains("Checked") == true && dated.since == nil)
        precondition(!dated.spoken.contains("PRIVATE") && !dated.spoken.contains(id))
        let expired = LocalWorkCard(privateFields, available: false)
        precondition(expired.title == "Update needed" && expired.action == "Open workspaces" && expired.since == nil)
        let old = WorkPresentation(locked, stale: true)
        precondition(old.status == "Open to refresh" && old.since == nil && old.phase == nil)
        precondition(!turn(.finished, "one", 14, in: other))
        precondition(!turn(.finished, "old", 15))
        precondition(observed("waiting_for_you", 16)?.phase == .waiting)
        let needsMe = LocalWorkCard(watch.shown, available: true)
        precondition(needsMe.waiting && needsMe.title == "Waiting for you" && needsMe.action == "Open chat")
        precondition(!turn(.finished, "one", 17))
        let waiting = WorkPresentation(watch.snapshot(now: at(18)), stale: true)
        precondition(waiting.phase == nil && waiting.status == "Open to refresh")
        precondition(observed("idle", 19) == nil)
        precondition(turn(.working, "two", 20))
        precondition(watch.shown?.phase == .working)
        precondition(turn(.received, "three", 21))
        precondition(!turn(.finished, "two", 22))
        precondition(turn(.finished, "three", 23) && watch.shown == nil)
        precondition(!turn(.received, "three", 22))
    }

    static func firstChatBeforeCatalog() throws {
        let scope = String(repeating: "a", count: 64)
        let other = String(repeating: "b", count: 64)
        let session = "hz-01J00000000000000000000000"
        let ticket = UUID(), activation = UUID().uuidString
        let identity = LiveIdentity(kind: .work, id: "work-" + UUID().uuidString, scope: other)
        let key = SymmetricKey(size: .bits256)
        func at(_ seconds: Double) -> Date { Date(timeIntervalSince1970: seconds) }
        var watch = WorkWatch()
        precondition(watch.observe([], workspace: scope, requested: at(1), now: at(2), swiped: false) == nil)
        precondition(watch.turn(.received, session: session, request: "one", workspace: scope, requested: at(3), now: at(4)))
        var card = watch.snapshot(now: at(5))!
        card.receipt = .init(ticket: ticket, workspace: scope, activation: activation,
                             checked: at(3), expires: at(93), waitingUntil: nil)
        let sealed = try LiveSeal.seal(card, for: identity, key: key)
        let restored = LiveSeal.open(WorkContent.self, sealed, for: identity, key: key)!
        let link = LiveRoute.localWork(ticket)
        precondition(!link.absoluteString.contains(session) && !link.absoluteString.contains(scope))
        precondition(LiveRoute.workTicket(link) == ticket)
        precondition(LiveRoute.workTicket(URL(string: link.absoluteString + "?chat=other")!) == nil)
        precondition(LiveRoute.workTicket(URL(string: "https://app/work/" + ticket.uuidString)!) == nil)
        func opens(_ token: UUID, _ workspace: String, _ pairing: String, _ time: Double) -> NativeRoute? {
            restored.destination(ticket: token, workspace: workspace, activation: pairing, now: at(time))
        }
        precondition(opens(ticket, scope, activation, 6) == .chat(workspace: scope, id: session))
        precondition(opens(ticket, scope, activation, 93) == nil)
        precondition(opens(ticket, scope, "replaced", 6) == nil)
        precondition(opens(ticket, other, activation, 6) == nil)
        precondition(opens(UUID(), scope, activation, 6) == nil)
        var relaunched = WorkWatch()
        precondition(!relaunched.restore(restored, workspace: scope, activation: activation, now: at(94)))
        precondition(!relaunched.restore(restored, workspace: scope, activation: "replaced", now: at(7)))
        precondition(relaunched.restore(restored, workspace: scope, activation: activation, now: at(7)))
        let row = WorkWatch.Row(id: session, state: "proposed", activity: "working")
        precondition(relaunched.observe([row], workspace: scope, requested: at(8), now: at(9), swiped: false)?.phase == .working)
        watch.dismiss()
        precondition(!watch.turn(.working, session: session, request: "one", workspace: scope, requested: at(8), now: at(9)))
        precondition(watch.turn(.received, session: session, request: "two", workspace: scope, requested: at(10), now: at(11)))
    }

    static func observedWork() throws {
        let scope = String(repeating: "a", count: 64)
        let other = String(repeating: "b", count: 64)
        let a = "hz-01J00000000000000000000000"
        let b = "hz-01J00000000000000000000001"
        func at(_ seconds: Double) -> Date { Date(timeIntervalSince1970: seconds) }
        func row(_ id: String, _ activity: String, _ state: String = "proposed") -> WorkWatch.Row {
            WorkWatch.Row(id: id, state: state, activity: activity)
        }
        var watch = WorkWatch()
        func read(_ rows: [WorkWatch.Row], _ seconds: Double, in workspace: String? = nil,
                  delay: Double = 0, swiped: Bool = false) -> WorkContent? {
            watch.observe(rows, workspace: workspace ?? scope, requested: at(seconds), now: at(seconds + delay), swiped: swiped)
        }
        let one = row(a, "working"), two = row(b, "working", "awake")
        precondition(read([one], 0) == nil)
        precondition(read([one], 19) == nil)
        // A replay, even after 20 seconds, supplies no new evidence.
        precondition(read([one], 19, delay: 2) == nil)
        let first = read([one, two], 20)!
        precondition(first.phase == .working && first.since == 0 && first.session == a && first.others == 1)
        precondition(first.name == "Heinzel" && first.result == nil && first.doing == "Tap to open the chat")
        precondition(read([two, one], 65) == first)
        let snapshot = watch.snapshot(now: at(70))!
        precondition(snapshot.observedAt == 65 && snapshot.session == a)
        let dated = WorkPresentation(snapshot, stale: false)
        precondition(dated.since == nil && dated.status.hasPrefix("Working at ") && dated.detail == "Tap for the latest")
        precondition(watch.snapshot(now: at(155)) == nil)
        let identity = LiveIdentity(kind: .work, id: "work-" + UUID().uuidString, scope: other)
        let key = SymmetricKey(size: .bits256)
        let state = try LiveSeal.seal(snapshot, for: identity, key: key)
        precondition(LiveSeal.open(WorkContent.self, state, for: identity, key: key) == snapshot)
        let wrong = LiveIdentity(kind: .work, id: identity.id, scope: scope)
        precondition(LiveSeal.open(WorkContent.self, state, for: wrong, key: key) == nil)
        let keys = try JSONSerialization.jsonObject(with: JSONEncoder().encode(state)) as! [String: String]
        precondition(Set(keys.keys) == ["e", "k"] && state.e.count <= 3000)
        let needsReply = read([two, row(a, "waiting_for_you")], 105)
        precondition(needsReply?.phase == .waiting && needsReply?.session == a, "Keep the actionable chat above other work")
        precondition(read([two], 110)?.session == b)
        precondition(read([row(b, "waiting_for_you")], 155)?.phase == .waiting)
        precondition(watch.snapshot(now: at(155))?.phase == .waiting)
        precondition(read([row(b, "idle")], 200) == nil)
        precondition(read([one], 245) == nil)
        precondition(read([one], 290, in: other) == nil)
        precondition(read([one], 335, in: other)?.since == 290)
        precondition(read([one], 425, in: other) == nil)
        precondition(read([one], 470, in: other, delay: 90) == nil)
        for invalid in [[], [row(a, "proud")], [row(a, "idle")], [row(a, "stuck")],
                        [row(a, "working", "retired")], [row(a, "working", "paused")],
                        [row("../bad", "working")], [one, one]] {
            watch = WorkWatch()
            precondition(read([one], 0) == nil && read([one], 45) != nil)
            precondition(read(invalid, 90) == nil)
            precondition(read([one], 135) == nil)
        }
        precondition(read([one], 180) != nil)
        precondition(read([one], 225, swiped: true) == nil)
        precondition(read([one], 270) == nil)
        precondition(read([], 315) == nil)
        precondition(read([one], 360) == nil && read([one], 405) != nil)
        precondition(LiveRoute.work(first, workspace: "../bad") == NativeRoute.workspaces.url)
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
