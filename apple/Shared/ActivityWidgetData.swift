import CryptoKit
import Foundation
import SwiftUI
import WidgetKit

/// Delivered rows are a lower bound when the advertised total is stale.
struct WidgetRosterOverflow {
    let total: Int
    let remaining: Int

    init(deliveredCount: Int, totalCount: Int?, visibleCount: Int) {
        total = max(deliveredCount, totalCount ?? 0)
        remaining = total - visibleCount
    }
}

/// Bounded columns for the Mac extra-large roster, retaining the snapshot's priority order.
struct WidgetRosterColumns {
    let columns: [[WidgetHeinzel]]
    let remaining: Int

    init(items: [WidgetHeinzel], totalCount: Int?, rowsPerColumn: Int) {
        let rows = min(6, max(1, rowsPerColumn))
        let visible = Array(items.prefix(rows * 2))
        columns = stride(from: 0, to: visible.count, by: rows).map {
            Array(visible[$0..<min($0 + rows, visible.count)])
        }
        remaining = WidgetRosterOverflow(deliveredCount: items.count, totalCount: totalCount,
                                         visibleCount: visible.count).remaining
    }
}

/// The chat column of the large Music and chat widget: whom to talk to, the Heinzels waiting for you first.
/// The extension reaches only the bounded status snapshot, never message text, so each row opens that chat.
struct WidgetChatPanel: Equatable {
    enum State: Equatable { case signedOut, refresh, empty, chats }

    let state: State
    let rows: [WidgetHeinzel]
    let remaining: Int

    /// The column's words, in one place so the render probe can hold them.
    enum Copy {
        static let title = "Chats"
        static let newChat = "New"
        static let openChats = "Open chats"
        static let emptyTitle = "No Heinzel yet"
        static let emptyDetail = "Tap to make your first one."
        static let signedOutTitle = "Who needs you?"
        static let signedOutDetail = "Open Heinzel once, then you see it here."
        static func more(_ count: Int) -> String { "+\(count) more" }
    }

    /// What VoiceOver reads for one row: name, status and the open asks the badge shows.
    static func accessibilityLabel(_ item: WidgetHeinzel, fresh: Bool, includeWords: Bool = true, now: Date = .now) -> String {
        var label = "\(item.name), \(fresh ? item.status : "last known: " + item.status)"
        if let asks = item.asks, asks > 0 { label += asks == 1 ? ", 1 open ask" : ", \(asks) open asks" }
        let detail = item.waits(at: now) ? item.recentQuestion(at: now) : item.line
        if includeWords, let words = [item.wants, detail].compactMap({ $0 }).first(where: { !$0.isEmpty }) { label += ". \(words)" }
        return label
    }

    /// Rows that fit beside the player (extra large) or below it (large).
    static func rowLimit(wide: Bool) -> Int { wide ? 6 : 4 }

    /// Waiting Heinzels first; the server's order is kept within each priority so rows do not shuffle.
    static func prioritized(_ roster: [WidgetHeinzel], now: Date = .now) -> [WidgetHeinzel] {
        func order(_ item: WidgetHeinzel) -> Int { item.waits(at: now) ? 0 : item.widgetPriority }
        return roster.enumerated().sorted { first, second in
            let one = order(first.element), other = order(second.element)
            return one != other ? one < other : first.offset < second.offset
        }.map(\.element)
    }

    /// Whom a new message goes to unless the person picks another: the one they wrote to last, else the newest chat.
    static func correspondent(_ roster: [WidgetHeinzel]) -> WidgetHeinzel? {
        let here = roster.filter { $0.state != "retired" }
        return here.filter { $0.wroteAt != nil }.max { $0.wroteAt! < $1.wroteAt! } ?? here.first
    }

