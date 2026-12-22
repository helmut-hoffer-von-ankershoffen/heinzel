#if os(iOS)
import ActivityKit
import CryptoKit
import Foundation
import SwiftUI
import UIKit
import UserNotifications

/// The app's side of Live Activities (ADR 0182). The meeting countdown starts one locally through `AttentionPhone`;
/// nothing else in a release build does: the feature `live_activities` is dark.
@MainActor
enum LiveActivityController {
    /// The address behind a Join tap, read from the sealed state of the activity it names.
    static func joinURL(_ id: String) -> URL? {
        Activity<MeetingActivity>.activities.first { $0.attributes.id == id }
            .flatMap { $0.attributes.open($0.content.state)?.joinURL }
    }

    private static let countdownPrefix = "countdown-"
    private static let startedKey = "attention.activity.started"

    /// The countdown object as the running activity holds it.
    static func countdown(_ id: String) -> AttentionObject? {
        Activity<MeetingActivity>.activities.first { $0.attributes.id == countdownPrefix + id }
            .flatMap { $0.attributes.open($0.content.state)?.attention }
    }

    /// Starts, updates or ends the countdown's activity so it matches `object`. A local start works only while the
    /// app is in front; one the person dismissed does not come back. `workspace` is the widgets' scope.
    static func show(_ object: AttentionObject?, workspace: String, defaults: UserDefaults = .standard) async {
        let id = object.map { countdownPrefix + $0.id }
        for activity in Activity<MeetingActivity>.activities
            where activity.attributes.id.hasPrefix(countdownPrefix) && activity.attributes.id != id {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        guard let object, let id, let entry = LiveDisplayKeyStore.current?.loadOrCreate(workspace: workspace)
        else { return }
        let all = Activity<MeetingActivity>.activities.filter { $0.attributes.id == id }
        let running = all.first { $0.activityState == .active || $0.activityState == .stale }
        let attributes = MeetingActivity(id: id, scope: running?.attributes.scope ?? entry.scope)
        let content = MeetingContent(
            title: String((object.next?.title ?? object.current?.title ?? "").prefix(120)),
            start: Double(object.nextStart ?? object.target), place: object.next?.place,
            join: object.next?.joinURL?.absoluteString, attention: object)
        let state: LiveSealedState
        do {
            state = try LiveSeal.seal(content, for: attributes.identity, key: entry.key)
        } catch {
            NSLog("Heinzel countdown: cannot seal: %@", String(describing: error))
            return
        }
        let update = ActivityContent(state: state, staleDate: CountdownPresentation.redraw(object))
        let dismissal = CountdownPresentation.dismissal(object, now: .now, grace: graceOverride(defaults))
        let live = AttentionPresentation(object).live && dismissal > .now
        let started = CountdownPresentation.Started(id: id, dismissal: dismissal)
        if running != nil {
            await change(id, to: update, live: live, dismissal: dismissal)
            return
        }
        // Ended by an earlier call (see `change`): the system removes it at its dismissal date, no app needed. It
        // cannot be updated, so a newer object replaces it, and an answer ends it. The system allows the new one while
        // the app is in front or runs one of the activity's buttons; otherwise the old one stays until its date.
        let ended = all.filter { $0.activityState == .ended }
        if let shown = ended.first {
            guard shown.attributes.open(shown.content.state)?.attention?.rev != object.rev else { return }
            let old = Set(ended.map(\.id))
            if !live {
                await endEnded(old, .after(Date.now.addingTimeInterval(CountdownPresentation.answerGrace)))
            } else if await start(attributes, update, dismissal: dismissal) {
                await endEnded(old, .immediate)
                defaults.set(started.stored, forKey: startedKey)
            }
        } else if live, CountdownPresentation.Started(defaults.string(forKey: startedKey))?
            .allows(id, until: dismissal, now: .now) ?? true {
            if await start(attributes, update, dismissal: dismissal) { defaults.set(started.stored, forKey: startedKey) }
        }
    }

    private nonisolated static func endEnded(_ ids: Set<String>, _ policy: ActivityUIDismissalPolicy) async {
        for activity in Activity<MeetingActivity>.activities where ids.contains(activity.id) {
            await activity.end(nil, dismissalPolicy: policy)
        }
    }

    /// Requests the activity and, at once, ends it with a dismissal date: the system keeps showing it, then removes
    /// it after the target plus the grace with the app closed. Nothing else on the device can end it on time. The price:
    /// the system draws it once, and the Dynamic Island shows only activities that are not ended.
    private nonisolated static func start(_ attributes: MeetingActivity, _ content: ActivityContent<LiveSealedState>,
                                          dismissal: Date) async -> Bool {
        do {
            let activity = try Activity.request(attributes: attributes, content: content, pushType: nil)
            await activity.end(content, dismissalPolicy: .after(dismissal))
            return true
        } catch {
            NSLog("Heinzel countdown: not started: %@", String(describing: error))
            return false
        }
    }

    private static func graceOverride(_ defaults: UserDefaults) -> TimeInterval? {
        #if DEBUG
        defaults.object(forKey: "HeinzelDemoGrace") == nil ? nil : defaults.double(forKey: "HeinzelDemoGrace")
        #else
        nil
        #endif
    }

    /// With no answer from hz: ends a countdown hz no longer serves, so it does not stay. One that hz extended
    /// meanwhile may start again.
    static func endExpired(now: Date, defaults: UserDefaults = .standard) async {
        for activity in Activity<MeetingActivity>.activities
            where activity.attributes.id.hasPrefix(countdownPrefix) {
            guard let object = activity.attributes.open(activity.content.state)?.attention,
                  CountdownPresentation.expiredOffline(object, now: now) else { continue }
            await activity.end(nil, dismissalPolicy: .immediate)
            if CountdownPresentation.Started(defaults.string(forKey: startedKey))?.id == activity.attributes.id { defaults.removeObject(forKey: startedKey) }
        }
    }

    /// Off the main actor: an activity is not sendable, so it is looked up and changed in one place.
    /// An activity that is ended cannot change again, and only an ended one has a dismissal date the system keeps with
    /// the app closed. So a live countdown shows its content and ends in the same call: it stays on the Lock Screen
    /// until `dismissal`. An answer leaves it for `CountdownPresentation.answerGrace` more seconds.
    private nonisolated static func change(_ id: String, to content: ActivityContent<LiveSealedState>, live: Bool,
                                           dismissal: Date) async {
        for activity in Activity<MeetingActivity>.activities
            where activity.attributes.id == id && (activity.activityState == .active || activity.activityState == .stale) {
            let until = live ? dismissal : Date.now.addingTimeInterval(CountdownPresentation.answerGrace)
            await activity.end(content, dismissalPolicy: .after(until))
        }
    }

    #if DEBUG
    private static let demoWorkspace = String(repeating: "0", count: 64)
    private static let demoSession = "hz-01J00000000000000000000000"

    /// `-HeinzelDemoActivity meeting|work` shows an example. `-HeinzelDemoPhase now|generic|done|waiting|end`
    /// picks another state; `-HeinzelDemoStartIn <seconds>` schedules the start (iOS 26).
    static func startDemoIfRequested(_ defaults: UserDefaults = .standard) async {
        if defaults.string(forKey: "HeinzelDemoActivity") == "countdown" {
            await countdownDemo(defaults)
            return
        }
        guard let kind = defaults.string(forKey: "HeinzelDemoActivity").flatMap(LiveKind.init(rawValue:)) else { return }
        let phase = defaults.string(forKey: "HeinzelDemoPhase") ?? ""
        let delay = defaults.double(forKey: "HeinzelDemoStartIn")
        await endAll()
        guard phase != "end" else { return }
        do {
            guard let entry = LiveDisplayKeyStore.current?.loadOrCreate(workspace: demoWorkspace) else {
                NSLog("Heinzel live demo: no display key")
                return
            }
            // A generic demo is sealed with a key this device does not keep.
            let sealing = phase == "generic" ? SymmetricKey(size: .bits256) : entry.key
            let now = Date.now
            switch kind {
            case .meeting:
                let start = now.addingTimeInterval(phase == "now" ? -30 : delay + 600)
                let attributes = MeetingActivity(id: "demo-meeting", scope: entry.scope)
                let state = try LiveSeal.seal(
                    MeetingContent(title: "Design review", start: start.timeIntervalSince1970, place: "Room Linden",
                                   join: "https://meet.example.com/design"),
                    for: attributes.identity, key: sealing
                )
                try request(attributes, state: state, stale: start, delay: delay, alert: "LIVE_MEETING_ALERT")
            case .work:
                let attributes = WorkActivity(id: "demo-work", scope: entry.scope)
                let shown = WorkContent.Phase(rawValue: phase) ?? .working
                let state = try LiveSeal.seal(
                    WorkContent(name: "Ada", session: demoSession, others: 2, doing: "Reading the quarterly figures",
                                since: now.addingTimeInterval(-95).timeIntervalSince1970, phase: shown,
                                result: shown == .waiting ? "Which of the two drafts?" : "The summary is ready"),
                    for: attributes.identity, key: sealing
                )
                try request(attributes, state: state, stale: now.addingTimeInterval(3600), delay: delay,
                            alert: "LIVE_WORK_ALERT")
            }
            NSLog("Heinzel live demo: requested %@ delay=%.0f", kind.rawValue, delay)
        } catch {
            NSLog("Heinzel live demo failed: %@", String(describing: error))
        }
    }

    /// `-HeinzelDemoActivity countdown -HeinzelDemoSituation free|none|follow -HeinzelDemoMinutes <left>`, with
    /// `-HeinzelDemoPhase going|gonext|end`: an invented object, shown and scheduled as the real one would be.
    private static func countdownDemo(_ defaults: UserDefaults) async {
        let situation = defaults.string(forKey: "HeinzelDemoSituation") ?? "follow"
        let phase = defaults.string(forKey: "HeinzelDemoPhase") ?? ""
        let minutes = defaults.object(forKey: "HeinzelDemoMinutes") == nil ? 10 : defaults.integer(forKey: "HeinzelDemoMinutes")
        let target = Int(Date.now.timeIntervalSince1970) + minutes * 60
        let mode: AttentionMode = situation == "free" ? .free : situation == "none" ? .meetNone : .meetFollow
        func object(_ mode: AttentionMode) -> AttentionObject {
            AttentionObject(
                id: "demo", rev: 1, mode: mode, target: target, nextStart: mode == .meetNone ? nil : target,
                current: mode == .free || mode == .going ? nil : .init(title: "Roadmap sync"),
                next: mode == .meetNone ? nil
                    : .init(title: "Supplier review", place: "Room Linde", join: "https://meet.example.com/x"),
                speaker: .init(name: "Mina", hat: "#0f766e"), told: false, muted: false, skip: false,
                can: mode == .free ? ["join", "onmyway", "late", "decline", "mute", "skip"]
                    : mode == .meetNone ? ["ended", "extend", "mute", "skip"]
                    : mode == .going ? ["join", "mute", "skip"] : ["gonext", "extend", "mute", "skip"])
        }
        await endAll()
        defaults.removeObject(forKey: startedKey)
        await AttentionNotifications.sync(nil, center: UNUserNotificationCenter.current())
        guard phase != "end" else { return }
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .provisional])
        await AttentionNotifications.register()
        let shown = object(phase == "going" ? .going : mode)
        await show(shown, workspace: demoWorkspace, defaults: defaults)
        await AttentionNotifications.sync(shown, center: UNUserNotificationCenter.current())
        await logPending()
        if phase == "gonext" {
            await show(object(.going), workspace: demoWorkspace, defaults: defaults)
            await AttentionNotifications.sync(object(.going), center: UNUserNotificationCenter.current())
            await logPending()
        }
    }

    private static func logPending() async {
        let pending = await UNUserNotificationCenter.current().pendingNotices()
            .filter { $0.hasPrefix(AttentionNotifications.prefix) }.sorted()
        NSLog("Heinzel countdown demo: pending %d %@", pending.count, pending.joined(separator: " "))
    }

    private static func request<Attributes: ActivityAttributes>(
        _ attributes: Attributes, state: LiveSealedState, stale: Date, delay: TimeInterval, alert: String.LocalizationValue
    ) throws where Attributes.ContentState == LiveSealedState {
        let content = ActivityContent(state: state, staleDate: stale)
        if delay > 0, #available(iOS 26.0, *) {
            _ = try Activity.request(
                attributes: attributes, content: content, pushType: nil, style: .standard,
                alertConfiguration: AlertConfiguration(title: "Heinzel", body: LocalizedStringResource(alert), sound: .default),
                start: Date.now.addingTimeInterval(delay)
            )
        } else {
            _ = try Activity.request(attributes: attributes, content: content, pushType: nil)
        }
    }

    private static func endAll() async {
        for activity in Activity<MeetingActivity>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        for activity in Activity<WorkActivity>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
    }
    #endif
}

