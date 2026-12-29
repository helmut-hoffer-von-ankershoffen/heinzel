import Foundation
import UserNotifications

enum WorkspaceAlertAccess {
    case denied, deliveryDisabled, permissionNeeded, appAllowed, workspaceOff, workspaceOn, unknown

    init(authorization: UNAuthorizationStatus, alerts: UNNotificationSetting,
         notificationCenter: UNNotificationSetting, workspaceOptIn: Bool?) {
        switch authorization {
        case .denied: self = .denied
        case .notDetermined, .provisional: self = .permissionNeeded
        case .authorized, .ephemeral:
            guard alerts == .enabled || notificationCenter == .enabled else {
                self = .deliveryDisabled
                return
            }
            if let workspaceOptIn {
                self = workspaceOptIn ? .workspaceOn : .workspaceOff
            } else {
                self = .appAllowed
            }
        @unknown default: self = .unknown
        }
    }

    var bridgeValue: String {
        switch self {
        case .denied, .deliveryDisabled: "denied"
        case .workspaceOn: "on"
        default: "off"
        }
    }
}

/// Local alerts from the existing notice stream, with independent consent for each connected workspace.
@MainActor
final class WorkspaceNotifications: NSObject, UNUserNotificationCenterDelegate {
    static let shared = WorkspaceNotifications()
    static let opened = Notification.Name("heinzelWorkspaceNoticeOpened")
    static let changed = Notification.Name("heinzelWorkspaceNoticeChanged")

    // On first use: the system center needs an app bundle, and a page event reaches `shared` without one in tests.
    private lazy var center = UNUserNotificationCenter.current()
    private let preference = "heinzelNativeNotificationWorkspaces"
    private var authorizing: String?
    private var authorizationCancelled = false
    private var openedRoute: (scope: String, path: String)?

    func install() {
        center.delegate = self
        PushNotifications.shared.install()
    }

    /// Open `path` in the workspace of `scope` once it is connected, as a tap on a notice does.
    func open(scope: String, path: String) {
        openedRoute = (scope, path)
        NotificationCenter.default.post(name: Self.opened, object: nil)
    }

    /// Said once, the first time this Mac publishes its sign-in through iCloud Keychain.
    func announceCloudPublish() async {
        let settings = await center.notificationSettings()
        guard settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional else { return }
        let content = UNMutableNotificationContent()
        content.title = "Sign-in shared through iCloud"
        content.body = "This Mac’s sign-in is now available to your devices through iCloud Keychain. Turn it off in Workspace."
        try? await center.add(UNNotificationRequest(identifier: "cloud-publish", content: content, trigger: nil))
    }

    func scope(for endpoint: Endpoint) -> String {
        // The locally owned Mac service binds a fresh loopback port at each launch.
        endpoint.origin.scheme == "http" ? "local" : endpoint.origin.absoluteString
    }

    private var enabled: Set<String> {
        get { Set(UserDefaults.standard.stringArray(forKey: preference) ?? []) }
        set { UserDefaults.standard.set(newValue.sorted(), forKey: preference) }
    }

    func alertAccess(for endpoint: Endpoint?) async -> WorkspaceAlertAccess {
        let settings = await center.notificationSettings()
        return WorkspaceAlertAccess(authorization: settings.authorizationStatus, alerts: settings.alertSetting,
                                    notificationCenter: settings.notificationCenterSetting,
                                    workspaceOptIn: endpoint.map { enabled.contains(scope(for: $0)) })
    }

    func status(for endpoint: Endpoint) async -> String {
        await alertAccess(for: endpoint).bridgeValue
    }

    func setEnabled(
        _ choice: Bool, for endpoint: Endpoint, workspaceIsCurrent: () -> Bool,
        confirm: () async -> Bool
    ) async -> String {
        let key = scope(for: endpoint)
        if !choice {
            if authorizing == key { authorizationCancelled = true }
            enabled.remove(key)
            NotificationCenter.default.post(name: Self.changed, object: nil)
            return await status(for: endpoint)
        }
        guard authorizing == nil, !enabled.contains(key) else {
            return await status(for: endpoint)
        }
        authorizing = key
        authorizationCancelled = false
        defer { authorizing = nil }
        guard await confirm(), !authorizationCancelled, workspaceIsCurrent() else {
            return await status(for: endpoint)
        }
        if (try? await center.requestAuthorization(options: [.alert, .sound])) == true,
           !authorizationCancelled, workspaceIsCurrent() {
            enabled.insert(key)
            NotificationCenter.default.post(name: Self.changed, object: nil)
        }
        return await status(for: endpoint)
    }

