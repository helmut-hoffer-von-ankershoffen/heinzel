import UserNotifications

extension PushNotice {
    /// The notification a notice becomes, in the extension (iOS) and the app (macOS) alike.
    func content(workspace: String, sound: UNNotificationSound? = nil) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        if let heinzel { content.subtitle = heinzel }
        content.threadIdentifier = chatSession ?? kind
        if let category { content.categoryIdentifier = category }
        content.userInfo = userInfo(workspace: workspace)
        content.sound = sound
        return content
    }
}
