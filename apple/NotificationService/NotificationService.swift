import UserNotifications
import WidgetKit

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
        let content = Self.content(for: request.content)
        // What is worth a notice is news for the cards too: a Heinzel asks, or is done. They ask hz themselves.
        if content !== request.content {
            for kind in ["HeinzelActivity", "HeinzelPinned", "HeinzelRoster", "HeinzelMusicChat", "HeinzelWritePrompt"] {
                WidgetCenter.shared.reloadTimelines(ofKind: kind)
            }
        }
        contentHandler(content)
        deliver = nil
    }

    override func serviceExtensionTimeWillExpire() {
        if let deliver, let fallback { deliver(fallback) }
        deliver = nil
    }

    /// The notice, opened with the identity the push names; the placeholder when none opens it, it is stale, or
    /// anything is malformed. The notification carries the workspace of that identity, so its actions go back there.
    static func content(for original: UNNotificationContent) -> UNNotificationContent {
        guard let sealed = original.userInfo["e"] as? String, let hint = original.userInfo["k"] as? String,
              let identity = PushKeyStore.current?.identity(hint: hint),
              let opened = try? PushSeal.open(sealed, key: identity.agreement, device: identity.device),
              case .notice(let notice) = try? PushPayload.decode(opened) else { return original }
        let content = notice.content(workspace: identity.workspace, sound: original.sound)
        notice.countdown?.apply(to: content, claims: PushKeyStore.current)
        return content
    }
}