    func show(_ value: [String: Any], for endpoint: Endpoint, workspaceIsCurrent: () -> Bool) async -> Bool {
        guard let id = value["id"] as? String, !id.isEmpty, id.utf8.count <= 256,
              let title = value["title"] as? String, !title.isEmpty, title.utf8.count <= 1024,
              let body = value["body"] as? String, body.utf8.count <= 8192,
              let path = value["path"] as? String, Self.permitsPath(path, for: endpoint) else { return false }
        let expiry = value["expires"]
        guard expiry is NSNull || expiry is Double else { return false }
        let expires = expiry as? Double ?? .infinity
        guard expires > Date().timeIntervalSince1970 * 1000,
              await status(for: endpoint) == "on", workspaceIsCurrent(),
              expires > Date().timeIntervalSince1970 * 1000 else { return false }
        let key = scope(for: endpoint)
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        // Only for a notice its person asked a sound for, and only where the page can't make it: it says so.
        let sounds = value["sound"] as? Bool == true
        if sounds { content.sound = .default }
        content.userInfo = ["workspace": key, "path": path].merging(sounds ? ["sound": "1"] : [:]) { $1 }
        do {
            try await center.add(UNNotificationRequest(identifier: key + ":" + id, content: content, trigger: nil))
            return true
        } catch {
            return false
        }
    }

    static func permitsPath(_ path: String, for endpoint: Endpoint) -> Bool {
        guard path.utf8.count <= 4096, path.hasPrefix("/"), !path.hasPrefix("//"), !path.contains("\\"),
              !path.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains),
              let destination = URL(string: path, relativeTo: endpoint.origin)?.absoluteURL else { return false }
        return endpoint.owns(destination)
    }

    /// The page is about to be made anew: it goes back to where it was, as to the place of a tapped notification.
    func keepPlace(_ url: URL, for endpoint: Endpoint) {
        guard openedRoute == nil, endpoint.owns(url), var parts = URLComponents(url: url, resolvingAgainstBaseURL: true)
        else { return }
        (parts.scheme, parts.host, parts.port, parts.fragment) = (nil, nil, nil, nil)
        guard let path = parts.string, path.hasPrefix("/"), path != "/" else { return }
        openedRoute = (scope(for: endpoint), path)
    }

    /// The workspace a tapped notification belongs to, until its page took the path.
    var openedScope: String? { openedRoute?.scope }

    func takeOpenedPath(for endpoint: Endpoint) -> String? {
        guard let selection = openedRoute, selection.scope == scope(for: endpoint) else { return nil }
        openedRoute = nil
        return Self.permitsPath(selection.path, for: endpoint) ? selection.path : nil
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        Self.presentation(of: notification.request.content)
    }

    /// While the app is in front: a sound only for a meeting, and where the page asked the app to make it. A push has
    /// none here, for the open page makes it.
    nonisolated static func presentation(of content: UNNotificationContent) -> UNNotificationPresentationOptions {
        let sounds = content.userInfo["attention"] != nil || content.userInfo["sound"] != nil
        return sounds ? [.banner, .list, .sound] : [.banner, .list]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        if let push = PushNotifications.Response(response) {
            await PushNotifications.shared.respond(push)
            return
        }
        #if os(iOS)
        if let object = response.notification.request.content.userInfo["attention"] as? String {
            _ = await AttentionPhone.shared?.respond(
                identifier: response.notification.request.identifier, action: response.actionIdentifier, object: object,
                meeting: response.notification.request.content.userInfo["meeting"] as? String)
            return
        }
        #endif
        guard response.actionIdentifier == UNNotificationDefaultActionIdentifier,
              let scope = response.notification.request.content.userInfo["workspace"] as? String,
              let path = response.notification.request.content.userInfo["path"] as? String else { return }
        await MainActor.run {
            openedRoute = (scope, path)
            NotificationCenter.default.post(name: Self.opened, object: nil)
        }
    }
}
