import UserNotifications

extension PushNotice {
    /// The notification a notice becomes, in the extension (iOS) and the app (macOS) alike.
    func content(workspace: String, sound: UNNotificationSound? = nil) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = title
        // Approve acts on exactly these, so they are what the notification shows.
        content.body = grant?.terms ?? body
        if let heinzel { content.subtitle = heinzel }
        content.threadIdentifier = chatSession ?? kind
        if let category { content.categoryIdentifier = category }
        content.userInfo = userInfo(workspace: workspace)
        content.sound = withSound ? .default : sound
        return content
    }
}

extension PushCountdown {
    /// Ring the step, or show it silently when the phone's own notification rings it (or it is late).
    func apply(to content: UNMutableNotificationContent, claims: (any CountdownClaimStore)?, now: Date = Date()) {
        guard rings(claims, now: now) else {
            content.sound = nil
            content.interruptionLevel = .passive
            return
        }
        // The app writes the silent file that makes the phone only vibrate.
        if urgent == true { content.interruptionLevel = .timeSensitive }
        content.sound = sound == .tap ? UNNotificationSound(named: UNNotificationSoundName("heinzel-tap.wav")) : .default
    }
}

/// What the app says after acting in the background: a confirmation, or that it did not happen. `userInfo` is what a
/// tap needs; a reply that was not sent keeps its text, id and grant there, so it survives the app ending.
enum PushFollowUp {
    static let notSent = "Not sent. Open Heinzel to send your answer"

    static func content(_ title: String, info: [String: String]) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = title
        content.userInfo = info.filter { ["notice", "path", "workspace", "session", "heinzel"].contains($0.key) }
        return content
    }

    static func unsent(info: [String: String], grant: String, text: String, id: String) -> UNMutableNotificationContent {
        let content = content(notSent, info: info)
        content.userInfo["grant"] = grant
        content.userInfo["replyText"] = text
        content.userInfo["replyID"] = id
        return content
    }
}
