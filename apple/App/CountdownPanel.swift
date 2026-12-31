#if os(macOS)
import AppKit
import CoreLocation
import JavaScriptCore
import MapKit
import SwiftUI

// MARK: - What the window is wired to

/// One workspace's countdown route with the credential that reads it.
struct CountdownConnection: Sendable {
    let client: AttentionClient
    let token: String
    let workspaceID: String
}

/// Why this Mac cannot answer from the window, and what to do about it (design D3).
enum CountdownSetup: Equatable, Sendable {
    /// This build has no push keychain group, so it can never hold a key.
    case noBuildKeychain
    /// The paired page registers the key when the workspace opens: for a few seconds it is not there yet.
    case gettingReady
    /// Still no key after those seconds: reloading the workspace asks the page again.
    case noKey
    /// hz answered 401 or 403 to a signed act.
    case keyRefused
    /// No workspace is open to answer through.
    case workspaceClosed

    var line: String {
        switch self {
        case .noBuildKeychain: "This build of Heinzel can't answer from here. Use a TestFlight or App Store build."
        case .gettingReady: "Getting ready to answer…"
        case .noKey: "One more step: reload the workspace so this Mac can answer."
        case .keyRefused: "hz no longer accepts this Mac's key. Reload the workspace to renew it."
        case .workspaceClosed: "Open this workspace in Heinzel to answer."
        }
    }

    /// The one button under the line; nil where there is nothing to open.
    var button: String? {
        switch self {
        case .noBuildKeychain, .gettingReady: nil
        case .noKey, .keyRefused: "Reload workspace"
        case .workspaceClosed: "Open Heinzel"
        }
    }
}

/// Whether this Mac can answer now: with a key, through the workspace's signed-in session, or the one reason it cannot.
enum CountdownAnswers {
    case ready(DeviceActionSigner)
    /// No device key: the open workspace's signed-in web session answers (`attention-web-act`, owner decision of
    /// 2026-12-06), so the window works without a push build or Push to this device.
    case session
    case needs(CountdownSetup)
}

struct CountdownWiring {
    /// The selected workspace, or nil while there is none or the feature is off.
    var connection: @MainActor () async -> CountdownConnection?
    /// The device's action key, the web session, or the reason there is neither; then no act is sent.
    var signer: @MainActor () async -> CountdownAnswers
    /// Sends one act through the workspace page's signed-in session; nil when the page could not ask hz.
    var session: @MainActor (AttentionAction) async -> AttentionActOutcome? = { _ in nil }
    var open: @MainActor (URL) -> Void = { NSWorkspace.shared.open($0) }
    /// Brings the workspace forward at the place that fixes `setup`.
    var openSetup: @MainActor (CountdownSetup) -> Void = { _ in }
    /// The personal Heinzel that speaks the countdown, or nil where hz cannot say. The countdown never waits for it.
    var look: @MainActor (_ speaker: AttentionObject.Speaker?) async -> CountdownLook? = { _ in nil }
    /// Whether others see this screen as macOS can tell: a mirrored display (a projector, AirPlay). macOS has no public
    /// way to know that an app records or shares the screen, so nothing here claims to notice that.
    var mirrored: @MainActor () -> Bool = CountdownAudience.mirrored
    /// Whether a call runs: some app uses the microphone.
    var inCall: @MainActor () -> Bool = CountdownCall.active
    /// Minutes by car from here to an address; nil where it cannot be known. The countdown never waits for it.
    var travel: @MainActor (_ address: String) async -> Int? = { await CountdownTravel.minutes(to: $0) }
}

enum CountdownAudience {
    /// Whether any display in use shows the same picture as another one.
    @MainActor static func mirrored() -> Bool {
        var count: UInt32 = 0
        guard CGGetOnlineDisplayList(0, nil, &count) == .success, count > 1 else { return false }
        var displays = [CGDirectDisplayID](repeating: 0, count: Int(count))
        guard CGGetOnlineDisplayList(count, &displays, &count) == .success else { return false }
        return displays.prefix(Int(count)).contains { CGDisplayIsInMirrorSet($0) != 0 }
    }
}

/// The way to a meeting somewhere: Apple Maps' directions and the time by car from this Mac's location.
enum CountdownTravel {
    /// Apple Maps with driving directions to `address`.
    static func directions(to address: String) -> URL? {
        var parts = URLComponents()
        (parts.scheme, parts.host, parts.path) = ("https", "maps.apple.com", "/")
        parts.queryItems = [URLQueryItem(name: "daddr", value: address), URLQueryItem(name: "dirflg", value: "d")]
        return parts.url
    }

    static let drivingTime = "countdown.drivingTime"

    /// "14 min by car", "1 h 05 by car".
    static func line(_ minutes: Int) -> String {
        minutes < 60 ? "\(minutes) min by car" : "\(minutes / 60) h \(String(format: "%02d", minutes % 60)) by car"
    }

    /// Minutes by car from the current location. Only with location access the person already gave this app; it is
    /// never asked for here. Nil without it, for an address Maps can't find, or when the lookup fails.
    /// Its own switch, off until the person turns it on (a right click on the address): the place is allowed for the
    /// weather, not for sending the addresses of meetings to Apple Maps (ADR 0251).
    @MainActor static func minutes(to address: String) async -> Int? {
        guard UserDefaults.standard.bool(forKey: drivingTime), CLLocationManager.locationServicesEnabled(),
              CLLocationManager().authorizationStatus == .authorizedAlways else { return nil }
        let search = MKLocalSearch.Request()
        search.naturalLanguageQuery = address
        search.resultTypes = .address
        guard let found = try? await MKLocalSearch(request: search).start().mapItems.first else { return nil }
        let request = MKDirections.Request()
        request.source = .forCurrentLocation()
        request.destination = found
        request.transportType = .automobile
        guard let eta = try? await MKDirections(request: request).calculateETA() else { return nil }
        return max(1, Int((eta.expectedTravelTime / 60).rounded(.up)))
    }
}

/// One part of the window under its head.
enum CountdownPart: Hashable { case choice, setup, row, question, either, unnamed }

// MARK: - Form and place

enum CountdownForm: String, CaseIterable {
    /// Small under the menu bar item.
    case pill
    case grown
    case top
    case centre
    /// Joined, ended, declined or missed: one quiet line.
    case done

    /// `opened` is a pill the person opened, by tapping it or one of its choices.
    static func of(_ object: AttentionObject, _ shown: AttentionPresentation, now: Date, opened: Bool) -> Self {
        guard shown.live else { return .done }
        let form: Self
        if object.unanswered && object.mode == .free {
            // Small, but with the question and its answers in sight.
            return .grown
        } else if object.loudness == .silent {
            form = .pill
        } else if object.mode == .going {
            let start = Double(object.nextStart ?? object.target)
            form = now.timeIntervalSince1970 >= start - 60 ? .grown : .pill
        } else if shown.stage == 0 {
            form = .pill
        } else if shown.stage == 1 {
            form = .grown
        } else {
            // One minute before somebody waits, and from then on: in the middle. With nothing after, or before a meeting
            // you said maybe to, at the top.
            form = shown.stage >= 3 && object.mode != .meetNone && object.loudness == .full ? .centre : .top
        }
        return form == .pill && opened ? .grown : form
    }

    /// Fixed width, or nil for as wide as the content.
    var width: CGFloat? {
        switch self {
        case .pill, .done: nil
        case .grown: 330
        case .top, .centre: 400
        }
    }

    /// The width for a panel whose button row is `row`: never narrower than its form, never a cut button.
    func width(row: [AttentionChoice]) -> CGFloat? {
        guard let width else { return nil }
        let shown = row.filter { !$0.more }
        let buttons = shown.filter(\.enabled)
        let icons = CGFloat(shown.count - buttons.count + (row.contains(where: \.more) ? 1 : 0))
        let needed = Self.rowWidth(buttons.compactMap { AttentionWords.text($0.word) },
                                   symbols: buttons.filter { Self.symbol($0.word) != nil }.count)
        return max(width, needed + icons * (Self.iconWidth + 6) + 2 * inset())
    }

    static let iconWidth: CGFloat = 36

    /// Only the acts that move you carry an icon, so five buttons stay calm.
    /// A button's spoken name where several say the same: "Join Roadmap sync", "I’ll go: Roadmap sync".
    static func name(_ choice: AttentionChoice, _ title: String) -> String {
        let text = AttentionWords.text(choice.word) ?? ""
        return choice.known == .join ? "\(text) \(title)" : "\(text): \(title)"
    }

    /// What a message says, without the meeting or the people.
    static func nameless(_ act: AttentionAct) -> String {
        switch act {
        case .decline: "Your calendar answers \"declined\"."
        case .onmyway, .tell: "You are on your way."
        case .late: "You are late."
        default: "You leave early or join late."
        }
    }

    static func symbol(_ word: String) -> String? {
        switch word {
        case "join", "accept_join", "rejoin", "join_still": "video.fill"
        case "onmyway", "accept_onmyway": "figure.walk"
        case "start": "play.fill"
        case "directions": "map"
        case "accept": "checkmark"
        case "break": "cup.and.saucer.fill"
        case "focus": "moon.fill"
        default: nil
        }
    }

    /// The panel's inner padding beside the content.
    func inset() -> CGFloat { self == .centre ? 14 : self == .pill || self == .done ? 5 : 10 }

    /// What a row of buttons with these titles needs: each title at its own width, `symbols` of them with an icon.
    static func rowWidth(_ titles: [String], symbols: Int = 0) -> CGFloat {
        let font = NSFont.systemFont(ofSize: 13.5, weight: .semibold)
        let text = titles.map { ceil(($0 as NSString).size(withAttributes: [.font: font]).width) }.reduce(0, +)
        return text + CGFloat(titles.count) * 16 + CGFloat(symbols) * 18 + CGFloat(max(0, titles.count - 1)) * 6
    }

    static let margin: CGFloat = 8

    /// Screen coordinates, origin bottom left. `anchor` is the middle of the menu bar item, when known.
    func frame(size: CGSize, visible: CGRect, anchor: CGFloat?) -> CGRect {
        let margin = Self.margin
        let x: CGFloat
        var y = visible.maxY - margin - size.height
        switch self {
        case .pill, .grown, .done:
            let wanted = anchor.map { $0 - size.width / 2 } ?? visible.maxX - margin - size.width
            x = min(max(wanted, visible.minX + margin), visible.maxX - margin - size.width)
        case .top:
            x = visible.midX - size.width / 2
        case .centre:
            x = visible.midX - size.width / 2
            y = visible.midY - size.height / 2
        }
        return CGRect(origin: CGPoint(x: x.rounded(), y: y.rounded()), size: size)
    }
}

/// The Heinzel's wink, wiggle and hop at one instant; with reduced motion he holds one winking, tilted pose.
struct CountdownMotion: Equatable {
    var eye: CGFloat = 1
    var degrees: Double = 0
    /// Points the full figure hops up.
    var lift: CGFloat = 0

    init(time: TimeInterval, wink: Bool, wiggle: Bool, bounce: Bool = false, reduced: Bool) {
        if bounce && !reduced { lift = 6 * CGFloat(abs(sin(time * .pi / 0.68))) }
        if wink {
            let phase = time.truncatingRemainder(dividingBy: 2.2) / 2.2
            if reduced || (phase >= 0.72 && phase <= 0.86) { eye = 0.12 }
        }
        if wiggle { degrees = reduced ? -9 : 11 * sin(time * .pi / 0.34) }
    }

    static func size(stage: Int) -> CGFloat { [22, 30, 36, 46, 50, 50][stage] }
}

