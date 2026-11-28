import UserNotifications

/// Opens each push with this device's key and shows the notice (ADR 0176). The system shows the relay's placeholder
/// until this replaces it; when a push can't be opened, the placeholder stays: never the ciphertext.
final class NotificationService: UNNotificationServiceExtension {
    private var deliver: ((UNNotificationContent) -> Void)?
    private var fallback: UNNotificationContent?

    override func didReceive(
        _ request: UNNotificationRequest, withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void
    ) {
        deliver = contentHandler
        fallback = request.content
        contentHandler(Self.content(for: request.content))
        deliver = nil
    }

    override func serviceExtensionTimeWillExpire() {
        if let deliver, let fallback { deliver(fallback) }
        deliver = nil
    }

    static func content(for original: UNNotificationContent) -> UNNotificationContent {
        guard let sealed = original.userInfo["e"] as? String, let store = PushKeyStore.current,
              let identity = store.load(),
              let opened = try? PushSeal.open(sealed, key: identity.agreement, device: identity.device),
              case .notice(let notice) = try? PushPayload.decode(opened) else { return original }
        return notice.content(sound: original.sound)
    }
}
