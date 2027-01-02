#if os(macOS)
import AppKit
import SwiftUI

// MARK: - What hz serves

/// One alert as `hz heinzel alerts` names it (ADR 0245).
struct AlertItem: Decodable, Equatable, Identifiable {
    struct Screen: Decodable, Equatable {
        let html: String?
        let detail: String
        let show_open: Bool
        let choose_snooze: Bool
        let counters: [Counter]?
    }
    struct Counter: Decodable, Equatable {
        let label: String
        let buttons: [Change]
        struct Change: Decodable, Equatable {
            let label: String
            let mode: String
            let by: Int
            var title: String {
                let sign = mode == "set" ? "=" : (by >= 0 ? "+" : "")
                return "\(label) \(sign)\(by)"
            }
        }
    }
    struct Counts: Decodable, Equatable {
        let version: Int
        let values: [Int]
    }
    var counts: Counts?

    var screen: Screen?
    struct Piece: Decodable, Equatable {
        let writer: String
        let line: String
        let at: String
    }

    struct Appearance: Decodable, Equatable {
        var age: String?
        var build: String?
        var beard: String?
        var hat: String?
        var shirt: String?
        var hat_kind: String?
        var hair: String?
        var hair_style: String?
        var pattern: String?
        var trousers: String?
        var boots: String?
        var accessories: [String]?

        /// The parts the picture takes by the name hz has for them.
        var parts: [String: String] {
            ["hat_kind": hat_kind, "hair": hair, "hair_style": hair_style, "pattern": pattern, "trousers": trousers,
             "boots": boots].compactMapValues { $0 }
        }
    }

    let alert_id: String
    let name: String
    let appearance: Appearance
    let title: String
    let line: String
    let writer: String?
    let opens: String
    let route: String
    let at: String
    let notice: String?
    let before: [Piece]
    let more: Int

    var id: String { alert_id }

    /// A chat and a topic are talks; anything else is just opened.
    var openWords: String { opens == "chat" || opens.hasPrefix("topic:") ? "Open the talk" : "Open" }

    /// When it happened, as the person's clock says it; nothing for a text that is no time.
    var moment: String {
        let form = ISO8601DateFormatter()
        var when = form.date(from: at)
        if when == nil {
            form.formatOptions.insert(.withFractionalSeconds)
            when = form.date(from: at)
        }
        guard let when else { return "" }
        let time = when.formatted(date: .omitted, time: .shortened)
        return Calendar.current.isDateInToday(when) ? time
            : "\(when.formatted(.dateTime.weekday(.wide).day().month(.abbreviated))), \(time)"
    }

    var look: CountdownLook {
        CountdownLook(name: name, age: appearance.age ?? "grown", build: appearance.build ?? "regular",
                      beard: appearance.beard, hat: appearance.hat, shirt: appearance.shirt,
                      accessories: appearance.accessories ?? [], parts: appearance.parts).sanitized
    }

    /// What moves the buttons when it changes.
    var shape: String { "\(alert_id) \(at) \(before.count)" }
}

private struct AlertsAnswer: Decodable {
    let up: [AlertItem]
    /// The person's "Hide titles", served with the words it is about; an hz from before says nothing.
    var hide_titles: Bool?
}

enum AlertPress: String {
    case open, later
    case gotIt = "got-it"
}

struct AlertWiring {
    /// A request of the selected workspace's signed-in page: path, JSON body, whether to POST; nil when hz can't be
    /// asked or said no.
    var request: @MainActor (_ path: String, _ body: String?, _ post: Bool) async -> Data?
    /// Brings the workspace forward at the place hz named.
    var open: @MainActor (_ route: String) -> Void
    /// Whether others see this screen: then only who has something is said.
    var veiled: @MainActor () -> Bool
    /// Whether the window of a meeting stands: then this one waits.
    var waits: @MainActor () -> Bool
    /// Whether somebody used this Mac lately: only then does a window that stands count as seen.
    var present: @MainActor () -> Bool
}