// MARK: - Model

/// What replaces the one button row: how to hide, the acts behind More, or the preview of one act.
enum CountdownChoice: Equatable { case hide, more, late, extend, decline, onmyway, tell }

@MainActor @Observable
final class CountdownModel {
    /// The object as hz served it last.
    private(set) var served: AttentionObject?
    /// The object as it is now; between two meetings the clock already runs to the next start.
    var object: AttentionObject? { served?.at(now) }
    /// `object` as the window may show it to whoever is looking.
    var face: AttentionObject? { object?.veiled(seen, opened: named) }
    /// "Show": the titles for a minute, or until the next step (15 seconds at least) or another meeting. The person's click is their decision.
    private var shownAt: Date?
    static let showLife: TimeInterval = 60
    static let showLeast: TimeInterval = 15
    var revealed: Bool {
        guard let shownAt else { return false }
        let since = now.timeIntervalSince(shownAt)
        return since < Self.showLeast || (since < Self.showLife && !stepped(since: shownAt))
    }
    /// Who may be looking, after "Show".
    private var seen: AttentionAudience { revealed ? .alone : audience }
    /// Whether a click opened the titles of private meetings: the window itself, "Show" or the preview of a message.
    private var named: Bool {
        if opened || revealed { return true }
        return switch choice {
        case .late, .extend, .decline, .onmyway, .tell: true
        case .hide, .more, nil: false
        }
    }
    /// Before a mirrored display always; else as the person set it, in the settings or for this meeting.
    var audience: AttentionAudience { mirrored || titlesHidden ? .shared : .alone }
    private var mirrored = false
    private var hidesTitles = false
    /// What the person chose for the running meeting; it ends with it.
    private var titlesFor: (hidden: Bool, title: String?, start: Int?, until: Date)?
    var titlesHidden: Bool { titlesFor.flatMap { now < $0.until ? $0.hidden : nil } ?? hidesTitles }
    /// Whether the menu behind More offers the switch: before a mirrored display it would change nothing.
    var offersTitles: Bool { !mirrored && object?.done == nil }
    private(set) var now: Date
    private(set) var choice: CountdownChoice?
    private(set) var minutes = 1
    /// The message hz prepared for the open choice; nothing is sent until `send`.
    private(set) var draft: AttentionDraft?
    private(set) var busy = false
    /// The small line under the row. Gone when the object's revision changes or after `problemLife` seconds.
    private(set) var problem: String?
    /// Why this Mac cannot answer, worked out at each poll and after each refused act; nil: it can.
    private(set) var setup: CountdownSetup?
    private var calendarWorkspace: URL?
    private var calendarSelection = 0
    private var emptyCalendarUnread: AttentionUnread?
    private var calendarStatusOpened = false
    private(set) var opened = false
    private(set) var hiddenAt: Date?
    /// Minutes by car to the next meeting's address, looked up for the object `id`; see `travelMinutes`.
    private(set) var travel: (id: String, minutes: Int?)?
    /// This countdown's sound as set on this Mac; it holds until hz's object says the same or the object changes.
    private(set) var localMute: (id: String, on: Bool)?
    /// Objects put away on this Mac alone, because no key could tell hz.
    private(set) var skippedLocally: Set<String> = []
    /// The person's own Heinzel, as hz's widget snapshot names it; kept when the countdown goes.
    private(set) var look: CountdownLook?
    /// Draws the look; the probe swaps it for one made from the generated script.
    var art: CountdownArt = .shared
    var locked = false
    private(set) var inCall = false

    private let wiring: CountdownWiring
    private let clock: () -> Date
    private var request = 0
    private var problemAt: Date?
    private var keyRefused = false
    private var noKeySince: Date?
    private var lookAt: Date?
    private var lookObject: String?

    /// Seconds the page gets to register the key after the workspace opened, before a reload is offered.
    static let keyGrace: TimeInterval = 6

    static let problemLife: TimeInterval = 8

    /// Seconds before the look is read again while one countdown is shown.
    static let lookLife: TimeInterval = 300

    init(wiring: CountdownWiring, clock: @escaping () -> Date = Date.init) {
        self.wiring = wiring
        self.clock = clock
        now = clock()
        mirrored = wiring.mirrored()
    }

    /// hz serves nothing 15 minutes after a target. One still held a minute later is one hz could not take back:
    /// the Mac slept, or hz can't be reached.
    static let stale: TimeInterval = 16 * 60

    func tick() {
        now = clock()
        mirrored = wiring.mirrored()
        checkCall()
        tickInvitations()
        if let object, now.timeIntervalSince1970 >= Double(object.target) + Self.stale { apply(nil) }
        if hiddenAt != nil && !hiddenUntilNextStep { hiddenAt = nil }
        if let problemAt, now.timeIntervalSince(problemAt) >= Self.problemLife { say(nil) }
        if setup == .gettingReady, let noKeySince, now.timeIntervalSince(noKeySince) >= Self.keyGrace { setup = .noKey }
    }

    private func say(_ words: String?) {
        problem = words
        problemAt = words == nil ? nil : clock()
    }

    var presentation: AttentionPresentation? {
        guard var object = face else { return nil }
        if let localMute, localMute.id == object.id { object = object.with(muted: localMute.on) }
        return AttentionPresentation(object, now: now, macLocked: locked)
    }

    var muted: Bool {
        guard let object else { return false }
        if let localMute, localMute.id == object.id { return localMute.on }
        return object.muted
    }

    /// The sound icon is shown only where it does something: this Mac sounds for the object (before a meeting, not
    /// quiet), or a key is ready and hz can silence the iPhone.
    var showsSound: Bool {
        if served?.choices != nil, object?.choice(.mute) == nil { return false }
        guard let object, presentation?.live == true else { return false }
        return (object.mode == .free && object.loudness == .full) || (setup == nil && object.allows(.mute))
    }

    var form: CountdownForm? {
        if invited != nil || invitedNote != nil || showsCalendarStatus { return .grown }
        guard let object, let presentation else { return nil }
        return .of(object, presentation, now: now, opened: opened || choice != nil)
    }

    /// The Heinzel grows with the stage; for an invitation not yet answered he stays small and still.
    var figure: CountdownFigure? {
        guard let object, let shown = presentation, let form else { return nil }
        return .of(object, shown, form: form)
    }

    private var hiddenUntilNextStep: Bool {
        // Put away at a time still to come: the clock was ahead then, and is right again. The steps come back.
        guard let hiddenAt, object != nil, hiddenAt.timeIntervalSince(now) < 30 else { return false }
        return !stepped(since: hiddenAt)
    }

    private func stepped(since: Date) -> Bool {
        guard let object else { return false }
        return AttentionPresentation.alertOffsets.contains { offset in
            let step = Date(timeIntervalSince1970: TimeInterval(object.target + offset * 60))
            return step > since && step <= now
        }
    }

    /// Live, but put away: the menu bar item counts instead.
    var away: Bool {
        guard let object, presentation?.live == true else { return false }
        return object.skip || skippedLocally.contains(object.id) || hiddenUntilNextStep
    }

    /// Whether the window of a meeting stands, so another window of the app waits. A card of an invitation is not one.
    var meetingShown: Bool { object != nil && !locked && !away }

    var windowShown: Bool { invited != nil || invitedNote != nil || meetingShown || showsCalendarStatus }

    var calendarStatusLine: String? { emptyCalendarUnread?.line(now: now) }

    var showsCalendarStatus: Bool { calendarStatusOpened && !locked && calendarStatusLine != nil }

    func selectCalendarWorkspace(_ origin: URL?) {
        guard origin != calendarWorkspace else { return }
        calendarWorkspace = origin
        calendarSelection += 1
        receiveCalendarStatus(nil)
    }

    func closeCalendarStatus() { calendarStatusOpened = false }

    private func receiveCalendarStatus(_ status: AttentionUnread?) {
        emptyCalendarUnread = status
        if status == nil { closeCalendarStatus() }
    }

    /// Whether a restart of the app would take a countdown away: one is up, or a meeting starts or ends within ten
    /// minutes. This Mac's hz knows that of its own calendar (`on_screen` in `_meeting_hold.py`); this is the calendar of
    /// the workspace in the window, where one that was already answered holds the app too.
    var holdsRestart: Bool {
        if invited != nil || invitedNote != nil || meetingShown || pendingAnswer != nil || answering { return true }
        let now = Int(clock().timeIntervalSince1970), ahead = 10 * 60, after = 15 * 60
        if let goAt = served?.goAt, let start = served?.nextStart, goAt - ahead <= now, now < start { return true }
        let steps = [served?.target, served?.nextStart, served?.runsUntil, coming?.start, running?.end]
        return steps.compactMap { $0 }.contains { ($0 - ahead..<$0 + after).contains(now) }
    }

    // MARK: Invitations

    private(set) var invitations: AttentionInvitations?
    /// The Accept or Maybe that goes out at `at`, until then it can be undone.
    private(set) var pendingAnswer: (invitation: AttentionInvitation, act: AttentionAct, at: Date)?
    /// The invitation whose Decline the person looks at before it goes out. It stays this one, whatever hz puts first.
    private(set) var declining: AttentionInvitation?
    /// What became of the last answer, in words, for a moment.
    private(set) var answered: (words: String, at: Date)?
    private var invitedSince: Date?
    private var answering = false
    static let undoTime: TimeInterval = 5
    /// How long a card nobody touches stays before it folds into the calendar.
    static let invitedLife: TimeInterval = 30
    static let answeredLife: TimeInterval = 4
    static let changed = "That invitation changed or is gone. Nothing was sent."

    /// A countdown always wins; before an audience, on a locked screen or in a call an invitation waits.
    private var mayInvite: Bool { object == nil && !locked && audience == .alone }

    /// The card shown now.
    var invited: AttentionInvitations? {
        guard mayInvite, !inCall, let invitations, !invitations.invitations.isEmpty else { return nil }
        return invitations
    }

    /// The one on the card: the one being answered, else hz's first.
    var invitation: AttentionInvitation? {
        guard let items = invited?.invitations else { return nil }
        guard let held = declining ?? pendingAnswer?.invitation else { return items.first }
        return items.first { $0.id == held.id } ?? held
    }

    /// What became of an answer, once no card is left to say it on.
    var invitedNote: String? { mayInvite && !inCall && invited == nil ? answered?.words : nil }

    /// Asked only while there is something a call matters for: a sound, or an invitation that would show.
    private func checkCall() {
        let waits = mayInvite && invitations?.invitations.isEmpty == false
        inCall = (object != nil || waits) && wiring.inCall()
    }

    /// An answer to `item`, the one the button stood on. Accept and Maybe wait for an Undo, Decline first shows what it
    /// sends.
    func answer(_ act: AttentionAct, _ item: AttentionInvitation) {
        guard let card = invited, pendingAnswer == nil, !answering else { return }
        (invitedSince, answered) = (now, nil)
        guard card.invitations.contains(where: { $0.same(item) }), declining?.same(item) != false else {
            return nothingSent()
        }
        if act == .decline {
            if declining == nil { declining = item; return }
            declining = nil
            Task { await send(item, act) }
        } else {
            declining = nil
            pendingAnswer = (item, act, now.addingTimeInterval(Self.undoTime))
        }
    }

    private func nothingSent() { (declining, answered) = (nil, (Self.changed, now)) }
    func undoAnswer() { (pendingAnswer, invitedSince) = (nil, now) }
    func keepInvitation() { (declining, invitedSince) = (nil, now) }

