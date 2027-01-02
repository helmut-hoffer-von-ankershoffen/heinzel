import Foundation
import UserNotifications
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// A workspace's delivery choice outlives its sign-in. Only public, retired device IDs survive key deletion.
struct PushEnrollmentChoices {
    private let defaults: UserDefaults
    private let key = "heinzelPushChoices"
    private let previousKey = "heinzelPushPreviousDevices"
    enum Choice: String { case automatic, automaticWithShares, manual, stopped }
    init(defaults: UserDefaults) { self.defaults = defaults }
    var initialized: Bool { defaults.object(forKey: key) != nil }
    private var choices: [String: String] { defaults.dictionary(forKey: key) as? [String: String] ?? [:] }

    func initialize(inactive: Set<String>) {
        guard !initialized else { return }
        defaults.set(Dictionary(uniqueKeysWithValues: inactive.map { ($0, Choice.stopped.rawValue) }), forKey: key)
    }

    func migrate(known: Set<String>, active: Set<String>, resting: Set<String>) {
        // Old sign-out deleted the identity, so its remote removal status cannot be checked.
        initialize(inactive: known.subtracting(active).union(resting))
    }

    func choice(for scope: String) -> Choice? { choices[scope].flatMap(Choice.init(rawValue:)) }
    func set(_ choice: Choice, for scope: String) {
        var kept = choices
        kept[scope] = choice.rawValue
        defaults.set(kept, forKey: key)
    }

    private var identities: [String: [String]] { defaults.dictionary(forKey: previousKey) as? [String: [String]] ?? [:] }
    func remember(_ device: String, for scope: String, replacing: Bool = false) {
        var kept = identities
        let previous = replacing ? [] : kept[scope] ?? []
        let next = Set(previous + [device]).sorted()
        if kept[scope] != next {
            kept[scope] = next
            defaults.set(kept, forKey: previousKey)
        }
    }

    func previous(for scope: String) -> [String] { identities[scope] ?? [] }
    func mayEnroll(_ scope: String, unavailable: Set<String> = []) -> Bool {
        initialized && choice(for: scope) != .stopped && unavailable.isDisjoint(with: previous(for: scope))
    }

    func automatic(_ scope: String) -> Bool {
        let choice = choice(for: scope)
        return choice == .automatic || choice == .automaticWithShares
    }

    func actionScopes(for scope: String, shares: Bool, widgets: [String]) -> [String] {
        let actions = automatic(scope)
            ? (choice(for: scope) == .automaticWithShares && shares ? ["attention", "share.send"] : ["attention"])
            : ["attention", "notice.reply", "notice.decide", "share.send"]
        return actions + PushKeyStore.widgetScopes(widgets)
    }
}

/// An APNs token belongs to the current OS registration. Stopping delivery discards both together.
@MainActor
final class ApplePushRegistration {
    private let register: () -> Void
    private let unregister: () -> Void
    private let changed: () -> Void
    private let timeout: Duration
    private var requested = false
    private var timer: Task<Void, Never>?
    private var waiters: [CheckedContinuation<String?, Never>] = []
    private(set) var token: String?

    init(timeout: Duration = .seconds(20), register: @escaping () -> Void, unregister: @escaping () -> Void,
         changed: @escaping () -> Void) {
        (self.timeout, self.register, self.unregister, self.changed) = (timeout, register, unregister, changed)
    }

    func request() {
        requested = true
        register()
    }

    func deliveryToken() async -> String? {
        if let token { return token }
        return await withCheckedContinuation { continuation in
            waiters.append(continuation)
            guard waiters.count == 1 else { return }
            timer = Task { [weak self, timeout] in
                do { try await Task.sleep(for: timeout) } catch { return }
                self?.failed()
            }
            request()
        }
    }

    func stop() {
        requested = false
        token = nil
        finish(nil)
        unregister()
    }

    func received(_ data: Data) {
        guard requested else { return }
        let value = data.map { String(format: "%02x", $0) }.joined()
        let newToken = value != token
        token = value
        finish(value)
        // The first workspace may already have timed out and still be visible.
        if newToken { changed() }
    }

    func failed() { finish(nil) }