// MARK: - Model

@MainActor @Observable
final class AlertModel {
    /// So long no press counts: one that was on its way when the window came was meant for something else.
    static let shield: TimeInterval = 0.7
    static let poll: TimeInterval = 5
    /// So many looks without an answer before what stands goes: one that failed must not make the window blink.
    static let lost = 3

    private(set) var up: [AlertItem] = []
    /// Coming back from the lock screen, the buttons rest again: a press on its way was meant for that screen.
    var locked = false {
        didSet { if oldValue && !locked { rest() } }
    }
    private(set) var veiled = false
    /// "Hide titles" as the last answer of hz said it.
    private var hides = false
    private(set) var waiting = false
    private(set) var ready = false
    private(set) var busy = false

    private let wiring: AlertWiring
    private let clock: () -> Date
    private var readyAt: Date?
    private var missed = 0
    private var said: Set<String> = []
    private var revision = 0

    init(wiring: AlertWiring, clock: @escaping () -> Date = Date.init) {
        self.wiring = wiring
        self.clock = clock
    }

    /// One window holds everything that is up. It stays away while the screen is locked or a meeting's window stands.
    var windowShown: Bool { !up.isEmpty && !locked && !waiting }

    func tick() {
        let privateScreen = hides || wiring.veiled()
        if privateScreen != veiled { rest() }
        veiled = privateScreen
        let held = wiring.waits()
        if waiting && !held { rest() }  // it comes back: its buttons rest again
        waiting = held
        if let readyAt, clock() >= readyAt {
            self.readyAt = nil
            ready = true
        }
    }

    private func rest() {
        ready = false
        readyAt = clock().addingTimeInterval(Self.shield)
    }

    func refresh() async {
        let before = revision
        let data = await wiring.request("/api/heinzel/alerts", nil, false)
        guard before == revision, !busy else { return }  // a press was answered meanwhile: this look is old
        take(data)
        await acknowledge()
    }

    private func take(_ data: Data?) {
        guard let data, let now = try? JSONDecoder().decode(AlertsAnswer.self, from: data) else {
            missed += 1
            if missed >= Self.lost { apply([]) }
            return
        }
        missed = 0
        keep(now)
    }

    /// Whether others may read it is settled before the words are taken.
    private func keep(_ now: AlertsAnswer) {
        hides = now.hide_titles ?? false
        tick()
        apply(now.up)
    }

    private func apply(_ now: [AlertItem]) {
        if now.map(\.shape) != up.map(\.shape) { rest() }
        up = now
    }

    /// Seen here, so neither the Mac nor a phone says it again; not while the window stays away, and not while nobody
    /// is at this Mac: the phone must still reach them.
    func acknowledge() async {
        tick()
        guard windowShown, wiring.present() else { return }
        let ids = up.compactMap(\.notice).filter { !said.contains($0) && $0.wholeMatch(of: /[A-Za-z0-9_-]+/) != nil }
        guard !ids.isEmpty else { return }
        said.formUnion(ids)
        _ = await wiring.request("/api/system/notify/ack?ids=" + ids.joined(separator: ","), nil, true)
    }

    private func answer(_ ids: [String], _ press: AlertPress, minutes: Int? = nil, alsoLater: [String] = []) async -> Bool {
        var request: [String: Any] = ["alert_ids": ids, "answer": press.rawValue]
        if let minutes { request["minutes"] = minutes }
        if !alsoLater.isEmpty { request["also_later"] = alsoLater }
        return await submit("/api/heinzel/answer-alerts", request)
    }

    private func submit(_ path: String, _ request: [String: Any]) async -> Bool {
        let body = try? JSONSerialization.data(withJSONObject: request)
        guard let body, let data = await wiring.request(path, String(decoding: body, as: UTF8.self), true),
              let now = try? JSONDecoder().decode(AlertsAnswer.self, from: data) else { return false }
        revision += 1
        keep(now)
        return true
    }