    /// hz's newest card. What the person is answering stays on it, or is said to have changed.
    private func receive(_ card: AttentionInvitations?) {
        guard pendingAnswer == nil, !answering else { return }
        if card?.id != invitations?.id { invitedSince = nil }
        invitations = card
        if let held = declining, card?.invitations.contains(where: { $0.same(held) }) != true { nothingSent() }
        checkCall()
    }

    /// Later, or half a minute without a click: into the calendar's list, and it does not come back by itself.
    func putAway() async {
        answered = nil
        guard let card = invitations else { return }
        (invitations, declining) = (nil, nil)
        _ = await perform(.invitation(card.id, .later))
        await refresh()
    }

    private func send(_ invitation: AttentionInvitation, _ act: AttentionAct) async {
        answering = true
        defer { answering = false }
        let words: String
        switch await perform(.invitation(invitation.id, act, of: invitation)) {
        case .done(let response) where response.answered == true:
            invitations = response.invitation
            words = "Your calendar says \(act == .accept ? "accepted" : act == .tentative ? "maybe" : "declined"): \(invitation.name)."
        case .stale(let response):
            invitations = response.invitation
            words = response.error ?? Self.changed
        case .notSent(let response):
            words = response.error ?? "Not answered. It stays in your calendar."
            // Its preview stays open, to try again; not when it may have gone out.
            if act == .decline, response.unsure != true { declining = invitation }
        case .unknown: words = "That invitation is gone. Nothing was answered."
        default: words = "Not confirmed. Look in your calendar."
        }
        (answered, invitedSince) = ((words, now), now)
        if invitations == nil { await refresh() }
    }

    private func tickInvitations() {
        if let held = pendingAnswer, now >= held.at {
            pendingAnswer = nil
            Task { await send(held.invitation, held.act) }
        }
        if let answered, now.timeIntervalSince(answered.at) >= Self.answeredLife { self.answered = nil }
        guard invited != nil else { invitedSince = nil; return }
        guard let since = invitedSince else { invitedSince = now; return }
        if pendingAnswer == nil, !answering, declining == nil, now.timeIntervalSince(since) >= Self.invitedLife { Task { await putAway() } }
    }

    /// The meeting running now, as hz's last read named it.
    private(set) var running: AttentionRunning?

    /// The meeting that starts next, as hz's last read named it.
    private(set) var coming: AttentionRunning?

    /// Accepted meetings at one time, as hz's last answer named them.
    private(set) var overlap: AttentionOverlap? {
        didSet { if oldValue?.options.map(\.id) != overlap?.options.map(\.id) { shownAt = nil } }
    }
    /// The message hz prepared about one of them; nothing is sent until `sendOption`.
    private(set) var optionDraft: (id: String, act: AttentionAct, draft: AttentionDraft)?

    /// End meeting, where hz's row has no room for it: it stands on a line of its own, never only behind More.
    var endedBelow: AttentionChoice? {
        guard let object, object.mode == .meetFollow, object.done == nil, object.current != nil else { return nil }
        return object.choice(.ended).flatMap { $0.more ? $0 : nil }
    }

    /// What stands under the head, in order. The way to the meeting I go to, and out of the running one, comes before
    /// the question about the others and never gives way to it; while hz asks which one, each has its own Join.
    var parts: [CountdownPart] {
        if choice != nil { return [.choice] }
        if setup != nil { return [.setup] }
        guard question != nil else { return twins ? [.unnamed, .row] : [.row] }
        let asks: CountdownPart = unnamed ? .unnamed : .question
        return object?.either == nil ? [.row, asks] : [asks, .either]
    }

    /// Several meetings could be meant and none has a title to tell it by: no Join and no "I'll go" then, only "Show".
    var unnamed: Bool {
        guard let options = question?.options else { return twins }
        return options.count(where: { seen.hides($0.private, opened: named) }) > 1
    }

    /// The same without a question: the next one and another one at its start, both without a title.
    private var twins: Bool {
        guard question == nil, setup == nil, let object, object.done == nil, let next = object.next, let also = object.also,
              also.own != true, also.aside != true, also.start == object.nextStart else { return false }
        return seen.hides(next.private, opened: named) && seen.hides(also.private, opened: named)
    }

    /// What `Show` stands under.
    var unnamedLine: String {
        if let overlap = question, overlap.decided { return "What about the rest?" }
        let starts = question?.options.map(\.start) ?? [object?.nextStart ?? object?.target ?? 0]
        let first = Date(timeIntervalSince1970: TimeInterval(starts.min() ?? 0)).formatted(date: .omitted, time: .shortened)
        return "\(question?.options.count ?? 2) meetings \(Set(starts).count == 1 ? "at" : "from") \(first)"
    }

    /// The buttons that may stand there now: with two nameless meetings only those about the running one and the window.
    func offered(_ choices: [AttentionChoice]) -> [AttentionChoice] {
        twins ? choices.filter { Self.nameless.contains($0.known) } : choices
    }
    private static let nameless: Set<AttentionAct?> = [.ended, .break, .focus, .mute, .skip]

    /// A message names a meeting and people: before an audience it is seen, and can be sent, only after "Show".
    var veilsMessage: Bool { seen == .shared }

    func reveal() { shownAt = now }

    /// The question: the question while hz asks, then what about the ones set aside.
    var question: AttentionOverlap? {
        setup == nil ? overlap?.question(object)?.veiled(seen, opened: named) : nil
    }

    /// What is not answered, or maybe, before it.
    private(set) var asked: AttentionRunning?

    /// Beside the menu bar icon: the countdown while its window is put away, else the time left in the meeting
    /// running now, for its whole length, else the time until the next one; one not answered before it says so. hz names only real meetings for both: no
    /// all-day or day-long block, nobody else's entry, nothing declined, tentative or free.
    var menuBarText: String? {
        if away { return presentation?.countdown }
        if let left = running?.timeLeft(at: now) { return left }
        if let asked, let wait = asked.timeUntil(at: now) {
            return (asked.answer == "tentative" ? "Maybe" : "Not answered") + " · \(wait)"
        }
        guard let coming, let wait = coming.timeUntil(at: now) else { return nil }
        // Nobody chose yet: not one of them is named as the next.
        if let overlap, overlap.ask != nil, !overlap.decided, overlap.options.contains(where: { $0.start == coming.start }) {
            return "\(overlap.options.filter { $0.start == coming.start }.count) meetings · \(wait)"
        }
        return wait
    }

    /// The large menu bar window's countdown row ("Planning starts in 12:34") while the window is put away.
    var menuBarLine: String? { away ? presentation?.line : calendarStatusLine }

    /// A button on a meeting card of the menu bar window or the app's calendar sidebar. `late` and `extend` open a
    /// preview and send nothing; `ended` and `gonext` act at once. Anything else is ignored. `id` and `rev` are the
    /// countdown the card was drawn for: the act was for that meeting, never for one that took its place. A page from
    /// before names none: then the window opens, and the person chooses there.
    func run(_ act: String, id: String? = nil, rev: Int? = nil) async {
        if ["late", "extend", "ended", "gonext"].contains(act) {
            guard let id else {
                await show()
                return say("That page is older than this app. Choose here.")
            }
            func same() -> Bool { object?.id == id && (rev == nil || object?.rev == rev) }
            if !same() { await refresh() }
            guard same() else { return say("It changed. Choose again.") }
        }
        switch act {
        case "late": await preview(.late)
        case "extend": await preview(.extend)
        case "ended": await ended()
        case "gonext": await goNext()
        case "show": await show()
        // An act was sent through the workspace's session: show what became of it at once.
        case "refresh": await refresh()
        default: break
        }
    }

    func apply(_ next: AttentionObject?) {
        if next?.id != object?.id {
            hiddenAt = nil
            shownAt = nil
            opened = false
            say(nil)
            dismiss()
        } else if next?.rev != object?.rev {
            say(nil)
        }
        if let held = localMute, next?.id != held.id || next?.muted == held.on { localMute = nil }
        if let next { skippedLocally = skippedLocally.filter { $0 == next.id } } else { skippedLocally = [] }
        served = next
        if presentation?.live != true { dismiss() }
    }

    // MARK: Local choices

    func toggleOpen() {
        opened.toggle()
        if !opened { dismiss() }
    }

    /// "Hide titles for this meeting", or show them again: until the running meeting ends, else until the next one does.
    func toggleTitles() {
        let meeting = running ?? coming
        let end = meeting?.end ?? (object?.target ?? Int(now.timeIntervalSince1970)) + 3600
        titlesFor = (!titlesHidden, meeting?.title ?? (object?.current?.title).map(AttentionPresentation.plain), meeting?.start, Date(timeIntervalSince1970: TimeInterval(end)))
        dismiss()
    }

    /// The running meeting was moved or made longer: what was chosen for it lasts as long.
    private func followTitles() {
        guard var held = titlesFor else { return }
        if let running, running.start == held.start { held.until = Date(timeIntervalSince1970: TimeInterval(running.end)) }
        if let served, let title = served.current?.title, AttentionPresentation.plain(title) == held.title, served.extended ?? 0 > 0 {
            held.until = max(held.until, Date(timeIntervalSince1970: TimeInterval(served.target)))
        }
        titlesFor = held
    }

    /// The x button: the two choices at once, again to close them.
    func close() {
        if choice == .hide { dismiss() } else { dismiss(); choice = .hide }
    }

    func hideUntilNextStep() {
        hiddenAt = now
        opened = false
        dismiss()
    }

    /// From the menu bar: bring a put-away window back.
    func show() async {
        hiddenAt = nil
        guard let object else {
            calendarStatusOpened = calendarStatusLine != nil
            return
        }
        skippedLocally.remove(object.id)
        if object.skip { await act(.skip(object, on: false)) }
    }

    /// The button under a setup line: opens the place that fixes it.
    func openSetup() {
        if let setup { wiring.openSetup(setup) }
    }

    /// Works out whether this Mac can answer, before any click.
    func updateSetup(_ connection: CountdownConnection?) async {
        guard connection != nil else {
            if object != nil { setup = .workspaceClosed }
            return
        }
        switch await wiring.signer() {
        case .needs(let reason):
            keyRefused = false
            if reason == .noKey {
                let since = noKeySince ?? clock()
                noKeySince = since
                setup = clock().timeIntervalSince(since) >= Self.keyGrace ? .noKey : .gettingReady
            } else {
                noKeySince = nil
                setup = reason
            }
        case .ready:
            noKeySince = nil
            setup = keyRefused ? .keyRefused : nil
        case .session:
            noKeySince = nil
            keyRefused = false
            setup = nil
        }
    }

    func dismiss() {
        choice = nil
        draft = nil
        minutes = 1
        request += 1
    }

    // MARK: Acts

    func skip() async {
        guard let object else { return }
        dismiss()
        // At once on this Mac; hz is told too where a key is ready.
        skippedLocally.insert(object.id)
        await updateSetup(await wiring.connection())
        if setup == nil { await act(.skip(object, on: true)) }
    }

    /// The sound of this one countdown. Works at once on this Mac; hz is told too where a key is ready, so the
    /// iPhone goes quiet as well. A second click toggles again; only the newest value is sent.
    func toggleMute() async {
        guard let object else { return }
        let next = !muted
        localMute = (object.id, next)
        say(nil)
        await updateSetup(await wiring.connection())
        guard setup == nil else {
            if next { say("Muted on this Mac only.") }
            return
        }
        let sent = await act(.mute(object, on: next))
        guard localMute?.on == next else { return }
        if sent == nil, next, self.object?.id == object.id, self.object?.muted != next { say("Muted on this Mac only.") }
    }