    init(snapshot: ActivityWidgetData?, fresh: Bool, signedOut: Bool, limit: Int) {
        guard let snapshot else {
            state = signedOut ? .signedOut : .refresh
            rows = []
            remaining = 0
            return
        }
        let ordered = Self.prioritized(snapshot.roster)
        guard !ordered.isEmpty else {
            state = fresh && snapshot.heinzels != nil ? .empty : .refresh
            rows = []
            remaining = 0
            return
        }
        state = .chats
        rows = Array(ordered.prefix(min(8, max(1, limit))))
        remaining = WidgetRosterOverflow(deliveredCount: ordered.count, totalCount: snapshot.rosterCount,
                                         visibleCount: rows.count).remaining
    }
}

struct WidgetHeinzel: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let name: String
    let state: String
    let activity: String?
    let asks: Int?
    let lastApproved: Double?
    let nextWake: Double?
    /// The face in the pose of its state, as the app drew it.
    var portrait: Data?
    /// The same face at rest: for a state the app has not drawn yet, for the extension can't draw one.
    var calm: Data? = nil
    /// The beginning of the latest message, in one line; never shown on a locked screen.
    var says: String? = nil
    var saidBy: String? = nil
    var saidAt: Double? = nil
    /// What waits for an answer, in hz's words.
    var wants: String? = nil
    /// The latest message asks the person something; then `says` is that question.
    var question: Bool? = nil
    /// When the person last wrote to it.
    var wroteAt: Double? = nil
    /// What was said before that, oldest first; only when it is the only Heinzel.
    var talk: [Said]? = nil

    struct Said: Codable, Equatable, Sendable {
        let by: String
        let words: String
    }

    enum CodingKeys: String, CodingKey {
        case id, name, state, activity, asks, lastApproved, nextWake, portrait, calm, says, wants, question, talk
        case saidBy = "said_by", saidAt = "said_at", wroteAt = "wrote_at"
    }

    /// The words and times of a card are bounded and printable, wherever they come from.
    func wordsAreValid(now: Date) -> Bool {
        let latest = now.addingTimeInterval(ActivityWidgetData.freshness).timeIntervalSince1970
        let talk = talk ?? []
        return talk.count <= 3 && talk.allSatisfy { ["heinzel", "you"].contains($0.by) && !$0.words.isEmpty }
            && ([says, wants] + talk.map(\.words)).allSatisfy { ($0?.count ?? 0) <= 200 && $0?.rangeOfCharacter(from: .controlCharacters) == nil }
            && [nil, "heinzel", "you"].contains(saidBy)
            && [saidAt, wroteAt].allSatisfy { $0.map { $0.isFinite && $0 > 0 && $0 <= latest } ?? true }
    }

    /// What an answer of the background refresh leaves out: the faces the app drew.
    func drawn(like old: WidgetHeinzel?) -> WidgetHeinzel {
        guard let old else { return self }
        var item = self
        item.portrait = old.activity == activity && old.state == state ? old.portrait : old.calm ?? old.portrait
        item.calm = old.calm
        return item
    }

    /// The latest words as a card says them: the person's own begin with "You".
    var line: String? {
        guard let says, !says.isEmpty else { return nil }
        return saidBy == "you" ? "You: \(says)" : says
    }

    /// Whether it needs the person: hz says so, or it asked something in the chat within the last two days.
    func waits(at now: Date) -> Bool {
        guard state != "retired" else { return false }
        if widgetPriority == 0 || (asks ?? 0) > 0 || wants?.isEmpty == false { return true }
        return recentQuestion(at: now) != nil
    }

    func recentQuestion(at now: Date) -> String? {
        guard state != "retired", question == true, saidBy != "you", let saidAt,
              now.timeIntervalSince1970 - saidAt < 2 * 24 * 60 * 60 else { return nil }
        return line
    }

    /// It cannot go on, and has no open question that would say more.
    var troubled: Bool { activity == "stuck" || activity == "overloaded" && question != true }

    var portraitImage: Image? {
        guard let portrait else { return nil }
        #if os(macOS)
        return NSImage(data: portrait).map(Image.init(nsImage:))
        #else
        return UIImage(data: portrait).map(Image.init(uiImage:))
        #endif
    }

    /// Attention first, then work in progress; lifecycle state wins over stale activity.
    var widgetPriority: Int {
        if state == "retired" { return 3 }
        switch activity {
        case "waiting_for_you", "stuck", "overloaded": return 0
        case "working": return 1
        default: return 2
        }
    }

    /// The scheduled wake while it is still ahead; a passed or unusable time says nothing.
    func upcomingWake(after now: Date) -> Date? {
        guard let nextWake, nextWake.isFinite, nextWake > now.timeIntervalSince1970 else { return nil }
        return Date(timeIntervalSince1970: nextWake)
    }

    /// "Scheduled 14:30" today, with the weekday on another day, as the pinned widget says it.
    static func scheduleText(_ wake: Date, now: Date, calendar: Calendar = .current) -> String {
        calendar.isDate(wake, inSameDayAs: now)
            ? "Scheduled \(wake.formatted(date: .omitted, time: .shortened))"
            : "Scheduled \(wake.formatted(.dateTime.weekday(.abbreviated).hour().minute()))"
    }

    var status: String {
        if state == "retired" { return "Retired" }
        if state == "proposed", activity == nil || activity == "idle" { return "New" }
        switch activity {
        case "paused": return "Paused"
        case "stuck": return "Stuck"
        case "waiting_for_you": return "Waiting for you"
        case "overloaded": return "Overloaded"
        case "working": return "Working"
        case "waiting_on_others": return "Waiting on others"
        case "proud": return "Done and proud"
        case "asleep": return "Asleep"
        case "idle": return "Idle"
        default: return state.capitalized
        }
    }
}