    /// What others may read of the list: nothing before them.
    var shown: [AlertItem] { veiled ? [] : up }

    /// Who has something; before others it is all that is said.
    var heading: String {
        if up.count == 1 { return "\(up[0].name) has something for you" }
        guard veiled else { return "\(up.count) things you asked to be alerted to" }
        var names: [String] = []
        for name in up.map(\.name) where !names.contains(name) { names.append(name) }
        return "\(ListFormatter.localizedString(byJoining: names)) \(names.count == 1 ? "has" : "have") something for you"
    }

    /// Later or Got it, for everything that is up. None of them is a yes to anything.
    func say(_ press: AlertPress) async {
        guard ready, !busy, windowShown else { return }
        busy = true
        _ = await answer(up.map(\.id), press)
        busy = false
    }

    /// The selection is only a draft until the person presses Snooze on that same visible alert.
    func snooze(_ alert: AlertItem, minutes: Int) async {
        tick()
        guard ready, windowShown, !veiled, !busy, up.contains(alert), alert.screen?.choose_snooze == true,
              [5, 10, 15, 30].contains(minutes) else { return }
        busy = true
        _ = await answer([alert.id], .later, minutes: minutes)
        busy = false
    }

    /// Only the server knows what this control does. A duplicate press has the old version.
    func count(_ alert: AlertItem, counter: Int, button: Int) async {
        tick()
        guard ready, windowShown, !veiled, !busy, up.contains(alert), let counts = alert.counts,
              let controls = alert.screen?.counters, controls.indices.contains(counter),
              controls[counter].buttons.indices.contains(button) else { return }
        busy = true
        let ok = await submit("/api/heinzel/press-alert-button", [
            "alert_id": alert.id, "counter": counter, "button": button, "version": counts.version
        ])
        busy = false
        if !ok { await refresh() }
    }

    /// Goes to one alert's place; the others would cover it, so they are back in ten minutes.
    func open(_ alert: AlertItem) async {
        guard ready, windowShown, !busy, up.contains(alert), veiled || alert.screen?.show_open != false else { return }
        busy = true
        let others = up.map(\.id).filter { $0 != alert.id }
        if await answer([alert.id], .open, alsoLater: others) { wiring.open(alert.route) }
        busy = false
    }
}

// MARK: - The window's content

/// As high as its content, up to `height`; more than that is offered no further room.
private struct Capped: Layout {
    let height: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        subviews.first?.sizeThatFits(ProposedViewSize(width: proposal.width, height: height)) ?? .zero
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, proposal: ProposedViewSize(width: bounds.width, height: height))
    }
}

struct AlertView: View {
    let model: AlertModel
    var art: CountdownArt = .shared
    @Environment(\.colorScheme) private var scheme

    private var palette: CountdownPalette { CountdownPalette(scheme) }

    /// Above this height the list scrolls, so the buttons stay on a small display.
    static let listHeight: CGFloat = 320

    var body: some View {
        if let first = model.up.first {
            let alone = model.up.count == 1
            let shape = RoundedRectangle(cornerRadius: 20)
            VStack(spacing: 12) {
                if let figure = art.image(first.look, pose: .waiting, view: .full) {
                    Image(nsImage: figure).resizable().scaledToFit().frame(height: alone ? 140 : 80).accessibilityHidden(true)
                } else {
                    CountdownHeinzel(size: alone ? 72 : 48, hat: .countdownHat(""))
                }
                Text(verbatim: model.heading).font(.system(size: 13.5, weight: .semibold))
                    .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
                if !model.shown.isEmpty { list(alone: alone) }
                HStack(spacing: 6) {
                    if !alone || model.veiled || first.screen?.choose_snooze != true {
                        button("Snooze 10 min") { await model.say(.later) }.help("It comes back in 10 minutes")
                    }
                    button("Got it") { await model.say(.gotIt) }
                    if alone && (model.veiled || first.screen?.show_open != false) {
                        button(model.veiled ? "Open" : first.openWords, main: true) { await model.open(first) }
                    }
                }
            }
            .foregroundStyle(palette.ink)
            .padding(18)
            .frame(width: 400)
            .fixedSize(horizontal: false, vertical: true)
            .background(palette.glass, in: shape)
            .overlay { shape.strokeBorder(CountdownPalette.amber, lineWidth: 2) }
            .padding(6)
            .privacySensitive()
            .accessibilityElement(children: .contain)
            .accessibilityLabel(model.heading)
        }
    }