    func goNext() async { if let object { await act(.goNext(object)) } }
    /// The meeting is over. With nothing after it the window closes on this Mac at once and stays closed for this
    /// object, key or not; before a next one the countdown to that start goes on. hz is told where it can be.
    func ended() async {
        guard let object else { return }
        dismiss()
        if object.mode == .meetNone { skippedLocally.insert(object.id) }
        await updateSetup(await wiring.connection())
        if setup == nil {
            await act(.ended(object))
        } else {
            skippedLocally.insert(object.id)
            say("Not sent to your other devices.")
        }
    }

    /// One click on a choice of the row or behind More: exactly the act hz offered, or its preview first.
    func press(_ choice: AttentionChoice) async {
        guard let object, choice.enabled, let known = choice.known else { return }
        guard !offered([choice]).isEmpty else { return reveal() }
        switch known {
        case .join:
            if let url = object.next?.joinURL ?? object.after?.joinURL { wiring.open(url) }
            await send(choice)
        case .onmyway:
            await onMyWay(choice)
        case .late: await preview(.late)
        case .decline: await preview(.decline)
        case .extend: await preview(.extend)
        case .tell: await preview(.tell)
        case .ended: await ended()
        case .gonext: await goNext()
        case .mute: await toggleMute()
        case .skip: dismiss(); self.choice = .hide
        case .directions: openDirections()
        case .arrived, .back, .accept, .tentative, .break, .focus, .stay: await send(choice)
        case .choose, .leave, .later: break  // only ever offered on one of several meetings, see `press(_:on:)`
        case .approve: break
        }
    }

    private func send(_ choice: AttentionChoice) async {
        guard let object, let action = AttentionAction.choice(object, choice) else { return }
        dismiss()
        await act(action)
    }

    /// Opens the acts behind More, again to close them.
    func toggleMore() {
        if choice == .more { dismiss() } else { dismiss(); choice = .more }
    }

    /// An act on one of several meetings at one time. Join opens its link; what tells someone is shown first.
    func press(_ choice: AttentionChoice, on option: AttentionOverlap.Option) async {
        guard let known = choice.known, choice.enabled, !busy else { return }
        guard !unnamed else { return reveal() }
        optionDraft = nil
        if known == .join, let url = option.joinURL { wiring.open(url) }
        busy = true
        defer { busy = false }
        guard let response = await act(.option(option, known, about: overlap?.start)) else { return }
        if let draft = response.draft { optionDraft = (option.id, known, draft) }
    }

    /// Sends exactly what was shown about one of them.
    func sendOption(_ option: AttentionOverlap.Option) async {
        guard let held = optionDraft, held.id == option.id, !busy else { return }
        guard !veilsMessage else { return reveal() }
        busy = true
        defer { busy = false }
        guard let response = await act(.option(option, .approve, draft: held.draft)) else { return }
        if response.confirms(held.draft) { optionDraft = nil } else { say(Self.unconfirmed) }
    }

    func keepOption() { optionDraft = nil }

    /// Join the other meeting at the same time.
    func joinOther() async {
        guard let object, let url = object.also?.joinURL else { return }
        guard !twins else { return reveal() }
        wiring.open(url)
        // An unanswered one after the running meeting is only opened: hz has no object for joining it from here.
        if object.also?.start == object.nextStart { await act(.joinOther(object)) }
    }

    /// On the way: hz switches the countdown to going at once and tells nobody. An hz before that may answer with a
    /// message to approve first. Then the travel time to the address is looked up.
    func onMyWay(_ pressed: AttentionChoice? = nil) async {
        guard let object else { return }
        dismiss()
        let response = await act(pressed.flatMap { AttentionAction.choice(object, $0) } ?? .onMyWay(object))
        if let draft = response?.draft {
            choice = .onmyway
            self.draft = draft
        }
        await updateTravel()
    }

    /// Apple Maps with directions to the next meeting's address.
    func openDirections() {
        guard let address = object?.next?.address, let url = CountdownTravel.directions(to: address) else { return }
        wiring.open(url)
    }

    /// Minutes by car to the address while on the way to it; nil while not known.
    var travelMinutes: Int? {
        guard let object, object.mode == .going, travel?.id == object.id else { return nil }
        return travel?.minutes
    }

    /// The person's own switch for it; Apple Maps then gets the address and where this Mac is.
    func showDrivingTime(_ on: Bool) {
        UserDefaults.standard.set(on, forKey: CountdownTravel.drivingTime)
        travel = nil
        Task { await updateTravel() }
    }

    /// Looked up once per countdown, once you are on your way to an address.
    private func updateTravel() async {
        guard let object, object.mode == .going, let address = object.next?.address, travel?.id != object.id else { return }
        travel = (object.id, nil)
        let minutes = await wiring.travel(address)
        if travel?.id == object.id { travel = (object.id, minutes) }
    }

    /// Opens a preview; where somebody would be told, hz's draft is fetched first. Nothing is sent.
    func preview(_ next: CountdownChoice) async {
        dismiss()
        choice = next
        minutes = next == .extend ? object?.longer[0] ?? 5 : AttentionAction.minuteChoices[0]
        await fetchDraft()
    }

    func pick(_ value: Int) async {
        minutes = value
        draft = nil
        request += 1
        await fetchDraft()
    }

    /// Whether the open choice tells somebody, so only hz's previewed draft may be sent.
    var tells: Bool {
        switch choice {
        case .late, .decline, .onmyway, .tell: true
        // One that was to go out at once has a draft when it would do something else than it said.
        case .extend: draft != nil || object?.choice(.extend)?.tells == true
        case .hide, .more, nil: false
        }
    }

    private func fetchDraft() async {
        guard tells, let object, let choice else { return }
        let action: AttentionAction = switch choice {
        case .late: .late(object, minutes: minutes)
        case .decline: .decline(object)
        case .onmyway: .onMyWay(object)
        case .tell: .choice(object, AttentionChoice(.tell, "tell", tells: true))!
        default: .extend(object, minutes: minutes)
        }
        let asked = request
        let response = await act(action)
        if asked == request { draft = response?.draft }
    }

    /// Sends the previewed draft, or extends at once where nobody is told.
    func send() async {
        guard let object, choice != nil else { return }
        if !tells {
            let response = choice == .extend ? await act(.extend(object, minutes: minutes)) : nil
            // It would do something else than the line said: that is shown first (`act` has said why).
            if problem == nil, response?.draft == nil { dismiss() } else if let shown = response?.draft { draft = shown }
            return
        }
        guard let draft, !busy else { return }
        guard !veilsMessage else { return reveal() }
        busy = true
        defer { busy = false }
        let asked = request
        guard let response = await act(.approve(object, draft)) else { return }
        // A choice made meanwhile is not this one's to close.
        guard asked == request else { return }
        if response.confirms(draft) { dismiss() } else { say(Self.unconfirmed) }
        await updateTravel()
    }

    /// What hz answered to an act on `id`; one about another meeting never replaces the countdown.
    private func take(_ response: AttentionResponse, to id: String, refused: Bool = false) async {
        var held = AttentionHeld(object: object, overlap: overlap)
        if held.answered(response, to: id, refused: refused) { return await refresh() }
        overlap = held.overlap
        apply(held.object)
    }

    /// One act to hz, whatever it is about; nil when this Mac cannot answer.
    private func perform(_ action: AttentionAction) async -> AttentionActOutcome? {
        guard let connection = await wiring.connection() else { return nil }
        switch await wiring.signer() {
        case .ready(let signer): return await connection.client.act(action, signer: signer)
        case .session: return await wiring.session(action) ?? .unreachable
        case .needs: return nil
        }
    }

    @discardableResult
    private func act(_ action: AttentionAction) async -> AttentionResponse? {
        say(nil)
        let connection = await wiring.connection()
        await updateSetup(connection)
        // The setup line says what is missing; no click is sent into a refusal.
        guard let connection, setup == nil else { return nil }
        let viaSession: Bool
        let outcome: AttentionActOutcome
        switch await wiring.signer() {
        case .ready(let signer):
            viaSession = false
            outcome = await connection.client.act(action, signer: signer)
        case .session:
            viaSession = true
            // The page could not ask hz: nothing left this Mac.
            outcome = await wiring.session(action) ?? .unreachable
        case .needs:
            return nil
        }
        switch outcome {
        case .done(let response):
            await take(response, to: action.id)
            return response
        case .stale(let response):
            await take(response, to: action.id, refused: true)
            // A draft is for one revision only.
            dismiss()
            say("It changed. Choose again.")
        case .notSent(let response):
            let open = (choice, minutes)
            await take(response, to: action.id, refused: true)
            if response.unsure == true {
                // It may have gone out: the button that sends it does not stay, the words say where to look.
                optionDraft = nil
                dismiss()
                say(response.error ?? Self.unconfirmed)
                return nil
            }
            // The draft to approve now stays on screen, to be sent or cancelled: hz's old one or, when it would do
            // something else than was shown, a new one, also for a meeting that moved and is another object now.
            if let held = optionDraft {
                optionDraft = (response.object?.id ?? held.id, held.act, response.draft ?? held.draft)
            } else {
                draft = response.draft ?? draft
                if choice == nil, response.draft != nil { (choice, minutes) = open }
            }
            say(veilsMessage ? "Not sent." : response.error ?? "Not sent.")
        case .unknown:
            // hz answers 404 when this meeting is no longer the current one, e.g. after Ended.
            dismiss()
            await refresh()
            say("That meeting is over. Nothing was changed.")
        case .refused(let status):
            switch status {
            case 401 where viaSession, 403 where viaSession:
                say("hz didn't accept this workspace's sign-in. Reload the workspace, then try again.")
            case 401, 403:
                keyRefused = true
                setup = .keyRefused
            case 429, 503: say("hz is busy. Try again in a moment.")
            default: say("That didn't work (hz answered \(status)).")
            }
            await refresh()
        case .unread(let words): say(words)
        case .unreachable:
            // Approving may have reached hz: only there it is not known.
            say(action.act == .approve ? Self.unconfirmed : "Can't reach hz right now. Nothing was sent.")
            await refresh()
        case .unconfirmed:
            say(Self.unconfirmed)
            await refresh()
        }
        return nil
    }

    private static let unconfirmed = "Not confirmed. Check, then choose again."

    /// Reads once. Offline keeps what is shown, since the clock still counts.
    func refresh() async {
        let selection = calendarSelection
        let connection = await wiring.connection()
        // A poll can finish after a switch, including a return to the same workspace.
        func updateStatus(_ status: AttentionUnread?) {
            guard selection == calendarSelection, connection == nil || connection?.client.origin == calendarWorkspace else { return }
            receiveCalendarStatus(status)
        }
        await updateSetup(connection)
        // The workspace is closed or the feature is off: what is shown keeps counting until hz would drop it.
        guard let connection else {
            updateStatus(nil)
            return
        }
        switch await connection.client.read(token: connection.token, workspaceID: connection.workspaceID) {
        case .received(let response):
            updateStatus(response.macCalendarUnread)
            running = response.running
            coming = response.coming
            asked = response.asked
            overlap = response.overlap
            hidesTitles = response.hideTitles ?? hidesTitles
            apply(response.object)
            followTitles()
            receive(response.invitation)
            await refreshLook()
            if invitations != nil { await prepareLook() }
            await updateTravel()
        case .off, .rejected:
            updateStatus(nil)
            running = nil
            coming = nil
            asked = nil
            overlap = nil
            apply(nil)
        case .unavailable: updateStatus(nil)
        }
    }