    private func finish(_ value: String?) {
        timer?.cancel()
        timer = nil
        let waiting = waiters
        waiters = []
        for waiter in waiting { waiter.resume(returning: value) }
    }
}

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
/// The extension shows iOS pushes; on a Mac the app opens them itself and posts the notice. Every action needs unlock.
/// A notice with a grant is answered in the background with the action key, straight to its workspace: Reply, Reject,
/// and Approve when the notification shows the complete terms. Without a grant, actions open the app: Reply sends its
/// text through the v1 `compose` envelope (ADR 0170), Approve and Reject open the notice's review. Nothing goes back
/// through the relay.
@MainActor
final class PushNotifications {
    static let shared = PushNotifications()
    static let tokenChanged = Notification.Name("heinzelPushTokenChanged")

    // On first use: the system center needs an app bundle, and a page event reaches `shared` without one in tests.
    private lazy var center = UNUserNotificationCenter.current()
    private let defaults = UserDefaults.standard
    private let scopesKey = "heinzelPushWorkspaces"
    private let installKey = "heinzelPushInstall"
    private let shareKey = "heinzelShareWorkspaces"
    private let restingKey = "heinzelPushResting"
    private let choices = PushEnrollmentChoices(defaults: .standard)
    private var consentRevision = 0
    private var telling: Task<Void, Never>?
    private let apple = ApplePushRegistration(register: {
        #if os(macOS)
        NSApplication.shared.registerForRemoteNotifications()
        #else
        UIApplication.shared.registerForRemoteNotifications()
        #endif
    }, unregister: {
        #if os(macOS)
        NSApplication.shared.unregisterForRemoteNotifications()
        #else
        UIApplication.shared.unregisterForRemoteNotifications()
        #endif
    }, changed: { NotificationCenter.default.post(name: PushNotifications.tokenChanged, object: nil) })
    private var replies = PushReplyQueue()
    /// The Mac's own service listens on a new port at each launch: the app says where it is now.
    var localOrigin: () -> URL? = { nil }
    /// The workspace's sign-in from iCloud, for a phone that never paired by itself.
    static var cloudSignIn: @Sendable (URL) -> String? = { _ in nil }

    static var enabledInBuild: Bool {
        Bundle.main.object(forInfoDictionaryKey: "HeinzelPushEnabled") as? String == "YES" && PushKeyStore.current != nil
    }

    /// The workspaces this device takes pushes from.
    private var scopes: Set<String> {
        get { Set(defaults.stringArray(forKey: scopesKey) ?? []) }
        set { defaults.set(newValue.sorted(), forKey: scopesKey) }
    }

    /// At launch: categories, a fresh set of keys after a reinstall, and a new token request while any workspace is on.
    func install() {
        guard Self.enabledInBuild, let store = PushKeyStore.current else { return }
        defaults.removeObject(forKey: "heinzelPushToken") // Earlier builds persisted this across OS registrations.
        if defaults.string(forKey: installKey) == nil {
            // App storage is new (a first launch or a reinstall) but the Keychain may hold an earlier install's keys.
            store.deleteAll()
            scopes = []
            choices.initialize(inactive: [])
            defaults.set(UUID().uuidString, forKey: installKey)
        } else if !choices.initialized {
            // Old releases kept no receipt for a completed stop. Leave known, inactive workspaces off.
            struct Address: Decodable { let address: String }
            let history = defaults.data(forKey: "workspaceHistory") ?? Data()
            let addresses = (try? JSONDecoder().decode([Address].self, from: history)) ?? []
            let forgotten = defaults.data(forKey: "forgottenWorkspaces") ?? Data()
            let removed = (try? JSONDecoder().decode([String: Date].self, from: forgotten)) ?? [:]
            var known = Set(addresses.map(\.address) + removed.keys + store.all().map(\.workspace))
            known.insert("local")
            if let last = defaults.string(forKey: "serverOrigin") { known.insert(last) }
            let resting = defaults.stringArray(forKey: restingKey) ?? []
            choices.migrate(known: known, active: scopes, resting: Set(resting))
        }
        installCategories()
        if !scopes.isEmpty { apple.request() }
    }