/// Where the countdown is read from and which workspace it belongs to.
struct AttentionLink: Sendable {
    let client: AttentionClient
    let token: String
    let workspaceID: String
    /// The widgets' scope of the workspace, for its display key.
    let scope: String
}

/// The iPhone's countdown: reads the object, keeps the Live Activity and the scheduled notifications matching it and
/// sends the signed acts. The link and the signer are injected.
@MainActor
final class AttentionPhone: ObservableObject {
    struct Preview: Identifiable, Equatable {
        let object: AttentionObject
        let act: AttentionAct
        var id: String { "\(object.id)/\(act.rawValue)" }
    }

    private(set) static var shared: AttentionPhone?

    /// Present `AttentionPreviewSheet` while this is set.
    @Published var preview: Preview?
    private var object: AttentionObject?
    private let link: () async -> AttentionLink?
    private let signer: () async -> DeviceActionSigner?

    /// Call once at launch, before any scene: a button on the Lock Screen may be what launched the app.
    @discardableResult
    static func install(link: @escaping () async -> AttentionLink?,
                        signer: @escaping () async -> DeviceActionSigner?) -> AttentionPhone {
        let phone = AttentionPhone(link: link, signer: signer)
        shared = phone
        AttentionIntentRunner.run = { id, act, on, accept in await phone.run(id, act, on: on, accept: accept) }
        Task { await AttentionNotifications.register() }
        return phone
    }

