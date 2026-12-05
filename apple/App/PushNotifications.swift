import Foundation
import UserNotifications
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// Pushes from each connected workspace's hz install (ADR 0176); nothing is pushed until a workspace has the
/// preview feature `push_notices` and its page registers this device.
///
/// Each workspace gets its own device id and key pair (`PushKeyStore`), so a notice opens only with the key of the
/// install that sent it, and its actions go back to that workspace's page only. The page registers through
/// `window.heinzelDesktop.push` over its own paired connection: on "Push to this device", again on every load while
/// the workspace is on, and when APNs gives this device a new token. Turning it off forgets the key here and the page
/// unregisters the device at hz. After a reinstall (the Keychain outlives the app) every key is made anew.
///
/// A paired page also registers the workspace's action key (ADR 0181), for background actions: `DeviceActionSigner.ready`.
///
/// The extension shows iOS pushes; on a Mac the app opens them itself and posts the notice. Every action needs unlock
/// and opens the app: Reply sends its text through the v1 `compose` envelope (ADR 0170), Approve and Reject open the
/// notice's review. Nothing goes back through the relay.
@MainActor
final class PushNotifications {
    static let shared = PushNotifications()
    static let tokenChanged = Notification.Name("heinzelPushTokenChanged")

    // On first use: the system center needs an app bundle, and a page event reaches `shared` without one in tests.
    private lazy var center = UNUserNotificationCenter.current()
    private let defaults = UserDefaults.standard
    private let scopesKey = "heinzelPushWorkspaces"
    private let tokenKey = "heinzelPushToken"
    private let installKey = "heinzelPushInstall"
    private var tokenWaiters: [CheckedContinuation<Data?, Never>] = []
    private var replies = PushReplyQueue()

    static var enabledInBuild: Bool {
        Bundle.main.object(forInfoDictionaryKey: "HeinzelPushEnabled") as? String == "YES" && PushKeyStore.current != nil
    }

    /// The workspaces this device takes pushes from.
    private var scopes: Set<String> {
        get { Set(defaults.stringArray(forKey: scopesKey) ?? []) }
        set { defaults.set(newValue.sorted(), forKey: scopesKey) }
    }

    private var token: String? {
        get { defaults.string(forKey: tokenKey) }
        set { defaults.set(newValue, forKey: tokenKey) }
    }

    /// At launch: categories, a fresh set of keys after a reinstall, and a new token request while any workspace is on.
    func install() {
        guard Self.enabledInBuild, let store = PushKeyStore.current else { return }
        if defaults.string(forKey: installKey) == nil {
            // App storage is new (a first launch or a reinstall) but the Keychain may hold an earlier install's keys.
            store.deleteAll()
            scopes = []
            token = nil
            defaults.set(UUID().uuidString, forKey: installKey)
        }
        installCategories()
        if !scopes.isEmpty { requestToken() }
    }

    private func installCategories() {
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
        #if os(iOS)
        // Setting replaces every category: the countdown's go back beside these.
        Task { await AttentionNotifications.register() }
        #endif
    }

    /// `action_key` goes only to a page that sends its paired device token: hz refuses it from any other (ADR 0181),
    /// and the refusal would take the push registration with it.
    private func registration(
        for identity: PushKeyStore.Identity, token: String, paired: Bool
    ) -> [String: Any] {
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
        var registration: [String: Any] = [
            "device": identity.device, "name": name, "platform": platform, "environment": environment,
            "topic": Bundle.main.bundleIdentifier ?? "", "token": token,
            "public_key": identity.agreement.publicKey.rawRepresentation.base64URL,
        ]
        if paired, let key = PushKeyStore.current?.loadOrCreateActionKey(workspace: identity.workspace) {
            registration["action_key"] = key.publicKey.rawRepresentation.base64URL
            registration["action_scopes"] = ["attention"]
        }
        return registration
    }

    /// What the page registers, or `["problem": …]` in words: the person turned push on for this workspace.
    func enable(scope: String, paired: Bool = false) async -> [String: Any] {
        guard Self.enabledInBuild, let store = PushKeyStore.current else {
            return ["problem": "This build of Heinzel can't receive pushes."]
        }
        guard (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) == true else {
            return ["problem": "Notifications are off for Heinzel in System Settings."]
        }
        guard let token = await apnsToken() else {
            return ["problem": "Apple's push service gave this device no token. Try again later."]
        }
        guard let identity = store.loadOrCreate(workspace: scope) else {
            return ["problem": "The device key could not be kept."]
        }
        scopes.insert(scope)
        return registration(for: identity, token: token.map { String(format: "%02x", $0) }.joined(), paired: paired)
    }

