import Foundation
import UserNotifications

/// The iPhone's local countdown notifications: without a relay they are what alerts, one per alerting step, scheduled
/// ahead with the prototype's lines. Nothing once you are going, or when skipped.
struct AttentionNotice: Equatable, Sendable {
    enum Sound: Equatable, Sendable {
        case none
        /// A silent sound, so the phone only vibrates.
        case tap
        case standard
    }

    let identifier: String
    let date: Date
    let title: String
    let body: String
    let sound: Sound
    let category: String?
    let object: String
    /// The last minute, and nobody reacted on any device: it may break through a Focus. A reaction removes it before.
    var urgent = false
    /// Which meeting its Join opens, see `AttentionObject.mark`.
    var meeting: String? = nil
}

/// What scheduling needs of the notification centre.
protocol AttentionNoticeCenter {
    func pendingNotices() async -> [String]
    /// The countdown's own among those shown, the pushed ones too.
    func shownNotices() async -> [String]
    func removeNotices(_ identifiers: [String], delivered: Bool)
    func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws
}

enum AttentionNotifications {
    static let prefix = "heinzel.attention."
    /// The start's steps while the meeting before it still runs: the same offsets, for the next start.
    static let nextSuffix = ".next"
    private static let actionPrefix = "heinzel.attention.act."
    private static let rowPrefix = "heinzel.attention.row."

    /// The rows a long press can show: iOS wants every category registered ahead, with at most four buttons. They are
    /// the first clicks of hz's rows (the probe holds them against the served situations).
    static let rows: [[AttentionAct]] = [
        [.join, .onmyway, .late], [.onmyway, .late], [.join, .onmyway], [.onmyway],
        [.join, .onmyway, .late, .extend], [.onmyway, .late, .extend], [.join, .onmyway, .extend], [.onmyway, .extend],
        [.join, .onmyway, .accept, .decline], [.onmyway, .accept, .decline],
        [.join, .late, .decline], [.late, .decline], [.gonext, .extend], [.ended, .extend],
        [.join, .onmyway, .break, .extend], [.onmyway, .break, .extend], [.join, .onmyway, .stay], [.onmyway, .stay],
        [.focus, .ended, .extend], [.join, .ended, .extend], [.ended, .join, .extend],
        [.decline, .join, .onmyway, .late], [.decline, .onmyway, .late], [.decline, .join, .onmyway, .extend],
        [.decline, .onmyway, .extend], [.decline, .join, .onmyway, .stay], [.decline, .onmyway, .stay],
        [.choose], [.ended, .choose], [.ended, .choose, .extend],
    ]

    /// The acts behind a long press, per category; those in `inPlace` run without opening the app.
    static let categories: [String: [AttentionAct]] = Dictionary(
        uniqueKeysWithValues: rows.map { (identifier($0), $0.count < 4 ? $0 + [.mute] : $0) })
    static let inPlace: Set<AttentionAct> = CountdownPresentation.inPlace.union([.mute])

    private static func identifier(_ row: [AttentionAct]) -> String {
        rowPrefix + row.map(\.rawValue).joined(separator: "-")
    }

    /// The category with hz's row, or nil when this app has none for it: the notification then has no buttons.
    static func category(_ object: AttentionObject) -> String? {
        let name = identifier(object.sight.prefix(4).compactMap(\.known))
        return categories[name] == nil ? nil : name
    }

    static func actionIdentifier(_ act: AttentionAct) -> String { actionPrefix + act.rawValue }

    /// The object and act of a tapped notification of ours; a plain tap has no act.
    static func response(identifier: String, action: String, object: String?) -> (id: String, act: AttentionAct?)? {
        guard identifier.hasPrefix(prefix), let object, LiveRoute.validID(object) else { return nil }
        guard action.hasPrefix(actionPrefix) else { return (object, nil) }
        return AttentionAct(rawValue: String(action.dropFirst(actionPrefix.count))).map { (object, $0) }
    }

