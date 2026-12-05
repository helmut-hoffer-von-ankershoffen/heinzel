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

/// Answers as hz would, from memory.
final class Host: @unchecked Sendable {
    var object: AttentionObject?
    var acts: [[String: Any]] = []
    var draft: AttentionDraft?
    /// How `approve` is answered: the status, and what it says was sent.
    var approval: (status: Int, sent: Bool?) = (200, true)

    var approved: [String] { acts.filter { $0["act"] as? String == "approve" }.compactMap { $0["draft"] as? String } }

    func answer(_ request: URLRequest) throws -> (Data, URLResponse) {
        if let body = request.httpBody {
            let act = try JSONSerialization.jsonObject(with: body) as! [String: Any]
            precondition(request.value(forHTTPHeaderField: "Heinzel-Signature") != nil, "unsigned act")
            acts.append(act)
            if let object, act["act"] as? String == "mute" || act["act"] as? String == "skip" {
                let on = act["on"] as! Bool, mute = act["act"] as? String == "mute"
                self.object = Fixture.object(object.mode, target: object.target, muted: mute ? on : object.muted,
                                             skip: mute ? object.skip : on, can: object.can)
            }
        }
        let act = request.httpBody == nil ? "" : acts.last?["act"] as? String ?? ""
        let approving = act == "approve"
        let status = approving ? approval.status : 200
        let asks = ["late", "decline", "extend"].contains(act) || (approving && status != 200)
        let data = try JSONEncoder().encode(AttentionResponse(
            v: 1, object: object, draft: asks ? draft : nil, sent: approving ? approval.sent : nil,
            error: status == 502 ? "Not done: invented refusal." : nil))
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
    static func model(_ object: AttentionObject, at minutes: Double) -> CountdownModel {
        host.object = object
        host.acts = []
        host.approval = (200, true)
        time.at(minutes)
        let client = AttentionClient(origin: URL(string: "https://hz.example.com")!) { try host.answer($0) }!
        let wiring = CountdownWiring(
            connection: { CountdownConnection(client: client, token: "fixture", workspaceID: "fixture") },
            signer: { DeviceActionSigner(device: "fixture", signing: .init()) },
            open: { _ in })
        let model = CountdownModel(wiring: wiring) { time.now }
        model.apply(object)
        return model
    }

    @MainActor
    static func main() async throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        forms()
        places()
        motion()
        sounds()
        try await acts()
        await firstClick()
        let window = CountdownWindow()
        precondition(!window.canBecomeKey && !window.canBecomeMain && window.styleMask.contains(.nonactivatingPanel))
        if CommandLine.arguments.count > 1 { try await snapshots(URL(fileURLWithPath: CommandLine.arguments[1])) }
        print("countdown panel probe passed")
    }

    @MainActor
    static func forms() {
        let steps: [Double] = [-10, -5, -2, -1, 0, 1, 2, 5]
        let free = steps.map { model(Fixture.object(.free), at: $0).form! }
        precondition(free == [.pill, .grown, .top, .centre, .centre, .centre, .centre, .done], "\(free)")
        for mode in [AttentionMode.meetNone, .meetFollow] {
            let forms = steps.map { model(Fixture.object(mode), at: $0).form! }
            precondition(forms == [.pill, .grown, .top, .top, .top, .top, .top, .top], "\(forms)")
        }
        precondition(model(Fixture.object(.going), at: -5).form == .pill)
        // An invitation not yet answered never grows by itself and never rings; opened, it offers its choices.
        var invited = Fixture.object(.free, can: ["decline", "mute", "skip"])
        invited.quiet = true
        precondition(steps.dropLast().allSatisfy { model(invited, at: $0).form == .pill })
        precondition(steps.allSatisfy { model(invited, at: $0).presentation!.macSound == .silent })
        precondition(steps.allSatisfy { model(invited, at: $0).heinzel == 22 }, "and its Heinzel stays small")
        precondition(model(Fixture.object(.free), at: -1).heinzel == 46)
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

        let muted = model(Fixture.object(.free), at: -1)
        await muted.toggleMute()
        precondition(muted.muted && muted.presentation?.macSound == .muted)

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

    @MainActor
    static func snapshots(_ output: URL) async throws {
        try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
        func write(_ name: String, _ model: CountdownModel, appearance: NSAppearance.Name = .aqua, reduced: Bool = false) throws {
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
    }
}
#endif
