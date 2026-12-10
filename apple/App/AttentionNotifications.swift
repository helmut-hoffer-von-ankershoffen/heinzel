import Foundation
import UserNotifications

/// The iPhone's local countdown notifications: without a relay they are what alerts, one per alerting step, scheduled
/// ahead with the prototype's lines. Nothing for a meeting with nothing after it, once you are going, or when skipped.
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
}

/// What scheduling needs of the notification centre.
protocol AttentionNoticeCenter {
    func pendingNotices() async -> [String]
    func removeNotices(_ identifiers: [String], delivered: Bool)
    func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws
}

enum AttentionNotifications {
    static let prefix = "heinzel.attention."
    static let freeCategory = "heinzel.attention.free"
    static let joinCategory = "heinzel.attention.join"
    static let followCategory = "heinzel.attention.follow"
    private static let actionPrefix = "heinzel.attention.act."

    /// The acts behind a long press, per category; those in `inPlace` run without opening the app.
    static let categories: [String: [AttentionAct]] = [
        freeCategory: [.late, .decline, .mute],
        joinCategory: [.join, .late, .decline, .mute],
        followCategory: [.gonext, .extend, .mute],
    ]
    static let inPlace: Set<AttentionAct> = [.mute, .gonext]

    static func actionIdentifier(_ act: AttentionAct) -> String { actionPrefix + act.rawValue }

    /// The object and act of a tapped notification of ours; a plain tap has no act.
    static func response(identifier: String, action: String, object: String?) -> (id: String, act: AttentionAct?)? {
        guard identifier.hasPrefix(prefix), let object, LiveRoute.validID(object) else { return nil }
        guard action.hasPrefix(actionPrefix) else { return (object, nil) }
        return AttentionAct(rawValue: String(action.dropFirst(actionPrefix.count))).map { (object, $0) }
    }

    static func plan(_ object: AttentionObject?, now: Date = .now,
                     time: (Date) -> String = { $0.formatted(date: .omitted, time: .shortened) }) -> [AttentionNotice] {
        guard let object, object.done == nil, !object.skip, object.quiet != true,
              object.mode != .going else { return [] }
        return AttentionPresentation.alertOffsets.compactMap { offset in
            let date = Date(timeIntervalSince1970: TimeInterval(object.target + offset * 60))
            guard date > now else { return nil }
            let shown = AttentionPresentation(object, now: date, time: time)
            // Nothing after the meeting: only the end itself is worth a notification.
            if object.mode == .meetNone && shown.phoneSound != .sound { return nil }
            let sound: AttentionNotice.Sound = switch shown.phoneSound {
            case .silent, .muted: .none
            case .haptic: .tap
            case .sound, .soundAndHaptic: .standard
            }
            let category: String? = object.mode == .meetFollow
                ? (object.allows(.gonext) ? followCategory : nil)
                : !object.allows(.late) ? nil
                : offset >= -1 && object.next?.joinURL != nil ? joinCategory : freeCategory
            return AttentionNotice(
                identifier: "\(prefix)\(object.id).\(offset)", date: date, title: object.speaker.name,
                body: shown.line, sound: sound, category: category, object: object.id)
        }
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
            AttentionPresentation.alertOffsets.map { "\(prefix)\(item.id).\($0)" }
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

    func removeNotices(_ identifiers: [String], delivered: Bool) {
        removePendingNotificationRequests(withIdentifiers: identifiers)
        if delivered { removeDeliveredNotifications(withIdentifiers: identifiers) }
    }

    func schedule(_ notice: AttentionNotice, after seconds: TimeInterval) async throws {
        let content = UNMutableNotificationContent()
        content.title = notice.title
        content.body = notice.body
        content.userInfo = ["attention": notice.object]
        if let category = notice.category { content.categoryIdentifier = category }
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
    /// Adds the countdown's categories beside whatever the app registered: setting replaces them all.
    static func register(_ center: UNUserNotificationCenter = .current()) async {
        let titles: [AttentionAct: String] = [
            .join: String(localized: "ATTENTION_JOIN"), .late: String(localized: "ATTENTION_LATE"),
            .decline: String(localized: "ATTENTION_DECLINE"), .gonext: String(localized: "ATTENTION_GONEXT"),
            .extend: String(localized: "ATTENTION_STAY"), .mute: String(localized: "ATTENTION_MUTE"),
        ]
        let ours = categories.map { name, acts in
            UNNotificationCategory(identifier: name, actions: acts.map { act in
                UNNotificationAction(identifier: actionIdentifier(act), title: titles[act] ?? act.rawValue,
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