extension CatalogHeinzel {
    var widgetHeinzel: WidgetHeinzel {
        WidgetHeinzel(id: id, name: name, state: state, activity: activity, asks: asks,
                      lastApproved: lastApproved, nextWake: nil, portrait: nil)
    }
}

struct ActivityWidgetData: Codable, Equatable {
    static let changed = Notification.Name("HeinzelWidgetSnapshotChanged")
    static let invalidated = Notification.Name("HeinzelWidgetActivationInvalidated")
    static let clearFailed = Notification.Name("HeinzelWidgetClearFailed")
    static let clearFinished = Notification.Name("HeinzelWidgetClearFinished")
    static func reportClearFailure(_ reason: String) {
        report(WidgetClearFailure(message: "Widgets may still show earlier information because " + reason + "."))
    }

    static func finished(_ target: WidgetClearFailure.Target?) {
        NotificationCenter.default.post(name: clearFinished, object: target)
    }

    static func report(_ failure: WidgetClearFailure) {
        NSLog("Heinzel widget cleanup: %@", failure.message)
        NotificationCenter.default.post(name: clearFailed, object: failure)
    }

    static let kind = "HeinzelActivity"
    static let pinnedKind = "HeinzelPinned"
    static let rosterKind = "HeinzelRoster"
    static let musicChatKind = "HeinzelMusicChat"
    static let writeKind = "HeinzelWritePrompt"
    static let chooserKind = "HeinzelChooser"
    /// The widget "From my Heinzels" (HeinzelCard.swift).
    static let cardsKind = "HeinzelCards"
    static let freshness: TimeInterval = 300
    /// The longest a card shows a state it could not renew, always with its time.
    static let longestShown: TimeInterval = 24 * 60 * 60
    @MainActor private(set) static var invalidation = 0
    private static var group: String? {
        #if os(macOS)
        // A team-prefixed group allows the signed desktop app and extension to share
        // snapshots without adding a provisioning-profile dependency to the Mac installer.
        guard let group = Bundle.main.object(forInfoDictionaryKey: "HeinzelWidgetGroup") as? String,
              group.wholeMatch(of: /[A-Z0-9]{10}\.team\.heinzel\.apple\.activity/) != nil else { return nil }
        #else
        let group = "group.team.heinzel.apple.activity"
        #endif
        return group
    }
    private static var defaults: UserDefaults? { group.flatMap(UserDefaults.init(suiteName:)) }
    // This is a label, never authority to read a snapshot or select a workspace. Keep just one
    // scope per remembered Mac. A name change updates it, forgetting the Mac removes it.
    private static let namesKey = "widgetWorkspaceNames"
    static func updateWorkspaceNames(_ names: [String: String], activation: ActivityCatalog.Activation?,
                                     storage: UserDefaults? = defaults) {
        guard let storage else { return }
        let previous = storage.dictionary(forKey: namesKey) as? [String: [String: String]] ?? [:]
        var next: [String: [String: String]] = [:]
        for (address, rawName) in names {
            let key = scope(for: address)
            let selected = activation?.endpoint == address ? activation?.scope : nil
            guard let source = selected ?? previous[key]?["scope"] else { continue }
            let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !name.isEmpty, name.count <= 64,
                  name.rangeOfCharacter(from: .controlCharacters) == nil,
                  !name.contains("/"), !name.contains("@") else { continue }
            next[key] = ["scope": source, "name": name]
        }
        if next != previous { storage.set(next, forKey: namesKey) }
    }