    private func installCategories() {
        func reply(_ options: UNNotificationActionOptions) -> UNNotificationAction {
            UNTextInputNotificationAction(
                identifier: PushCategory.replyAction, title: "Reply", options: options,
                textInputButtonTitle: "Send", textInputPlaceholder: "Your answer"
            )
        }
        func action(_ id: String, _ title: String, _ options: UNNotificationActionOptions) -> UNNotificationAction {
            UNNotificationAction(identifier: id, title: title, options: options)
        }
        func category(_ id: String, _ actions: [UNNotificationAction]) -> UNNotificationCategory {
            UNNotificationCategory(identifier: id, actions: actions, intentIdentifiers: [])
        }
        let unlock: UNNotificationActionOptions = [.authenticationRequired]
        let opens: UNNotificationActionOptions = [.authenticationRequired, .foreground]
        let approve = PushCategory.approveAction, reject = PushCategory.rejectAction
        let directReject = action(reject, "Reject", [.authenticationRequired, .destructive])
        center.setNotificationCategories([
            category(PushCategory.reply, [reply(opens)]),
            category(PushCategory.replyDirect, [reply(unlock)]),
            category(PushCategory.decide, [
                action(approve, "Approve", opens), action(reject, "Reject", opens.union(.destructive)),
            ]),
            category(PushCategory.decideDirect, [action(approve, "Approve", unlock), directReject]),
            category(PushCategory.decideReview, [action(PushCategory.reviewAction, "Review", opens), directReject]),
        ])
        #if os(iOS)
        // Setting replaces every category: the countdown's go back beside these.
        Task { await AttentionNotifications.register() }
        #endif
    }

    /// `action_key` goes only to a page that sends its paired device token: hz refuses it from any other (ADR 0181),
    /// and the refusal would take the push registration with it.
    private func registration(
        for identity: PushKeyStore.Identity, token: String, paired: Bool, widgets: [String]
    ) -> [String: Any] {
        #if DEBUG
        let environment = "sandbox"
        #else
        let environment = "production"
        #endif
        let (platform, name) = Self.deviceKind
        var registration: [String: Any] = [
            "device": identity.device, "name": name, "platform": platform, "environment": environment,
            "topic": Bundle.main.bundleIdentifier ?? "", "token": token,
            "public_key": identity.agreement.publicKey.rawRepresentation.base64URL,
        ]
        if paired, let key = PushKeyStore.current?.loadOrCreateActionKey(workspace: identity.workspace) {
            registration["action_key"] = key.publicKey.rawRepresentation.base64URL
            // Automatic delivery retains the actions available through the key-only registration.
            registration["action_scopes"] = choices.actionScopes(for: identity.workspace,
                shares: takesShares(scope: identity.workspace), widgets: widgets)
        }
        return registration
    }

    private static var deviceKind: (platform: String, name: String) {
        #if os(macOS)
        ("macos", "Mac")
        #else
        ("ios", UIDevice.current.model)
        #endif
    }

    /// The action key alone (ADR 0181), for a paired page whose workspace has no push here: the countdown's buttons
    /// are signed with it. Needs only the push keychain, no push build, permission or APNs token, and registers
    /// nothing for pushes: no token, public key, topic or environment. NSNull unless the page is paired.
    func keyOnly(scope: String, paired: Bool, widgets: [String] = []) -> Any {
        guard paired, let store = PushKeyStore.current, let identity = store.loadOrCreate(workspace: scope),
              let key = store.loadOrCreateActionKey(workspace: scope) else { return NSNull() }
        choices.remember(identity.device, for: scope)
        let (platform, name) = Self.deviceKind
        return PushKeyStore.keyOnlyRegistration(
            identity: identity, actionKey: key, name: name, platform: platform, shares: takesShares(scope: scope),
            widgets: widgets)
    }

    /// What the page registers, or `["problem": …]` in words: the person turned push on for this workspace.
    func enable(scope: String, paired: Bool = false, widgets: [String] = [], current: () -> Bool = { true }) async -> [String: Any] {
        guard Self.enabledInBuild, let store = PushKeyStore.current else {
            return ["problem": "This build of Heinzel can't receive pushes."]
        }
        let revision = consentRevision
        guard (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) == true else {
            return ["problem": "Notifications are off for Heinzel in System Settings."]
        }
        guard let token = await apple.deliveryToken() else {
            return ["problem": "Apple's push service gave this device no token. Try again later."]
        }
        guard revision == consentRevision, current() else { return ["problem": "Open this workspace first."] }
        guard let identity = store.loadOrCreate(workspace: scope) else {
            return ["problem": "The device key could not be kept."]
        }
        choices.set(.manual, for: scope)
        choices.remember(identity.device, for: scope, replacing: true)
        finishResting(scope)
        scopes.insert(scope)
        return registration(for: identity, token: token, paired: paired, widgets: widgets)
    }