    @ViewBuilder private func list(alone: Bool) -> some View {
        let rows = VStack(spacing: 10) {
            ForEach(model.shown) { alert in
                if !alone { Divider() }
                row(alert, alone: alone)
            }
        }
        Capped(height: Self.listHeight) {
            ViewThatFits(in: .vertical) {
                rows
                ScrollView { rows }
            }
        }
    }

    private func row(_ alert: AlertItem, alone: Bool) -> some View {
        let side: HorizontalAlignment = alone ? .center : .leading
        return HStack(alignment: .top, spacing: 10) {
            VStack(alignment: side, spacing: 4) {
                Text(verbatim: alert.title).font(.system(size: alone ? 19 : 13.5, weight: .semibold))
                if let writer = alert.writer, !alert.before.isEmpty {
                    quote(writer, alert.line)
                    ForEach(Array(alert.before.enumerated()), id: \.offset) { quote($0.element.writer, $0.element.line) }
                    if alert.more > 0 { small("and \(alert.more) more") }
                } else if let writer = alert.writer, !alert.line.isEmpty {
                    // Words of others stand in quotes under their writer's name.
                    small("\(writer) writes:")
                    Text(verbatim: "“\(alert.line)”").font(.system(size: 13))
                } else if !alert.line.isEmpty {
                    Text(verbatim: alert.line).font(.system(size: 13))
                }
                if let detail = alert.screen?.detail, !detail.isEmpty {
                    Text(verbatim: detail).font(.system(size: 13))
                }
                if let html = alert.screen?.html, !html.isEmpty {
                    AlertMarkup(html: html).id(alert.id).frame(height: 180)
                        .accessibilityLabel(Text(verbatim: alert.title))
                }
                small(alone ? alert.moment : "\(alert.name), \(alert.moment)")
                if let counts = alert.counts, let counters = alert.screen?.counters {
                    AlertCounters(model: model, alert: alert, counters: counters, values: counts.values)
                }
                if alert.screen?.choose_snooze == true {
                    AlertSnooze(model: model, alert: alert).id(alert.id)
                }
            }
            .multilineTextAlignment(alone ? .center : .leading)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: Alignment(horizontal: side, vertical: .top))
            if !alone && alert.screen?.show_open != false { button(alert.openWords) { await model.open(alert) }.fixedSize() }
        }
    }

    private func quote(_ writer: String, _ line: String) -> some View {
        Text(verbatim: "\(writer): “\(line)”").font(.system(size: 13))
    }

    private func small(_ words: String) -> some View {
        Text(verbatim: words).font(.system(size: 12)).foregroundStyle(palette.sub)
    }

    private func button(_ title: String, main: Bool = false, action: @escaping () async -> Void) -> some View {
        Button { Task { await action() } } label: { Text(verbatim: title) }
            .buttonStyle(CountdownButtonStyle(fill: main ? .countdownHat("") : palette.button,
                                              text: main ? .white : palette.ink))
            .disabled(!model.ready || model.busy)
    }
}

private struct AlertCounters: View {
    let model: AlertModel
    let alert: AlertItem
    let counters: [AlertItem.Counter]
    let values: [Int]

