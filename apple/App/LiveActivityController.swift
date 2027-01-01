#if os(iOS)
import ActivityKit
import CryptoKit
import Foundation
import SwiftUI
import UIKit
import UserNotifications

/// The app's side of Live Activities (ADR 0182). Local starts require a foreground app. Neither uses a push token.
@MainActor
enum LiveActivityController {
    /// The address behind a Join tap, read from the sealed state of the activity it names.
    static func joinURL(_ id: String) -> URL? {
        Activity<MeetingActivity>.activities.first { $0.attributes.id == id }
            .flatMap { $0.attributes.open($0.content.state)?.joinURL }
    }

    /// The countdown as last read, sealed like an activity's state: a tap may start the app while hz can't be reached.
    private struct Kept: Codable {
        let id: String
        let scope: String
        let state: LiveSealedState
        /// The links of all that begin together.
        var links: LiveSealedState? = nil
        var identity: LiveIdentity { LiveIdentity(kind: .meeting, id: "kept-" + id, scope: scope) }
    }
    private static let keptKey = "attention.kept"

    static func keep(_ object: AttentionObject?, _ overlap: AttentionOverlap?, workspace: String, defaults: UserDefaults = .standard) {
        guard let object, let entry = LiveDisplayKeyStore.current?.loadOrCreate(workspace: workspace) else {
            return defaults.removeObject(forKey: keptKey)
        }
        let identity = LiveIdentity(kind: .meeting, id: "kept-" + object.id, scope: entry.scope)
        let state = try? LiveSeal.countdown(object, for: identity, key: entry.key)
        let links = (overlap?.links).flatMap { try? LiveSeal.seal($0, for: identity, key: entry.key) }
        let data = state.flatMap { try? JSONEncoder().encode(Kept(id: object.id, scope: entry.scope, state: $0, links: links)) }
        defaults.set(data, forKey: keptKey)
    }

    static func kept(_ defaults: UserDefaults = .standard) -> (object: AttentionObject, links: [AttentionLinked])? {
        guard let held = defaults.data(forKey: keptKey).flatMap({ try? JSONDecoder().decode(Kept.self, from: $0) }) else { return nil }
        let key = LiveDisplayKeyStore.current?.load(scope: held.scope)?.key
        guard let object = LiveSeal.open(MeetingContent.self, held.state, for: held.identity, key: key)?.attention else { return nil }
        let links = held.links.flatMap { LiveSeal.open([AttentionLinked].self, $0, for: held.identity, key: key) }
        return (object, links ?? object.links)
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
        let state: LiveSealedState
        do {
            state = try LiveSeal.countdown(object, for: attributes.identity, key: entry.key)
        } catch {
            NSLog("Heinzel countdown: cannot seal: %@", String(describing: error))
            return
        }
        let update = ActivityContent(state: state, staleDate: CountdownPresentation.staleDate(object, now: .now))
        // Ended by an earlier call (see `change`): the system removes it at its date, no app needed, and ignores a new one.
        let ended = all.filter { $0.activityState == .ended }
        let started = CountdownPresentation.Started(defaults.string(forKey: startedKey))
        let step = CountdownPresentation.step(
            object, id: id, running: running != nil,
            ended: ended.first.map { $0.attributes.open($0.content.state)?.attention?.rev ?? -1 },
            started: started, now: .now, grace: graceOverride(defaults))
        var began = false
        switch step {
        case .keep: break
        case .update(let until): await change(id, to: update, until: until)
        case .start(let until):
            began = await start(attributes, update, dismissal: until)
        case .replace(let until, let orRemove):
            let old = Set(ended.map(\.id))
            began = await start(attributes, update, dismissal: until)
            if began || orRemove { await endNow(old) }
        }
        defaults.set(step.remembered(started, id: id, began: began)?.stored, forKey: startedKey)
    }

    /// Ends every countdown at once and drops what is kept of it.
    static func forget(defaults: UserDefaults = .standard) async {
        defaults.removeObject(forKey: keptKey)
        defaults.removeObject(forKey: startedKey)
        await endNow(Set(Activity<MeetingActivity>.activities.filter { $0.attributes.id.hasPrefix(countdownPrefix) }.map(\.id)))
    }