    /// The page must check its live push switch and remote removals with this pairing before enrolling.
    func candidate(scope: String) -> [String: Any]? {
        guard Self.enabledInBuild, choices.mayEnroll(scope), !scopes.contains(scope) else { return nil }
        return ["previous": choices.previous(for: scope)]
    }

    func isAutomatic(scope: String) -> Bool { choices.automatic(scope) }

    func automatic(scope: String, unavailable: Set<String>, pairedLocally: Bool, widgets: [String],
                   current: () -> Bool) async -> Any {
        let revision = consentRevision
        func available() -> Bool {
            current() && revision == consentRevision && !scopes.contains(scope) && choices.mayEnroll(scope, unavailable: unavailable)
        }
        guard Self.enabledInBuild, available(), let store = PushKeyStore.current else { return NSNull() }
        let permission = await center.notificationSettings().authorizationStatus
        guard Self.permitsDelivery(permission), available(),
              let identity = store.loadOrCreate(workspace: scope), !unavailable.contains(identity.device) else { return NSNull() }
        guard let value = await apple.deliveryToken(), Self.permitsDelivery(await center.notificationSettings().authorizationStatus),
              available(), apple.token == value, store.load(workspace: scope)?.device == identity.device else { return NSNull() }
        let restoring = defaults.stringArray(forKey: restingKey)?.contains(scope) == true
        if !restoring { choices.set(takesShares(scope: scope) ? .automaticWithShares : .automatic, for: scope) }
        choices.remember(identity.device, for: scope, replacing: true)
        finishResting(scope)
        scopes.insert(scope)
        return registration(for: identity, token: value, paired: pairedLocally, widgets: widgets)
    }

    private func finishResting(_ scope: String) {
        let resting = defaults.stringArray(forKey: restingKey) ?? []
        if resting.contains(scope) { defaults.set(resting.filter { $0 != scope }, forKey: restingKey) }
    }

    /// What the page says its hz does with `share_to_heinzel`; off until it says so.
    func setShares(_ on: Bool, scope: String) {
        var workspaces = Set(defaults.stringArray(forKey: shareKey) ?? [])
        if on { workspaces.insert(scope) } else { workspaces.remove(scope) }
        defaults.set(workspaces.sorted(), forKey: shareKey)
    }

    func takesShares(scope: String) -> Bool { defaults.stringArray(forKey: shareKey)?.contains(scope) == true }

    /// What the page registers again while this workspace is on (each load, a new token); NSNull when it is off.
    func status(scope: String, paired: Bool = false, widgets: [String] = [], current: () -> Bool = { true }) async -> Any {
        func permitted() -> Bool { !isAutomatic(scope: scope) || current() }
        guard Self.enabledInBuild, permitted(), scopes.contains(scope) else { return NSNull() }
        var authorization = await center.notificationSettings().authorizationStatus
        if Self.permitsDelivery(authorization), apple.token == nil, permitted(), scopes.contains(scope) {
            _ = await apple.deliveryToken()
            authorization = await center.notificationSettings().authorizationStatus
        }
        guard permitted(), scopes.contains(scope),
              let identity = PushKeyStore.current?.load(workspace: scope) else { return NSNull() }
        choices.remember(identity.device, for: scope)
        return Self.status(authorization: authorization, device: identity.device) {
            guard let token = apple.token else { return NSNull() }
            return registration(for: identity, token: token, paired: paired, widgets: widgets)
        }
    }

    static func status(authorization: UNAuthorizationStatus, device: String, registration: () -> Any) -> Any {
        permitsDelivery(authorization) ? registration() : ["device": device, "permissionNeeded": true] as [String: Any]
    }

    static func permitsDelivery(_ authorization: UNAuthorizationStatus) -> Bool {
        switch authorization {
        case .authorized, .provisional: return true
        #if os(iOS)
        case .ephemeral: return true
        #endif
        default: return false
        }
    }

    enum Retirement { case disable, alreadyOff, unknown }

    /// A missing APNs token says nothing about consent. Decide using the workspace's actual local preference
    /// and identity, synchronously with disabling it. A retry for an old device must leave a replacement alone.
    static func retirement(target: String, device: String?, enabled: Bool, resting: Bool) -> Retirement {
        if resting || target.isEmpty { return .unknown }
        if !enabled { return .alreadyOff }
        guard let device else { return .unknown }
        return target == device ? .disable : .alreadyOff
    }