    private init(link: @escaping () async -> AttentionLink?, signer: @escaping () async -> DeviceActionSigner?) {
        self.link = link
        self.signer = signer
    }

    /// Reads and applies. Call on foreground, on background refresh and every `AttentionClient.pollInterval`.
    @discardableResult
    func refresh() async -> AttentionObject? {
        if let link = await link() {
            switch await link.client.read(token: link.token, workspaceID: link.workspaceID) {
            case .received(let response): await apply(response.object, link: link); return object
            case .off: await apply(nil, link: link); return object
            case .rejected, .unavailable: break
            }
        }
        let now = Date.now
        if let object, CountdownPresentation.expiredOffline(object, now: now) { self.object = nil }
        await LiveActivityController.endExpired(now: now)
        return object
    }

    private func apply(_ next: AttentionObject?, link: AttentionLink) async {
        object = next
        // Asked only once there is a countdown to sound, so nothing shows while the feature is off.
        if next != nil, UIApplication.shared.applicationState == .active {
            _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        }
        await LiveActivityController.show(next, workspace: link.scope)
        await AttentionNotifications.sync(next, center: UNUserNotificationCenter.current(), claims: PushKeyStore.current)
    }

    private func current(_ id: String) async -> AttentionObject? {
        if let held = LiveActivityController.countdown(id) ?? object, held.id == id { return held }
        let read = await refresh()
        return read?.id == id ? read : nil
    }