    /// What the page registers again while this workspace is on (each load, a new token); NSNull when it is off.
    func status(scope: String, paired: Bool = false) -> Any {
        guard Self.enabledInBuild, scopes.contains(scope), let token,
              let identity = PushKeyStore.current?.load(workspace: scope) else { return NSNull() }
        return registration(for: identity, token: token, paired: paired)
    }

    /// Turn push off for this workspace: its key is forgotten here, and the page unregisters the device id at hz.
    func disable(scope: String) -> [String: Any] {
        let device = PushKeyStore.current?.load(workspace: scope)?.device
        PushKeyStore.current?.delete(workspace: scope)
        scopes.remove(scope)
        if scopes.isEmpty {
            #if os(macOS)
            NSApplication.shared.unregisterForRemoteNotifications()
            #else
            UIApplication.shared.unregisterForRemoteNotifications()
            #endif
        }
        return device.map { ["device": $0] } ?? [:]
    }

    private func requestToken() {
        #if os(macOS)
        NSApplication.shared.registerForRemoteNotifications()
        #else
        UIApplication.shared.registerForRemoteNotifications()
        #endif
    }

    private func apnsToken() async -> Data? {
        await withCheckedContinuation { continuation in
            tokenWaiters.append(continuation)
            requestToken()
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(20))
                self?.finish(nil)
            }
        }
    }

    /// APNs gave this device a token: remembered, and pages register again when it changed.
    func received(token data: Data) {
        let hex = data.map { String(format: "%02x", $0) }.joined()
        let changed = hex != token
        token = hex
        finish(data)
        if changed && !scopes.isEmpty { NotificationCenter.default.post(name: Self.tokenChanged, object: nil) }
    }

    func failed() { finish(nil) }

    private func finish(_ token: Data?) {
        let waiters = tokenWaiters
        tokenWaiters = []
        for waiter in waiters { waiter.resume(returning: token) }
    }

    /// A background push: on a Mac the notice to post, anywhere the notices seen elsewhere to remove.
    func received(remote sealed: String, hint: String) async {
        guard Self.enabledInBuild, let identity = PushKeyStore.current?.identity(hint: hint),
              scopes.contains(identity.workspace),
              let opened = try? PushSeal.open(sealed, key: identity.agreement, device: identity.device),
              let payload = try? PushPayload.decode(opened) else { return }
        switch payload {
        case .notice(let notice):
            #if os(macOS)
            let content = notice.content(workspace: identity.workspace, sound: .default)
            try? await center.add(UNNotificationRequest(identifier: "push:" + notice.id, content: content, trigger: nil))
            #endif
        case .clear(let ids):
            let seen = Set(ids)
            let delivered = await center.deliveredNotifications()
            let gone = delivered.filter {
                let info = $0.request.content.userInfo
                return info["workspace"] as? String == identity.workspace
                    && (info["notice"] as? String).map(seen.contains) == true
            }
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
            for key in ["notice", "path", "session", "heinzel", "workspace"] { info[key] = raw[key] as? String }
            guard info["notice"] != nil, info["path"] != nil, info["workspace"] != nil else { return nil }
            action = response.actionIdentifier
            self.info = info
            text = (response as? UNTextInputNotificationResponse)?.userText
        }
    }

    /// Act on a push notification's response in the workspace that sent it: reply, or open the notice's review.
    func respond(_ response: Response) {
        guard let path = response.info["path"], let scope = response.info["workspace"], scopes.contains(scope) else {
            return
        }
        switch response.action {
        case PushCategory.replyAction:
            guard let text = response.text,
                  let envelope = PushReply.envelope(id: UUID(), userInfo: response.info, text: text) else { return }
            replies.put(scope: scope, envelope: envelope)
            WorkspaceNotifications.shared.open(scope: scope, path: path)
        case UNNotificationDefaultActionIdentifier, PushCategory.approveAction, PushCategory.rejectAction:
            // The review decides, with its exact terms (ADR 0068): the notification only opens it.
            WorkspaceNotifications.shared.open(scope: scope, path: path)
        default: break
        }
    }

    /// The reply waiting for this workspace's page, once; another workspace's page gets nothing.
    func takeReply(scope: String) -> [String: Any]? { replies.take(scope: scope) }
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
        guard let sealed = userInfo["e"] as? String, let hint = userInfo["k"] as? String else { return .noData }
        await PushNotifications.shared.received(remote: sealed, hint: hint)
        // A background push is also a chance to bring the countdown up to date.
        await AttentionPhone.shared?.refresh()
        return .newData
    }
}
#endif