    /// Turn push off for this workspace: its key is forgotten here, and the page unregisters the device id at hz.
    func disable(scope: String, target: String? = nil, stopped: Bool = true) -> [String: Any] {
        let store = PushKeyStore.current
        let device = store?.load(workspace: scope)?.device
        if let target {
            let resting = defaults.stringArray(forKey: restingKey) ?? []
            switch Self.retirement(target: target, device: device, enabled: scopes.contains(scope), resting: resting.contains(scope)) {
            case .alreadyOff:
                if !scopes.contains(scope) { choices.set(.stopped, for: scope) }
                return ["device": target]
            case .unknown: return [:]
            case .disable: break
            }
        }
        consentRevision += 1
        if stopped {
            choices.set(.stopped, for: scope)
            finishResting(scope)
        }
        store?.delete(workspace: scope)
        scopes.remove(scope)
        if scopes.isEmpty { apple.stop() }
        return device.map { ["device": $0] } ?? [:]
    }

    private var endsCountdown: (String) -> Void = { _ in }
    /// What else of a workspace ends with its sign-in: the places its person named.
    var alsoEnds: (String) -> Void = { _ in }

    /// The iPhone's countdown ends with the sign-in of the workspace it is of, whoever hears of that first. The page's
    /// or the widgets' refresh may get hz's refusal before the countdown does, and then it has nothing left to ask with:
    /// it would never hear the refusal itself. `chosen`: that workspace's address; none, and there is no countdown to keep.
    func endCountdown(of chosen: @escaping () -> String?, _ forget: @escaping () -> Void) {
        endsCountdown = { scope in
            let chosen = chosen() ?? ""
            if chosen.isEmpty || chosen == scope { forget() }
        }
    }

    /// Signed out of `scope`, or its hz refused this device: what still speaks for it on this device ends here. The
    /// countdown goes, no push of it can be opened from now on, and hz is told to send none. The person's choice comes
    /// back with the sign-in (`signedIn`), unless the workspace was removed.
    /// `signIn`: the iCloud sign-in where it is gone from here already; it is used now and not kept.
    @discardableResult
    func signedOut(scope: String, removed: Bool = false, signIn: String? = nil) -> Task<Void, Never>? {
        endsCountdown(scope)
        alsoEnds(scope)
        guard let store = PushKeyStore.current else { return nil }
        if let identity = store.load(workspace: scope), let origin = URL(string: scope), origin.scheme == "https" {
            choices.remember(identity.device, for: scope)
            let key = store.actionKey(workspace: scope)?.rawRepresentation
            store.keep(PushFarewell(origin: origin, device: identity.device, key: key, since: .now))
        }
        if scopes.contains(scope), choices.previous(for: scope).isEmpty {
            // An unreadable key on an older install leaves no ID against which to check remote removal.
            choices.set(.stopped, for: scope)
        }
        var resting = Set(defaults.stringArray(forKey: restingKey) ?? [])
        if removed { resting.remove(scope) } else if scopes.contains(scope) { resting.insert(scope) }
        defaults.set(resting.sorted(), forKey: restingKey)
        _ = disable(scope: scope, stopped: removed)
        return tellHosts(scope: scope, signIn: signIn)
    }

    /// The workspace is open again: push comes back where the person had it on before signing out.
    func signedIn(scope: String) {
        if choices.choice(for: scope) != .stopped { NotificationCenter.default.post(name: Self.tokenChanged, object: nil) }
    }

    /// Tells the hz this device signed out of, as soon as each answers: at once, and whenever a network is there.
    @discardableResult
    func tellHosts(scope: String? = nil, signIn: String? = nil) -> Task<Void, Never>? {
        guard let store = PushKeyStore.current, telling == nil || scope != nil else { return telling }
        #if os(iOS)
        let background = UIApplication.shared.beginBackgroundTask()
        #endif
        let earlier = telling, cloud = Self.cloudSignIn
        let task = Task {
            await earlier?.value
            let previous = Set(store.farewells().map(\.device))
            await store.tell(signIn: { $0.absoluteString == scope ? signIn ?? cloud($0) : cloud($0) })
            if !previous.isSubset(of: store.farewells().map(\.device)) {
                NotificationCenter.default.post(name: Self.tokenChanged, object: nil)
            }
            #if os(iOS)
            UIApplication.shared.endBackgroundTask(background)
            #endif
        }
        telling = task
        Task {
            await task.value
            if telling == task { telling = nil }
        }
        return task
    }