    /// The owner's Heinzel for a surface that shows no countdown (the menu bar panel): read with no speaker, at most
    /// every `lookLife` seconds, and only while no countdown holds an object of its own.
    func prepareLook() async {
        guard object == nil, lookAt.map({ clock().timeIntervalSince($0) >= Self.lookLife }) ?? true else { return }
        lookAt = clock()
        look = await wiring.look(nil) ?? look
    }

    /// The owner's Heinzel as a small bust, nil while its look is not known: callers draw the glyph, never a stranger.
    var head: NSImage? { look.flatMap { art.image($0, pose: .idle, view: .bust) } }

    /// Once per countdown and every `lookLife` seconds; a failed read keeps the look held.
    private func refreshLook() async {
        guard let object else { return }
        let due = lookAt.map { clock().timeIntervalSince($0) >= Self.lookLife } ?? true
        guard due || lookObject != object.id else { return }
        lookAt = clock()
        lookObject = object.id
        look = await wiring.look(object.speaker) ?? look
    }
}

extension AttentionObject {
    fileprivate func with(muted: Bool) -> AttentionObject {
        AttentionObject(id: id, rev: rev, mode: mode, target: target, nextStart: nextStart, current: current,
                        next: next, speaker: speaker, told: told, muted: muted, skip: skip, quiet: quiet, done: done, can: can,
                        level: level, answer: answer, organizer: organizer, choices: choices, also: also,
                        levelAfter: levelAfter)
    }
}

// MARK: - The person's own Heinzel

/// The faces of `heinzel.ts` the countdown uses.
enum CountdownPose: String, CaseIterable { case idle, waiting, blocked, done }

/// Name and look of one personal Heinzel. Values come from the closed lists of `web/src/components/heinzel.ts`; anything
/// else is dropped, so the drawing falls back to its default for that part and no text ever reaches the script.
struct CountdownLook: Hashable, Sendable, Codable {
    let name: String
    let age, build: String
    let beard, hat, shirt: String?
    let accessories: [String]
    /// The Heinzel's session id, so a kept look can be matched to the speaker.
    var id: String? = nil
    /// Every other part somebody chose, by the name the script has for it; a look kept by an app from before has none.
    var parts: [String: String]? = nil

    static let ages = ["baby", "young", "grown", "old"]
    static let beards = ["none", "short", "medium", "long"]
    static let hats = ["red", "rust", "ochre", "green", "teal", "blue", "purple", "slate"]
    static let shirts = ["green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose"]
    static let builds = ["slim", "regular", "round"]
    static let worn = ["umbrella", "sunglasses", "glasses", "scarf", "feather"]
    static let clothes = shirts + ["red", "brown", "black"]
    static let others = [
        "hat_kind": ["pointed", "bobble", "cap", "straw", "top-hat", "none"],
        "hair": ["blond", "ginger", "brown", "black", "grey", "white"],
        "hair_style": ["short", "long", "curls", "braids"],
        "pattern": ["plain", "stripes", "dots", "checks"],
        "trousers": clothes, "boots": clothes,
    ]

    private static func keep(_ value: Any?, _ list: [String]) -> String? {
        (value as? String).flatMap { list.contains($0) ? $0 : nil }
    }

    /// The parts of `others` that hold a value of their list; nil when nobody chose one.
    static func parts(_ values: [String: Any]?) -> [String: String]? {
        let kept = others.reduce(into: [String: String]()) { $0[$1.key] = keep(values?[$1.key], $1.value) }
        return kept.isEmpty ? nil : kept
    }

    /// The personal Heinzel that speaks the countdown, from a version 2 widget snapshot body, in this order: the row
    /// whose id is the speaker's session; the snapshot's `calendar_heinzel`; the row named like the speaker without
    /// regard to case; the first created that is not proposed; the first created.
    static func pick(snapshot: Data, speaker: AttentionObject.Speaker?) -> CountdownLook? {
        guard let root = try? JSONSerialization.jsonObject(with: snapshot) as? [String: Any],
              let roster = root["roster"] as? [[String: Any]] else { return nil }
        let rows = roster.compactMap { row -> (id: String, name: String, state: String, art: [String: Any])? in
            guard let id = row["id"] as? String, let name = row["name"] as? String else { return nil }
            return (id, name, row["state"] as? String ?? "", row["artwork"] as? [String: Any] ?? [:])
        }
        func first(_ rows: [(id: String, name: String, state: String, art: [String: Any])]) -> (id: String, name: String, state: String, art: [String: Any])? {
            rows.min { $0.id < $1.id }
        }
        let calendar = root["calendar_heinzel"] as? String
        let named = speaker.map { who in rows.filter { $0.name.compare(who.name, options: .caseInsensitive) == .orderedSame } } ?? []
        guard let row = speaker?.session.flatMap({ id in rows.first { $0.id == id } })
                ?? calendar.flatMap({ id in rows.first { $0.id == id } })
                ?? first(named) ?? first(rows.filter { $0.state != "proposed" }) ?? first(rows) else { return nil }
        var seen = Set<String>()
        let accessories = (row.art["accessories"] as? [Any] ?? []).compactMap { keep($0, worn) }.filter { seen.insert($0).inserted }
        return CountdownLook(
            name: String(row.name.prefix(40)), age: keep(row.art["age"], ages) ?? "grown",
            build: keep(row.art["build"], builds) ?? "regular", beard: keep(row.art["beard"], beards),
            hat: keep(row.art["hat"], hats), shirt: keep(row.art["shirt"], shirts), accessories: accessories,
            id: row.id, parts: parts(row.art))
    }

    /// A look read back from storage: only the closed lists survive, so nothing stored can reach the script.
    var sanitized: CountdownLook {
        var seen = Set<String>()
        return CountdownLook(
            name: String(name.prefix(40)), age: Self.keep(age, Self.ages) ?? "grown",
            build: Self.keep(build, Self.builds) ?? "regular", beard: Self.keep(beard, Self.beards),
            hat: Self.keep(hat, Self.hats), shirt: Self.keep(shirt, Self.shirts),
            accessories: accessories.compactMap { Self.keep($0, Self.worn) }.filter { seen.insert($0).inserted },
            id: id.flatMap { $0.wholeMatch(of: /hz-[0-9A-HJKMNP-TV-Z]{26}/) == nil ? nil : $0 },
            parts: Self.parts(parts))
    }

    /// What the script is called with: only values from the closed lists, so hostile text becomes the default look.
    func arguments(pose: CountdownPose) -> [String: Any] {
        var values: [String: Any] = ["state": pose.rawValue]
        values["age"] = Self.keep(age, Self.ages) ?? "grown"
        values["build"] = Self.keep(build, Self.builds) ?? "regular"
        if let value = Self.keep(beard, Self.beards) { values["beard"] = value }
        if let value = Self.keep(hat, Self.hats) { values["hat"] = value }
        if let value = Self.keep(shirt, Self.shirts) { values["shirt"] = value }
        for (part, value) in Self.parts(parts) ?? [:] { values[part] = value }
        var seen = Set<String>()
        values["accessories"] = accessories.compactMap { Self.keep($0, Self.worn) }.filter { seen.insert($0).inserted }
        return values
    }
}

/// Draws the web app's Heinzel (`HeinzelArtwork.js`, in the app bundle) with JavaScriptCore and the system's SVG
/// reader. Any failure is nil: the caller draws the small head instead.
@MainActor
final class CountdownArt {
    static let shared = CountdownArt(script: Bundle.main.url(forResource: "HeinzelArtwork", withExtension: "js")
        .flatMap { try? String(contentsOf: $0, encoding: .utf8) } ?? "")

    private struct Key: Hashable {
        let look: CountdownLook?
        let pose: CountdownPose
        let view: CountdownFigure.View
    }

    /// The generated script leaves out the status badge and takes the view.
    private static let wrapper = """
        function countdownSvg(look, view) {
          const box = viewBox(look.age, view, look.accessories);
          return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + box + '">' +
            heinzelShapes(look).filter(s => s.part !== 'badge').map(s => svgShape(s)).join('') + '</svg>';
        }
        """

    private let script: String
    private var context: JSContext?
    private var loaded = false
    private var cache: [Key: NSImage] = [:]

    init(script: String) { self.script = script }

    private func drawing() -> JSValue? {
        if !loaded {
            loaded = true
            if !script.isEmpty, let made = JSContext() {
                made.exceptionHandler = { _, _ in }
                made.evaluateScript(script)
                made.evaluateScript(Self.wrapper)
                context = made
            }
        }
        guard let function = context?.objectForKeyedSubscript("countdownSvg"), function.isObject else { return nil }
        return function
    }

    /// The SVG text; nil when the script is missing or fails.
    func svg(_ look: CountdownLook?, pose: CountdownPose, view: CountdownFigure.View) -> String? {
        let values = look?.arguments(pose: pose) ?? ["state": pose.rawValue]
        guard let result = drawing()?.call(withArguments: [values, view.rawValue]), result.isString,
              let text = result.toString(), text.hasPrefix("<svg") else { return nil }
        return text
    }

    /// A bitmap at twice the largest size used, cached per look, pose and view; nil when the drawing fails.
    func image(_ look: CountdownLook?, pose: CountdownPose, view: CountdownFigure.View) -> NSImage? {
        let key = Key(look: look, pose: pose, view: view)
        if let kept = cache[key] { return kept }
        guard let text = svg(look, pose: pose, view: view), let vector = NSImage(data: Data(text.utf8)),
              vector.size.width > 0, vector.size.height > 0 else { return nil }
        let high = view == .full ? 360 : 88
        let wide = max(1, Int((Double(high) * vector.size.width / vector.size.height).rounded()))
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: wide, pixelsHigh: high, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                         bytesPerRow: 0, bitsPerPixel: 0),
              let context = NSGraphicsContext(bitmapImageRep: rep) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        vector.draw(in: NSRect(x: 0, y: 0, width: wide, height: high))
        NSGraphicsContext.restoreGraphicsState()
        let image = NSImage(size: NSSize(width: Double(wide) / 2, height: Double(high) / 2))
        image.addRepresentation(rep)
        if cache.count >= 64 { cache = [:] }
        cache[key] = image
        return image
    }
}

/// How big the Heinzel is, which drawing and which face (design 2.2).
struct CountdownFigure: Equatable {
    enum View: String { case bust, full }
    let view: View
    /// Points; the width follows the image's own proportions.
    let height: CGFloat
    let pose: CountdownPose

    static func of(_ object: AttentionObject, _ shown: AttentionPresentation, form: CountdownForm) -> Self {
        guard shown.live else {
            return Self(view: .bust, height: 22, pose: object.done?.kind == .joined ? .done : .idle)
        }
        guard object.mode != .going, object.loudness != .silent, !object.unanswered, shown.stage >= 1 else {
            return Self(view: .bust, height: 22, pose: .idle)
        }
        switch shown.stage {
        case 1: return Self(view: .full, height: 56, pose: .idle)
        case 2: return Self(view: .full, height: 96, pose: .waiting)
        default:
            let worried = shown.stage >= 4 && object.mode != .meetNone && object.loudness == .full
            return Self(view: .full, height: form == .centre ? 180 : 120, pose: worried ? .blocked : .waiting)
        }
    }
}

// MARK: - The Heinzel

struct CountdownHeinzel: View {
    let size: CGFloat
    let hat: Color
    var motion = CountdownMotion(time: 0, wink: false, wiggle: false, reduced: false)