    /// One signed act; whatever hz answers is applied. A stale revision only updates what is shown.
    func send(_ action: AttentionAction) async -> AttentionActOutcome {
        guard let link = await link(), let signer = await signer() else { return .refused(401) }
        let outcome = await link.client.act(action, signer: signer)
        switch outcome {
        case .done(let response), .stale(let response), .notSent(let response):
            await apply(response.object, link: link)
        case .unknown, .unconfirmed, .unreachable: await refresh()
        case .refused: break
        }
        return outcome
    }

    /// The acts that run without the app on screen. A message an older hz wants approved first opens nowhere here: false.
    func run(_ id: String, _ act: AttentionAct, on: Bool? = nil, accept: Bool = false) async -> Bool {
        guard let object = await current(id) else { return false }
        let action: AttentionAction?
        if act == .mute {
            action = .mute(object, on: on ?? true)
        } else if CountdownPresentation.inPlace.contains(act) {
            let offered = object.choice(act) ?? AttentionChoice(act, act.rawValue)
            // Only what the button said: an act that also accepts by now is not the one that was shown.
            guard offered.accept == accept || !accept else { return false }
            action = .choice(object, AttentionChoice(act, offered.word, accept: accept))
        } else {
            action = nil
        }
        guard let action else { return false }
        if case .done(let response) = await send(action) { return response.draft == nil }
        return false
    }

    /// A countdown button that opens the app. False for any other URL.
    func open(_ url: URL) -> Bool {
        guard let route = LiveRoute.attentionAct(url) else { return false }
        Task { await show(route.id, route.act) }
        return true
    }

    /// A tapped notification or one of its buttons. False for any other notification.
    func respond(identifier: String, action: String, object: String?) async -> Bool {
        guard let response = AttentionNotifications.response(identifier: identifier, action: action, object: object)
        else { return false }
        if let act = response.act {
            if AttentionNotifications.inPlace.contains(act) { _ = await run(response.id, act) }
            else { await show(response.id, act) }
        } else {
            await refresh()
        }
        return true
    }

