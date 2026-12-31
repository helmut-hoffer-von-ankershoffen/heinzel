// Offscreen probe of the Mac countdown window: form and place per stage, motion, sounds, the model's acts through an
// injected transport and a click on x in a window that is never shown. With a second argument it also writes one PNG
// per form into that directory. A plain binary: no app bundle, no network, no sound. From the repository root:
//
//   xcrun swiftc -parse-as-library -swift-version 6 apple/Shared/AttentionState.swift apple/Shared/AttentionClient.swift \
//     apple/Shared/DeviceActionSigner.swift apple/Shared/PushPayload.swift apple/App/CountdownPanel.swift \
//     apple/App/CountdownSound.swift apple/tests/CountdownPanelTests.swift -o apple/.build/countdown-panel-tests
//   apple/.build/countdown-panel-tests [snapshot-directory]
#if os(macOS)
import AppKit
import CryptoKit
import SwiftUI

/// Answers as hz would, from memory. Used on the main actor only, the requests of `AttentionClient` included.
final class Host: @unchecked Sendable {
    var object: AttentionObject?
    var acts: [[String: Any]] = []
    var draft: AttentionDraft?
    /// How `approve` is answered: the status, and what it says was sent.
    var approval: (status: Int, sent: Bool?) = (200, true)
    /// Why this Mac cannot answer; nil: it holds a key.
    var needs: CountdownSetup?
    /// No key: the workspace page's signed-in session answers, unsigned, through `attention-web-act`.
    var viaSession = false
    /// The page could not ask hz (no page, no token).
    var pageGone = false
    /// The workspace is closed: no connection.
    var closed = false
    /// The meeting running now, as hz's read names it.
    var running: AttentionRunning?
    /// The meeting that starts next, as hz's read names it.
    var coming: AttentionRunning?
    /// The one not settled before it.
    var asked: AttentionRunning?
    var overlap: AttentionOverlap?
    var mirrored = false
    var hideTitles: Bool?
    var invitation: AttentionInvitations?
    var refuses = false
    /// No calendar can be read: what hz says to every act then.
    var unread: String?
    var calendarUnread: AttentionUnread?
    /// The approved message was handed over and nobody knows whether it went out.
    var unsure = false
    var inCall = false
    var callChecks = 0
    /// Runs while an act is on its way to hz.
    var during: (() -> Void)?
    /// How often a model began to talk to hz, and how many reads it got.
    var connections = 0
    var duringRead: (@MainActor () -> Void)?
    var reads = 0
    var other: AttentionObject?
    /// hz is unreachable: every request fails in transport.
    var reachable = true
    /// Every signed act is answered with this status and nothing else.
    var failWith: Int?
    var opened: [CountdownSetup] = []
    /// The status of every act that is not an approval; 404 is a meeting that is no longer the current one.
    var actStatus = 200
    /// The personal Heinzel hz would name, and how often the model asked.
    var look: CountdownLook?
    var lookCalls = 0
    /// Whether `onmyway` drafts a message to the organiser, as hz does with mail and someone else organising.
    var tellsOnMyWay = false
    /// The time by car the Mac would find, the addresses it was asked for and the links it opened.
    var travelMinutes: Int?
    var travelAsked: [String] = []
    var openedURLs: [URL] = []
    func reset() {
        (needs, closed, reachable, failWith, opened, look, lookCalls) = (nil, false, true, nil, [], nil, 0)
        (viaSession, pageGone, mirrored, hideTitles, calendarUnread) = (false, false, false, nil, nil)
        (tellsOnMyWay, travelMinutes, travelAsked, openedURLs) = (false, nil, [], [])
    }

    /// `object` on the way: going, Join kept where it was offered.
    static func going(_ object: AttentionObject) -> AttentionObject {
        var going = Fixture.object(.going, target: object.target, can: (object.allows(.join) ? ["join"] : []) + ["mute", "skip"])
        going.next = object.next
        return going
    }

    /// The page's `attention-web-act`: the same body unsigned, answered with the signed route's status and body.
    func session(_ action: AttentionAction) throws -> AttentionActOutcome? {
        if pageGone { return nil }
        var request = URLRequest(url: URL(string: "https://hz.example.com/api/org/attention-web-act")!)
        request.httpBody = try AttentionClient.body(action)
        let (data, response) = try answer(request)
        return AttentionClient.outcome(action.act, status: (response as! HTTPURLResponse).statusCode, data: data)
    }

    var approved: [String] { acts.filter { $0["act"] as? String == "approve" }.compactMap { $0["draft"] as? String } }

    func answer(_ request: URLRequest) throws -> (Data, URLResponse) {
        if !reachable { throw URLError(.notConnectedToInternet) }
        if request.httpBody == nil { reads += 1 }
        if let body = request.httpBody {
            during?()
            let act = try JSONSerialization.jsonObject(with: body) as! [String: Any]
            let signed = request.value(forHTTPHeaderField: "Heinzel-Signature") != nil
            precondition(signed != viaSession, viaSession ? "a session act carries no device signature" : "unsigned act")
            acts.append(act)
            if let unread {
                let data = Data(#"{"v": 1, "error": "\#(unread)"}"#.utf8)
                return (data, HTTPURLResponse(url: request.url!, statusCode: 503, httpVersion: nil, headerFields: nil)!)
            }
            if let failWith {
                return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: failWith, httpVersion: nil, headerFields: nil)!)
            }
            let previous = acts.dropLast().last?["act"] as? String
            if let object, act["act"] as? String == "onmyway" && !tellsOnMyWay
                || act["act"] as? String == "approve" && previous == "onmyway" && approval == (200, true) {
                self.object = Self.going(object)
            }
            if let object, act["act"] as? String == "mute" || act["act"] as? String == "skip" {
                let on = act["on"] as! Bool, mute = act["act"] as? String == "mute"
                self.object = Fixture.object(object.mode, target: object.target, muted: mute ? on : object.muted,
                                             skip: mute ? object.skip : on, can: object.can)
            }
        }
        if let body = request.httpBody, invitation != nil {
            let act = try JSONSerialization.jsonObject(with: body) as! [String: Any]
            let failed = refuses && act["act"] as? String != "later"
            if !failed { invitation = nil }
            let data = try JSONEncoder().encode(AttentionResponse(
                v: 1, invitation: invitation, answered: failed || act["act"] as? String == "later" ? nil : true,
                error: failed ? "Not done: the calendar refused." : nil))
            return (data, HTTPURLResponse(url: request.url!, statusCode: failed ? 502 : 200, httpVersion: nil, headerFields: nil)!)
        }
        let act = request.httpBody == nil ? "" : acts.last?["act"] as? String ?? ""
        let approving = act == "approve"
        let status = approving ? approval.status : actStatus
        let asks = ["late", "decline"].contains(act) || (act == "onmyway" && tellsOnMyWay)
            || (act == "extend" && (status == 502 || object?.choice(.extend)?.tells == true)) || (approving && status != 200 && !unsure)
        // hz answers a message about one of several meetings with that meeting, not with the countdown.
        let about = asks && acts.last?["id"] as? String != object?.id ? other ?? object : object
        let data = try JSONEncoder().encode(AttentionResponse(
            v: 1, object: about, running: running, coming: coming, asked: asked, overlap: overlap, hideTitles: hideTitles, invitation: request.httpBody == nil ? invitation : nil,
            unread: request.httpBody == nil ? calendarUnread : nil, draft: asks ? draft : nil, sent: approving && !unsure ? approval.sent : nil,
            error: status == 502 ? unsure ? "It may have been sent. Look in Sent." : "Not done: invented refusal." : nil,
            unsure: status == 502 ? unsure : nil))
        return (data, HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
    }
}

enum Fixture {
    static let target = 1_796_637_600

    static func object(_ mode: AttentionMode, target: Int = target, muted: Bool = false, skip: Bool = false,
                       done: AttentionObject.Done? = nil, can: [String]? = nil) -> AttentionObject {
        let offered: [String] = switch mode {
        case .free: ["join", "late", "decline", "mute", "skip"]
        case .meetNone: ["ended", "extend", "mute", "skip"]
        case .meetFollow: ["gonext", "extend", "mute", "skip"]
        case .going: ["mute", "skip"]
        }
        return AttentionObject(
            id: "a1b2c3d4e5f60718", rev: 1, mode: mode, target: target, nextStart: target,
            current: mode == .meetNone || mode == .meetFollow ? .init(title: "Roadmap sync") : nil,
            next: mode == .meetNone ? nil : .init(title: "Supplier review", join: "https://meet.example.com/x"),
            speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: muted, skip: skip, done: done,
            can: done == nil ? can ?? offered : [])
    }
}

final class Time: @unchecked Sendable {
    var now = Date(timeIntervalSince1970: TimeInterval(Fixture.target - 600))
    /// Minutes from the target.
    func at(_ minutes: Double) { now = Date(timeIntervalSince1970: TimeInterval(Fixture.target) + minutes * 60) }
}

@main
struct CountdownPanelTests {
    static let host = Host()
    static let time = Time()

    @MainActor
    static func model(_ object: AttentionObject?, at minutes: Double) -> CountdownModel {
        host.object = object
        host.acts = []
        host.approval = (200, true)
        host.reset()
        time.at(minutes)
        let client = AttentionClient(origin: URL(string: "https://hz.example.com")!) { request in
            try await MainActor.run {
                if request.httpBody == nil { host.duringRead?() }
                return try host.answer(request)
            }
        }!
        let wiring = CountdownWiring(
            connection: {
                host.connections += 1
                return host.closed ? nil : CountdownConnection(client: client, token: "fixture", workspaceID: "fixture")
            },
            signer: {
                if let needs = host.needs { return .needs(needs) }
                return host.viaSession ? .session : .ready(DeviceActionSigner(device: "fixture", signing: .init()))
            },
            session: { try? host.session($0) },
            open: { host.openedURLs.append($0) },
            openSetup: { host.opened.append($0) },
            look: { _ in
                host.lookCalls += 1
                return host.look
            },
            mirrored: { host.mirrored },
            inCall: { host.callChecks += 1; return host.inCall },
            travel: {
                host.travelAsked.append($0)
                return host.travelMinutes
            })
        let model = CountdownModel(wiring: wiring) { time.now }
        model.apply(object)
        return model
    }