    static func plan(_ object: AttentionObject?, now: Date = .now,
                     time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) -> [AttentionNotice] {
        // What its buttons are about, before a title is hidden: a meeting without a link is known by its title.
        let mark = object?.mark
        // A notification stands on a locked screen: a private meeting has no title there.
        guard let object = object?.veiled(.alone, opened: false),
              object.done == nil, !object.skip, object.mode != .going else { return [] }
        let own = ownStart(object, now: now)
        guard object.loudness != .silent else { return own }
        var notices = steps(object, mark, now: now, time: time) + own
        if object.gap > 0 {
            // It ends before the next one starts: no late step at the end, and the start's own steps already now,
            // since this app may not run again in between.
            notices = notices.filter { $0.date <= Date(timeIntervalSince1970: TimeInterval(object.target)) }
                + (object.between.loudness == .silent ? [] : steps(object.between, mark, now: now, suffix: nextSuffix, time: time))
                    .filter { $0.date > Date(timeIntervalSince1970: TimeInterval(object.target)) }
        }
        return notices
    }

    /// One soft line when a block of my own begins while a meeting runs.
    private static func ownStart(_ object: AttentionObject, now: Date) -> [AttentionNotice] {
        let block = object.nudge == true ? object.next.map { ($0.title, object.target) }
            : object.also?.own == true ? object.also.map { ($0.title, $0.start) } : nil
        guard let (title, start) = block, !object.muted, Double(start) > now.timeIntervalSince1970 else { return [] }
        return [AttentionNotice(
            identifier: "\(prefix)\(object.id).0.own", date: Date(timeIntervalSince1970: TimeInterval(start)),
            title: object.speaker.name, body: "\(AttentionPresentation.short(title)) starts now.", sound: .tap,
            category: nil, object: object.id)]
    }

    private static func steps(_ object: AttentionObject, _ mark: String?, now: Date, suffix: String = "",
                              time: (Date) -> String) -> [AttentionNotice] {
        AttentionPresentation.alertOffsets.compactMap { offset in
            let date = Date(timeIntervalSince1970: TimeInterval(object.target + offset * 60))
            guard date > now, !object.resting(at: date) else { return nil }
            let shown = AttentionPresentation(object, now: date, time: time)
            // Nothing after the meeting: its end and, softly, 5 and 2 minutes before it; before a maybe, only its start.
            if object.mode == .meetNone && shown.phoneSound != .sound && shown.phoneSound != .haptic { return nil }
            if object.loudness == .soft && offset != 0 { return nil }
            let sound: AttentionNotice.Sound = switch shown.phoneSound {
            case .silent, .muted: .none
            case .haptic: .tap
            case .sound, .soundAndHaptic: .standard
            }
            return AttentionNotice(
                identifier: "\(prefix)\(object.id).\(offset)\(suffix)", date: date, title: object.speaker.name,
                body: shown.line, sound: sound, category: category(object), object: object.id,
                urgent: offset == -1 && object.mode != .meetNone && object.gap == 0 && sound != .none,
                meeting: mark)
        }
    }

    /// Whether a notification is one of the countdown's: planned here, or pushed by hz under a name that says nothing.
    static func isOurs(_ identifier: String, _ info: [AnyHashable: Any]) -> Bool {
        identifier.hasPrefix(prefix) || (info["notice"] as? String)?.hasPrefix("countdown-") == true
    }

    /// The sign-in is gone: no step rings any more, and none stays on the Lock Screen with a title.
    static func forget(center: some AttentionNoticeCenter, now: Date = .now, claims: (any CountdownClaimStore)? = nil) async {
        let planned = await center.pendingNotices().filter { $0.hasPrefix(prefix) }
        await center.removeNotices(planned + center.shownNotices(), delivered: true)
        if let claims { planned.forEach { CountdownClaims.release($0, in: claims, now: now) } }
    }

    /// Makes the pending notifications match the object. Delivered ones stay while there is still something to say.
    /// `claims` is shared with the notification extension: a step a push already rang is not scheduled again.
    static func sync(_ object: AttentionObject?, center: some AttentionNoticeCenter, now: Date = .now,
                     claims: (any CountdownClaimStore)? = nil) async {
        let notices = plan(object, now: now)
        let wanted = Set(notices.map(\.identifier))
        let pending = await center.pendingNotices().filter { $0.hasPrefix(prefix) }
        let over = object == nil || object?.done != nil || object?.mode == .going || object?.skip == true
        let all = object.map { item in
            AttentionPresentation.alertOffsets.flatMap { offset in
                ["", nextSuffix].map { "\(prefix)\(item.id).\(offset)\($0)" }
            } + ["\(prefix)\(item.id).failed"]
        } ?? []
        let removed = pending.filter { !wanted.contains($0) } + (over ? all : [])
        center.removeNotices(removed, delivered: over)
        if let claims {
            removed.forEach { CountdownClaims.release($0, in: claims, now: now) }
            CountdownClaims.prune(claims, now: now)
        }
        for notice in notices {
            let due = Int(notice.date.timeIntervalSince1970)
            if let claims, !CountdownClaims.claim(notice.identifier, due: due, by: .local, in: claims),
               claims.value(notice.identifier) != nil { continue }
            do {
                try await center.schedule(notice, after: max(1, notice.date.timeIntervalSince(now)))
            } catch {
                NSLog("Heinzel countdown: notification not scheduled: %@", String(describing: error))
            }
        }
    }
}