    static func workspaceName(for scope: String, storage: UserDefaults? = defaults) -> String? {
        let names = storage?.dictionary(forKey: namesKey) as? [String: [String: String]]
        return names?.values.first { $0["scope"] == scope }?["name"]
    }

    /// A named card or pinned Heinzel on a different Mac. Automatic places follow the current Mac.
    static func otherWorkspace(_ identifier: String?, current: String?) -> String? {
        guard let identifier, let current, let slash = identifier.firstIndex(of: "/"),
              identifier.index(after: slash) < identifier.endIndex else { return nil }
        let source = String(identifier[..<slash])
        guard source != current, source.wholeMatch(of: /[a-f0-9]{64}/) != nil else { return nil }
        return source
    }
    private static var catalogURL: URL? {
        guard let group, let directory = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else { return nil }
        return directory.appendingPathComponent("activity-catalog.sqlite")
    }
    private static var catalog: ActivityCatalog? { catalogURL.flatMap(ActivityCatalog.init(url:)) }
    static func sharedCatalogURL() -> URL? { catalogURL }
    /// Where the widget "From my Heinzels" keeps its cards. Kept here, so that ending a pairing ends them too.
    static func sharedCards() -> URL? {
        catalogURL?.deletingLastPathComponent().appendingPathComponent("heinzel-cards", isDirectory: true)
    }
    static func backgroundCatalog() -> ActivityCatalog? { catalog }
    static func refreshToken() -> Data? { catalogURL.flatMap(ActivityCatalog.refreshToken(url:)) }
    static func legacyRefreshToken() -> Data? { catalogURL.flatMap(ActivityCatalog.legacyRefreshToken(url:)) }
    static func currentActivation() -> ActivityCatalog.Activation? { catalogURL.flatMap(ActivityCatalog.activation(url:)) }
    private static let detailsKey = "activityDetailRequests"
    private static let refusedKey = "widgetSignInRefused"

    /// A sign-in hz refused, noted beside the catalog: when that could not be written, the next process of the
    /// extension must still not show what the refused sign-in had read.
    static func noteRefused(_ activation: String) { defaults?.set(activation, forKey: refusedKey) }
    static func wasRefused(_ activation: String) -> Bool { defaults?.string(forKey: refusedKey) == activation }

    let awake: Int
    let waiting: Int
    let updatedAt: Date
    var heinzels: [WidgetHeinzel]?
    var workspaceScope: String?
    var generation: String?
    var catalogUpdatedAt: Date? = nil
    var rosterCount: Int? = nil

    var expiresAt: Date { updatedAt.addingTimeInterval(Self.freshness) }
    var shownUntil: Date { updatedAt.addingTimeInterval(Self.longestShown) }
    /// Nil once the state is too old to be shown.
    func shown(at date: Date) -> Self? { date < shownUntil ? self : nil }