    @MainActor
    static func main() async throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        forms()
        figures()
        places()
        motion()
        looks()
        await heldLook()
        art()
        sounds()
        try await acts()
        await timeLeft()
        await holdsRestart()
        await emptyCalendarStatus()
        await firstClick()
        placeLine()
        await rows()
        await whichOne()
        await veils()
        await invites()
        await askedAgain()
        answers()
        gap()
        await onMyWay()
        let window = CountdownWindow()
        precondition(!window.canBecomeKey && !window.canBecomeMain && window.styleMask.contains(.nonactivatingPanel))
        if CommandLine.arguments.count > 1 { try await snapshots(URL(fileURLWithPath: CommandLine.arguments[1])) }
        print("countdown panel probe passed")
    }

    @MainActor
    static func emptyCalendarStatus() async {
        let model = model(nil, at: -2)
        let home = URL(string: "https://hz.example.com")!, other = URL(string: "https://other.example.com")!
        model.selectCalendarWorkspace(home)
        host.calendarUnread = AttentionUnread(since: Fixture.target - 300, every: true)
        await model.refresh()
        precondition(model.menuBarLine?.hasPrefix("Can't read your calendar since ") == true)
        precondition(!model.windowShown && model.presentation == nil && !model.holdsRestart)
        await model.show()
        precondition(model.showsCalendarStatus && model.windowShown && model.form == .grown)
        precondition(model.presentation == nil && !model.holdsRestart && host.acts.isEmpty)
        model.selectCalendarWorkspace(other)
        precondition(model.menuBarLine == nil && !model.windowShown, "A switch must clear the old open status immediately")
        await model.refresh()
        precondition(model.menuBarLine == nil, "The old workspace can still answer during navigation")
        model.selectCalendarWorkspace(home)
        host.duringRead = {
            model.selectCalendarWorkspace(other)
            model.selectCalendarWorkspace(home)
        }
        await model.refresh()
        host.duringRead = nil
        precondition(model.menuBarLine == nil, "An old poll must not survive a switch away and back")
        await model.refresh()
        precondition(model.calendarStatusLine != nil && !model.windowShown)
        await model.show()
        model.closeCalendarStatus()
        precondition(!model.windowShown)
        await model.refresh()
        precondition(!model.windowShown, "Polling must not reopen an outage window")
        host.reachable = false
        await model.refresh()
        precondition(model.menuBarLine == nil && !model.windowShown, "A failed transport must not claim a calendar outage")
        host.reachable = true

        host.object = Fixture.object(.free, can: ["join"])
        await model.refresh()
        precondition(model.calendarStatusLine == nil && model.object?.allows(.join) == true)
        host.calendarUnread = nil
        host.object = nil
        await model.refresh()
        precondition(model.menuBarLine == nil && !model.windowShown)
    }

    @MainActor
    static func forms() {
        let steps: [Double] = [-10, -5, -2, -1, 0, 1, 2, 5]
        let free = steps.map { model(Fixture.object(.free), at: $0).form! }
        precondition(free == [.pill, .grown, .top, .centre, .centre, .centre, .centre, .done], "\(free)")
        let follow = steps.map { model(Fixture.object(.meetFollow), at: $0).form! }
        precondition(follow == [.pill, .grown, .top, .centre, .centre, .centre, .centre, .centre], "\(follow)")
        let none = steps.map { model(Fixture.object(.meetNone), at: $0).form! }
        precondition(none == [.pill, .grown, .top, .top, .top, .top, .top, .top], "\(none)")
        precondition(model(Fixture.object(.going), at: -5).form == .pill)
        // An invitation not yet answered never grows by itself and never rings; opened, it offers its choices.
        var invited = Fixture.object(.free, can: ["decline", "mute", "skip"])
        invited.quiet = true
        invited.answer = nil
        precondition(steps.dropLast().allSatisfy { model(invited, at: $0).form == .pill })
        precondition(steps.allSatisfy { model(invited, at: $0).presentation!.macSound == .silent })
        precondition(steps.allSatisfy { model(invited, at: $0).figure?.height == 22 }, "and its Heinzel stays small")
        let asked = model(invited, at: -1)
        asked.toggleOpen()
        precondition(asked.form == .grown)
        precondition(model(Fixture.object(.going), at: -1).form == .grown)
        let pill = model(Fixture.object(.free), at: -10)
        pill.close()
        precondition(pill.form == .grown && pill.choice == .hide, "x on the pill opens its choices at once")
        pill.close()
        precondition(pill.form == .pill && pill.choice == nil)
    }

    /// Size, drawing and face of the Heinzel (design 2.2).
    @MainActor
    static func figures() {
        func figure(_ object: AttentionObject, _ minutes: Double) -> CountdownFigure {
            let shown = model(object, at: minutes).figure
            precondition(shown != nil)
            return shown!
        }
        func full(_ height: CGFloat, _ pose: CountdownPose) -> CountdownFigure { .init(view: .full, height: height, pose: pose) }
        let bust = CountdownFigure(view: .bust, height: 22, pose: .idle)
        for mode in [AttentionMode.free, .meetNone, .meetFollow] {
            precondition(figure(Fixture.object(mode), -10) == bust, "\(mode)")
            precondition(figure(Fixture.object(mode), -5) == full(56, .idle), "\(mode)")
            precondition(figure(Fixture.object(mode), -2) == full(96, .waiting), "\(mode)")
        }
        for mode in [AttentionMode.free, .meetFollow] {
            precondition(figure(Fixture.object(mode), -1) == full(180, .waiting), "\(mode)")
            for minutes in [0.0, 1, 2] { precondition(figure(Fixture.object(mode), minutes) == full(180, .blocked), "\(mode)") }
        }
        // Nobody waits after a meeting with nothing next: bigger, still at the top, never reproachful.
        for minutes in [-1.0, 0, 1, 2] { precondition(figure(Fixture.object(.meetNone), minutes) == full(120, .waiting)) }
        var invited = Fixture.object(.free, can: ["decline", "mute", "skip"])
        invited.quiet = true
        for minutes in [-10.0, -5, -2, -1, 0] { precondition(figure(invited, minutes) == bust) }
        for minutes in [-10.0, -5, -1] { precondition(figure(Fixture.object(.going), minutes) == bust) }
        let joined = Fixture.object(.free, done: .init(kind: .joined, at: Fixture.target))
        precondition(figure(joined, 0) == CountdownFigure(view: .bust, height: 22, pose: .done))
        let declined = Fixture.object(.free, done: .init(kind: .declined, at: Fixture.target))
        precondition(figure(declined, 0) == bust)
        // An opened pill is grown but keeps the bust.
        let opened = model(Fixture.object(.free), at: -10)
        opened.toggleOpen()
        precondition(opened.form == .grown && opened.figure == bust)
    }

    static func places() {
        let screen = CGRect(x: 0, y: 0, width: 1440, height: 875)
        let size = CGSize(width: 400, height: 120)
        precondition(CountdownForm.pill.frame(size: size, visible: screen, anchor: 1000).origin == CGPoint(x: 800, y: 747))
        precondition(CountdownForm.grown.frame(size: size, visible: screen, anchor: 1430).maxX == 1432)
        precondition(CountdownForm.grown.frame(size: size, visible: screen, anchor: nil).maxX == 1432)
        let top = CountdownForm.top.frame(size: size, visible: screen, anchor: 1000)
        precondition(top.midX == 720 && top.maxY == 867)
        let centre = CountdownForm.centre.frame(size: size, visible: screen, anchor: 1000)
        precondition(centre.midX == 720 && abs(centre.midY - screen.midY) <= 1)
    }

    static func motion() {
        precondition(CountdownMotion(time: 1.7, wink: true, wiggle: false, reduced: false).eye < 1)
        precondition(CountdownMotion(time: 0.1, wink: true, wiggle: false, reduced: false).eye == 1)
        let first = CountdownMotion(time: 0.1, wink: true, wiggle: true, reduced: true)
        precondition(first == CountdownMotion(time: 7.3, wink: true, wiggle: true, reduced: true), "reduced motion holds still")
        precondition(first.eye < 1 && first.degrees == -9)
        precondition((1...5).allSatisfy { CountdownMotion.size(stage: $0) >= CountdownMotion.size(stage: $0 - 1) })
        let hops = (0..<60).map {
            CountdownMotion(time: Double($0) * 0.0137, wink: false, wiggle: true, bounce: true, reduced: false).lift
        }
        precondition(hops.allSatisfy { (0...6).contains($0) } && hops.contains { $0 > 3 })
        let held = CountdownMotion(time: 0.1, wink: false, wiggle: true, bounce: true, reduced: true)
        precondition(held == CountdownMotion(time: 7.3, wink: false, wiggle: true, bounce: true, reduced: true) && held.lift == 0)
        precondition(CountdownMotion(time: 0.2, wink: false, wiggle: true, reduced: false).lift == 0, "no bounce unless asked")
    }

    static let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("fixtures")

    /// Which personal Heinzel speaks, and nothing but closed values reaching the drawing.
    static func looks() {
        let data = try! Data(contentsOf: fixtures.appendingPathComponent("widget-snapshot-looks.json"))
        func speaker(_ name: String, _ session: String? = nil) -> AttentionObject.Speaker {
            .init(name: name, hat: "#0f766e", session: session)
        }
        let helmi = "hz-01JZZZZZZZZZZZZZZZZZZZZZ0C", pilz = "hz-01JZZZZZZZZZZZZZZZZZZZZZ0B"
        let named = CountdownLook.pick(snapshot: data, speaker: speaker("helmi"))
        precondition(named == CountdownLook(name: "Helmi", age: "young", build: "slim", beard: "none", hat: "teal",
                                            shirt: "blue", accessories: ["scarf", "glasses", "feather"], id: helmi,
                                            parts: ["hat_kind": "cap", "hair": "ginger", "hair_style": "braids",
                                                    "pattern": "dots", "trousers": "red", "boots": "black"]),
                     "\(String(describing: named))")
        let drawn = named!.arguments(pose: CountdownPose.allCases[0])
        precondition(drawn["hair_style"] as? String == "braids" && drawn["boots"] as? String == "black", "\(drawn)")
        // Kept on the Mac and read back it is the same; one that an app from before the hair kept has no such parts.
        let kept = try! JSONEncoder().encode(named)
        precondition((try! JSONDecoder().decode(CountdownLook.self, from: kept)).sanitized == named)
        let before = Data(#"{"name": "Moos", "age": "old", "build": "slim", "accessories": []}"#.utf8)
        precondition((try! JSONDecoder().decode(CountdownLook.self, from: before)).sanitized.parts == nil)
        // The speaker's session wins over everything; the snapshot's calendar Heinzel wins over a name; nil speaks as it.
        precondition(CountdownLook.pick(snapshot: data, speaker: speaker("Helmi", pilz))?.name == "Pilz", "session wins")
        precondition(CountdownLook.pick(snapshot: data, speaker: speaker("Pilz"))?.name == "Helmi", "calendar over name")
        precondition(CountdownLook.pick(snapshot: data, speaker: nil)?.name == "Helmi", "no speaker: the calendar Heinzel")
        // No session, no calendar Heinzel and no name match: the first created that is not proposed. An unknown hat is
        // nil, an unknown accessory is gone.
        let older = Data(String(decoding: data, as: UTF8.self).replacingOccurrences(of: "calendar_heinzel", with: "x").utf8)
        let first = CountdownLook.pick(snapshot: older, speaker: speaker("Mina"))
        precondition(first?.name == "Pilz" && first?.hat == nil && first?.shirt == "slate", "\(String(describing: first))")
        precondition(first?.accessories == ["umbrella"] && first?.age == "old" && first?.build == "round")
        precondition(first?.parts == ["hair": "grey"], "\(String(describing: first?.parts))")
        func roster(_ rows: String) -> Data { Data("{\"roster\": [\(rows)]}".utf8) }
        let proposed = roster("""
            {"id": "hz-2", "name": "Zwei", "state": "proposed"}, {"id": "hz-1", "name": "Eins", "state": "proposed"}
            """)
        precondition(CountdownLook.pick(snapshot: proposed, speaker: nil)?.name == "Eins", "all proposed: the first created")
        precondition(CountdownLook.pick(snapshot: roster(""), speaker: nil) == nil)
        precondition(CountdownLook.pick(snapshot: Data("not json".utf8), speaker: nil) == nil)
        precondition(CountdownLook.pick(snapshot: Data("{\"roster\": 3}".utf8), speaker: nil) == nil)
        let long = roster("{\"id\": \"hz-1\", \"name\": \"\(String(repeating: "N", count: 90))\", \"state\": \"awake\"}")
        precondition(CountdownLook.pick(snapshot: long, speaker: nil)?.name.count == 40)
        let plain = CountdownLook.pick(snapshot: long, speaker: nil)
        precondition(plain?.age == "grown" && plain?.build == "regular" && plain?.hat == nil && plain?.accessories == [])
    }

    /// The model asks once per countdown and again after 300 s; an answer of nil keeps the look it holds.
    @MainActor
    static func heldLook() async {
        let styled = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                   accessories: [])
        let m = model(Fixture.object(.free), at: -2)
        host.look = styled
        precondition(m.look == nil && host.lookCalls == 0)
        await m.refresh()
        precondition(m.look == styled && host.lookCalls == 1)
        await m.refresh()
        time.at(-2 + 299.0 / 60); await m.refresh()
        precondition(host.lookCalls == 1, "once per countdown")
        host.look = nil
        time.at(-2 + 301.0 / 60); await m.refresh()
        precondition(host.lookCalls == 2 && m.look == styled, "asked again; nothing new keeps the held look")
        host.closed = true
        time.at(-2 + 700.0 / 60); await m.refresh()
        precondition(host.lookCalls == 2, "no workspace, no question")

        // A surface without a countdown reads with no speaker, at most every `lookLife` seconds.
        let idle = model(nil, at: -2)
        host.look = styled
        precondition(idle.head == nil && idle.look == nil)
        await idle.prepareLook()
        precondition(idle.look == styled && host.lookCalls == 1)
        await idle.prepareLook()
        precondition(host.lookCalls == 1, "not again within the life")
    }

    /// The drawing itself, where `HEINZEL_ARTWORK` names the generated script; without it the fallback head.
    @MainActor
    static func art() {
        let empty = CountdownArt(script: "")
        precondition(empty.image(nil, pose: .idle, view: .full) == nil && empty.svg(nil, pose: .idle, view: .bust) == nil)
        let broken = CountdownArt(script: "this is not script (")
        precondition(broken.image(nil, pose: .idle, view: .full) == nil)
        let fallback = model(Fixture.object(.free), at: -1)
        fallback.art = empty
        let (window, host) = window(CountdownView(model: fallback, still: 0), appearance: .aqua)
        precondition(host.fittingSize.width == 412 && host.fittingSize.height > 100, "the head still renders: \(host.fittingSize)")
        window.close()
        guard let script = artwork else { print("ART SKIPPED"); return }
        let art = CountdownArt(script: script)
        for pose in CountdownPose.allCases {
            let full = art.image(nil, pose: pose, view: .full), bust = art.image(nil, pose: pose, view: .bust)
            precondition(full != nil && bust != nil, "\(pose)")
            precondition(abs(full!.size.width / full!.size.height - 512.0 / 860) < 0.01, "full is 512:860")
            precondition(abs(bust!.size.width / bust!.size.height - 1) < 0.01, "bust is square")
            precondition(art.svg(nil, pose: pose, view: .full)?.contains("<image") == false)
        }
        let teal = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: nil, accessories: [])
        precondition(art.svg(teal, pose: .idle, view: .full)?.contains("#1F9488") == true)
        precondition(art.svg(nil, pose: .idle, view: .full)?.contains("#1F9488") == false)
        precondition(art.svg(nil, pose: .waiting, view: .full) != art.svg(nil, pose: .idle, view: .full))
        precondition(art.svg(nil, pose: .idle, view: .full)?.contains("badge") == false)
        let hostile = CountdownLook(name: "x", age: "\"><script>alert(1)</script>", build: "'];evil()//", beard: "</svg>",
                                    hat: "red\" onload=\"x", shirt: "[1]", accessories: ["<b>", "scarf\")"])
        precondition(art.svg(hostile, pose: .idle, view: .full) == art.svg(nil, pose: .idle, view: .full), "closed values only")
        let umbrella = CountdownLook(name: "U", age: "grown", build: "regular", beard: nil, hat: nil, shirt: nil, accessories: ["umbrella"])
        precondition(art.image(umbrella, pose: .idle, view: .full) != nil && art.image(umbrella, pose: .idle, view: .bust) != nil)
    }

    static var artwork: String? {
        ProcessInfo.processInfo.environment["HEINZEL_ARTWORK"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) }
    }

    @MainActor
    static func sounds() {
        var played: [CountdownTone] = []
        let sounder = CountdownSounder { played.append($0) }
        func hear(_ minutes: Double, _ object: AttentionObject = Fixture.object(.free), call: Bool = false) -> [CountdownTone] {
            played = []
            let shown = model(object, at: minutes).presentation
            sounder.update(shown, inCall: call)
            sounder.update(shown, inCall: call)
            return played
        }
        precondition(hear(-10).isEmpty && hear(-5) == [.chime] && hear(-2) == [.chime])
        precondition(hear(-1) == [.ring] && sounder.ringing != nil)
        precondition(hear(-1, Fixture.object(.free, muted: true)).isEmpty && sounder.ringing == nil)
        precondition(hear(-1, call: true).isEmpty && sounder.ringing == nil)
        let locked = model(Fixture.object(.free), at: -1)
        locked.locked = true
        sounder.update(locked.presentation)
        precondition(sounder.ringing == nil && !locked.windowShown)
        precondition(hear(0) == [.ring] && sounder.ringing == nil && hear(2) == [.ring])
        precondition(hear(-1, Fixture.object(.meetFollow)).isEmpty, "the Mac never sounds in a meeting")
        // Late for the next meeting: the first late minute rings once, never twice, and the rules above still win.
        precondition(hear(1, Fixture.object(.meetFollow)) == [.ring] && sounder.ringing == nil)
        precondition(hear(2, Fixture.object(.meetFollow)).isEmpty && hear(1, Fixture.object(.meetNone)).isEmpty)
        precondition(hear(1, Fixture.object(.meetFollow, muted: true)).isEmpty)
        precondition(hear(1, Fixture.object(.meetFollow), call: true).isEmpty)
        precondition(CountdownTone.allCases.allSatisfy { NSSound(data: $0.wave) != nil })
    }

    @MainActor
    static func acts() async throws {
        // Hidden until the next step: the menu bar counts, the window returns at -2. Nothing is sent.
        let hidden = model(Fixture.object(.free), at: -4)
        hidden.close()
        hidden.hideUntilNextStep()
        precondition(!hidden.windowShown && hidden.menuBarText == "4:00" && host.acts.isEmpty)
        time.at(-2.5); hidden.tick()
        precondition(!hidden.windowShown)
        time.at(-2); hidden.tick()
        precondition(hidden.windowShown && hidden.menuBarText == nil)

        // Put away while the clock was ahead: once it is right the steps to come are shown.
        let early = model(Fixture.object(.free), at: 3)
        early.hideUntilNextStep()
        time.at(-4); early.tick()
        precondition(early.windowShown, "hidden until a time that a wrong clock set")

        // hz unreachable or the Mac asleep: the clock counts on, but nothing is shown longer than hz would serve it.
        for mode in [AttentionMode.free, .meetNone, .meetFollow, .going] {
            let kept = model(Fixture.object(mode), at: -1)
            time.at(15.9); kept.tick()
            precondition(kept.object != nil && kept.windowShown, "\(mode)")
            time.at(16); kept.tick()
            precondition(kept.object == nil && !kept.windowShown && kept.presentation == nil, "\(mode) stayed after hz was gone")
        }

        let skipped = model(Fixture.object(.free), at: -4)
        skipped.close()
        await skipped.skip()
        precondition(!skipped.windowShown && skipped.menuBarText != nil && host.acts.last?["act"] as? String == "skip")
        await skipped.show()
        precondition(skipped.windowShown && host.acts.last?["on"] as? Bool == false)

        // The large window's countdown row: its line only while the window is put away.
        let row = model(Fixture.object(.free), at: -4)
        precondition(row.menuBarLine == nil, "No row while the countdown window is shown")
        row.close()
        await row.skip()
        precondition(row.menuBarLine == row.presentation?.line && row.menuBarLine?.isEmpty == false, "Row line when put away")
        precondition(model(nil, at: 0).menuBarLine == nil, "No row without a meeting")
        // A card's buttons: late opens a preview and sends nothing; an unknown act does nothing.
        host.draft = AttentionDraft(id: "d-run", to: "organiser", text: "Invented message.", effect: .message)
        let sentBefore = host.approved.count
        let card = model(Fixture.object(.free), at: -2)
        let drawn = Fixture.object(.free)
        await card.run("late", id: drawn.id, rev: drawn.rev)
        precondition(card.choice == .late && card.draft?.id == "d-run" && host.approved.count == sentBefore, "run(late) previews only")
        card.dismiss()
        let before = host.acts.count
        await card.run("nonsense")
        precondition(host.acts.count == before && card.choice == nil, "An unknown act does nothing")
        // A card names the countdown it was drawn for: nothing runs on the one that took its place.
        for (id, rev) in [("another", drawn.rev), (drawn.id, drawn.rev - 1)] {
            for act in ["late", "extend", "ended", "gonext"] { await card.run(act, id: id, rev: rev) }
        }
        precondition(host.acts.count == before && card.choice == nil, "An act shown for another meeting does nothing")
        await card.run("late", id: drawn.id, rev: drawn.rev)
        precondition(card.choice == .late, "The one it was shown for")
        card.dismiss()
        // A page from before names no countdown: nothing is guessed, the window says to choose there.
        for act in ["late", "extend", "ended", "gonext"] {
            let sent = host.acts.count
            await card.run(act)
            precondition(host.acts.count == sent && card.choice == nil && card.problem?.contains("Choose here") == true, act)
        }
        await skipped.show()

        let muted = model(Fixture.object(.free), at: -1)
        await muted.toggleMute()
        precondition(muted.muted && muted.presentation?.macSound == .muted)

        await sound()
        await setups()
        await sessions()
        await messages()

        // A preview comes first; only Send approves it.
        host.draft = AttentionDraft(id: "d-1", to: "organiser", text: "Invented message.", effect: .message)
        let late = model(Fixture.object(.free), at: -2)
        await late.preview(.late)
        await late.pick(5)
        precondition(late.draft?.id == "d-1" && host.approved.isEmpty && host.acts.last?["minutes"] as? Int == 5)
        late.dismiss()
        await late.send()
        precondition(host.approved.isEmpty, "Cancel sends nothing")
        await late.preview(.late)
        await late.send()
        precondition(host.approved == ["d-1"] && late.choice == nil && late.problem == nil)

        // Extend after Ended: hz no longer knows the meeting as current; the window says so and closes the choice.
        let over = model(Fixture.object(.meetNone), at: 5)
        host.actStatus = 404
        await over.preview(.extend)
        await over.send()
        precondition(over.choice == nil && over.problem == "That meeting is over. Nothing was changed.")
        host.actStatus = 200

        // Not sent keeps the draft and says why; an answer that doesn't say sent is never taken as sent.
        let failing = model(Fixture.object(.free), at: -2)
        host.approval = (502, false)
        await failing.preview(.late)
        await failing.send()
        precondition(failing.choice == .late && failing.draft?.id == "d-1")
        precondition(failing.problem == "Not done: invented refusal.")
        host.approval = (200, nil)
        await failing.send()
        precondition(failing.choice == .late && failing.problem?.hasPrefix("Not confirmed") == true)
        host.approval = (409, nil)
        await failing.send()
        precondition(failing.choice == nil && failing.draft == nil && failing.problem == "It changed. Choose again.")
        host.approval = (200, true)

        // Extending with nobody to tell asks nothing of hz until Extend.
        let solo = model(Fixture.object(.meetNone), at: -2)
        await solo.preview(.extend)
        precondition(host.acts.isEmpty && !solo.tells)
        await solo.send()
        precondition(host.acts.map { $0["act"] as? String } == ["extend"] && solo.choice == nil && host.approved.isEmpty)
    }

    @MainActor
    static func sound() async {
        // No key: the icon works at once on this Mac, nothing is sent, and the small line says so.
        let sounder = CountdownSounder { _ in precondition(false, "a muted countdown must not sound") }
        let local = model(Fixture.object(.free), at: -1)
        host.needs = .noBuildKeychain
        precondition(local.showsSound, "this Mac sounds before a meeting")
        await local.toggleMute()
        precondition(local.muted && local.presentation?.macSound == .muted && host.acts.isEmpty)
        precondition(local.problem == "Muted on this Mac only." && local.setup == .noBuildKeychain)
        sounder.update(local.presentation)
        precondition(sounder.ringing == nil, "the ring stops in the same frame")
        await local.toggleMute()
        precondition(!local.muted && local.problem == nil && host.acts.isEmpty, "unmuting says nothing")
        // In a meeting with no key there is nothing on this Mac to mute: no icon. With a key it silences the phone.
        let silent = model(Fixture.object(.meetFollow), at: -2)
        host.needs = .noBuildKeychain
        await silent.refresh()
        precondition(!silent.showsSound)
        host.needs = nil
        await silent.refresh()
        precondition(silent.showsSound)
        var invited = Fixture.object(.free)
        invited.quiet = true
        let quiet = model(invited, at: -2)
        host.needs = .noBuildKeychain
        await quiet.refresh()
        precondition(!quiet.showsSound)
        // A key: one mute is sent, the phone goes quiet, and the local override ends with hz's answer.
        let keyed = model(Fixture.object(.free), at: -1)
        await keyed.toggleMute()
        precondition(host.acts.map { $0["act"] as? String } == ["mute"] && host.acts[0]["on"] as? Bool == true)
        precondition(keyed.muted && keyed.localMute == nil && keyed.problem == nil && keyed.object?.muted == true)
        // No key: skip hides the window on this Mac alone.
        let hidden = model(Fixture.object(.free), at: -4)
        host.needs = .noBuildKeychain
        hidden.close()
        await hidden.skip()
        precondition(!hidden.windowShown && hidden.menuBarText != nil && host.acts.isEmpty)
        await hidden.show()
        precondition(hidden.windowShown)
        // Ended without a key closes the window on this Mac, sends nothing and stays closed across tick and poll.
        for mode in [AttentionMode.meetNone, .meetFollow] {
            let over = model(Fixture.object(mode), at: 1)
            host.needs = .noBuildKeychain
            await over.ended()
            precondition(!over.windowShown && host.acts.isEmpty && over.problem == "Not sent to your other devices.", "\(mode)")
            time.at(1.5); over.tick()
            await over.refresh()
            time.at(2); over.tick()
            await over.refresh()
            precondition(!over.windowShown && host.acts.isEmpty, "\(mode) stays closed")
        }
        // With a key hz is told as well.
        let told = model(Fixture.object(.meetNone), at: 1)
        await told.ended()
        precondition(!told.windowShown && host.acts.map { $0["act"] as? String } == ["ended"])
    }

    /// No device key, but a signed-in workspace (heinzel-management-ms7ev): sound and every answer work through the
    /// page's session; nothing says this Mac can't answer.
    @MainActor
    static func sessions() async {
        let sound = model(Fixture.object(.meetFollow), at: -2)
        host.viaSession = true
        await sound.refresh()
        precondition(sound.setup == nil && sound.showsSound, "the sound icon works without a key")
        await sound.toggleMute()
        precondition(host.acts.map { $0["act"] as? String } == ["mute"] && host.acts[0]["on"] as? Bool == true)
        precondition(sound.muted && sound.object?.muted == true && sound.problem == nil)

        host.draft = AttentionDraft(id: "d-1", to: "organiser", text: "Invented message.", effect: .message)
        let late = model(Fixture.object(.free), at: -2)
        host.viaSession = true
        await late.preview(.late)
        precondition(late.draft?.id == "d-1" && late.problem == nil)
        await late.send()
        precondition(host.approved == ["d-1"] && late.choice == nil && late.problem == nil)

        let over = model(Fixture.object(.meetNone), at: 1)
        host.viaSession = true
        await over.ended()
        precondition(!over.windowShown && host.acts.map { $0["act"] as? String } == ["ended"] && over.problem == nil)

        let solo = model(Fixture.object(.meetNone), at: -2)
        host.viaSession = true
        await solo.preview(.extend)
        await solo.send()
        precondition(host.acts.map { $0["act"] as? String } == ["extend"] && solo.choice == nil && solo.problem == nil)

        // Extend after Ended (heinzel-management-cqpuj): hz no longer offers it; the window says why, not "Not done".
        let ended = model(Fixture.object(.meetNone), at: 5)
        host.viaSession = true
        host.actStatus = 404
        await ended.preview(.extend)
        await ended.send()
        precondition(ended.choice == nil && ended.problem == "That meeting is over. Nothing was changed.")
        host.actStatus = 200

        // The page could not ask hz: nothing was sent, and the window says so.
        let gone = model(Fixture.object(.meetNone), at: -2)
        (host.viaSession, host.pageGone) = (true, true)
        await gone.preview(.extend)
        await gone.send()
        precondition(gone.problem == "Can't reach hz right now. Nothing was sent." && gone.setup == nil)

        // The web head refused the sign-in: no key is blamed, the line says what to do.
        let refused = model(Fixture.object(.meetNone), at: -2)
        host.viaSession = true
        host.failWith = 401
        await refused.preview(.extend)
        await refused.send()
        precondition(refused.setup == nil
            && refused.problem == "hz didn't accept this workspace's sign-in. Reload the workspace, then try again.")
    }

    /// The app never restarts itself under a countdown, nor in the minutes in which one may begin.
    @MainActor
    static func holdsRestart() async {
        let start = Fixture.target
        let none = model(nil, at: -5)
        precondition(!none.holdsRestart, "no meeting")
        let away = model(Fixture.object(.free, skip: true), at: -5)
        precondition(!away.windowShown && away.holdsRestart, "put away, and the meeting starts in five minutes")
        away.locked = true
        precondition(away.holdsRestart, "nobody sees it behind the locked screen, and it counts all the same")
        precondition(model(Fixture.object(.free), at: -30).holdsRestart, "a countdown that is up")
        // A break ends half an hour before the meeting (`goAt`): from ten minutes ahead of that until the meeting starts.
        var leaves = Fixture.object(.free, skip: true)
        leaves.goAt = start - 30 * 60
        for (minutes, holds) in [(-41.0, false), (-40, true), (-29, true), (-11, true)] {
            let soon = model(leaves, at: minutes)
            precondition(!soon.windowShown && soon.holdsRestart == holds, "\(minutes) minutes, with 30 minutes to go there")
        }
        // hz names the next meeting and the end of the running one long before it counts them down.
        for running in [false, true] {
            let read = model(nil, at: -30)
            (host.running, host.coming) = (nil, nil)
            if running { host.running = AttentionRunning(title: "Planning", start: start - 7200, end: start) }
            else { host.coming = AttentionRunning(title: "Planning", start: start, end: start + 1800) }
            await read.refresh()
            for (minutes, holds) in [(-30.0, false), (-10.5, false), (-10, true), (14.5, true), (15, false)] {
                time.at(minutes)
                precondition(read.holdsRestart == holds, "\(minutes) minutes from \(running ? "the end" : "the start")")
            }
        }
        (host.running, host.coming) = (nil, nil)
        // An answer to an invitation goes out in a moment: also once the screen is locked and its card is gone.
        let card = await invited([invite()])
        time.at(-60)
        card.answer(.accept, card.invitation!)
        card.locked = true
        precondition(!card.windowShown && card.pendingAnswer != nil && card.holdsRestart, "an answer waits to go out")
        card.undoAnswer()
        precondition(!card.holdsRestart, "undone")
        card.locked = false
        card.answer(.decline, card.invitation!)
        card.answer(.decline, card.invitation!)
        card.locked = true
        var held: Bool?
        host.during = { held = !card.windowShown && card.holdsRestart }
        // The words are there a moment before the calendar is read again; the answer is on its way until then.
        await until("the decline is answered, and nothing holds the restart") { card.answered != nil && !card.holdsRestart }
        host.during = nil
        precondition(held == true, "an answer is on its way: \(String(describing: held))")
    }

    /// Beside the menu bar icon: the time left in the meeting running now, for its whole length.
    @MainActor
    static func timeLeft() async {
        let end = Fixture.target
        let meeting = AttentionRunning(title: "Quarterly planning", start: end - 90 * 60, end: end)
        func at(_ seconds: Int) -> Date { Date(timeIntervalSince1970: TimeInterval(end - seconds)) }
        precondition(meeting.timeLeft(at: at(72 * 60)) == "1 h 12")
        precondition(meeting.timeLeft(at: at(38 * 60)) == "38 min")
        precondition(meeting.timeLeft(at: at(38 * 60 - 30)) == "38 min", "minutes round up")
        precondition(meeting.timeLeft(at: at(10 * 60)) == "10 min")
        precondition(meeting.timeLeft(at: at(10 * 60 - 1)) == "9:59", "the last ten minutes count as today")
        precondition(meeting.timeLeft(at: at(59)) == "0:59")
        precondition(meeting.timeLeft(at: at(0)) == nil && meeting.timeLeft(at: at(-5)) == nil, "nothing after the end")

        // The model shows it from hz's read with no countdown object at all, and drops it after the end.
        let model = model(nil, at: -38)
        host.running = meeting
        await model.refresh()
        precondition(model.object == nil && model.menuBarText == "38 min", "\(model.menuBarText ?? "nil")")
        time.at(-1); model.tick()
        precondition(model.menuBarText == "1:00")
        time.at(0.5); model.tick()
        precondition(model.menuBarText == nil)
        // Between meetings hz names none: nothing beside the icon.
        host.running = nil
        time.at(-38); model.tick()
        await model.refresh()
        precondition(model.menuBarText == nil)
        // Before the next real meeting: the time until it, in whole minutes rounded up, gone once it begins.
        let next = AttentionRunning(title: "PRs", start: end + 4 * 60, end: end + 170 * 60)
        precondition(next.timeUntil(at: at(0)) == "4 min" && next.timeUntil(at: at(-30)) == "4 min")
        precondition(next.timeUntil(at: at(91 * 60)) == "1 h 35")
        precondition(next.timeUntil(at: at(-4 * 60)) == nil, "nothing once it has begun")
        host.coming = next
        time.at(0); model.tick()
        await model.refresh()
        precondition(model.menuBarText == "4 min", "\(model.menuBarText ?? "nil")")
        // One not answered before it is named as such, never as the next one.
        host.asked = AttentionRunning(title: "Review", start: end + 2 * 60, end: end + 30 * 60, answer: "pending")
        await model.refresh()
        precondition(model.menuBarText == "Not answered · 2 min", "\(model.menuBarText ?? "nil")")
        host.asked?.answer = "tentative"
        await model.refresh()
        precondition(model.menuBarText == "Maybe · 2 min")
        host.asked = nil
        // A running meeting wins over the next one.
        host.running = AttentionRunning(title: "Standup", start: end - 600, end: end + 120)
        await model.refresh()
        precondition(model.menuBarText == "2:00", "\(model.menuBarText ?? "nil")")
        (host.running, host.coming) = (nil, nil)
        await model.refresh()
        precondition(model.menuBarText == nil)
        // A countdown window put away still shows its own countdown.
        let away = Self.model(Fixture.object(.meetNone), at: -4)
        host.running = meeting
        await away.refresh()
        precondition(away.windowShown && away.menuBarText == "4:00", "the running meeting, while the window is shown")
        away.hideUntilNextStep()
        precondition(away.menuBarText == away.presentation?.countdown)
        host.running = nil
        print("PASS time left beside the icon")
    }

    @MainActor
    static func setups() async {
        precondition(CountdownSetup.gettingReady.line == "Getting ready to answer…" && CountdownSetup.gettingReady.button == nil)
        precondition(CountdownSetup.noKey.line == "One more step: reload the workspace so this Mac can answer.")
        precondition(CountdownSetup.noKey.button == "Reload workspace")
        precondition(CountdownSetup.keyRefused.line
            == "hz no longer accepts this Mac's key. Reload the workspace to renew it.")
        precondition(CountdownSetup.keyRefused.button == "Reload workspace")
        precondition(CountdownSetup.workspaceClosed.line == "Open this workspace in Heinzel to answer.")
        precondition(CountdownSetup.workspaceClosed.button == "Open Heinzel")
        precondition(CountdownSetup.noBuildKeychain.line
            == "This build of Heinzel can't answer from here. Use a TestFlight or App Store build.")
        precondition(CountdownSetup.noBuildKeychain.button == nil)

        // Worked out before any click, and no act is sent into a refusal.
        for reason in [CountdownSetup.noBuildKeychain, .noKey] {
            let m = model(Fixture.object(.meetFollow), at: -2)
            host.needs = reason
            await m.refresh()
            // A missing key is first "getting ready": the page registers it as the workspace opens.
            let shown: CountdownSetup = reason == .noKey ? .gettingReady : reason
            precondition(m.setup == shown, "\(reason)")
            if reason == .noKey {
                time.at(-2 + 5.0 / 60); m.tick()
                precondition(m.setup == .gettingReady)
                time.at(-2 + 6.0 / 60); m.tick()
                precondition(m.setup == .noKey && m.setup?.button == "Reload workspace")
            }
            await m.goNext()
            precondition(host.acts.isEmpty && m.problem == nil, "\(reason)")
            m.openSetup()
            precondition(host.opened == [m.setup!])
            host.needs = nil
            await m.refresh()
            precondition(m.setup == nil, "ready again")
        }
        let closed = model(Fixture.object(.free), at: -2)
        host.closed = true
        await closed.refresh()
        precondition(closed.setup == .workspaceClosed && closed.object != nil)
        host.closed = false
        await closed.refresh()
        precondition(closed.setup == nil)

        // 401 and 403 switch to keyRefused, which holds until the key situation changes.
        for status in [401, 403] {
            let m = model(Fixture.object(.free), at: -2)
            host.failWith = status
            await m.goNext()
            precondition(host.acts.count == 1 && m.setup == .keyRefused && m.problem == nil, "\(status)")
            host.failWith = nil
            await m.refresh()
            precondition(m.setup == .keyRefused)
            host.needs = .noKey
            await m.refresh()
            precondition(m.setup == .gettingReady)
            host.needs = nil
            await m.refresh()
            precondition(m.setup == nil)
        }
    }

    @MainActor
    static func messages() async {
        for (status, words) in [(429, "hz is busy. Try again in a moment."), (503, "hz is busy. Try again in a moment."),
                                (500, "That didn't work (hz answered 500).")] {
            let m = model(Fixture.object(.free), at: -2)
            host.failWith = status
            await m.goNext()
            precondition(m.problem == words && m.setup == nil, "\(status): \(m.problem ?? "-")")
        }
        let offline = model(Fixture.object(.free), at: -2)
        host.reachable = false
        await offline.goNext()
        precondition(offline.problem == "Can't reach hz right now. Nothing was sent.")
        // The small line goes after 8 seconds, or when the revision changes; a setup line stays.
        let line = model(Fixture.object(.free), at: -2)
        host.failWith = 500
        await line.goNext()
        precondition(line.problem != nil)
        time.at(-2 + 7.9 / 60); line.tick()
        precondition(line.problem != nil)
        time.at(-2 + 8.0 / 60); line.tick()
        precondition(line.problem == nil)
        let changed = model(Fixture.object(.free), at: -2)
        host.failWith = 500
        await changed.goNext()
        precondition(changed.problem != nil)
        let o = changed.object!
        changed.apply(AttentionObject(id: o.id, rev: 2, mode: o.mode, target: o.target, nextStart: o.nextStart,
                                      current: o.current, next: o.next, speaker: o.speaker, told: o.told, muted: o.muted,
                                      skip: o.skip, quiet: o.quiet, done: o.done, can: o.can))
        precondition(changed.problem == nil)
    }

    /// Lets AppKit and SwiftUI finish their turn, also when called from an async step.
    @MainActor
    static func settle(_ seconds: Double) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }

    @MainActor
    static func window(_ view: CountdownView, appearance: NSAppearance.Name) -> (NSWindow, CountdownHostingView) {
        let host = CountdownHostingView(rootView: view)
        host.appearance = NSAppearance(named: appearance)
        let window = NSWindow(contentRect: NSRect(x: -4000, y: -4000, width: 10, height: 10),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.appearance = NSAppearance(named: appearance)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        window.setContentSize(host.fittingSize)
        settle(0.15)
        return (window, host)
    }

    /// The objects hz serves for the situations of its table (`attention_choices_test.py` pins the file).
    static let situations = try! JSONDecoder().decode(
        [String: AttentionObject].self, from: Data(contentsOf: fixtures.appendingPathComponent("attention-situations.json")))

    /// The answers hz serves while two meetings begin together (`attention_overlap_test.py` pins the file).
    static let overlaps = try! JSONDecoder().decode(
        [String: AttentionResponse].self, from: Data(contentsOf: fixtures.appendingPathComponent("attention-overlap.json")))

    @MainActor
    static func asked(_ name: String) async -> CountdownModel {
        let shown = model(overlaps[name]!.object, at: -4)
        host.overlap = overlaps[name]!.overlap
        host.look = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                  accessories: [])
        await shown.refresh()
        precondition(shown.look?.name == "Helmi" && shown.figure != nil, "\(name): the Heinzel is there")
        return shown
    }

    /// Everything the window writes, tooltips and spoken names included.
    @MainActor
    static func written(_ model: CountdownModel) -> [String] {
        let object = model.face!, shown = model.presentation!
        let options = model.question?.options ?? []
        return [shown.line, shown.headline, shown.detail, shown.place, shown.placeFull, shown.also, object.current?.title,
                object.next?.title, object.next?.shownPlace, object.also?.title, object.followed, object.organizer].compactMap { $0 }
            + (object.prices ?? []).map(\.line)
            + options.flatMap { [$0.title, $0.facts, $0.placeLine ?? "", $0.why ?? ""] }
            + options.flatMap { option in option.row.map { CountdownForm.name($0, option.title) } }
            + (model.veilsMessage ? [] : [model.draft, model.optionDraft?.draft].compactMap { $0 }.flatMap { [$0.to, $0.text] })
    }

    /// Before an audience no title, place or people; a private meeting without a title until a click opened it.
    @MainActor
    static func veils() async {
        let secrets = ["Roadmap", "Budget", "Supplier", "report", "Design", "Linde", "Example", "Video call", "people", "person", "organize"]
        func leaks(_ model: CountdownModel) -> [String] { written(model).filter { text in secrets.contains { text.contains($0) } } }
        for (name, object) in situations {
            for minute in [-10.0, -4, -1, 0, 1] {
                let shared = model(object, at: minute)
                precondition(!leaks(shared).isEmpty || object.next == nil && object.current == nil, "\(name): the check sees titles")
                host.mirrored = true
                shared.tick()
                precondition(leaks(shared).isEmpty, "\(name) \(minute): \(leaks(shared))")
                shared.toggleOpen()
                precondition(leaks(shared).isEmpty, "\(name): a click changes nothing before an audience")
                precondition(shared.object?.row == object.at(time.now).row, "\(name): every button stays")
            }
        }
        for name in overlaps.keys {
            let shared = await asked(name)
            host.mirrored = true
            shared.tick()
            precondition(leaks(shared).isEmpty, "\(name): \(leaks(shared))")
            // Nobody can tell them apart: no Join and no "I'll go", whatever is pressed, only "Show", for a minute.
            guard shared.question != nil else { continue }
            precondition(shared.unnamed && shared.parts.contains(.unnamed) && !shared.parts.contains(.question), name)
            let (opened, acts) = (host.openedURLs.count, host.acts.count)
            let first = shared.question!.options.first { !$0.row.isEmpty }!
            await shared.press(first.row[0], on: first)
            precondition(host.openedURLs.count == opened && host.acts.count == acts && shared.revealed, name)
            precondition(!leaks(shared).isEmpty && !shared.unnamed && shared.parts.contains(.question), "\(name): shown")
            time.at(-3.1)
            shared.tick()
            precondition(!leaks(shared).isEmpty)
            time.at(-2.9)
            shared.tick()
            precondition(leaks(shared).isEmpty && shared.unnamed, "\(name): neutral after a minute")
            shared.reveal()
            time.at(-2)
            shared.tick()
            precondition(leaks(shared).isEmpty, "\(name): and at the next step")
            time.at(-1.05)
            shared.tick()
            shared.reveal()
            time.at(-0.85)
            shared.tick()
            precondition(!leaks(shared).isEmpty, "\(name): but not before there was time to read them")
            time.at(-0.75)
            shared.tick()
            precondition(leaks(shared).isEmpty, "\(name): 15 seconds are enough")
        }
        // Chosen and the other one settled: one meeting is meant, and its Join is one click away.
        let settled = await asked("all-said")
        host.mirrored = true
        settled.tick()
        precondition(leaks(settled).isEmpty && !settled.unnamed && settled.parts == [.row])
        precondition(settled.object!.also?.aside == true && settled.offered(settled.object!.row).contains { $0.known == .join })
        let joined = host.openedURLs.count
        await settled.press(settled.object!.choice(.join)!)
        precondition(host.openedURLs.count == joined + 1)
        // Two at the start without a question (an hz before it, or one not answered): the same.
        var twins = situations["in-meeting-next-after"]!
        twins.also = AttentionObject.Also(title: "Budget round", start: twins.nextStart!, join: "https://meet.example/other")
        let pair = model(twins, at: -4)
        precondition(!pair.unnamed && pair.parts == [.row], "both have a title")
        host.mirrored = true
        pair.tick()
        precondition(pair.unnamed && pair.parts == [.unnamed, .row] && pair.unnamedLine.hasPrefix("2 meetings at"))
        precondition(Set(pair.offered(pair.object!.row).map(\.known)).isDisjoint(with: [.join, .onmyway, .late, .decline, .gonext, .extend]))
        precondition(pair.endedBelow != nil, "ending the running one is never in doubt")
        await pair.joinOther()
        precondition(pair.revealed && host.acts.isEmpty && !pair.unnamed)
        host.mirrored = false
        for index in 0..<2 {
            // Alone: two private ones are alike, one private one beside a named one is not.
            _ = await asked("asked")
            for other in 0...index { host.overlap!.options[other].private = true }
            let shown = model(host.object, at: -4)
            await shown.refresh()
            precondition(shown.unnamed == (index == 1), "\(index + 1) private")
            shown.toggleOpen()
            precondition(!shown.unnamed && shown.question!.options.map(\.title) == ["Roadmap sync", "Budget round"], "a click opens the titles")
        }
        host.overlap = nil
        // A message before an audience is seen, and sent, only after "Show".
        host.draft = AttentionDraft(id: "d-7", to: "Ada Example", text: "I'm running 5 min late for Supplier review.", effect: .message)
        let late = model(situations["free-link"], at: -4)
        host.mirrored = true
        late.tick()
        await late.preview(.late)
        precondition(late.draft != nil && late.veilsMessage && leaks(late).isEmpty)
        let before = host.acts.count
        await late.send()
        precondition(host.acts.count == before && late.revealed && !leaks(late).isEmpty, "the first click only shows it")
        await late.send()
        precondition(host.acts.last?["act"] as? String == "approve")
        host.draft = nil
        // Who asks for a private meeting is private too.
        var asks = situations["unanswered"]!
        asks.organizer = "Ada Example"
        asks.next?.private = true
        host.mirrored = false
        precondition(!written(model(asks, at: -4)).contains { $0.contains("Example") })
        let line = model(situations["free-link"], at: -4)
        host.mirrored = true
        line.tick()
        precondition(line.presentation!.line == "Next meeting in 4 minutes." && line.object!.choice(.join) != nil)
        // The setting does the same, and a click does not open it; the switch behind More is for this meeting only.
        let set = model(situations["in-meeting-next-after"], at: -4)
        host.hideTitles = true
        await set.refresh()
        precondition(leaks(set).isEmpty && set.titlesHidden)
        set.toggleOpen()
        precondition(leaks(set).isEmpty)
        set.toggleTitles()
        precondition(!leaks(set).isEmpty && !set.titlesHidden, "shown again for this meeting")
        let once = model(situations["in-meeting-next-after"], at: -4)
        host.running = AttentionRunning(title: "Roadmap sync", start: Fixture.target - 3600, end: Fixture.target)
        host.hideTitles = false
        await once.refresh()
        precondition(!leaks(once).isEmpty && once.offersTitles)
        once.toggleMore()
        once.toggleTitles()
        precondition(leaks(once).isEmpty && once.choice == nil && host.acts.isEmpty, "nothing is sent")
        time.at(-0.1)
        await once.refresh()
        once.tick()
        precondition(leaks(once).isEmpty, "to its end")
        var longer = situations["in-meeting-next-after"]!
        longer.extended = 1
        host.object = AttentionObject(id: longer.id, rev: 9, mode: longer.mode, target: longer.target + 300, nextStart: longer.nextStart,
                                      current: longer.current, next: longer.next, speaker: longer.speaker, told: false, muted: false,
                                      skip: false, can: longer.can, level: longer.level, choices: longer.choices)
        host.object!.extended = 1
        await once.refresh()
        time.at(4)
        once.tick()
        precondition(leaks(once).isEmpty, "a longer meeting hides them as long")
        time.at(5)
        once.tick()
        precondition(!leaks(once).isEmpty, "and it ends by itself")
        host.running = nil
        host.hideTitles = nil
        // Alone, only the private one is hidden, until a click opens it; closed again, it is hidden again.
        var secret = situations["in-meeting-next-after"]!
        secret.next?.private = true
        let own = model(secret, at: -4)
        precondition(written(own).allSatisfy { !$0.contains("Supplier") } && written(own).contains { $0.contains("Roadmap") })
        precondition(own.presentation!.detail.hasPrefix("Next: Private meeting"))
        own.toggleOpen()
        precondition(written(own).contains { $0.contains("Supplier review") }, "opened with a click")
        own.toggleOpen()
        precondition(written(own).allSatisfy { !$0.contains("Supplier") })
    }

    /// hz does not send what it would not say again: the new message stands there at once, with why, and nothing is lost.
    @MainActor
    static func askedAgain() async {
        func message(_ id: String, _ text: String) -> AttentionDraft { AttentionDraft(id: id, to: "a guest", text: text, effect: .message) }
        host.draft = message("d-1", "I'm running 5 min late for Supplier review.")
        let late = model(Fixture.object(.free), at: -2)
        await late.preview(.late)
        await late.pick(5)
        precondition(late.draft?.id == "d-1")
        // The meeting moved: another object, and another message.
        host.approval = (502, false)
        host.draft = message("d-2", "I'm running 3 min late for Supplier review.")
        host.object = AttentionObject(id: "b1b2c3d4e5f60718", rev: 1, mode: .free, target: Fixture.target + 120, nextStart: Fixture.target + 120,
                                      next: .init(title: "Supplier review"), speaker: .init(name: "Mina", hat: "#0f766e"),
                                      told: false, muted: false, skip: false, can: ["late", "mute", "skip"])
        await late.send()
        precondition(late.choice == .late && late.minutes == 5 && late.draft?.id == "d-2" && late.object?.id.hasPrefix("b1") == true)
        precondition(late.problem == "Not done: invented refusal.", "hz's own words")
        host.approval = (200, true)
        await late.send()
        precondition(host.approved == ["d-1", "d-2"] && late.choice == nil)
        // No calendar can be read: the words, and the same message for another try.
        let unread = model(Fixture.object(.free), at: -2)
        await unread.preview(.late)
        host.unread = "Your calendar can't be read right now. Nothing was sent or changed. Try again."
        await unread.send()
        precondition(unread.problem == host.unread && unread.choice == .late && unread.draft?.id == "d-2" && unread.object != nil)
        host.unread = nil
        await unread.send()
        precondition(host.approved == ["d-2", "d-2"] && unread.choice == nil)
        // One that was to go out at once, and does something else by now: shown, then sent.
        var plain = Fixture.object(.meetFollow)
        plain.choices = [.init(.gonext, "gonext"), .init(.extend, "stay")]
        plain.prices = [.init(minutes: 5, costs: "waits", says: "Slack, to Ada: late.", until: Fixture.target + 330,
                              key: String(repeating: "a", count: 32))]
        let longer = model(plain, at: 0.5)
        await longer.preview(.extend)
        precondition(!longer.tells && longer.draft == nil && host.acts.isEmpty, "the line is enough")
        precondition(longer.object?.end(longer: 5, now: time.now) == Date(timeIntervalSince1970: Double(Fixture.target + 330)))
        host.actStatus = 502
        host.draft = message("d-4", "Slack, to Bo: late.")
        await longer.send()
        precondition(host.acts.last?["until"] as? Int == Fixture.target + 330 && (host.acts.last?["key"] as? String)?.count == 32)
        precondition(longer.tells && longer.draft?.id == "d-4" && longer.choice == .extend && longer.problem != nil)
        host.actStatus = 200
        await longer.send()
        precondition(host.approved == ["d-4"] && longer.choice == nil && longer.draft == nil)
        await longer.preview(.extend)
        await longer.pick(5)
        precondition(!longer.tells, "another number of minutes is a new line")
        // A calendar that can't be read is named before the click.
        plain.prices![0].without = "Without the calendar \"Team\": it can't be read."
        precondition(plain.aside(longer: 5, end: "11:10").line.hasSuffix("New end 11:10.\nWithout the calendar \"Team\": it can't be read."))
        precondition(!plain.veiled(.shared, opened: false).aside(longer: 5, end: "11:10").line.contains("Team"))
        // It may have gone out: the words say where to look, and no button sends it again.
        let maybe = model(Fixture.object(.free), at: -2)
        await maybe.preview(.late)
        (host.approval, host.unsure) = ((502, false), true)
        await maybe.send()
        precondition(maybe.draft == nil && maybe.choice == nil && maybe.problem == "It may have been sent. Look in Sent.")
        (host.approval, host.unsure) = ((200, true), false)
        // The same for one of several.
        let which = await asked("chosen")
        let aside = which.question!.options.first(where: \.unsettled)!
        await which.press(aside.row.first { $0.known == .late }!, on: aside)
        host.approval = (502, false)
        host.other = Fixture.object(.free, target: aside.start)
        host.draft = message("d-3", "I'm running 20 min late for Budget round.")
        await which.sendOption(aside)
        precondition(which.optionDraft?.draft.id == "d-3" && which.optionDraft?.act == .late)
        (host.approval, host.other, host.draft, host.overlap) = ((200, true), nil, nil, nil)
    }

    static func invite(_ id: String = "e1", _ changes: (inout AttentionInvitation) -> Void = { _ in }) -> AttentionInvitation {
        var item = AttentionInvitation(
            id: id, kind: "new", title: "Supplier review", start: Fixture.target + 7200, end: Fixture.target + 9000,
            who: "Ada Example", placeLine: "Room Linde",
            day: .init(kind: "overlaps", title: "Roadmap sync", start: Fixture.target + 7200, end: Fixture.target + 9000))
        changes(&item)
        return item
    }

    @MainActor
    static func invited(_ items: [AttentionInvitation], shows: String = "one") async -> CountdownModel {
        let shown = model(nil, at: -4)
        host.look = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue", accessories: [])
        host.invitation = AttentionInvitations(id: "c1", shows: shows, invitations: items, overlaps: 1)
        await shown.refresh()
        shown.tick()
        return shown
    }

    /// Waits for what a task that a tick or a click started does in the end. It leaves the main actor on its way, so how
    /// long that takes is up to the machine: never a number of turns, and no limit of its own. The test that runs this
    /// probe has one, and shows what was waited for.
    @MainActor
    static func until(_ what: String, line: UInt = #line, _ done: () -> Bool) async {
        let began = ContinuousClock.now
        var said = false
        while !done() {
            if !said, ContinuousClock.now - began > .seconds(5) {
                said = true
                FileHandle.standardError.write(Data("line \(line) waits: \(what)\n".utf8))
            }
            try? await Task.sleep(for: .milliseconds(2))
        }
    }

    /// No task was started: one begins on the main actor, in its turn, and asks for the connection before it leaves it.
    @MainActor
    static func nothingStarted(_ what: String, line: UInt = #line, _ click: () -> Void) async {
        let before = host.connections
        click()
        for _ in 0..<5 { await Task.yield() }
        precondition(host.connections == before && host.acts.isEmpty, what, line: line)
    }

    /// Invitations: silent, one at a time, an Undo of five seconds, and never beside a countdown or before an audience.
    @MainActor
    static func invites() async {
        let card = await invited([invite()])
        precondition(card.windowShown && card.form == .grown && card.presentation == nil, "no sound and no colour: there is no countdown")
        precondition(card.invited!.invitations[0].dayLine { _ in "13:00" } == "Overlaps Roadmap sync, 13:00 to 13:00.")
        card.answer(.accept, card.invitation!)
        time.at(-4 + 4.0 / 60)
        await nothingStarted("not before five seconds") { card.tick() }
        precondition(card.pendingAnswer != nil)
        card.undoAnswer()
        time.at(-3.8)
        await nothingStarted("undone") { card.tick() }
        precondition(card.pendingAnswer == nil)
        card.answer(.tentative, card.invitation!)
        time.at(-3.7)
        var reads = host.reads
        card.tick()
        // An answer that leaves no card reads once more: that belongs to this model, not to the next one's checks.
        await until("maybe is answered, and hz read again") { card.answered != nil && host.reads == reads + 1 }
        precondition(host.acts.count == 1 && host.acts[0]["act"] as? String == "tentative" && host.acts[0]["id"] as? String == "e1")
        precondition(card.answered?.words == "Your calendar says maybe: Supplier review." && card.invited == nil, "\(card.answered?.words ?? "nothing")")

        let refused = await invited([invite()])
        host.refuses = true
        refused.answer(.decline, refused.invitation!)
        precondition(refused.declining != nil && host.acts.isEmpty, "first what it sends")
        refused.answer(.decline, refused.invitation!)
        await until("the refusal is said") { refused.answered != nil }
        precondition(host.acts.last?["confirmed"] as? Bool == true && refused.answered?.words == "Not done: the calendar refused.")
        precondition(refused.invited != nil && refused.declining?.id == "e1", "still open, its preview too")
        host.refuses = false

        // The preview stays with the invitation it was opened for, whatever hz puts first.
        let several = [invite("e1"), invite("e2") { $0.title = "Budget round" }, invite("e3")]
        let turned = await invited(several, shows: "several")
        turned.answer(.decline, turned.invitation!)
        host.invitation = AttentionInvitations(id: "c1", shows: "several", invitations: [several[1], several[0], several[2]], overlaps: 1)
        await turned.refresh()
        precondition(turned.invitation!.id == "e1" && turned.declining?.id == "e1" && host.acts.isEmpty, "still the one that was pressed")
        reads = host.reads
        turned.answer(.decline, turned.invitation!)
        await until("the decline is answered, and hz read again") { turned.answered != nil && host.reads == reads + 1 }
        precondition(host.acts.map { $0["id"] as? String } == ["e1"] && host.acts[0]["start"] as? Int == several[0].start)
        // Gone, moved or cancelled meanwhile: nothing is sent, and the card says so, also when no other one is left.
        for left in [[several[1]], [invite("e1") { $0.was = $0.start }], []] as [[AttentionInvitation]] {
            let changed = await invited(several, shows: "several")
            changed.answer(.decline, changed.invitation!)
            var after = left
            if after.first?.was != nil {
                after = [AttentionInvitation(id: "e1", kind: "changed", title: "Supplier review", start: several[0].start + 900,
                                             end: several[0].end + 900, day: several[0].day)]
            }
            host.invitation = after.isEmpty ? nil : AttentionInvitations(id: "c2", shows: "one", invitations: after)
            await changed.refresh()
            precondition(changed.declining == nil && changed.windowShown && changed.answered?.words == CountdownModel.changed)
            await nothingStarted("nothing was sent") {
                if let next = changed.invitation { changed.answer(.decline, several[0]); precondition(changed.declining == nil, next.id) }
            }
            time.at(-4 + 5.0 / 60)
            changed.tick()
            precondition(changed.windowShown != after.isEmpty, "said for a moment")
        }

        let alone = await invited([invite()])
        time.at(-4 + 31.0 / 60)
        reads = host.reads
        alone.tick()
        await until("put away, and hz read again") { host.acts.count == 1 && host.reads == reads + 1 }
        precondition(host.acts.map { $0["act"] as? String } == ["later"] && alone.invited == nil, "folded after half a minute")

        let busy = await invited([invite()])
        host.mirrored = true
        busy.tick()
        precondition(busy.invited == nil && !busy.windowShown, "before an audience it waits")
        host.mirrored = false
        busy.tick()
        // A call of any app, also one no calendar knows: asked before the card shows, and only while one waits.
        host.inCall = true
        busy.tick()
        precondition(busy.invited == nil && !busy.windowShown, "in a call too")
        let called = await invited([invite()])
        precondition(called.invited == nil && !called.windowShown, "not even for a moment")
        host.inCall = false
        called.tick()
        precondition(called.invited != nil, "after the call")
        host.invitation = nil
        await called.refresh()
        let asked = host.callChecks
        called.tick()
        precondition(host.callChecks == asked, "nothing to show, nothing asked")
        busy.tick()
        host.object = Fixture.object(.free)
        await busy.refresh()
        precondition(busy.invited == nil && busy.windowShown, "the countdown wins")
        host.object = nil
        let morning = await invited([invite(), invite("e2"), invite("e3")], shows: "morning")
        precondition(morning.invited!.heading == "Open for today and tomorrow: 3, 1 with an overlap")
        host.invitation = nil
    }

    /// Two meetings at one time: both are named with their own acts, hz is told which one, and nothing goes out unseen.
    @MainActor
    static func whichOne() async {
        for (name, answer) in overlaps {
            for option in answer.overlap!.options { precondition(option.row == option.choices, "\(name): an unknown word or act") }
        }
        let which = await asked("asked")
        let options = which.question!.options
        precondition(options.map(\.title) == ["Roadmap sync", "Budget round"] && options[0].why == "organise")
        precondition(options.flatMap(\.row).filter(\.primary).count == 1 && options.allSatisfy { $0.joinURL != nil })
        host.coming = AttentionRunning(title: "Roadmap sync", start: options[0].start, end: options[0].end)
        let early = await asked("asked")
        early.close()
        host.object = nil
        await early.refresh()
        precondition(early.menuBarText == "2 meetings · 4 min", early.menuBarText ?? "nothing")
        host.coming = nil
        await which.press(options[1].row.first { $0.known == .join }!, on: options[1])
        precondition(host.openedURLs.last == options[1].joinURL && host.acts.last?["id"] as? String == options[1].id)
        await which.press(options[0].row.first { $0.known == .choose }!, on: options[0])
        precondition(host.acts.last?["act"] as? String == "choose" && host.acts.last?["about"] as? Int == options[0].start && host.acts.last?["id"] as? String == options[0].id)
        let running = await asked("asked-in-a-meeting")
        precondition(running.parts == [.question, .either] && running.object!.either!.first?.known == .ended)
        let inside = await asked("chosen-in-a-meeting")
        precondition(inside.parts == [.row, .question] && inside.endedBelow?.known == .ended)
        for name in ["in-meeting-next-after", "in-meeting-next-in-15-minutes", "in-meeting-next-overlaps"] {
            precondition(model(situations[name], at: -2).endedBelow != nil, "\(name): ending is in sight")
        }
        precondition(running.question != nil && running.object!.either!.contains { $0.known == .extend })
        let chosen = await asked("chosen")
        let aside = chosen.question!.options.first(where: \.unsettled)!
        precondition(CountdownForm.name(options[0].row.first { $0.known == .join }!, options[0].title) == "Join Roadmap sync")
        // What about the rest never takes the place of the way to the one I go to: the panel grows by the question.
        for minute in [-4.0, -1, 0, 1] {
            time.at(minute)
            chosen.tick()
            precondition(chosen.parts == [.row, .question], "\(minute): \(chosen.parts)")
            let row = chosen.object!.row.filter { !$0.more }.compactMap(\.known)
            precondition(row.contains(.join) && row.contains(.onmyway) && chosen.windowShown, "\(minute): \(row)")
        }
        time.at(-4)
        host.draft = AttentionDraft(id: "d-9", to: "organiser", text: "I'm running 30 min late for Budget round.", effect: .message)
        host.other = Fixture.object(.free, target: aside.start + 1800)
        let mine = chosen.object!
        await chosen.press(aside.row.first { $0.known == .late }!, on: aside)
        precondition(chosen.object?.id == mine.id && chosen.object?.target == mine.target, "my countdown stays while I look at a message")
        host.other = nil
        precondition(chosen.optionDraft?.id == aside.id && host.approved.isEmpty, "shown, not sent")
        precondition(host.acts.last?["minutes"] as? Int == aside.late)
        await chosen.sendOption(aside)
        precondition(host.approved == ["d-9"] && host.acts.last?["id"] as? String == aside.id && chosen.optionDraft == nil)
        let said = await asked("all-said")
        precondition(said.question == nil && said.object!.either == nil, "asked once")
        host.overlap = nil
    }

    /// The panel draws hz's row and nothing else: its order, one filled button, never wider than the words need, and
    /// each act sent is the one hz offered.
    @MainActor
    static func rows() async {
        precondition(situations.count >= 20)
        for (name, object) in situations {
            let served = object.choices!
            precondition(object.row == served, "\(name): a word or act this app does not know")
            precondition(object.row.filter(\.primary).count == 1, name)
            for choice in served where CountdownForm.symbol(choice.word) != nil {
                let symbol = CountdownForm.symbol(choice.word)!
                precondition(NSImage(systemSymbolName: symbol, accessibilityDescription: nil) != nil, "\(symbol) is an SF Symbol")
            }
            let width = CountdownForm.top.width(row: object.row)!
            precondition(width >= 400 && width <= 470, "\(name): the row needs \(width) points")
        }
        let room = model(situations["in-meeting-next-overlaps"], at: -4)
        await room.press(room.object!.choice(.onmyway)!)
        precondition(host.acts.map { $0["act"] as? String } == ["onmyway"] && host.acts[0]["accept"] == nil, "one click")
        precondition(room.choice == nil && room.draft == nil, "no question, no message")
        let asked = model(situations["unanswered"], at: -4)
        await asked.press(asked.object!.choice(.join)!)
        precondition(host.acts.last?["act"] as? String == "join" && host.acts.last?["accept"] as? Bool == true)
        precondition(host.openedURLs.count == 1, "the link opens at once")
        let more = model(situations["free-link"], at: -4)
        more.toggleMore()
        precondition(more.choice == .more && host.acts.isEmpty)
        await more.press(more.object!.choice(.skip)!)
        precondition(more.choice == .hide && host.acts.isEmpty, "Hide asks for how long")
        let note = model(situations["own-block"], at: -4)
        await note.press(note.object!.choice(.join)!)
        precondition(host.acts.isEmpty && host.openedURLs.isEmpty, "a note is no button")
        // A newer hz: an act and a word this app has no text for are left out, the rest stays.
        var newer = situations["free-link"]!
        newer.choices!.insert(try! JSONDecoder().decode(AttentionChoice.self, from: Data(#"{"act":"beam","word":"beam"}"#.utf8)), at: 0)
        precondition(newer.row == situations["free-link"]!.row)
    }

    /// How loud each answer is: accepted goes to the middle, maybe stays at the top, unanswered small and silent.
    @MainActor
    static func answers() {
        let steps: [Double] = [-10, -5, -2, -1, 0, 1, 4]
        func forms(_ name: String) -> [CountdownForm] { steps.map { model(situations[name], at: $0).form! } }
        func sounds(_ name: String) -> [AttentionMacSound] { steps.map { model(situations[name], at: $0).presentation!.macSound } }
        precondition(forms("free-link") == [.pill, .grown, .top, .centre, .centre, .centre, .centre])
        precondition(forms("maybe") == [.pill, .grown, .top, .top, .top, .top, .top], "maybe: never the middle")
        precondition(sounds("maybe") == [.silent, .silent, .silent, .silent, .chime, .silent, .silent], "one soft step")
        precondition(steps.allSatisfy { model(situations["maybe"], at: $0).presentation!.colour != .red })
        precondition(forms("unanswered") == Array(repeating: .grown, count: 7))
        precondition(sounds("unanswered") == Array(repeating: .silent, count: 7))
        precondition(steps.allSatisfy { model(situations["unanswered"], at: $0).figure!.height == 22 })
        let asked = model(situations["unanswered"], at: -4).presentation!
        precondition(asked.headline == "Not answered yet." && asked.detail.hasSuffix("Ada Example asks"), asked.detail)
    }

    /// A meeting that ends ten minutes before the next: at its end the clock runs to that start, nothing says late.
    @MainActor
    static func gap() {
        let object = situations["in-meeting-next-in-15-minutes"]!
        let gap = model(object, at: 2)
        precondition(gap.object?.mode == .free && gap.presentation?.countdown == "13:00" && gap.form == .pill)
        for minutes in stride(from: 0.1, to: 14.9, by: 0.5) {
            let shown = model(object, at: minutes).presentation!
            precondition(shown.stage < 5 && shown.colour != .red && !shown.line.contains("late"), "\(minutes): \(shown.line)")
        }
        precondition(model(object, at: 0).presentation?.line == "Time is up. Supplier review in 15 minutes.")
    }

    /// A meeting somewhere, with somebody waiting: "On my way" before it, in the row with Join, Running late and
    /// Decline.
    static func street(_ can: [String] = ["join", "onmyway", "late", "decline", "mute", "skip"]) -> AttentionObject {
        var object = Fixture.object(.free, can: can)
        object.next = .init(title: "Team sync", place: "1 Example Street, Exampleton", placeLine: "1 Example Street",
                            join: "https://meet.example.com/team", address: "1 Example Street, Exampleton")
        return object
    }

    @MainActor
    static func onMyWay() async {
        precondition(CountdownTravel.line(14) == "14 min by car" && CountdownTravel.line(65) == "1 h 05 by car")
        precondition(CountdownTravel.directions(to: "1 Example Street, Exampleton")?.absoluteString
            == "https://maps.apple.com/?daddr=1%20Example%20Street,%20Exampleton&dirflg=d")

        // Nobody to tell: one click goes, the countdown stops pressing, Join stays, the time by car is looked up.
        let alone = model(street(), at: -2)
        host.travelMinutes = 14
        precondition(alone.presentation!.macSound != .silent, "before: it rings")
        await alone.onMyWay()
        precondition(host.acts.map { $0["act"] as? String } == ["onmyway"] && alone.choice == nil)
        precondition(alone.object?.mode == .going && alone.object?.allows(.join) == true && alone.object?.allows(.onmyway) == false)
        precondition(alone.presentation!.macSound == .silent && alone.presentation!.colour == .none, "nothing nags")
        precondition(alone.form == .pill, "on the way: small until a minute before")
        precondition(host.travelAsked == ["1 Example Street, Exampleton"] && alone.travelMinutes == 14)
        await alone.refresh()
        precondition(host.travelAsked.count == 1, "looked up once per countdown")
        alone.openDirections()
        precondition(host.openedURLs == [CountdownTravel.directions(to: "1 Example Street, Exampleton")!])

        // No location access or nothing found: no time, the rest the same.
        let unknown = model(street(), at: -2)
        await unknown.onMyWay()
        precondition(unknown.object?.mode == .going && unknown.travelMinutes == nil)

        // The organiser is told: hz's draft first, nothing changes until Send.
        let told = model(street(), at: -2)
        host.tellsOnMyWay = true
        host.travelMinutes = 9
        host.draft = AttentionDraft(id: "d-0a0b0c0d0e0f", to: "Alex Example (organiser)", subject: "On my way: Team sync",
                                    text: "I'm on my way to Team sync.", effect: .message)
        await told.onMyWay()
        precondition(told.choice == .onmyway && told.draft?.id == "d-0a0b0c0d0e0f" && told.object?.mode == .free)
        precondition(host.travelAsked.isEmpty, "not on the way yet")
        await told.send()
        precondition(host.approved == ["d-0a0b0c0d0e0f"] && told.choice == nil)
        precondition(told.object?.mode == .going && told.travelMinutes == 9)
        host.draft = nil

        // Never a cut button: the panel is as wide as its row.
        let row = street().row
        precondition(CountdownForm.grown.width(row: row)! > CountdownForm.grown.width!, "the row widens the grown panel")
        precondition(CountdownForm.grown.width(row: Host.going(street()).row) == 330, "on the way: the row is Join alone")

        // Not offered (a video call only): no button, nothing to look up.
        let video = model(Fixture.object(.free), at: -2)
        precondition(video.object?.allows(.onmyway) == false && video.object?.next?.address == nil)
    }

    /// The notice draws where the next meeting is on a line of its own, cut at the panel's width: a very long place
    /// neither wraps nor widens it. The snapshots show it (`11-top-place`).
    @MainActor
    static func placeLine() {
        let rooms = "Lisbon-5-5.10 Room-X (7) [ZOOM Room], Porto-2-2.04 Room-Y (9) [ZOOM Room]"
        /// The notice's size and its pixels, for the next meeting at `place` (no link: no "Video call" fallback).
        func drawn(_ place: String?, _ line: String?) -> (CGSize, Data) {
            var object = Fixture.object(.meetFollow)
            object.next = .init(title: "Supplier review", place: place, placeLine: line)
            let (window, host) = window(CountdownView(model: model(object, at: -2), still: 0), appearance: .aqua)
            defer { window.close() }
            let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds)!
            host.cacheDisplay(in: host.bounds, to: rep)
            return (host.fittingSize, Data(bytes: rep.bitmapData!, count: rep.bytesPerRow * rep.pixelsHigh))
        }
        var object = Fixture.object(.meetFollow)
        object.next = .init(title: "Supplier review", place: rooms, placeLine: "Porto-2-2.04 Room-Y +1")
        let shown = model(object, at: -2).presentation
        precondition(shown?.place == "Porto-2-2.04 Room-Y +1" && shown?.placeFull == rooms)
        let bare = drawn(nil, nil)
        let placed = drawn(rooms, "Porto-2-2.04 Room-Y +1")
        precondition(placed.0 == bare.0 && placed.1 != bare.1, "the notice draws no place line")
        let long = String(repeating: "Hall with a very long name ", count: 4) + "…"
        let cut = drawn(String(repeating: "Hall with a very long name ", count: 8), long)
        precondition(cut.0 == placed.0, "a long place wrapped or widened the notice: \(placed.0) \(cut.0)")
    }

    /// One click on x, in a window that is never key and sits far off every screen, opens the two choices.
    @MainActor
    static func firstClick() async {
        let pill = model(Fixture.object(.free), at: -10)
        let (window, host) = window(CountdownView(model: pill, still: 0), appearance: .aqua)
        precondition(host.acceptsFirstMouse(for: nil))
        // SwiftUI delivers clicks only to an ordered window.
        window.setFrameOrigin(NSPoint(x: -4000, y: -4000))
        window.orderFrontRegardless()
        settle(0.3)
        precondition(!window.isKeyWindow && NSScreen.screens.allSatisfy { !$0.frame.intersects(window.frame) })
        // x is the last control: 6 outer + 5 inner padding + half its 30 points from the right edge.
        let point = NSPoint(x: host.bounds.width - 26, y: host.bounds.height / 2)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            window.sendEvent(NSEvent.mouseEvent(with: type, location: point, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                                windowNumber: window.windowNumber, context: nil, eventNumber: 0,
                                                clickCount: 1, pressure: 1)!)
        }
        settle(0.2)
        precondition(pill.choice == .hide, "first click on x did not open its choices")
        window.close()
    }

    static func object(_ name: String) -> AttentionObject { situations[name]! }

    /// The real view's pixels at one animation instant.
    @MainActor
    static func pixels(_ model: CountdownModel, _ instant: TimeInterval) -> Data {
        let (window, host) = window(CountdownView(model: model, still: instant, reducesMotion: false), appearance: .aqua)
        defer { window.close() }
        let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds)!
        host.cacheDisplay(in: host.bounds, to: rep)
        return Data(bytes: rep.bitmapData!, count: rep.bytesPerRow * rep.pixelsHigh)
    }

    @MainActor
    static func snapshots(_ output: URL) async throws {
        try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
        @discardableResult
        func write(_ name: String, _ model: CountdownModel, appearance: NSAppearance.Name = .aqua, reduced: Bool = false) throws -> CGSize {
            // 1.7 s is inside the wink.
            let (window, host) = window(CountdownView(model: model, still: 1.7, reducesMotion: reduced), appearance: appearance)
            let size = host.bounds.size
            let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size.width) * 2, pixelsHigh: Int(size.height) * 2,
                                       bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                       colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            rep.size = size
            host.cacheDisplay(in: host.bounds, to: rep)
            try rep.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent(name + ".png"))
            print("SNAPSHOT \(name).png \(Int(size.width))x\(Int(size.height))")
            window.close()
            return size
        }
        for (name, object) in situations.sorted(by: { $0.key < $1.key }) {
            let shown = model(object, at: name == "next-has-started" ? 3 : name == "between-two-meetings" ? 1 : -2)
            shown.art = CountdownArt(script: artwork ?? "")
            host.look = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                      accessories: [])
            await shown.refresh()
            if shown.form == .pill { shown.toggleOpen() }
            try write("mac-" + name, shown)
            try write("mac-\(name)-dark", shown, appearance: .darkAqua)
            if ["free-room-and-link", "in-meeting-next-after", "unanswered", "on-my-way-address"].contains(name) {
                shown.toggleMore()
                try write("mac-\(name)-more", shown)
            }
        }
        for name in overlaps.keys.sorted() {
            let shown = await asked(name)
            shown.art = CountdownArt(script: artwork ?? "")
            try write("mac-overlap-" + name, shown)
            try write("mac-overlap-\(name)-dark", shown, appearance: .darkAqua)
            if name == "chosen" {
                host.draft = AttentionDraft(id: "d-9", to: "organiser", text: "I'm running 30 min late for Budget round. Please start without me.", effect: .message)
                let aside = shown.question!.options.first(where: \.unsettled)!
                await shown.press(aside.row.first { $0.known == .late }!, on: aside)
                try write("mac-overlap-late-preview", shown)
            }
        }
        for (name, answer) in [("asked", true), ("chosen-in-a-meeting", true), ("asked", false)] {
            let shown = await asked(name)
            shown.art = CountdownArt(script: artwork ?? "")
            if answer { host.mirrored = true; shown.tick() } else {
                var object = overlaps[name]!.object!
                object.next?.private = true
                host.object = object
                for index in host.overlap!.options.indices where index == 0 { host.overlap!.options[index].private = true }
                await shown.refresh()
            }
            try write(answer ? "mac-shared-\(name)" : "mac-private-\(name)", shown)
            if answer { shown.reveal(); try write("mac-shared-\(name)-shown", shown) }
        }
        host.mirrored = false
        host.overlap = nil
        host.draft = AttentionDraft(id: "d-8", to: "Ada Example (organiser)", text: "I'm running 5 min late for Supplier review.", effect: .message)
        let veiled = model(situations["free-link"], at: -4)
        veiled.art = CountdownArt(script: artwork ?? "")
        await veiled.refresh()
        host.mirrored = true
        veiled.tick()
        await veiled.preview(.late)
        try write("mac-shared-late", veiled)
        veiled.reveal()
        try write("mac-shared-late-shown", veiled)
        host.mirrored = false
        host.draft = nil
        for (name, items, act) in [("invite", [invite()], AttentionAct?.none), ("invite-undo", [invite()], .accept), ("invite-decline", [invite()], .decline),
                                   ("invite-moved", [invite { $0.was = Fixture.target + 3600; $0.repeats = true }, invite("e2"), invite("e3")], nil)] {
            let shown = await invited(items, shows: items.count > 1 ? "several" : "one")
            shown.art = CountdownArt(script: artwork ?? "")
            if let act { shown.answer(act, shown.invitation!) }
            precondition(shown.look?.name == "Helmi" && (artwork == nil || shown.head != nil), "\(name): the Heinzel is there")
            try write("mac-\(name)", shown)
        }
        try write("mac-invite-dark", await invited([invite()]), appearance: .darkAqua)
        host.invitation = nil
        let menu = model(situations["in-meeting-next-after"], at: -4)
        menu.art = CountdownArt(script: artwork ?? "")
        host.look = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                  accessories: [])
        await menu.refresh()
        menu.toggleMore()
        try write("mac-hide-titles-menu", menu)
        menu.toggleTitles()
        try write("mac-hide-titles-on", menu)
        for name in ["free-room-and-link", "in-meeting-next-after", "maybe", "unanswered"] {
            let shown = model(situations[name], at: -1)
            shown.art = CountdownArt(script: artwork ?? "")
            host.look = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                      accessories: [])
            await shown.refresh()
            precondition(shown.look?.name == "Helmi" && shown.figure != nil, name)
            try write("mac-\(name)-last-minute", shown)
            // The owner's moment: in the middle, full figure, 180 points, and he moves between two instants.
            let loud = object(name).loudness == .full
            precondition((shown.form == .centre && shown.figure == CountdownFigure(view: .full, height: 180, pose: .waiting)) == loud, name)
            if artwork != nil {
                precondition((pixels(shown, 1.7) != pixels(shown, 1.95)) == loud, "\(name): moves only in the middle")
            }
        }
        try write("1-pill", model(Fixture.object(.free), at: -10))
        try write("2-grown", model(Fixture.object(.free), at: -5))
        try write("3-top", model(Fixture.object(.meetFollow), at: -2))
        try write("4-centre", model(Fixture.object(.free), at: -1))
        try write("4-centre-dark-reduced-motion", model(Fixture.object(.free), at: 0), appearance: .darkAqua, reduced: true)
        try write("5-done", model(Fixture.object(.free, done: .init(kind: .joined, at: Fixture.target)), at: 0))
        let hide = model(Fixture.object(.free), at: -10)
        hide.close()
        try write("6-hide-choices", hide)
        host.draft = AttentionDraft(id: "d-1", to: "organiser",
                                    text: "I'm running 5 min late for Supplier review. (Alex, via hz)", effect: .message)
        let late = model(Fixture.object(.free), at: -2)
        await late.preview(.late)
        await late.pick(5)
        try write("7-late-preview", late)
        let solo = model(Fixture.object(.meetNone, muted: true), at: -2)
        await solo.preview(.extend)
        try write("8-extend-muted-dark", solo, appearance: .darkAqua)
        let waiting = model(Fixture.object(.meetFollow), at: -2)
        host.needs = .noKey
        await waiting.refresh()
        try write("9-setup-getting-ready", waiting)
        try write("10-late-for-next-centre", model(Fixture.object(.meetFollow), at: 1))
        var placed = Fixture.object(.meetFollow)
        placed.next = .init(title: "Supplier review", place: "Lisbon-5-5.10 Room-X (7) [ZOOM Room], Porto-2-2.04 Room-Y (9) [ZOOM Room]",
                            placeLine: "Porto-2-2.04 Room-Y +1")
        try write("11-top-place", model(placed, at: -2))

        // The Join mark: a meeting with a link (Join, and before Join opens) and one without.
        func team(join: String?, can: [String]) -> AttentionObject {
            var object = Fixture.object(.free, can: can)
            object.next = .init(title: "Team sync", place: "1 Example Street", join: join)
            return object
        }
        try write("12-join-video", model(team(join: "https://meet.example.com/team", can: ["join", "late", "decline", "mute", "skip"]), at: -5))
        try write("12-no-video-link", model(team(join: nil, can: ["late", "decline", "mute", "skip"]), at: -5))
        // On my way: before the click, in the row with Join, Running late and Decline; after it, on the way
        // with the time by car beside the address.
        try write("21-on-my-way-before", model(street(), at: -5))
        var unlinked = street(["onmyway", "late", "decline", "mute", "skip"])
        unlinked.next = .init(title: "Team sync", place: "1 Example Street, Exampleton", placeLine: "1 Example Street",
                              address: "1 Example Street, Exampleton")
        try write("23-no-link-on-my-way", model(unlinked, at: -5))
        try write("21-on-my-way-before-top", model(street(), at: -2))
        let asking = model(street(), at: -5)
        host.tellsOnMyWay = true
        host.draft = AttentionDraft(id: "d-0a0b0c0d0e0f", to: "Alex Example (organiser)", subject: "On my way: Team sync",
                                    text: "I'm on my way to Team sync.", effect: .message)
        await asking.onMyWay()
        try write("21-on-my-way-preview", asking)
        host.tellsOnMyWay = false
        host.draft = nil
        let onTheWay = model(street(), at: -5)
        host.travelMinutes = 14
        await onTheWay.onMyWay()
        try write("22-on-my-way-going-pill", onTheWay)
        onTheWay.toggleOpen()
        try write("22-on-my-way-going-open", onTheWay)
        host.travelMinutes = nil

        // The person's own Heinzel: teal hat, blue shirt, a scarf; the drawing needs the generated script.
        let styled = CountdownLook(name: "Helmi", age: "grown", build: "regular", beard: nil, hat: "teal", shirt: "blue",
                                   accessories: ["scarf"])
        let art = CountdownArt(script: artwork ?? "")
        func dressed(_ object: AttentionObject, at minutes: Double, look: CountdownLook? = styled, art: CountdownArt = art,
                     needs: CountdownSetup? = nil) async -> CountdownModel {
            let made = model(object, at: minutes)
            made.art = art
            host.look = look
            host.needs = needs
            await made.refresh()
            return made
        }
        try write("11-styled-grown", await dressed(Fixture.object(.free), at: -5))
        try write("12-styled-top", await dressed(Fixture.object(.free), at: -2))
        let centre = try write("13-styled-centre-free", await dressed(Fixture.object(.free), at: -1))
        try write("14-styled-centre-follow", await dressed(Fixture.object(.meetFollow), at: -1))
        try write("15-styled-centre-late-dark-reduced", await dressed(Fixture.object(.meetFollow), at: 1),
                  appearance: .darkAqua, reduced: true)
        try write("16-styled-top-meet-none", await dressed(Fixture.object(.meetNone), at: -1))
        try write("17-centre-no-key", await dressed(Fixture.object(.free), at: -1, needs: .noKey))
        let hiding = await dressed(Fixture.object(.free), at: -1)
        hiding.close()
        try write("18-centre-hide-choices", hiding)
        try write("19-centre-default-look", await dressed(Fixture.object(.free), at: -1, look: nil))
        try write("20-centre-fallback-head", await dressed(Fixture.object(.free), at: -1, art: CountdownArt(script: "")))
        precondition(centre.width == 412 && centre.height <= 392, "the centre card is 400 wide and at most 380 high: \(centre)")
    }
}
#endif