    var body: some View {
        Canvas { context, canvas in
            context.scaleBy(x: canvas.width / 40, y: canvas.height / 44)
            var cap = Path()
            cap.move(to: CGPoint(x: 22, y: 1))
            cap.addCurve(to: CGPoint(x: 34, y: 22), control1: CGPoint(x: 24, y: 9), control2: CGPoint(x: 30, y: 16))
            cap.addLine(to: CGPoint(x: 6, y: 22))
            cap.addCurve(to: CGPoint(x: 22, y: 1), control1: CGPoint(x: 11, y: 17), control2: CGPoint(x: 17, y: 10))
            context.fill(cap, with: .color(hat))
            context.fill(Path(roundedRect: CGRect(x: 4.5, y: 20, width: 31, height: 4.5), cornerRadius: 2.2), with: .color(hat))
            let skin = Color(red: 0.95, green: 0.79, blue: 0.65)
            context.fill(Path(ellipseIn: CGRect(x: 11, y: 19, width: 18, height: 18)), with: .color(skin))
            var beard = Path()
            beard.move(to: CGPoint(x: 10.6, y: 29))
            beard.addCurve(to: CGPoint(x: 20, y: 43.6), control1: CGPoint(x: 11, y: 40), control2: CGPoint(x: 17, y: 43.6))
            beard.addCurve(to: CGPoint(x: 29.4, y: 29), control1: CGPoint(x: 23, y: 43.6), control2: CGPoint(x: 29, y: 40))
            beard.addCurve(to: CGPoint(x: 10.6, y: 29), control1: CGPoint(x: 26, y: 32.6), control2: CGPoint(x: 14, y: 32.6))
            context.fill(beard, with: .color(.white))
            let eye = Color(red: 0.11, green: 0.14, blue: 0.19)
            context.fill(Path(ellipseIn: CGRect(x: 14.5, y: 25.1, width: 3, height: 3.8)), with: .color(eye))
            context.fill(Path(ellipseIn: CGRect(x: 22.5, y: 27 - 1.9 * motion.eye, width: 3, height: 3.8 * motion.eye)),
                         with: .color(eye))
            context.fill(Path(ellipseIn: CGRect(x: 17.5, y: 28.1, width: 5, height: 5)),
                         with: .color(Color(red: 0.89, green: 0.61, blue: 0.47)))
        }
        .frame(width: size, height: size * 1.1)
        .rotationEffect(.degrees(motion.degrees), anchor: UnitPoint(x: 0.5, y: 0.9))
        .accessibilityHidden(true)
    }
}

extension Color {
    /// `#rrggbb` as hz names a hat; anything else is the default hat.
    static func countdownHat(_ hex: String) -> Color {
        let value = hex.count == 7 && hex.hasPrefix("#") ? UInt32(hex.dropFirst(), radix: 16) : nil
        return countdown(value ?? 0x0F766E)
    }

    fileprivate static func countdown(_ rgb: UInt32) -> Color {
        Color(red: Double(rgb >> 16 & 255) / 255, green: Double(rgb >> 8 & 255) / 255, blue: Double(rgb & 255) / 255)
    }
}

struct CountdownPalette {
    let glass, ink, sub, button, edge: Color
    static let amber = Color.countdown(0xF59E0B)
    static let red = Color.countdown(0xE5484D)

    init(_ scheme: ColorScheme) {
        let dark = scheme == .dark
        glass = .countdown(dark ? 0x2B2E35 : 0xF4F5F8)
        ink = .countdown(dark ? 0xF1F2F4 : 0x1B1D22)
        sub = .countdown(dark ? 0xA9AEB9 : 0x5D6370)
        button = .countdown(dark ? 0x3D414A : 0xDCDFE6)
        edge = .countdown(dark ? 0x4B505B : 0xB9BEC8)
    }
}

struct CountdownButtonStyle: ButtonStyle {
    let fill: Color
    let text: Color
    /// The label's fixed width; nil shares the row with the other buttons.
    var width: CGFloat? = nil
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13.5, weight: .semibold))
            .lineLimit(1)
            // Never cut: a longer title gets the room it needs, the rest is shared; a fixed width stays fixed.
            .fixedSize(horizontal: true, vertical: false)
            .frame(minWidth: width, maxWidth: width ?? .infinity, minHeight: 36)
            .padding(.horizontal, 8)
            .foregroundStyle(text)
            .background(fill, in: RoundedRectangle(cornerRadius: 10))
            .contentShape(Rectangle())
            .opacity(!enabled ? 0.45 : configuration.isPressed ? 0.7 : 1)
    }
}

private struct AnyInsettableShape: InsettableShape {
    private let draw: @Sendable (CGRect) -> Path
    private let inset: @Sendable (CGFloat) -> AnyInsettableShape

    init<S: InsettableShape>(_ shape: S) {
        draw = { shape.path(in: $0) }
        inset = { AnyInsettableShape(shape.inset(by: $0)) }
    }

    func path(in rect: CGRect) -> Path { draw(rect) }
    func inset(by amount: CGFloat) -> AnyInsettableShape { inset(amount) }
}

// MARK: - The window's content

struct CountdownView: View {
    let model: CountdownModel
    /// Fixes the animation instant for snapshots.
    var still: TimeInterval?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var systemReducesMotion
    var reducesMotion: Bool?

    private var palette: CountdownPalette { CountdownPalette(scheme) }
    private var reduced: Bool { reducesMotion ?? systemReducesMotion }

    var body: some View {
        if let card = model.invited, let item = model.invitation {
            invitation(card, item)
        } else if let words = model.invitedNote {
            Text(words).font(.system(size: 12.5)).fixedSize(horizontal: false, vertical: true)
                .invitationCard(palette)
        } else if let object = model.face, let shown = model.presentation, let form = model.form {
            let moving = still == nil && !reduced && shown.live && object.mode != .going
                && !object.unanswered && (shown.stage >= 1 || shown.macSound == .ringOnce || shown.macSound == .ringRepeating)
            TimelineView(.animation(minimumInterval: 1 / 30, paused: !moving)) { timeline in
                surface(object, shown, form, time: still ?? timeline.date.timeIntervalSinceReferenceDate)
            }
        } else if model.showsCalendarStatus, let words = model.calendarStatusLine {
            HStack(spacing: 8) {
                Text(words).font(.system(size: 12.5)).fixedSize(horizontal: false, vertical: true)
                icon("xmark", label: "Close calendar status", on: false) { model.closeCalendarStatus() }
            }
            .invitationCard(palette)
        }
    }