    var body: some View {
        ForEach(counters.indices, id: \.self) { index in
            if values.indices.contains(index) {
                let counter = counters[index]
                VStack(spacing: 6) {
                    Text(verbatim: "\(counter.label)  \(values[index])")
                        .font(.headline).monospacedDigit()
                    ViewThatFits(in: .horizontal) {
                        HStack { actions(index, counter) }.fixedSize()
                        VStack { actions(index, counter) }
                    }
                }
                .padding(8)
                .background(.quaternary, in: RoundedRectangle(cornerRadius: 8))
                .disabled(!model.ready || model.busy)
            }
        }
    }

    private func actions(_ index: Int, _ counter: AlertItem.Counter) -> some View {
        ForEach(counter.buttons.indices, id: \.self) { button in
            Button {
                Task { await model.count(alert, counter: index, button: button) }
            } label: {
                Text(verbatim: counter.buttons[button].title).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

private struct AlertSnooze: View {
    let model: AlertModel
    let alert: AlertItem
    @State private var minutes = 10

    var body: some View {
        HStack {
            Picker("Snooze duration", selection: $minutes) {
                ForEach([5, 10, 15, 30], id: \.self) { Text("\($0) min").tag($0) }
            }
            .labelsHidden()
            .fixedSize()
            Button("Snooze") { Task { await model.snooze(alert, minutes: minutes) } }
        }
        .disabled(!model.ready || model.busy)
    }
}

// MARK: - The windows

/// The countdown's window, one on each screen. It never takes the keyboard by itself; after a click into it, Escape
/// means Later.
final class AlertWindow: CountdownWindow {
    var escape: (() -> Void)?

    override var canBecomeKey: Bool { true }

    override func keyDown(with event: NSEvent) {
        if event.keyCode != 53 { return super.keyDown(with: event) }
        if !event.isARepeat { escape?() }
    }

    override func cancelOperation(_ sender: Any?) { escape?() }
}

private final class AlertHostingView: NSHostingView<AlertView> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Asks hz through the open page and keeps one window on every screen in step with the model.
@MainActor
final class AlertPanelController {
    let model: AlertModel
    private var windows: [(window: AlertWindow, host: AlertHostingView)] = []
    private var ticking: Task<Void, Never>?
    private var polling: Task<Void, Never>?
    private var observers: [NSObjectProtocol] = []

    init(model: AlertModel) {
        self.model = model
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
                update()
                try? await Task.sleep(for: .seconds(AlertModel.poll))
            }
        }
        ticking = Task { [weak self] in
            while !Task.isCancelled, let self {
                await model.acknowledge()
                update()
                // Sooner while the buttons rest, so they wake on time.
                try? await Task.sleep(for: .seconds(model.windowShown && !model.ready ? AlertModel.shield : 1))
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
        windows.forEach { $0.window.orderOut(nil) }
        windows = []
    }

    /// A press changes the model between two ticks: follow it at once.
    private func observe() {
        withObservationTracking {
            _ = (model.up, model.windowShown, model.veiled)
        } onChange: { [weak self] in
            Task { @MainActor in
                guard let self, self.ticking != nil else { return }
                self.update()
                self.observe()
            }
        }
    }

    private func update() {
        guard model.windowShown else { return windows.forEach { $0.window.orderOut(nil) } }
        let screens = NSScreen.screens
        while windows.count > screens.count { windows.removeLast().window.orderOut(nil) }
        while windows.count < screens.count {
            let window = AlertWindow()
            let host = AlertHostingView(rootView: AlertView(model: model))
            window.contentView = host
            window.escape = { [weak self] in Task { await self?.model.say(.later) } }
            windows.append((window, host))
        }
        for (screen, each) in zip(screens, windows) {
            each.host.layoutSubtreeIfNeeded()
            let frame = CountdownForm.centre.frame(size: each.host.fittingSize, visible: screen.visibleFrame, anchor: nil)
            if each.window.frame != frame { each.window.setFrame(frame, display: true) }
            if !each.window.isVisible { each.window.orderFrontRegardless() }
        }
    }
}
#endif