#if os(iOS)
extension UNUserNotificationCenter: AttentionNoticeCenter {
    func pendingNotices() async -> [String] { await pendingNotificationRequests().map(\.identifier) }

    func shownNotices() async -> [String] {
        await deliveredNotifications().map(\.request)
            .filter { AttentionNotifications.isOurs($0.identifier, $0.content.userInfo) }.map(\.identifier)
    }

    func removeNotices(_ identifiers: [String], delivered: Bool) {
        removePendingNotificationRequests(withIdentifiers: identifiers)
        if delivered { removeDeliveredNotifications(withIdentifiers: identifiers) }
    }

    func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws {
        let content = UNMutableNotificationContent()
        content.title = notice.title
        content.body = notice.body
        content.userInfo = ["attention": notice.object].merging(notice.meeting.map { ["meeting": $0] } ?? [:]) { $1 }
        if let category = notice.category { content.categoryIdentifier = category }
        if notice.urgent { content.interruptionLevel = .timeSensitive }
        switch notice.sound {
        case .none: content.sound = nil
        case .standard: content.sound = .default
        case .tap: content.sound = AttentionNotifications.silentSound()
        }
        try await add(UNNotificationRequest(
            identifier: notice.identifier, content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: seconds, repeats: false)))
    }
}

extension AttentionNotifications {
    /// A button of a notification did nothing: said in one, since the app is not on screen.
    static func failed(_ object: String, center: UNUserNotificationCenter = .current()) async {
        let content = UNMutableNotificationContent()
        content.title = "Not done"
        content.body = "The meeting changed or hz can’t be reached. Open Heinzel to see it."
        content.userInfo = ["attention": object]
        try? await center.add(UNNotificationRequest(identifier: "\(prefix)\(object).failed", content: content, trigger: nil))
    }

    /// Adds the countdown's categories beside whatever the app registered: setting replaces them all.
    static func register(_ center: UNUserNotificationCenter = .current()) async {
        let ours = categories.map { name, acts in
            UNNotificationCategory(identifier: name, actions: acts.map { act in
                let word = act == .extend && acts.contains(where: { [.onmyway, .gonext].contains($0) }) ? "stay"
                    : act == .gonext ? "onmyway" : act == .stay ? "stay_here" : act == .choose ? "which" : act.rawValue
                return UNNotificationAction(identifier: actionIdentifier(act), title: AttentionWords.text(word) ?? act.rawValue,
                                            options: inPlace.contains(act) ? [] : [.foreground])
            }, intentIdentifiers: [])
        }
        let others = await center.notificationCategories().filter { categories[$0.identifier] == nil }
        center.setNotificationCategories(others.union(ours))
        _ = silentSound()  // a countdown push names it too, also before anything was scheduled here
    }

    /// A fifth of a second of silence in Library/Sounds, written once.
    static func silentSound() -> UNNotificationSound {
        let name = "heinzel-tap.wav"
        let folder = URL.libraryDirectory.appendingPathComponent("Sounds", isDirectory: true)
        let file = folder.appendingPathComponent(name)
        if !FileManager.default.fileExists(atPath: file.path) {
            let samples = 1600
            func little(_ value: Int, _ bytes: Int) -> Data { Data((0..<bytes).map { UInt8(value >> ($0 * 8) & 255) }) }
            var wave = Data("RIFF".utf8) + little(36 + samples * 2, 4) + Data("WAVEfmt ".utf8)
            wave += little(16, 4) + little(1, 2) + little(1, 2) + little(8000, 4) + little(16000, 4)
            wave += little(2, 2) + little(16, 2) + Data("data".utf8) + little(samples * 2, 4) + Data(count: samples * 2)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try? wave.write(to: file)
        }
        return UNNotificationSound(named: UNNotificationSoundName(name))
    }
}
#endif