    /// An invitation: small, still and silent, with the three answers.
    private func invitation(_ card: AttentionInvitations, _ item: AttentionInvitation) -> some View {
        func clock(_ epoch: Int) -> String {
            Date(timeIntervalSince1970: TimeInterval(epoch)).formatted(date: .omitted, time: .shortened)
        }
        let start = Date(timeIntervalSince1970: TimeInterval(item.start))
        let day = Calendar.current.isDate(start, inSameDayAs: model.now) ? "Today"
            : start.formatted(.dateTime.weekday(.wide).day().month(.abbreviated))
        let facts = [item.who.map { "\($0) asks" }, item.placeLine].compactMap { $0 }.joined(separator: " · ")
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 9) {
                // The person's own Heinzel, still; the menu bar's glyph until it is known, as for the countdown.
                (model.head.map { Image(nsImage: $0) } ?? Image("MenuBarIcon").renderingMode(.template))
                    .resizable().scaledToFit().frame(width: 34, height: 34).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    if let heading = card.heading { Text(heading).font(.system(size: 12)).foregroundStyle(palette.sub) }
                    Text(item.cancelled ? "Cancelled: \(item.name)" : item.name).font(.system(size: 13.5, weight: .semibold)).lineLimit(2)
                    Text("\(day) \(clock(item.start)) – \(clock(item.end))").font(.system(size: 12)).foregroundStyle(palette.sub)
                    if !facts.isEmpty { Text(facts).font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(1) }
                    if let was = item.was { Text("Moved from \(clock(was)). Still fine?").font(.system(size: 12)) }
                    Text(item.cancelled ? "You are free then." : item.dayLine { $0.formatted(date: .omitted, time: .shortened) })
                        .font(.system(size: 12.5))
                    if item.repeats == true, !item.cancelled {
                        Text("One date of a series: your answer is for this date.").font(.system(size: 12)).foregroundStyle(palette.sub)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                icon("xmark", label: "Later", on: false) { Task { await model.putAway() } }
            }
            if let said = model.answered { Text(said.words).font(.system(size: 12.5)).fixedSize(horizontal: false, vertical: true) }
            if model.pendingAnswer != nil {
                HStack(spacing: 6) {
                    Text(model.pendingAnswer?.act == .accept ? "Accept goes out in a moment." : "Maybe goes out in a moment.")
                        .font(.system(size: 12.5))
                    Spacer(minLength: 0)
                    button("Undo") { model.undoAnswer() }.fixedSize()
                }
            } else if model.declining != nil {
                message("To the organiser", "Your calendar answers \"declined\". No message is sent.")
                HStack(spacing: 6) {
                    button("Decline", .warn) { model.answer(.decline, item) }
                    button("Keep") { model.keepInvitation() }
                }
            } else if item.cancelled {
                button("OK") { await model.putAway() }
            } else {
                HStack(spacing: 6) {
                    button("Accept", .go) { model.answer(.accept, item) }
                    button("Maybe") { model.answer(.tentative, item) }
                    button("Decline…") { model.answer(.decline, item) }
                }
            }
        }
        .invitationCard(palette)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Invitation: \(item.name)")
    }

    private func surface(_ object: AttentionObject, _ shown: AttentionPresentation, _ form: CountdownForm,
                         time: TimeInterval) -> some View {
        let ringing = shown.live && !model.inCall && (shown.macSound == .ringOnce || shown.macSound == .ringRepeating)
        // Just under half the height: a full capsule leaves stray strokes at its ends.
        let small = form == .pill || form == .done
        let shape = small ? AnyInsettableShape(RoundedRectangle(cornerRadius: 18, style: .circular)) : AnyInsettableShape(RoundedRectangle(cornerRadius: 20))
        let glow = small ? AnyInsettableShape(RoundedRectangle(cornerRadius: 23, style: .circular)) : AnyInsettableShape(RoundedRectangle(cornerRadius: 25))
        let border: Color = shown.colour == .red ? CountdownPalette.red
            : shown.colour == .amber ? CountdownPalette.amber : palette.edge
        return content(object, shown, form, time: time)
            .foregroundStyle(palette.ink)
            .padding(form.inset())
            .frame(width: form.width(row: object.row))
            .fixedSize(horizontal: form.width == nil, vertical: true)
            .background(palette.glass, in: shape)
            .overlay { shape.strokeBorder(border, lineWidth: shown.colour == .none ? 1 : 2) }
            .overlay {
                if ringing {
                    // The glow pulses once a second; with reduced motion it stays.
                    glow
                        .strokeBorder(CountdownPalette.amber.opacity(reduced ? 0.75 : 0.75 * abs(sin(time * .pi))), lineWidth: 5)
                        .padding(-5)
                        .allowsHitTesting(false)
                }
            }
            .padding(6)
            .privacySensitive()
    }

    /// The person's Heinzel as a picture; the small drawn head where the script cannot draw.
    @ViewBuilder private func heinzel(_ figure: CountdownFigure, _ shown: AttentionPresentation, _ form: CountdownForm,
                                      time: TimeInterval) -> some View {
        if model.look == nil {
            // Not the owner's Heinzel yet, or none: the menu bar glyph, never the default drawing or another face.
            let size: CGFloat = figure.view == .bust ? 22 : min(50, figure.height / 2)
            Image("MenuBarIcon")
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
        } else if let image = model.art.image(model.look, pose: figure.pose, view: figure.view) {
            let width = figure.height * image.size.width / image.size.height
            let big = figure.view == .full && form == .centre
            let motion = CountdownMotion(time: time, wink: false, wiggle: big, bounce: big, reduced: reduced)
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .frame(width: width, height: figure.height)
                .rotationEffect(.degrees(reduced ? 0 : motion.degrees * 0.45), anchor: UnitPoint(x: 0.5, y: 1))
                .offset(y: -motion.lift)
                .frame(width: width, height: figure.height + 6, alignment: .bottom)
                .accessibilityHidden(true)
        } else {
            let size: CGFloat = figure.view == .bust ? 22 : min(50, figure.height / 2)
            CountdownHeinzel(
                size: size, hat: .countdownHat(model.object?.speaker.hat ?? ""),
                motion: CountdownMotion(time: time, wink: size > 22 && shown.stage >= 1,
                                        wiggle: size > 22 && shown.stage >= 3, reduced: reduced))
        }
    }

    @ViewBuilder private func content(_ object: AttentionObject, _ shown: AttentionPresentation, _ form: CountdownForm,
                                      time: TimeInterval) -> some View {
        let gnome = heinzel(.of(object, shown, form: form), shown, form, time: time)
        let digits = Text(shown.countdown)
            .font(.system(size: form == .centre ? 40 : form == .top ? 24 : form == .pill ? 15 : 20, weight: .semibold,
                          design: .monospaced))
            .foregroundStyle(shown.colour == .red ? CountdownPalette.red
                : shown.colour == .amber ? CountdownPalette.amber : palette.ink)
            .fixedSize()
        let headline = Text("\(Text(model.look?.name ?? object.speaker.name).bold()) · \(shown.headline)")
            .font(.system(size: 13.5))
        let detail = VStack(alignment: form == .centre ? .center : .leading, spacing: 1) {
            Text(shown.detail).font(.system(size: 12)).foregroundStyle(palette.sub)
            if let place = shown.place {
                // One line cut at the panel's width; the whole location in the tooltip and for VoiceOver.
                let line = Text(place)
                    .font(.system(size: 12))
                    .foregroundStyle(palette.sub)
                    .lineLimit(1)
                    .truncationMode(.tail)
                if object.next?.address != nil {
                    // Somewhere to travel to: a click opens the directions; on the way, the time by car beside it.
                    Button { model.openDirections() } label: {
                        VStack(alignment: .leading, spacing: 1) {
                            line
                            if let minutes = model.travelMinutes { travelTime(minutes) }
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .contextMenu {
                        Toggle("Show time by car (asks Apple Maps)", isOn: Binding(
                            get: { UserDefaults.standard.bool(forKey: CountdownTravel.drivingTime) },
                            set: { model.showDrivingTime($0) }
                        ))
                    }
                    .help("Directions in Maps: \(shown.placeFull ?? place)")
                    .accessibilityLabel("Location: \(shown.placeFull ?? place)"
                        + (model.travelMinutes.map { ", \(CountdownTravel.line($0))" } ?? ""))
                    .accessibilityHint("Opens directions in Maps")
                } else {
                    line
                        .help(shown.placeFull ?? place)
                        .accessibilityLabel("Location: \(shown.placeFull ?? place)")
                }
            }
        }
        switch form {
        case .done:
            HStack(spacing: 8) {
                gnome
                Text(shown.line).font(.system(size: 12.5)).fixedSize()
            }
            .padding(.trailing, 8)
        case .pill:
            HStack(spacing: 4) {
                Button { model.toggleOpen() } label: {
                    HStack(spacing: 6) {
                        gnome
                        digits
                        if let minutes = model.travelMinutes { travelTime(minutes) }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open countdown, \(shown.countdown)")
                icons
            }
        case .grown, .top:
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 6) {
                    Button { model.toggleOpen() } label: {
                        HStack(alignment: form == .top ? .bottom : .center, spacing: 9) {
                            gnome
                            VStack(alignment: .leading, spacing: 1) {
                                headline
                                detail
                            }
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            digits
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    icons
                }
                answers(object, shown)
            }
        case .centre:
            ZStack(alignment: .topTrailing) {
                VStack(spacing: 8) {
                    Button { model.toggleOpen() } label: {
                        VStack(spacing: 4) {
                            gnome
                            digits
                            headline
                            detail
                        }
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    answers(object, shown)
                }
                icons
            }
        }
    }

    /// The choices, the setup line or the one button row, and the small line under them.
    @ViewBuilder private func answers(_ object: AttentionObject, _ shown: AttentionPresentation) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(model.parts, id: \.self) { part in
                switch part {
                case .choice: if let choice = model.choice { choices(choice, object, shown) }
                case .setup: if let setup = model.setup { setupRow(setup) }
                case .row:
                    row(object)
                    if let ended = model.endedBelow { endsRunning(object, ended) }
                case .question: if let question = model.question { overlap(question) }
                case .unnamed: unnamed()
                case .either: row((object.either ?? []).filter { !$0.more }, more: object.row.contains(where: \.more))
                }
            }
            if model.question == nil, let also = shown.also { other(also, object) }
            if let followed = object.followed {
                Text(followed).font(.system(size: 12)).foregroundStyle(palette.sub).fixedSize(horizontal: false, vertical: true)
            }
            if let problem = model.problem {
                Text(problem).font(.system(size: 12)).foregroundStyle(palette.sub)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var icons: some View {
        HStack(spacing: 4) {
            if model.showsSound {
                icon(model.muted ? "speaker.slash.fill" : "speaker.wave.2.fill",
                     label: model.muted ? "Unmute this countdown" : "Mute this countdown",
                     value: model.muted ? "Muted" : "Sound on", on: model.muted) { Task { await model.toggleMute() } }
            }
            icon("xmark", label: "Hide", on: false) { model.close() }
        }
    }

    private func icon(_ symbol: String, label: String, value: String? = nil, on: Bool,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(on ? Color.countdown(0x201300) : palette.ink)
                .frame(width: 30, height: 30)
                .background(on ? CountdownPalette.amber : palette.button, in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(label)
        .accessibilityLabel(label)
        .accessibilityValue(value ?? "")
    }

    private enum Weight { case plain, go, warn }

    /// The time by car, beside the address or in the pill: a car and "14 min by car".
    private func travelTime(_ minutes: Int) -> some View {
        HStack(spacing: 3) {
            Image(systemName: "car.fill").font(.system(size: 10, weight: .semibold))
            Text(CountdownTravel.line(minutes)).font(.system(size: 12))
        }
        .foregroundStyle(palette.sub)
        .fixedSize()
    }

    private func button(_ title: String, _ weight: Weight = .plain, enabled: Bool = true, symbol: String? = nil,
                        action: @escaping () async -> Void) -> some View {
        let hat = Color.countdownHat(model.object?.speaker.hat ?? "")
        return Button { Task { await action() } } label: {
            if let symbol {
                HStack(spacing: 4) {
                    Image(systemName: symbol).font(.system(size: 12, weight: .semibold))
                    Text(title)
                }
            } else {
                Text(title)
            }
        }
            .buttonStyle(CountdownButtonStyle(
                fill: weight == .go ? hat : weight == .warn ? CountdownPalette.red : palette.button,
                text: weight == .plain ? palette.ink : .white))
            .disabled(!enabled || model.busy)
    }

    /// Instead of buttons that cannot work: what is missing and, where there is one, the way to fix it.
    private func setupRow(_ setup: CountdownSetup) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(setup.line).font(.system(size: 12.5)).foregroundStyle(palette.sub)
                .fixedSize(horizontal: false, vertical: true)
            if let title = setup.button { button(title, .go) { model.openSetup() } }
        }
    }

    /// That going to the next one ends the running one too, and the button that only ends it.
    private func endsRunning(_ object: AttentionObject, _ ended: AttentionChoice) -> some View {
        HStack(spacing: 6) {
            let title = object.current?.title ?? ""
            Text(model.unnamed ? "" : "Join or On my way ends "
                 + (AttentionPresentation.plain(title) == AttentionObject.thisMeeting
                    ? "this meeting" + AttentionPresentation.age(title) : AttentionPresentation.short(title)))
                .font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            button(AttentionWords.text(ended.word) ?? "") { await model.press(ended) }.fixedSize()
        }
    }

    /// Several meetings without a title: no button about one of them before the person sees which is which.
    private func unnamed() -> some View {
        HStack(spacing: 6) {
            Text(model.unnamedLine).font(.system(size: 13.5, weight: .semibold))
            Spacer(minLength: 0)
            button("Show", model.parts.first == .unnamed ? .go : .plain, symbol: "eye") { model.reveal() }.fixedSize()
                .accessibilityLabel("Show which meetings")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A message before an audience: what it says without a name, and the way to see it. Sending comes after that.
    @ViewBuilder private func veiledMessage(_ words: String, back: String, close: @escaping () -> Void) -> some View {
        message("Who gets it is hidden", words)
        HStack(spacing: 6) {
            button("Show", .go, symbol: "eye") { model.reveal() }.accessibilityLabel("Show the message")
            button(back) { close() }
        }
    }

    /// Which one do you go to? All of them, each with its own acts; once chosen, what about the others.
    private func overlap(_ overlap: AttentionOverlap) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(overlap.decided ? "What about the rest? Nothing is sent before you see it." : "Which one do you go to?")
                .font(.system(size: 13.5, weight: .semibold))
            ForEach(overlap.decided ? overlap.options.filter(\.unsettled) : overlap.options) { option in
                self.option(option)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func option(_ option: AttentionOverlap.Option) -> some View {
        func clock(_ epoch: Int) -> String {
            Date(timeIntervalSince1970: TimeInterval(epoch)).formatted(date: .omitted, time: .shortened)
        }
        return VStack(alignment: .leading, spacing: 5) {
            Text(option.title).font(.system(size: 13.5, weight: .semibold)).lineLimit(2)
            Text("\(clock(option.start)) – \(clock(option.end))" + (option.placeLine.map { " · \($0)" } ?? ""))
                .font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(1)
            if !option.facts.isEmpty { Text(option.facts).font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(1) }
            if let why = option.why.flatMap(AttentionWords.why), !option.aside { Text(why).font(.system(size: 12)) }
            if let held = model.optionDraft, held.id == option.id, model.veilsMessage {
                veiledMessage(CountdownForm.nameless(held.act), back: "Not now") { model.keepOption() }
            } else if let held = model.optionDraft, held.id == option.id {
                message(held.act == .decline ? "Your calendar answers \"declined\". To \(held.draft.to):" : Self.heading(held.draft),
                        held.draft.text)
                HStack(spacing: 6) {
                    button(held.act == .decline ? "Decline" : "Send", held.act == .decline ? .warn : .go) { await model.sendOption(option) }
                    button("Not now") { model.keepOption() }
                }
            } else {
                let acts = option.row.filter { !$0.more }
                ForEach(Array(stride(from: 0, to: acts.count, by: 2)), id: \.self) { index in
                    HStack(spacing: 6) {
                        ForEach(acts[index..<min(index + 2, acts.count)]) { choice in
                            button(AttentionWords.text(choice.word) ?? "", choice.primary ? .go : .plain,
                                   symbol: CountdownForm.symbol(choice.word)) { await model.press(choice, on: option) }
                                .accessibilityLabel(CountdownForm.name(choice, option.title))
                        }
                    }
                }
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(palette.sub.opacity(0.35)))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(option.title)
    }

    /// The one button row, exactly hz's: its order, its one filled button, the rest behind More.
    private func row(_ object: AttentionObject) -> some View {
        row(model.offered(object.row).filter { !$0.more }, more: object.row.contains(where: \.more))
    }

    private func row(_ choices: [AttentionChoice], more: Bool) -> some View {
        HStack(spacing: 6) {
            ForEach(choices) { choice in
                if choice.enabled {
                    button(AttentionWords.text(choice.word) ?? "", choice.primary ? .go : .plain,
                           symbol: CountdownForm.symbol(choice.word)) { await model.press(choice) }
                } else {
                    note(AttentionWords.text(choice.word) ?? "")
                }
            }
            if more { self.more(open: false) }
        }
    }

    /// The acts behind More, in rows of two, with the way back.
    private func behind(_ object: AttentionObject) -> some View {
        let acts = model.offered(object.row).filter(\.more)
        return VStack(spacing: 6) {
            ForEach(Array(stride(from: 0, to: acts.count, by: 2)), id: \.self) { index in
                HStack(spacing: 6) {
                    ForEach(acts[index..<min(index + 2, acts.count)]) { choice in
                        let muted = choice.known == .mute && model.muted
                        button(muted ? "Sound on" : AttentionWords.text(choice.word) ?? "",
                               symbol: CountdownForm.symbol(choice.word)) { await model.press(choice) }
                    }
                    if index + 2 >= acts.count { more(open: true) }
                }
            }
            if model.offersTitles {
                button(model.titlesHidden ? "Show titles for this meeting" : "Hide titles for this meeting",
                       symbol: model.titlesHidden ? "eye" : "eye.slash") { model.toggleTitles() }
            }
        }
    }

    private func more(open: Bool) -> some View {
        Button { model.toggleMore() } label: {
            Image(systemName: open ? "chevron.up" : "ellipsis").font(.system(size: 13.5, weight: .semibold))
        }
        .buttonStyle(CountdownButtonStyle(fill: palette.button, text: palette.ink, width: CountdownForm.iconWidth - 16))
        .help(open ? "Back" : "More")
        .accessibilityLabel(open ? "Back" : "More")
    }

    /// A quiet note in Join's place: the struck-through video icon, its words in the tooltip and for VoiceOver.
    private func note(_ text: String) -> some View {
        Image(systemName: "video.slash")
            .font(.system(size: 13.5, weight: .semibold))
            .foregroundStyle(palette.sub)
            .frame(width: CountdownForm.iconWidth, height: 36)
            .help(text)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
    }

    /// The other meeting at the same time, or the unanswered one after this: one quiet line with its own Join.
    private func other(_ line: String, _ object: AttentionObject) -> some View {
        HStack(spacing: 6) {
            Text(line).font(.system(size: 12)).foregroundStyle(palette.sub).lineLimit(1).truncationMode(.tail)
            Spacer(minLength: 0)
            if object.also?.joinURL != nil, model.setup == nil, !model.unnamed {
                Button(AttentionWords.text("join") ?? "Join") { Task { await model.joinOther() } }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .semibold))
                    .underline()
                    .disabled(model.busy)
                    .accessibilityLabel("Join \(object.also?.title ?? "")")
            }
        }
        .help(object.also?.title ?? "")
    }

    @ViewBuilder private func choices(_ choice: CountdownChoice, _ object: AttentionObject,
                                      _ shown: AttentionPresentation) -> some View {
        let next = object.next?.title ?? "(no title)"
        let follow = object.mode == .meetFollow
        switch choice {
        case .more: behind(object)
        case .hide:
            HStack(spacing: 6) {
                button("Hide for now") { model.hideUntilNextStep() }
                if object.allows(.skip) { button("Hide for this meeting") { await model.skip() } }
            }
        case .late, .extend:
            VStack(alignment: .leading, spacing: 7) {
                Text(choice == .late ? "Running late by" : follow ? "Stay longer by" : "Extend by")
                    .font(.system(size: 13.5, weight: .semibold))
                HStack(spacing: 6) {
                    ForEach(choice == .late ? AttentionAction.minuteChoices : object.longer, id: \.self) { value in
                        Button("\(value)") { Task { await model.pick(value) } }
                            .buttonStyle(CountdownButtonStyle(fill: model.minutes == value ? palette.ink : palette.button,
                                                              text: model.minutes == value ? palette.glass : palette.ink))
                            .accessibilityAddTraits(model.minutes == value ? .isSelected : [])
                    }
                    Text("min").font(.system(size: 12.5)).foregroundStyle(palette.sub)
                }
                if model.tells, model.draft != nil, model.veilsMessage {
                    // Shown below, with the way to see it.
                } else if model.tells {
                    message(model.draft.map { Self.heading($0) } ?? "Preview", model.draft?.text ?? waiting)
                } else {
                    let end = object.end(longer: model.minutes, now: model.now)
                    let told = object.aside(longer: model.minutes, end: end.formatted(date: .omitted, time: .shortened))
                    message(told.heading, told.line)
                }
                if choice == .extend, let price = object.prices?.first(where: { $0.minutes == model.minutes }) {
                    Text(price.line).font(.system(size: 12.5))
                }
                if model.tells, model.draft != nil, model.veilsMessage {
                    veiledMessage(choice == .late ? "You are \(model.minutes) min late." : "You stay \(model.minutes) min longer.",
                                  back: "Cancel") { model.dismiss() }
                } else {
                    HStack(spacing: 6) {
                        button(choice == .late ? "Send" : follow && model.tells ? "Send and extend" : "Extend", .go,
                               enabled: !model.tells || model.draft != nil) { await model.send() }
                        button("Cancel") { model.dismiss() }
                    }
                }
            }
        case .onmyway, .tell:
            VStack(alignment: .leading, spacing: 7) {
                Text(choice == .tell ? "Tell them you're coming to \(next)" : "On my way to \(next)").font(.system(size: 13.5, weight: .semibold))
                if model.draft != nil, model.veilsMessage {
                    veiledMessage(CountdownForm.nameless(.onmyway), back: "Cancel") { model.dismiss() }
                } else {
                    message(model.draft.map { Self.heading($0) } ?? "Preview", model.draft?.text ?? waiting)
                    HStack(spacing: 6) {
                        button("Send", .go, enabled: model.draft != nil) { await model.send() }
                        button("Cancel") { model.dismiss() }
                    }
                }
            }
        case .decline:
            VStack(alignment: .leading, spacing: 7) {
                Text("Decline \(next)?").font(.system(size: 13.5, weight: .semibold))
                if model.draft != nil, model.veilsMessage {
                    veiledMessage(CountdownForm.nameless(.decline), back: "Keep") { model.dismiss() }
                } else {
                    message("Your calendar answers \"declined\"." + (model.draft.map { " To \($0.to):" } ?? ""),
                            model.draft?.text ?? waiting)
                    HStack(spacing: 6) {
                        button("Decline", .warn, enabled: model.draft != nil) { await model.send() }
                        button("Keep") { model.dismiss() }
                    }
                }
            }
        }
    }

    /// Who gets it and under which subject: all of it is sent.
    private static func heading(_ draft: AttentionDraft) -> String {
        "To \(draft.to)" + (draft.subject.map { $0.isEmpty ? "" : " · \($0)" } ?? "")
    }

    private var waiting: String { model.problem == nil ? "Preparing the message…" : "No message yet." }

    private func message(_ heading: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(heading).font(.system(size: 11.5)).foregroundStyle(palette.sub)
            Text(text).font(.system(size: 13))
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.leading, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .leading) {
            Rectangle().fill(Color.countdownHat(model.object?.speaker.hat ?? "")).frame(width: 3)
        }
    }
}

private extension View {
    /// The small still card of an invitation and of what became of its answer.
    func invitationCard(_ palette: CountdownPalette) -> some View {
        let shape = RoundedRectangle(cornerRadius: 20)
        return frame(maxWidth: .infinity, alignment: .leading)
            .foregroundStyle(palette.ink)
            .padding(CountdownForm.grown.inset())
            .frame(width: 344)
            .fixedSize(horizontal: false, vertical: true)
            .background(palette.glass, in: shape)
            .overlay { shape.strokeBorder(palette.edge, lineWidth: 1) }
            .padding(6)
            .privacySensitive()
    }
}

// MARK: - The window

/// Floats over other apps and never takes the keyboard or activates Heinzel.
class CountdownWindow: NSPanel {
    init() {
        super.init(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isFloatingPanel = true
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        animationBehavior = .none
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// A button works on the first click although Heinzel is not the active app.
final class CountdownHostingView: NSHostingView<CountdownView> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Reads hz, counts every second and keeps the window and sounds in step with the model.
@MainActor
final class CountdownPanelController {
    let model: CountdownModel
    private let sounder: CountdownSounder
    private let window = CountdownWindow()
    private let host: CountdownHostingView
    private var ticking: Task<Void, Never>?
    private var polling: Task<Void, Never>?
    private var observers: [NSObjectProtocol] = []

    init(model: CountdownModel, sounder: CountdownSounder = CountdownSounder()) {
        self.model = model
        self.sounder = sounder
        host = CountdownHostingView(rootView: CountdownView(model: model))
        window.contentView = host
    }

    func start() {
        guard ticking == nil else { return }
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        model.locked = session?["CGSSessionScreenIsLocked"] as? Bool ?? false
        for (name, locked) in [("com.apple.screenIsLocked", true), ("com.apple.screenIsUnlocked", false)] {
            observers.append(DistributedNotificationCenter.default().addObserver(
                forName: Notification.Name(name), object: nil, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated {
                        self?.model.locked = locked
                        self?.update()
                    }
                })
        }
        polling = Task { [weak self] in
            while !Task.isCancelled, let self {
                await model.refresh()
                try? await Task.sleep(for: .seconds(AttentionClient.pollInterval(model.object)))
            }
        }
        ticking = Task { [weak self] in
            while !Task.isCancelled, let self {
                model.tick()
                update()
                try? await Task.sleep(for: .seconds(1))
            }
        }
        observe()
    }

    func stop() {
        ticking?.cancel()
        polling?.cancel()
        (ticking, polling) = (nil, nil)
        observers.forEach(DistributedNotificationCenter.default().removeObserver)
        observers = []
        sounder.update(nil)
        window.orderOut(nil)
    }

    /// A click changes the model between two ticks: follow it at once.
    private func observe() {
        withObservationTracking {
            _ = (model.invited, model.pendingAnswer?.at, model.declining, model.inCall, model.answered?.at, model.revealed, model.form, model.look, model.windowShown, model.choice, model.draft, model.problem, model.muted, model.setup, model.showsSound, model.calendarStatusLine, model.showsCalendarStatus)
        } onChange: { [weak self] in
            Task { @MainActor in
                guard let self, self.ticking != nil else { return }
                self.update()
                self.observe()
            }
        }
    }

    private func update() {
        // A call keeps the window, as in the prototype, but never a sound.
        sounder.update(model.presentation, inCall: model.inCall)
        guard model.windowShown, let form = model.form else { return window.orderOut(nil) }
        host.layoutSubtreeIfNeeded()
        let item = NSApp.windows.first { $0.className.contains("NSStatusBarWindow") }
        guard let screen = item?.screen ?? NSScreen.main else { return }
        let frame = form.frame(size: host.fittingSize, visible: screen.visibleFrame, anchor: item?.frame.midX)
        if window.frame != frame {
            let animate = window.isVisible && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
            window.setFrame(frame, display: true, animate: animate)
        }
        if !window.isVisible { window.orderFrontRegardless() }
    }
}
#endif