    private nonisolated static func endNow(_ ids: Set<String>) async {
        for activity in Activity<MeetingActivity>.activities where ids.contains(activity.id) {
            await activity.end(nil, dismissalPolicy: .immediate)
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
    /// until then.
    private nonisolated static func change(_ id: String, to content: ActivityContent<LiveSealedState>,
                                           until: Date) async {
        for activity in Activity<MeetingActivity>.activities
            where activity.attributes.id == id && (activity.activityState == .active || activity.activityState == .stale) {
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
        if defaults.string(forKey: "HeinzelDemoActivity") == "choice" {
            await choiceDemo(defaults)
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

    /// `-HeinzelDemoActivity choice`, with `-HeinzelDemoPhase chosen|extend|offline`: the countdown while two meetings start at
    /// one time, and the sheet its "Choose…" opens; or the stay-longer sheet with its price.
    private static func choiceDemo(_ defaults: UserDefaults) async {
        let phase = defaults.string(forKey: "HeinzelDemoPhase") ?? ""
        let start = Int(Date.now.timeIntervalSince1970) + 240
        func option(_ id: String, _ title: String, _ minutes: Int, _ role: String, _ people: Int) -> AttentionOverlap.Option {
            let first = id == "a", asked = phase != "chosen"
            return .init(id: id, title: title, start: start, end: start + minutes * 60, placeLine: "Video call",
                         join: "https://meet.example.com/\(id)", role: role, people: people, minutes: 30,
                         why: first ? "organise" : nil, chosen: !asked && first, aside: !asked && !first, late: 30,
                         choices: asked ? [.init(.join, "join", primary: first), .init(.choose, "choose")]
                             : first ? [.init(.join, "join", primary: true)]
                             : [.init(.decline, "decline_invitation", tells: true), .init(.late, "join_late", tells: true),
                                .init(.leave, "leave")])
        }
        let overlap = AttentionOverlap(
            ask: phase == "chosen" || phase == "offline" ? nil : "now", decided: phase == "chosen", start: start,
            options: [option("a", "Roadmap sync", 30, "organise", 1), option("b", "Budget round", 60, "required", 3)])
        var object = AttentionObject(
            id: "demo", rev: 1, mode: .meetFollow, target: start, nextStart: start, current: .init(title: "Design review"),
            next: .init(title: "Roadmap sync", join: "https://meet.example.com/a"), speaker: .init(name: "Mina", hat: "#0f766e"),
            told: false, muted: false, skip: false, can: ["ended", "extend", "mute", "skip"])
        object.also = .init(title: "Budget round", start: start, join: "https://meet.example.com/b")
        if phase.isEmpty { object.either = [.init(.ended, "ended"), .init(.extend, "stay", tells: true)] }
        object.prices = [.init(minutes: 5, costs: "waits", title: "Roadmap sync", takes: 5, people: 4)]
        object.choices = [.init(.ended, "ended"), .init(.extend, "stay", tells: true)]
        await endAll()
        defaults.removeObject(forKey: startedKey)
        await show(object, workspace: demoWorkspace, defaults: defaults)
        AttentionPhone.shared?.demo(object, overlap, phase == "extend" ? .extend : .choose)
    }

    /// `-HeinzelDemoActivity countdown -HeinzelDemoSituation free|none|follow -HeinzelDemoMinutes <left>`, with
    /// `-HeinzelDemoPhase going|gonext|ended|end`: an invented object, shown and scheduled as the real one would be.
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
        if phase == "ended" {
            // Answered a moment later, as Ended is on the Lock Screen: the card says so and goes after `answerGrace`.
            try? await Task.sleep(for: .seconds(4))
            let answered = AttentionObject(
                id: "demo", rev: 2, mode: mode, target: target, current: shown.current, next: shown.next, speaker: shown.speaker,
                told: false, muted: false, skip: false, done: .init(kind: .ended, at: Int(Date.now.timeIntervalSince1970)), can: [])
            await show(answered, workspace: demoWorkspace, defaults: defaults)
            await AttentionNotifications.sync(answered, center: UNUserNotificationCenter.current())
        }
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

/// One local work activity across all windows. Only a verified turn, an authenticated foreground read or a
/// fresh, scoped answer from the widget endpoint can change it. Background work can never start a card.
@MainActor
final class PhoneWork {
    static let shared = PhoneWork()
    static let preference = "showWorkLiveActivity"
    private var watch = WorkWatch()
    private var workspace: String?
    private var running: String?
    private var expiry: Date?
    private var expire: Task<Void, Never>?
    private var pending: Task<Void, Never>?
    private var waitingUntil: Date?
    private var refreshing = false
    private var receipt: WorkContent.Receipt?
    private var mayResume = true

    private var local: [Activity<WorkActivity>] {
        Activity<WorkActivity>.activities.filter { $0.attributes.id.hasPrefix("work-") }
    }

    private var pairing: WidgetCredentialCapture? {
        let defaults = UserDefaults.standard
        guard defaults.object(forKey: Self.preference) as? Bool != false,
              ActivityAuthorizationInfo().areActivitiesEnabled,
              let capture = WidgetCredentialStore.configured()?.capture(),
              capture.activation.endpoint == defaults.string(forKey: "serverOrigin"),
              !ActivityWidgetData.wasRefused(capture.activation.id) else { return nil }
        return capture
    }

    func revalidate() {
        resumeIfNeeded()
        guard let workspace, let capture = pairing, capture.activation.scope == workspace,
              receipt == nil || receipt?.activation == capture.activation.id else { return forget() }
        if let expiry, expiry <= .now { forget() }
    }

    /// A notification or a tap can relaunch the process while the system still has the activity. Recover
    /// only from its sealed, fresh receipt, once. Never resurrect a card while an earlier removal is in flight.
    private func resumeIfNeeded() {
        guard mayResume else { return }
        mayResume = false
        let activities = local
        guard let capture = pairing, let scope = capture.activation.scope else { return forget() }
        for activity in activities where activity.activityState == .active && activity.attributes.workspace == scope {
            guard let content = activity.attributes.open(activity.content.state), let saved = content.receipt,
                  let stale = activity.content.staleDate, stale > .now,
                  watch.restore(content, workspace: scope, activation: capture.activation.id, now: .now) else { continue }
            workspace = scope
            running = activity.id
            receipt = saved
            waitingUntil = saved.waitingUntil
            expireAt(min(saved.expires, stale, capture.credential.expiresAt))
            break
        }
        change(Set(activities.filter { $0.id != running }.map(\.id)), content: nil)
    }

    func destination(_ ticket: UUID) -> NativeRoute? {
        resumeIfNeeded()
        guard let capture = pairing, let scope = capture.activation.scope, workspace == scope,
              let current, current.activityState == .active, current.attributes.workspace == scope,
              receipt?.ticket == ticket, let expiry, expiry > .now,
              let content = current.attributes.open(current.content.state), content.session == watch.shown?.session
        else { return nil }
        return content.destination(ticket: ticket, workspace: scope, activation: capture.activation.id, now: .now)
    }

    private var current: Activity<WorkActivity>? {
        local.first { $0.id == running && ($0.activityState == .active || $0.activityState == .stale) }
    }

    func permits(_ activation: ActivityCatalog.Activation) -> Bool {
        activation.scope != nil && pairing?.activation == activation
    }

    func turn(_ state: WorkWatch.Turn, session: String, request: String,
              activation: ActivityCatalog.Activation, requested: Date) {
        guard let capture = pairing, activation == capture.activation, let scope = activation.scope else { return }
        resumeIfNeeded()
        if state != .finished {
            guard UIApplication.shared.applicationState == .active else { return }
            if workspace != scope || (receipt != nil && receipt?.activation != activation.id) { forget() }
            if running != nil && current == nil { watch.dismiss(); removeCards() }
        }
        let previous = watch.shown
        guard watch.turn(state, session: session, request: request, workspace: scope, requested: requested, now: .now)
        else { return }
        workspace = scope
        display(capture, previous: previous, requested: requested)
    }

    func observe(_ rows: [WorkWatch.Row], scope: String, activation: ActivityCatalog.Activation?,
                 requested: Date, background: Bool = false) {
        guard let capture = pairing else { return forget() }
        guard capture.activation == activation, capture.activation.scope == scope else { return }
        resumeIfNeeded()
        if background {
            guard running != nil, workspace == scope else { return }
        } else if UIApplication.shared.applicationState != .active { return }
        if workspace != scope || (receipt != nil && receipt?.activation != capture.activation.id) { forget() }
        guard watch.isNewer(requested) else { return }
        if current != nil && watch.keepsReceipt(rows) { return }
        workspace = scope
        let previous = watch.shown
        _ = watch.observe(rows, workspace: scope, requested: requested, now: .now, swiped: running != nil && current == nil)
        display(capture, previous: previous, requested: requested, background: background)
    }

    private func display(_ capture: WidgetCredentialCapture, previous: WorkContent?, requested: Date,
                         background: Bool = false) {
        let current = self.current, now = Date.now
        guard let scope = workspace, var next = background ? watch.snapshot(now: now) : watch.shown else { return removeCards() }
        guard let entry = LiveDisplayKeyStore.current?.loadOrCreate(workspace: scope) else { return forget() }
        let attributes = current?.attributes ?? WorkActivity(id: "work-" + UUID().uuidString, scope: entry.scope)
        // Waiting remains retractable on sign-out, on an answer or on a new turn. Its limit never rolls forward.
        if next.phase != .waiting { waitingUntil = nil }
        else if waitingUntil == nil { waitingUntil = requested.addingTimeInterval(WorkWatch.waitingGrace) }
        let until = min(requested.addingTimeInterval(WorkWatch.freshness), capture.credential.expiresAt,
                        waitingUntil ?? .distantFuture)
        guard now < until else { return forget() }
        // A foreground transition can restart polling before its normal 45 seconds. Never spend an update
        // on a duplicate observation in the same 15-second window.
        if current != nil, !background, next == previous, let expiry, until >= expiry, until.timeIntervalSince(expiry) < 15 { return }
        // A redrawn card for a different chat gets a new ticket. A link from its previous drawing cannot follow it.
        let ticket = previous?.session == next.session ? receipt?.ticket : nil
        let binding = WorkContent.Receipt(ticket: ticket ?? UUID(), workspace: scope, activation: capture.activation.id,
                                          checked: requested, expires: until, waitingUntil: waitingUntil)
        next.receipt = binding
        guard attributes.scope == entry.scope,
              let state = try? LiveSeal.seal(next, for: attributes.identity, key: entry.key) else { return forget() }
        let content = ActivityContent(state: state, staleDate: until, relevanceScore: next.phase == .waiting ? 1 : 0)
        if let current {
            change([current.id], content: content)
        } else {
            guard !background, UIApplication.shared.applicationState == .active, next.phase != .waiting else { return }
            removeCards()
            do {
                running = try Activity.request(attributes: attributes, content: content, pushType: nil).id
            } catch {
                // Retry only on another confirmed observation. Never log a workspace or a chat.
                NSLog("Heinzel: work Live Activity unavailable")
                return
            }
        }
        receipt = binding
        expireAt(until)
    }

    private func expireAt(_ until: Date) {
        expiry = until
        expire?.cancel()
        expire = Task {
            do { try await Task.sleep(for: .seconds(until.timeIntervalSinceNow)) } catch { return }
            if expiry == until { forget() }
        }
    }

    /// Keep a single updateable activity when the whole application leaves the screen. Replace the timer before
    /// asking for the final observation. A failed read must never move the stale date into the future.
    func background() {
        guard let running else { return }
        guard let current else { watch.dismiss(); removeCards(); return }
        let attributes = current.attributes
        guard let workspace, let capture = pairing, capture.activation.scope == workspace,
              let receipt, receipt.activation == capture.activation.id,
              let expiry, expiry > .now, var last = watch.snapshot(now: .now),
              let entry = LiveDisplayKeyStore.current?.load(scope: attributes.scope), entry.workspace == workspace
        else { return forget() }
        last.receipt = receipt
        guard let state = try? LiveSeal.seal(last, for: attributes.identity, key: entry.key) else { return forget() }
        change([running], content: ActivityContent(state: state, staleDate: expiry, relevanceScore: last.phase == .waiting ? 1 : 0))
        let task = UIApplication.shared.beginBackgroundTask()
        Task {
            defer { UIApplication.shared.endBackgroundTask(task) }
            await refresh()
        }
    }

    /// A signed background push for the same workspace is another opportunity. The payload is never trusted as
    /// a turn state. A truncated roster may omit this chat, so absence there proves nothing.
    func refresh(origin: String? = nil) async {
        resumeIfNeeded()
        guard !refreshing, let running, let session = watch.shown?.session,
              let capture = pairing, let scope = capture.activation.scope, scope == workspace,
              origin == nil || origin == capture.activation.endpoint,
              let store = WidgetCredentialStore.configured() else { return }
        let requested = Date.now
        refreshing = true
        defer { refreshing = false }
        let outcome = await WidgetSnapshotClient(store: store).fetch(captured: capture)
        guard self.running == running, workspace == scope, watch.shown?.session == session else { return }
        switch outcome {
        case .unavailable: return
        case .rejected(_, let result):
            if result.revoked { ActivityWidgetData.didInvalidate(); ActivityWidgetData.reload() }
            if !result.stale { forget() }
        case .received(let snapshot, _):
            guard let at = snapshot.timestamp, at >= requested.addingTimeInterval(-5),
                  snapshot.roster.contains(where: { $0.id == session }) || snapshot.rosterCount == snapshot.roster.count
            else { return }
            let rows = snapshot.roster.map { WorkWatch.Row(id: $0.id, state: $0.state, activity: $0.activity) }
            observe(rows, scope: scope, activation: capture.activation, requested: requested, background: true)
        }
    }

    func forget() {
        mayResume = false
        watch = WorkWatch()
        workspace = nil
        removeCards()
    }

    private func removeCards() {
        expire?.cancel()
        expiry = nil
        let ids = Set(local.map(\.id) + [running].compactMap { $0 })
        running = nil
        waitingUntil = nil
        receipt = nil
        change(ids, content: nil)
    }

    /// Apply changes in order, and only to the system ids captured before suspension. In particular a late
    /// sign-out cleanup cannot end the next workspace's activity.
    private func change(_ ids: Set<String>, content: ActivityContent<LiveSealedState>?) {
        guard !ids.isEmpty else { return }
        let previous = pending
        let task = UIApplication.shared.beginBackgroundTask()
        pending = Task {
            defer { UIApplication.shared.endBackgroundTask(task) }
            await previous?.value
            await Self.apply(ids, content: content)
        }
    }

    private nonisolated static func apply(_ ids: Set<String>, content: ActivityContent<LiveSealedState>?) async {
        for activity in Activity<WorkActivity>.activities where ids.contains(activity.id) {
            if let content {
                await activity.update(content)
            } else {
                await activity.end(nil, dismissalPolicy: .immediate)
            }
        }
    }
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
    @Published private var held = AttentionHeld()
    private var readOrigin: URL?
    private var object: AttentionObject? { held.object }
    private var overlap: AttentionOverlap? { held.overlap }
    /// Whether hz answered the last read.
    var heard: Bool { held.heard }
    /// What hz said last; nil before its first answer and once nothing is served.
    var latest: AttentionObject? { held.object }

    func calendarStatusLine(workspace: URL?) -> String? {
        guard let workspace, workspace == readOrigin, held.heard, preview == nil, object == nil else { return nil }
        return held.emptyCalendarUnread?.line()
    }
    /// Which of several meetings, or what about the ones not chosen; nil when nothing is open.
    var question: AttentionOverlap? { overlap?.question(object) }
    /// The one the person said they go to.
    var chosen: AttentionOverlap.Option? { overlap?.options.first(where: \.chosen) }
    private let links: () async -> [AttentionLink]
    private let gone: () -> Bool
    private let signer: () async -> DeviceActionSigner?
    /// Changes when the sign-in goes: an answer that was still on its way then shows nothing any more.
    private var epoch = 0

    /// Call once at launch, before any scene: a button on the Lock Screen may be what launched the app.
    @discardableResult
    static func install(links: @escaping () async -> [AttentionLink], gone: @escaping () -> Bool,
                        signer: @escaping () async -> DeviceActionSigner?) -> AttentionPhone {
        let phone = AttentionPhone(links: links, gone: gone, signer: signer)
        shared = phone
        AttentionIntentRunner.run = { id, act, on, accept, meeting in
            await phone.run(id, act, on: on, accept: accept, meeting: meeting)
        }
        Task { await AttentionNotifications.register() }
        return phone
    }

    #if DEBUG
    func demo(_ object: AttentionObject, _ overlap: AttentionOverlap, _ act: AttentionAct) {
        held = AttentionHeld(object: object, overlap: overlap, heard: overlap.ask != nil || overlap.decided)
        preview = Preview(object: object, act: act)
    }
    #endif

    private init(links: @escaping () async -> [AttentionLink], gone: @escaping () -> Bool,
                 signer: @escaping () async -> DeviceActionSigner?) {
        self.links = links
        self.gone = gone
        self.signer = signer
    }

    /// Reads and applies. Call on foreground, on background refresh and every `AttentionClient.pollInterval`.
    /// `limit`: seconds a tap waits for hz.
    @discardableResult
    func refresh(limit: TimeInterval? = nil) async -> AttentionObject? {
        let epoch = self.epoch
        let standing = await AttentionStanding.read(limit: limit, gone: gone, find: links)
        guard epoch == self.epoch else { return object }
        switch standing {
        case .served(let response, let link):
            Self.readWithSharedSignIn = link.signedIn
            readOrigin = link.client.origin
            held.read(response)
            await show(link)
            return object
        case .ended: await forget().value; return nil
        case .unknown: held.heard = false
        }
        let now = Date.now
        if let object, CountdownPresentation.expiredOffline(object, now: now) { held.object = nil }
        await LiveActivityController.endExpired(now: now)
        return object
    }

    /// Whether the last answer came with the iCloud sign-in alone, also after a restart: `AttentionStanding.gone`.
    static var readWithSharedSignIn: Bool {
        get { UserDefaults.standard.bool(forKey: "attention.shared") }
        set { UserDefaults.standard.set(newValue, forKey: "attention.shared") }
    }

    /// Signed out, or the workspace was removed: no title stays on the Lock Screen and nothing rings any more. What is
    /// held goes at once, the system's copies in a moment, also while the app leaves the screen.
    @discardableResult
    func forget() -> Task<Void, Never> {
        epoch += 1
        (held, preview, readOrigin) = (AttentionHeld(), nil, nil)
        let background = UIApplication.shared.beginBackgroundTask()
        return Task {
            await clear()
            UIApplication.shared.endBackgroundTask(background)
        }
    }

    private func clear() async {
        await LiveActivityController.forget()
        await AttentionNotifications.forget(center: UNUserNotificationCenter.current(), claims: PushKeyStore.current)
    }

    /// Brings the Lock Screen, the planned notifications and the kept copy in line with what is held.
    private func show(_ link: AttentionLink) async {
        let next = object, epoch = self.epoch
        LiveActivityController.keep(next, overlap, workspace: link.scope)
        // Asked only once there is a countdown to sound, so nothing shows while the feature is off.
        if next != nil, UIApplication.shared.applicationState == .active {
            _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        }
        guard epoch == self.epoch else { return }
        await LiveActivityController.show(next, workspace: link.scope)
        await AttentionNotifications.sync(next, center: UNUserNotificationCenter.current(), claims: PushKeyStore.current)
        // The sign-in went while this was under way.
        if epoch != self.epoch { await clear() }
    }

    private func current(_ id: String) async -> AttentionObject? {
        if let known = known(id) { return known }
        let read = await refresh()
        return read?.id == id ? read : nil
    }

    /// The newest copy on this device: what hz said last, what was kept of it, or what the Lock Screen draws.
    private func known(_ id: String) -> AttentionObject? {
        AttentionHeld.newest([object, LiveActivityController.kept()?.object, LiveActivityController.countdown(id)], id: id)
    }

    /// One signed act; whatever hz answers is applied. A stale revision only updates what is shown.
    func send(_ action: AttentionAction) async -> AttentionActOutcome {
        let epoch = self.epoch
        let available = await links()
        let key = await signer()
        guard epoch == self.epoch else { return .refused(401) }
        guard let link = AttentionLink.forAction(available, hasSigner: key != nil) else {
            await refresh()
            return .refused(401)
        }
        let outcome: AttentionActOutcome
        if let signer = key { outcome = await link.client.act(action, signer: signer) }
        else if link.signedIn { outcome = await link.client.act(action, signIn: link.token) }
        else { return .refused(401) }
        guard epoch == self.epoch else { return outcome }
        switch outcome {
        case .done(let response):
            if held.answered(response, to: action.id) { await refresh() } else { await show(link) }
        case .stale(let response), .notSent(let response):
            if held.answered(response, to: action.id, refused: true) { await refresh() } else { await show(link) }
        // A refusal too: this phone may have been removed.
        case .unknown, .unconfirmed, .unreachable, .refused: await refresh()
        case .unread: break
        }
        return outcome
    }

    /// The acts that run without the app on screen. A message an older hz wants approved first opens nowhere here: false.
    func run(_ id: String, _ act: AttentionAct, on: Bool? = nil, accept: Bool = false, meeting: String? = nil) async -> Bool {
        // A button of an old Lock Screen or notification never goes to the meeting that took its place.
        guard let object = await current(id), object.means(act, mark: meeting) else { return false }
        switch await run(object, act, on: on, accept: accept) {
        case .done(let response): return response.draft == nil
        case .stale(let response):
            // It changed meanwhile, on another device or in the calendar. Said again when it still means the same.
            guard let now = response.object, now.id == id, now.means(act, mark: object.mark), now.either == nil || act == .ended,
                  case .done(let again) = await run(now, act, on: on, accept: accept) else { return false }
            return again.draft == nil
        default: return false
        }
    }

    private func run(_ object: AttentionObject, _ act: AttentionAct, on: Bool?, accept: Bool) async -> AttentionActOutcome? {
        let action: AttentionAction?
        if act == .mute {
            action = .mute(object, on: on ?? true)
        } else if CountdownPresentation.inPlace.contains(act) {
            let offered = object.choice(act) ?? AttentionChoice(act, act.rawValue)
            // Only what the button said: an act that also accepts by now is not the one that was shown.
            guard offered.accept == accept || !accept else { return nil }
            action = .choice(object, AttentionChoice(act, offered.word, accept: accept))
        } else {
            action = nil
        }
        guard let action else { return nil }
        return await send(action)
    }

    /// A countdown button that opens the app. False for any other URL.
    func open(_ url: URL) -> Bool {
        guard let route = LiveRoute.attentionAct(url) else { return false }
        Task { await show(route.id, route.act, meeting: route.meeting) }
        return true
    }

    /// A tapped notification or one of its buttons. False for any other notification.
    func respond(identifier: String, action: String, object: String?, meeting: String? = nil) async -> Bool {
        guard let response = AttentionNotifications.response(identifier: identifier, action: action, object: object)
        else { return false }
        if let act = response.act {
            if AttentionNotifications.inPlace.contains(act) {
                if await !run(response.id, act, meeting: meeting) { await AttentionNotifications.failed(response.id) }
            } else { await show(response.id, act, meeting: meeting) }
        } else {
            await refresh()
        }
        return true
    }

    private func show(_ id: String, _ act: AttentionAct, meeting: String? = nil) async {
        if act == .join || act == .choose { return await choose(id, act, meeting: meeting) }
        await refresh(limit: 2)
        guard let object = await current(id), object.done == nil else { return }
        // Drawn for a meeting that another one took the place of: no sheet for that one.
        guard object.means(act, mark: meeting) else { return await AttentionNotifications.failed(id) }
        if act == .directions {
            var parts = URLComponents(string: "https://maps.apple.com/")!
            parts.queryItems = [URLQueryItem(name: "daddr", value: object.next?.address), URLQueryItem(name: "dirflg", value: "d")]
            if object.next?.address != nil, let url = parts.url { _ = await UIApplication.shared.open(url) }
            return
        }
        preview = Preview(object: object, act: act)
    }

    /// Join and "Choose…": hz is asked first, for two seconds, then what this phone knows counts. A Join opens only the
    /// meeting its button was made for; for anything else the sheet names them, with their links also without hz.
    private func choose(_ id: String, _ act: AttentionAct, meeting: String?) async {
        let before = known(id), drawn = LiveActivityController.countdown(id)
        await refresh(limit: 2)
        let newest = heard ? object : before
        let mark = meeting ?? (drawn ?? before)?.mark
        if act == .join, case .open(let url) = AttentionObject.tapped(newest, mark: mark), let newest {
            if await UIApplication.shared.open(url) {
                _ = await send(newest.choice(.join).flatMap { .choice(newest, $0) } ?? .join(newest))
            }
            return
        }
        // Nothing known here at all: the sheet says so, a tap is never without an answer.
        let nothing = AttentionObject(id: id, rev: 0, mode: .free, target: Int(Date.now.timeIntervalSince1970),
                                      speaker: .init(name: "", hat: ""), told: false, muted: false, skip: false, can: [])
        preview = Preview(object: newest ?? before ?? drawn ?? nothing, act: .choose)
    }

    /// The links this phone knows without hz: of all that begin together where it has them, else the countdown's own.
    func links(of tapped: AttentionObject) -> [AttentionLinked] {
        let known = overlap?.links ?? LiveActivityController.kept().flatMap { $0.object.id == tapped.id ? $0.links : nil } ?? []
        return known.count > tapped.links.count ? known : tapped.links
    }

    /// Opens one meeting's link from what this phone knows; hz hears of it when it can.
    func join(_ link: AttentionLinked, of object: AttentionObject) async {
        guard await UIApplication.shared.open(link.url) else { return }
        // A third one has no act of its own here: opening its link is all that is asked.
        if link.url == object.next?.joinURL { _ = await send(.join(object)) }
        else if link.url == object.also?.joinURL { _ = await send(.joinOther(object)) }
    }
}

/// Which one do you go to, and then what about the others (ADR 0191): the same card as in the web app and on the Mac.
struct AttentionChoiceSheet: View {
    @ObservedObject var phone: AttentionPhone
    /// What was tapped: its links are here also while hz can't be reached.
    let tapped: AttentionObject
    @Environment(\.dismiss) private var dismiss
    @State private var busy = false
    @State private var problem: String?
    @State private var draft: (id: String, act: AttentionAct, draft: AttentionDraft)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if phone.heard, let question = phone.question {
                    Text(question.decided ? "What about the rest?" : "Which one do you go to?").font(.headline)
                    if question.decided { Text("Nothing is sent before you see it.").font(.subheadline).foregroundStyle(.secondary) }
                    ForEach(question.decided ? question.options.filter(\.unsettled) : question.options) { card($0, question.start) }
                } else {
                    let object = phone.heard ? phone.latest : tapped
                    let links = phone.heard ? object?.links ?? [] : phone.links(of: tapped)
                    Text(phone.heard ? (links.isEmpty ? "Nothing to choose any more." : "Your next meeting") : "hz can’t be reached")
                        .font(.headline)
                    if !phone.heard {
                        Text(links.isEmpty ? "This phone knows no video link." : "This phone knows these links.")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                    if let object { ForEach(links) { row($0, object, alone: links.count == 1) } }
                }
                if let problem { Text(problem).foregroundStyle(.red) }
                QuietButton(phone.question?.decided == false ? "Not now" : "Done") { dismiss() }
                    .padding(.leading, -QuietButton.beside)
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .modifier(AttentionSheetStyle())
        .onChange(of: phone.question?.options.map(\.id)) { (draft, problem) = (nil, nil) }
    }

    private func row(_ link: AttentionLinked, _ object: AttentionObject, alone: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(link.title).font(.headline).lineLimit(2)
            Text(clock(link.start)).font(.subheadline).foregroundStyle(.secondary)
            button("Join", filled: alone) { await phone.join(link, of: object) }
                .accessibilityLabel("Join: \(link.title)")
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 14))
    }

    private func card(_ option: AttentionOverlap.Option, _ about: Int?) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(option.title).font(.headline).lineLimit(2)
            Text("\(clock(option.start)) – \(clock(option.end))" + (option.placeLine.map { " · \($0)" } ?? ""))
                .font(.subheadline).foregroundStyle(.secondary)
            if !option.facts.isEmpty { Text(option.facts).font(.subheadline).foregroundStyle(.secondary) }
            if !option.aside, let why = option.why.flatMap(AttentionWords.why) { Text(why).font(.subheadline) }
            if let draft, draft.id == option.id {
                Text((draft.act == .decline ? "Your calendar answers \"declined\". " : "") + "To \(draft.draft.to)")
                    .font(.caption).foregroundStyle(.secondary)
                Text(draft.draft.text)
                AttentionButtons {
                    button(draft.act == .decline ? "Decline" : "Send", filled: true) { await approve(option) }
                    button("Not now") { self.draft = nil }
                }
            } else {
                let acts = option.row.filter { $0.enabled && !$0.more }
                ForEach(Array(stride(from: 0, to: acts.count, by: 2)), id: \.self) { index in
                    AttentionButtons {
                        ForEach(acts[index..<min(index + 2, acts.count)]) { choice in
                            let words = AttentionWords.text(choice.word) ?? ""
                            button(words, filled: choice.primary) { await press(choice, option, about) }
                                .accessibilityLabel("\(words): \(option.title)")
                        }
                    }
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 14))
    }

    @ViewBuilder private func button(_ title: String, filled: Bool = false, action: @escaping () async -> Void) -> some View {
        let label = Text(title).fontWeight(.semibold).frame(maxWidth: .infinity, minHeight: 32)
        if filled {
            Button { Task { await action() } } label: { label }.prominentButtonStyle().disabled(busy)
        } else {
            Button { Task { await action() } } label: { label }.buttonStyle(.bordered).disabled(busy)
        }
    }

    private func clock(_ epoch: Int) -> String {
        Date(timeIntervalSince1970: TimeInterval(epoch)).formatted(date: .omitted, time: .shortened)
    }

    private func press(_ choice: AttentionChoice, _ option: AttentionOverlap.Option, _ about: Int?) async {
        guard let act = choice.known else { return }
        if act == .join, let url = option.joinURL { _ = await UIApplication.shared.open(url) }
        if let response = await send(.option(option, act, about: about)), let made = response.draft {
            draft = (option.id, act, made)
        }
    }

    private func approve(_ option: AttentionOverlap.Option) async {
        guard let held = draft else { return }
        guard let response = await send(.option(option, .approve, draft: held.draft)) else { return }
        if response.confirms(held.draft) { draft = nil } else { problem = "Not confirmed. Check, then try again." }
    }

    private func send(_ action: AttentionAction) async -> AttentionResponse? {
        busy = true
        defer { busy = false }
        problem = nil
        switch await phone.send(action) {
        case .done(let response): return response
        case .stale: (draft, problem) = (nil, "It changed. Choose again.")
        case .notSent(let response):
            // What may have gone out is not offered to be sent again.
            if response.unsure == true { draft = nil }
            if let held = draft { draft = (response.object?.id ?? held.id, held.act, response.draft ?? held.draft) }
            problem = response.error ?? "Not sent."
        case .unread(let words): problem = words
        case .unknown: (draft, problem) = (nil, "That meeting is over. Nothing was changed.")
        case .unconfirmed, .unreachable: problem = "Not confirmed. Check, then try again."
        case .refused(let status): problem = "hz refused that (\(status)). Open Heinzel to check."
        }
        return nil
    }
}

/// The preview behind Running late, Stay longer, Extend, Decline and Tell them I'm coming. hz prepares a draft; only Send or Decline
/// under its exact text approves it, and nothing is called sent unless hz's answer says so.
struct AttentionPreviewSheet: View {
    let phone: AttentionPhone
    let preview: AttentionPhone.Preview
    @Environment(\.dismiss) private var dismiss
    @State private var minutes: Int
    /// What went out at once by the person's standing yes (ADR 0185).
    @State private var followed: String?
    /// The object the next act is for: the preview's, or hz's newer one after it changed.
    @State private var latest: AttentionObject?
    @State private var draft: AttentionDraft?
    @State private var problem: String?
    @State private var busy = false
    /// It may have gone out, or its meeting is gone: the sheet says so and sends nothing more.
    @State private var unsure = false

    init(phone: AttentionPhone, preview: AttentionPhone.Preview) {
        (self.phone, self.preview) = (phone, preview)
        _minutes = State(initialValue: Self.choices(preview)[0])
    }

    private static func choices(_ preview: AttentionPhone.Preview) -> [Int] {
        preview.act == .extend ? preview.object.longer : AttentionAction.minuteChoices
    }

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

    var body: some View { AttentionSheet { content } }

    private var content: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(title).font(.headline)
            if timed {
                Picker("Minutes", selection: $minutes) {
                    ForEach(Self.choices(preview), id: \.self) { Text("\($0) min").tag($0) }
                }
                .modifier(MinutesPicker())
                .disabled(busy)
                .onChange(of: minutes) { draft = nil }
            }
            if preview.act == .extend, followed == nil, let price = object.prices?.first(where: { $0.minutes == minutes }) {
                Text(price.line)
            }
            if let followed {
                Text(followed)
            } else if let draft {
                Text("To \(draft.to)").font(.caption).foregroundStyle(.secondary)
                if let subject = draft.subject, !subject.isEmpty { Text(subject).bold() }
                Text(draft.text)
            } else if tellsNobody, !unsure {
                let end = object.end(longer: minutes, now: .now)
                let told = object.aside(longer: minutes, end: end.formatted(date: .omitted, time: .shortened))
                Text(told.heading).bold()
                Text(told.line)
            }
            if let problem { Text(problem).foregroundStyle(.red) }
            AttentionButtons {
                if followed == nil, !unsure {
                    Button(confirm) { Task { await proceed() } }
                        .prominentButtonStyle()
                        .disabled(busy)
                }
                QuietButton(followed != nil || unsure ? "Done" : preview.act == .decline ? "Keep" : "Cancel") { dismiss() }
            }
        }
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
            } else if preview.act == .extend, let said = response.object?.followed {
                followed = said
            } else if tellsNobody {
                dismiss()
            } else {
                fail("No message was prepared.")
            }
        case .notSent(let response):
            // The draft to approve now, the old one or what it would say instead: here to be sent or cancelled.
            latest = response.object ?? latest
            unsure = response.unsure == true
            draft = unsure ? nil : response.draft ?? draft
            problem = response.error ?? "Not sent."
        case .stale(let response):
            if let now = response.object, !now.means(preview.act, mark: preview.object.mark) {
                // The sheet names the meeting it was opened for, and sends nothing for the one in its place.
                unsure = true
                return fail("The meeting changed. Nothing was sent.")
            }
            latest = response.object ?? latest
            fail("It changed. Choose again.")
        case .unread(let words): problem = words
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