    func visibleInStatusMenu(scope: String?, at date: Date) -> Bool {
        guard let scope else { return false }
        return workspaceScope == scope && updatedAt <= date && date < expiresAt
    }

    var roster: [WidgetHeinzel] { heinzels ?? [] }
    /// Who waits, as every card says it: one by name, several as a number; nil when nobody does.
    static func waitingSummary(_ names: [String], atLeast reported: Int = 0) -> String? {
        let count = max(names.count, reported)
        guard count > 0 else { return nil }
        if count == 1 { return names.first.map { "\($0) waits for you" } ?? "1 waits for you" }
        return "\(count) wait for you"
    }
    var menuNeedsAttention: [WidgetHeinzel] { roster.filter { $0.widgetPriority == 0 } }

    func observationTime(for id: String) -> Date {
        roster.contains(where: { $0.id == id }) ? updatedAt : (catalogUpdatedAt ?? updatedAt)
    }

    static func scope(for origin: URL) -> String {
        #if os(macOS)
        // The local service chooses a fresh loopback port on each start.
        if origin.scheme == "http" { return scope(for: "heinzel:local-workspace") }
        #endif
        return scope(for: origin.absoluteString)
    }

    static func scope(for address: String) -> String {
        SHA256.hash(data: Data(address.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    static func currentScope(for origin: URL) -> String? {
        guard let catalogURL else { return nil }
        return ActivityCatalog.workspaceScope(url: catalogURL, endpoint: origin.absoluteString, legacy: scope(for: origin))
    }

    static func read() -> Self? {
        guard let data = catalog?.snapshot() else { return nil }
        return try? JSONDecoder().decode(Self.self, from: data)
    }

    static func reload() {
        NotificationCenter.default.post(name: changed, object: nil)
        for kind in [kind, pinnedKind, rosterKind, musicChatKind, writeKind, chooserKind] { WidgetCenter.shared.reloadTimelines(ofKind: kind) }
        WidgetCenter.shared.reloadTimelines(ofKind: cardsKind)
    }

    static func requestedDetails(scope: String) -> [String] {
        (defaults?.stringArray(forKey: detailsKey) ?? []).compactMap { value in
            let prefix = scope + "/"
            guard value.hasPrefix(prefix) else { return nil }
            let id = String(value.dropFirst(prefix.count))
            return NativeRoute.isSessionID(id) ? id : nil
        }
    }

    static func requestDetails(for id: String, scope: String) {
        guard NativeRoute.isSessionID(id), let defaults else { return }
        let current = defaults.stringArray(forKey: detailsKey) ?? []
        let key = scope + "/" + id
        guard !current.contains(key) else { return }
        defaults.set(Array(([key] + current).prefix(4)), forKey: detailsKey)
    }

    static func search(scope: String, generation: String? = nil, query: String = "", offset: Int = 0) -> [CatalogHeinzel] {
        guard let generation = generation ?? read()?.generation else { return [] }
        return catalog?.search(scope: scope, generation: generation, query: query, offset: offset) ?? []
    }

    static func find(scope: String, generation: String? = nil, id: String) -> CatalogHeinzel? {
        guard let generation = generation ?? read()?.generation else { return nil }
        return catalog?.find(scope: scope, generation: generation, id: id)
    }

    @discardableResult
    static func save(awake: Int, waiting: Int, heinzels: [WidgetHeinzel], entries: [CatalogHeinzel], workspaceScope: String, expectedToken: Data, now: Date = .now, catalogOverride: ActivityCatalog? = nil) -> Bool {
        guard awake >= 0, waiting >= 0, let catalog = catalogOverride ?? catalog else { return false }
        let generation = UUID().uuidString
        let snapshot = Self(awake: awake, waiting: waiting, updatedAt: now, heinzels: heinzels, workspaceScope: workspaceScope,
                            generation: generation, catalogUpdatedAt: now, rosterCount: entries.count)
        guard let data = try? JSONEncoder().encode(snapshot) else { return false }
        guard catalog.publish(scope: workspaceScope, generation: generation, snapshot: data, entries: entries, expectedToken: expectedToken) else { return false }
        if catalogOverride == nil { defaults?.removeObject(forKey: "activitySnapshot") }
        return true
    }

    @discardableResult
    @MainActor static func clear(expectedToken: Data? = nil, retryAuthority: Data? = nil,
                                 at url: URL? = catalogURL, invalidate: @MainActor () -> Void = didInvalidate,
                                 finish: (URL, ActivityCatalog.Activation) -> ActivityCatalog.ClearResult? = { _, _ in nil }) -> Bool {
        let original = retryAuthority.map(WidgetClearFailure.Target.authority) ?? expectedToken.map(WidgetClearFailure.Target.writer)
        guard let url else {
            report(.unavailable(target: original))
            return false
        }
        let result = ActivityCatalog.clear(url: url, expectedToken: expectedToken, retryAuthority: retryAuthority)
        if result.stale {
            // A replacement is already active. Retire only the obsolete retry action.
            if let original { finished(original) }
            return false
        }
        // The original request invalidates shared cards and defaults. A delayed retry must never do this again.
        if retryAuthority == nil, expectedToken == nil || result.retryAuthority != nil || result.revoked {
            invalidate()
        }
        let target = result.retryAuthority.map(WidgetClearFailure.Target.authority) ?? original
        var complete = result.complete
        if let activation = result.cleanup {
            // Invalidation purges the same catalog again. Report only the final outcome, and never recapture
            // another activation's cleanup handle between the two writer locks.
            let cleanup = finish(url, activation)
            if cleanup?.stale == true {
                if let original { finished(original) }
                return false
            }
            complete = cleanup?.complete == true
        }
        if complete {
            finished(original)
        } else {
            NSLog("Heinzel widget cleanup incomplete; revoked=%d catalogPurged=%d", result.revoked ? 1 : 0, result.purged ? 1 : 0)
            report(.incomplete(revoked: result.revoked, target: target, automatic: original == nil))
        }
        return complete
    }

    @MainActor static func didInvalidate() {
        invalidation &+= 1
        if let cards = sharedCards() { try? FileManager.default.removeItem(at: cards) }
        defaults?.removeObject(forKey: detailsKey)
        defaults?.removeObject(forKey: "activitySnapshot")
        NotificationCenter.default.post(name: invalidated, object: nil)
    }
}

/// Menu policy uses the same scoped snapshot as widgets; no credentials live here.
enum MacMenuStatus: String {
    case healthy, working, attention, offline, stale
    static func resolve(_ snapshot: ActivityWidgetData?, scope: String?, available: Bool, now: Date) -> Self {
        guard available, scope != nil else { return .offline }
        guard let snapshot, snapshot.visibleInStatusMenu(scope: scope, at: now) else { return .stale }
        if snapshot.waiting > 0 || snapshot.roster.contains(where: { $0.widgetPriority == 0 }) { return .attention }
        if snapshot.roster.contains(where: { $0.state != "retired" && $0.activity == "working" }) { return .working }
        return .healthy
    }
    var symbol: String {
        switch self {
        case .healthy: return "checkmark.circle"
        case .working: return "gearshape.2"
        case .attention: return "exclamationmark.circle.fill"
        case .offline: return "network.slash"
        case .stale: return "clock.badge.exclamationmark"
        }
    }
    var label: String {
        switch self {
        case .healthy: return "Heinzel: up to date"
        case .working: return "Heinzel: working"
        case .attention: return "Heinzel: needs attention"
        case .offline: return "Heinzel: offline"
        case .stale: return "Heinzel: status out of date"
        }
    }
    static func interval(open: Bool) -> TimeInterval { open ? 30 : 300 }
}

#if os(macOS)
/// Installed only by the authorized app host. The menu cannot enroll or read credentials.
@MainActor final class MacHostRefresh {
    typealias Schedule = (TimeInterval, @escaping @MainActor () async -> Void) -> (() -> Void)
    private let schedule: Schedule
    private var cancel: (() -> Void)?
    private var owner: ObjectIdentifier?
    private var revision = 0
    private var generation = 0
    private var inFlight = false
    private var refresh: (() async -> Void)?
    private var surfaces: Set<String> = []
    var didRefresh: (() -> Void)?

    init(schedule: @escaping Schedule = { delay, action in
        let task = Task { @MainActor in
            do { try await Task.sleep(for: .seconds(delay)) } catch { return }
            guard !Task.isCancelled else { return }
            await action()
        }
        return { task.cancel() }
    }) { self.schedule = schedule }

    func install(owner: ObjectIdentifier, revision: Int, refresh: @escaping () async -> Void) {
        guard self.owner != owner || self.revision != revision else { return }
        self.owner = owner
        self.revision = revision
        self.refresh = refresh
        restart()
    }

    func remove(owner: ObjectIdentifier) {
        guard self.owner == owner else { return }
        generation += 1
        cancel?()
        cancel = nil
        self.owner = nil
        refresh = nil
    }

    func setVisible(_ visible: Bool, surface: String) {
        let wasOpen = !surfaces.isEmpty
        if visible { surfaces.insert(surface) } else { surfaces.remove(surface) }
        if wasOpen != !surfaces.isEmpty { restart() }
    }

    private func restart() {
        generation += 1
        cancel?()
        cancel = nil
        // Cancellation fences publication but WebKit may keep fetching until its
        // callback returns. Keep the slot through that await, across owners too.
        guard refresh != nil, !inFlight else { return }
        enqueue(after: 0, generation: generation)
    }

    private func enqueue(after delay: TimeInterval, generation: Int) {
        cancel = schedule(delay) { [weak self] in
            guard let self, !Task.isCancelled, !self.inFlight,
                  self.generation == generation, let refresh = self.refresh else { return }
            self.inFlight = true
            await refresh()
            self.inFlight = false
            self.cancel = nil
            if self.generation != generation {
                if self.refresh != nil { self.enqueue(after: 0, generation: self.generation) }
                return
            }
            guard !Task.isCancelled, self.generation == generation else { return }
            self.didRefresh?()
            self.enqueue(after: MacMenuStatus.interval(open: !self.surfaces.isEmpty), generation: generation)
        }
    }
}

@MainActor enum MacMenuHostSource {
    static let scheduler = MacHostRefresh()
}
#endif

/// Only non-secret, captured identities can be retried. Never use the workspace current at button-press time.
struct WidgetClearFailure: Equatable, Sendable {
    enum Target: Equatable, Sendable {
        case authority(Data)
        case writer(Data)
        case activation(ActivityCatalog.Activation)
    }

    let message: String
    var target: Target? = nil
    var blocked = false
    var automatic = false

    func resolved(by note: Notification) -> Bool {
        guard note.name == ActivityWidgetData.clearFinished else { return false }
        // A successful full clear resolves prior notices. A scoped completion resolves only its own notice.
        return note.object == nil || (note.object as? Target).map { $0 == target } == true
    }

    static func unavailable(target: Target?) -> Self {
        Self(message: "Heinzel can’t reach widget storage on this device. Widgets may still show earlier information.",
             target: target)
    }

    static func incomplete(revoked: Bool, target: Target?, automatic: Bool = false) -> Self {
        let message = revoked
            ? "Access to the old widget data is blocked. Some data couldn’t be deleted from this device. Widgets may show their last update until they refresh."
            : "Heinzel couldn’t confirm that widget access has stopped. Widgets may still show information from the previous workspace."
        return Self(message: message, target: target, blocked: revoked, automatic: automatic && target != nil)
    }
}