    func received(token data: Data) { apple.received(data) }
    func failed() { apple.failed() }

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
            for key in ["notice", "path", "session", "heinzel", "workspace", "grant", "digest", "direct", "replyText",
                        "replyID"] { info[key] = raw[key] as? String }
            guard info["notice"] != nil, info["path"] != nil, info["workspace"] != nil else { return nil }
            action = response.actionIdentifier
            self.info = info
            text = (response as? UNTextInputNotificationResponse)?.userText
        }
    }

    /// Act on a push notification's response in the workspace that sent it: in the background with the action key,
    /// or by opening the app. Returns when it is done, which is what keeps a background launch running.
    func respond(_ response: Response) async {
        let info = response.info
        guard let path = info["path"], let scope = info["workspace"], scopes.contains(scope) else { return }
        let step = PushStep.of(action: response.action, info: info, text: response.text, unlocked: sessionUnlocked,
                               tap: UNNotificationDefaultActionIdentifier)
        #if os(iOS)
        let background = UIApplication.shared.beginBackgroundTask()
        defer { UIApplication.shared.endBackgroundTask(background) }
        #endif
        switch step {
        case .reply(let grant, let text, let id):
            if await client(scope)?.reply(grant: grant, text: text, id: id) != .sent {
                await post(PushFollowUp.unsent(info: info, grant: grant, text: text, id: id), about: info)
            }
        case .retryReply(let grant, let text, let id):
            open(scope: scope, path: path)
            switch await client(scope)?.reply(grant: grant, text: text, id: id) {
            case .sent: break
            // hz may already have it: keep it under the same id rather than send a second message.
            case .unconfirmed: await post(PushFollowUp.unsent(info: info, grant: grant, text: text, id: id), about: info)
            case .refused, nil: compose(text, info: info, scope: scope, path: path)
            }
        case .decide(let grant, let digest, let approve):
            let outcome = await client(scope)?.decide(grant: grant, digest: digest, approve: approve)
            let said = switch outcome {
            case .done(let text), .failed(let text): text
            case nil: "Not decided. Open Heinzel to review."
            }
            await post(PushFollowUp.content(said, info: info), about: info)
        case .compose(let text):
            compose(text, info: info, scope: scope, path: path)
        case .open:
            // The review decides, with its exact terms (ADR 0068).
            open(scope: scope, path: path)
        case .ignore: break
        }
    }

    func client(_ scope: String) -> DeviceActionClient? {
        guard let signer = DeviceActionSigner.ready(workspace: scope),
              let origin = scope == "local" ? localOrigin() : URL(string: scope) else { return nil }
        return DeviceActionClient(origin: origin, signer: signer)
    }

    private func post(_ content: UNNotificationContent, about info: [String: String]) async {
        let id = "push-result:" + (info["notice"] ?? "")
        try? await center.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    private func compose(_ text: String, info: [String: String], scope: String, path: String) {
        guard let envelope = PushReply.envelope(id: UUID(), userInfo: info, text: text) else { return }
        replies.put(scope: scope, envelope: envelope)
        open(scope: scope, path: path)
    }

    private func open(scope: String, path: String) {
        #if os(macOS)
        NSApplication.shared.activate()
        #endif
        WorkspaceNotifications.shared.open(scope: scope, path: path)
    }

    /// A Mac acts on a decision only while its session is unlocked; unknown counts as locked.
    private var sessionUnlocked: Bool {
        #if os(macOS)
        guard let session = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
        return session["CGSSessionScreenIsLocked"] as? Bool != true
        #else
        true
        #endif
    }

    /// The reply waiting for this workspace's page, once; another workspace's page gets nothing.
    func takeReply(scope: String) -> [String: Any]? { replies.take(scope: scope) }
}

#if os(iOS)
/// The system's APNs callbacks on iPhone and iPad; the Mac's come to `LocalService`.
final class PushAppDelegate: NSObject, UIApplicationDelegate {
    /// Also when the system starts the app because the person came over a line around a place.
    func application(
        _ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        MainActor.assumeIsolated { NamedPlaces.shared.start() }
        return true
    }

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
        // One of a workspace signed out of without a network: hz has not heard it yet.
        PushNotifications.shared.tellHosts()
        // A background push is also a chance to bring the countdown up to date.
        await AttentionPhone.shared?.refresh()
        await NamedPlaces.shared.pushed()
        return .newData
    }
}
#endif
