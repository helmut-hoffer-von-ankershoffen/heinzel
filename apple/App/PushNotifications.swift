import Foundation
import UserNotifications
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// Pushes from the connected workspace's hz install (ADR 0176), dark unless the build sets `HeinzelPushEnabled`.
///
/// The page registers this device through `window.heinzelDesktop.push`: the app asks for permission, gets an APNs
/// token, makes the device's key pair once and hands the page what it registers over its own paired connection. The
/// extension shows iOS pushes; on a Mac the app opens them itself and posts the notice. Every action needs unlock and
/// opens the app: Reply sends its text through the v1 `compose` envelope (ADR 0170), Approve and Reject open the
/// notice's review. Nothing goes back through the relay.
@MainActor
final class PushNotifications {
    static let shared = PushNotifications()

    private let center = UNUserNotificationCenter.current()
    private let workspaceKey = "heinzelPushWorkspace"
    private var tokenWaiters: [CheckedContinuation<Data?, Never>] = []
    private var pendingReply: (scope: String, envelope: [String: Any])?

    static var enabledInBuild: Bool {
        Bundle.main.object(forInfoDictionaryKey: "HeinzelPushEnabled") as? String == "YES" && PushKeyStore.current != nil
    }

    /// The workspace scope that registered this device last: pushes and their actions belong to it.
    private var workspace: String? {
        get { UserDefaults.standard.string(forKey: workspaceKey) }
        set { UserDefaults.standard.set(newValue, forKey: workspaceKey) }
    }

    func installCategories() {
        guard Self.enabledInBuild else { return }
        let reply = UNTextInputNotificationAction(
            identifier: PushCategory.replyAction, title: "Reply", options: [.authenticationRequired, .foreground],
            textInputButtonTitle: "Send", textInputPlaceholder: "Your answer"
        )
        let approve = UNNotificationAction(
            identifier: PushCategory.approveAction, title: "Approve", options: [.authenticationRequired, .foreground]
        )
        let reject = UNNotificationAction(
            identifier: PushCategory.rejectAction, title: "Reject",
            options: [.authenticationRequired, .foreground, .destructive]
        )
        center.setNotificationCategories([
            UNNotificationCategory(identifier: PushCategory.reply, actions: [reply], intentIdentifiers: []),
            UNNotificationCategory(identifier: PushCategory.decide, actions: [approve, reject], intentIdentifiers: []),
        ])
    }

    /// What the page registers, or `["problem": …]` in words.
    func enable(scope: String) async -> [String: Any] {
        guard Self.enabledInBuild, let store = PushKeyStore.current else {
            return ["problem": "This build of Heinzel can't receive pushes."]
        }
        guard (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) == true else {
            return ["problem": "Notifications are off for Heinzel in System Settings."]
        }
        guard let token = await apnsToken() else {
            return ["problem": "Apple's push service gave this device no token. Try again later."]
        }
        guard let identity = store.loadOrCreate() else { return ["problem": "The device key could not be kept."] }
        workspace = scope
        #if DEBUG
        let environment = "sandbox"
        #else
        let environment = "production"
        #endif
        #if os(macOS)
        let platform = "macos", name = "Mac"
        #else
        let platform = "ios", name = UIDevice.current.model
        #endif
        return [
            "device": identity.device, "name": name, "platform": platform, "environment": environment,
            "topic": Bundle.main.bundleIdentifier ?? "", "token": token.map { String(format: "%02x", $0) }.joined(),
            "public_key": identity.agreement.publicKey.rawRepresentation.base64URL,
        ]
    }

    func disable() -> [String: Any] {
        workspace = nil
        #if os(macOS)
        NSApplication.shared.unregisterForRemoteNotifications()
        #else
        UIApplication.shared.unregisterForRemoteNotifications()
        #endif
        return ["ok": true]
    }

    private func apnsToken() async -> Data? {
        await withCheckedContinuation { continuation in
            tokenWaiters.append(continuation)
            #if os(macOS)
            NSApplication.shared.registerForRemoteNotifications()
            #else
            UIApplication.shared.registerForRemoteNotifications()
            #endif
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(20))
                self?.finish(nil)
            }
        }
    }

    func received(token: Data) { finish(token) }
    func failed() { finish(nil) }

    private func finish(_ token: Data?) {
        let waiters = tokenWaiters
        tokenWaiters = []
        for waiter in waiters { waiter.resume(returning: token) }
    }

    /// A background push: on a Mac the notice to post, anywhere the notices seen elsewhere to remove.
    func received(remote userInfo: [AnyHashable: Any]) async {
        guard Self.enabledInBuild, let sealed = userInfo["e"] as? String, let identity = PushKeyStore.current?.load(),
              let opened = try? PushSeal.open(sealed, key: identity.agreement, device: identity.device),
              let payload = try? PushPayload.decode(opened) else { return }
        switch payload {
        case .notice(let notice):
            #if os(macOS)
            let request = UNNotificationRequest(
                identifier: "push:" + notice.id, content: notice.content(sound: .default), trigger: nil
            )
            try? await center.add(request)
            #endif
        case .clear(let ids):
            let seen = Set(ids)
            let delivered = await center.deliveredNotifications()
            let gone = delivered.filter { ($0.request.content.userInfo["notice"] as? String).map(seen.contains) == true }
            center.removeDeliveredNotifications(withIdentifiers: gone.map(\.request.identifier))
        }
    }

    /// What an action needs of a push notification's response, read where the system delivers it.
    struct Response: Sendable {
        let action: String
        let info: [String: String]
        let text: String?

        init?(_ response: UNNotificationResponse) {
            let raw = response.notification.request.content.userInfo
            var info: [String: String] = [:]
            for key in ["notice", "path", "session", "heinzel"] { info[key] = raw[key] as? String }
            guard info["notice"] != nil, info["path"] != nil else { return nil }
            action = response.actionIdentifier
            self.info = info
            text = (response as? UNTextInputNotificationResponse)?.userText
        }
    }

    /// Act on a push notification's response: reply, or open the notice's review.
    func respond(_ response: Response) {
        guard let path = response.info["path"], let scope = workspace else { return }
        switch response.action {
        case PushCategory.replyAction:
            guard let text = response.text,
                  let envelope = PushReply.envelope(id: UUID(), userInfo: response.info, text: text) else { return }
            pendingReply = (scope, envelope)
            WorkspaceNotifications.shared.open(scope: scope, path: path)
        case UNNotificationDefaultActionIdentifier, PushCategory.approveAction, PushCategory.rejectAction:
            // The review decides, with its exact terms (ADR 0068): the notification only opens it.
            WorkspaceNotifications.shared.open(scope: scope, path: path)
        default: break
        }
    }

    /// The reply waiting for this workspace's page, once.
    func takeReply(scope: String) -> [String: Any]? {
        guard let pendingReply, pendingReply.scope == scope else { return nil }
        self.pendingReply = nil
        return pendingReply.envelope
    }
}

#if os(iOS)
/// The system's APNs callbacks on iPhone and iPad; the Mac's come to `LocalService`.
final class PushAppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        MainActor.assumeIsolated { PushNotifications.shared.received(token: token) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {
        MainActor.assumeIsolated { PushNotifications.shared.failed() }
    }

    /// A background push (`remote-notification`): notices seen elsewhere leave Notification Center.
    func application(
        _ application: UIApplication, didReceiveRemoteNotification userInfo: [AnyHashable: Any]
    ) async -> UIBackgroundFetchResult {
        guard let sealed = userInfo["e"] as? String else { return .noData }
        await PushNotifications.shared.received(remote: ["e": sealed])
        return .newData
    }
}
#endif