    private func show(_ id: String, _ act: AttentionAct) async {
        guard let object = await current(id), object.done == nil else { return }
        if act == .directions {
            var parts = URLComponents(string: "https://maps.apple.com/")!
            parts.queryItems = [URLQueryItem(name: "daddr", value: object.next?.address), URLQueryItem(name: "dirflg", value: "d")]
            if object.next?.address != nil, let url = parts.url { _ = await UIApplication.shared.open(url) }
            return
        }
        guard act == .join else {
            preview = Preview(object: object, act: act)
            return
        }
        guard let url = object.next?.joinURL, await UIApplication.shared.open(url) else { return }
        _ = await send(object.choice(.join).flatMap { .choice(object, $0) } ?? .join(object))
    }
}

/// The preview behind Running late, Stay longer, Extend, Can't attend and Tell them I'm coming. hz prepares a draft; only Send or Decline
/// under its exact text approves it, and nothing is called sent unless hz's answer says so.
struct AttentionPreviewSheet: View {
    let phone: AttentionPhone
    let preview: AttentionPhone.Preview
    @Environment(\.dismiss) private var dismiss
    @State private var minutes = AttentionAction.minuteChoices[0]
    /// The object the next act is for: the preview's, or hz's newer one after it changed.
    @State private var latest: AttentionObject?
    @State private var draft: AttentionDraft?
    @State private var problem: String?
    @State private var busy = false

    private var object: AttentionObject { latest ?? preview.object }
    private var tellsNobody: Bool { preview.act == .extend && object.choice(.extend)?.tells != true }
    private var timed: Bool { preview.act == .late || preview.act == .extend }

    private var title: String {
        switch preview.act {
        case .late: "Running late by"
        case .decline: "Decline \(object.next?.title ?? "the meeting")?"
        case .tell: "Tell them you're coming to \(object.next?.title ?? "the meeting")"
        default: object.mode == .meetFollow ? "Stay longer by" : "Extend by"
        }
    }

    private var confirm: String {
        guard let draft else { return tellsNobody ? "Extend" : "Show message" }
        return draft.effect == .decline ? "Decline" : "Send"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(title).font(.headline)
            if timed {
                Picker("Minutes", selection: $minutes) {
                    ForEach(AttentionAction.minuteChoices, id: \.self) { Text("\($0) min").tag($0) }
                }
                .pickerStyle(.segmented)
                .disabled(busy)
                .onChange(of: minutes) { draft = nil }
            }
            if let draft {
                Text("To \(draft.to)").font(.caption).foregroundStyle(.secondary)
                if let subject = draft.subject, !subject.isEmpty { Text(subject).bold() }
                Text(draft.text)
            } else if tellsNobody {
                let end = Date(timeIntervalSince1970: max(Double(object.target), Date.now.timeIntervalSince1970))
                    .addingTimeInterval(Double(minutes) * 60)
                Text("Nobody is told. New end \(end.formatted(date: .omitted, time: .shortened)).")
            }
            if let problem { Text(problem).foregroundStyle(.red) }
            HStack {
                Button(confirm) { Task { await proceed() } }
                    .prominentButtonStyle()
                    .disabled(busy)
                Button(preview.act == .decline ? "Keep" : "Cancel", role: .cancel) { dismiss() }
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .presentationDetents([.medium])
    }

    private func proceed() async {
        busy = true
        defer { busy = false }
        problem = nil
        let shown = draft
        let action: AttentionAction = if let shown {
            .approve(object, shown)
        } else {
            switch preview.act {
            case .late: .late(object, minutes: minutes)
            case .decline: .decline(object)
            case .tell: .choice(object, AttentionChoice(.tell, "tell", tells: true))!
            default: .extend(object, minutes: minutes)
            }
        }
        switch await phone.send(action) {
        case .done(let response):
            latest = response.object ?? latest
            if let shown {
                if response.confirms(shown) { dismiss() } else { fail("Not confirmed. Check, then try again.") }
            } else if let prepared = response.draft {
                draft = prepared
            } else if tellsNobody {
                dismiss()
            } else {
                fail("No message was prepared.")
            }
        case .notSent(let response):
            // hz keeps the draft, so it stays here to be sent again or cancelled.
            latest = response.object ?? latest
            draft = response.draft ?? draft
            problem = response.error ?? "Not sent."
        case .stale(let response):
            latest = response.object ?? latest
            fail("It changed. Choose again.")
        case .unconfirmed, .unreachable: fail("Not confirmed. Check, then try again.")
        case .unknown: fail("That meeting is over. Nothing was changed.")
        case .refused(let status): fail("hz refused that (\(status)). Open Heinzel to check.")
        }
    }

    private func fail(_ words: String) {
        draft = nil
        problem = words
    }
}
#endif
