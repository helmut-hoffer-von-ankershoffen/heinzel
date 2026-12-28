import CryptoKit
import Foundation
import Security

/// The device's push identities (ADR 0176): one random device id and X25519 key pair per workspace, so a notice from
/// one hz install opens only with that install's key and its actions go back to that workspace only. Kept in the
/// Keychain group the app shares with its notification service extension only; never synced; readable after the first
/// unlock, so the extension can open a push that arrives while the device is locked.
struct PushKeyStore {
    static let service = "team.heinzel.push"
    /// The action keys (ADR 0181) go by their own service, so `all()` stays the push identities only.
    static let actionService = "team.heinzel.action-key"
    /// The registrations this device left and hz still has to forget (`PushFarewell`).
    static let farewellService = "team.heinzel.push-off"
    let accessGroup: String

    /// The store of this build, from `HeinzelPushKeychainGroup`; nil when the build has no push keychain group.
    static var current: PushKeyStore? {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "HeinzelPushKeychainGroup") as? String,
              group.wholeMatch(of: /[A-Z0-9]{10}\.team\.heinzel\.push/) != nil else { return nil }
        return PushKeyStore(accessGroup: group)
    }

    struct Identity {
        let device: String
        let agreement: Curve25519.KeyAgreement.PrivateKey
        let workspace: String

        /// An opaque digest of the public key, as hz names it in each push: which identity opens it.
        var hint: String { Self.hint(for: agreement.publicKey) }

        static func hint(for key: Curve25519.KeyAgreement.PublicKey) -> String {
            Data(SHA256.hash(data: key.rawRepresentation).prefix(12)).base64URL
        }

        /// The stored form: the key, the device id, then the workspace scope.
        var encoded: Data { agreement.rawRepresentation + Data(device.utf8) + Data(workspace.utf8) }

        init(device: String, agreement: Curve25519.KeyAgreement.PrivateKey, workspace: String) {
            self.device = device
            self.agreement = agreement
            self.workspace = workspace
        }

        init?(encoded data: Data) {
            guard data.count > 32 + 36, data.count <= 32 + 36 + 4096,
                  let device = String(data: data.dropFirst(32).prefix(36), encoding: .utf8),
                  UUID(uuidString: device) != nil,
                  let workspace = String(data: data.dropFirst(68), encoding: .utf8), !workspace.isEmpty,
                  let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: data.prefix(32)) else { return nil }
            self.init(device: device.lowercased(), agreement: key, workspace: workspace)
        }
    }

    static func account(for workspace: String) -> String {
        "identity:" + SHA256.hash(data: Data(workspace.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    func query(_ account: String? = nil, service: String = PushKeyStore.service) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
            kSecAttrAccessGroup as String: accessGroup, kSecAttrSynchronizable as String: false,
        ]
        if let account { query[kSecAttrAccount as String] = account }
        return query
    }

    /// The identity of a workspace, if one exists.
    func load(workspace: String) -> Identity? {
        var request = query(Self.account(for: workspace))
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              let identity = Identity(encoded: data), identity.workspace == workspace else { return nil }
        return identity
    }

    /// Every identity, for the extension to find the one a push names.
    func all() -> [Identity] {
        var request = query()
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitAll
        var items: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &items) == errSecSuccess,
              let found = items as? [Data] else { return [] }
        return found.compactMap(Identity.init(encoded:))
    }

    /// The identity a push names by its key hint.
    func identity(hint: String) -> Identity? { all().first { $0.hint == hint } }

    /// The workspace's identity, made once.
    func loadOrCreate(workspace: String) -> Identity? {
        if let identity = load(workspace: workspace) { return identity }
        let identity = Identity(
            device: UUID().uuidString.lowercased(), agreement: Curve25519.KeyAgreement.PrivateKey(), workspace: workspace
        )
        var attributes = query(Self.account(for: workspace))
        attributes[kSecValueData as String] = identity.encoded
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(attributes as CFDictionary, nil)
        if status == errSecDuplicateItem { return load(workspace: workspace) }
        return status == errSecSuccess ? identity : nil
    }

    /// The workspace's Ed25519 action key (ADR 0181), if one was made.
    func actionKey(workspace: String) -> Curve25519.Signing.PrivateKey? {
        var request = query(Self.account(for: workspace), service: Self.actionService)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess, let data = item as? Data
        else { return nil }
        return try? Curve25519.Signing.PrivateKey(rawRepresentation: data)
    }

    /// The workspace's action key, made once; never synced and never on another device, like the identity.
    func loadOrCreateActionKey(workspace: String) -> Curve25519.Signing.PrivateKey? {
        if let key = actionKey(workspace: workspace) { return key }
        let key = Curve25519.Signing.PrivateKey()
        var attributes = query(Self.account(for: workspace), service: Self.actionService)
        attributes[kSecValueData as String] = key.rawRepresentation
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(attributes as CFDictionary, nil)
        if status == errSecDuplicateItem { return actionKey(workspace: workspace) }
        return status == errSecSuccess ? key : nil
    }

    /// What the widgets' cards need. The page names the scopes its hz knows: an older hz refuses a registration with
    /// one it doesn't, and with it the push. Only these are ever asked, whatever a page names.
    static func widgetScopes(_ known: [String]) -> [String] { ["widget.press"].filter(known.contains) }

    /// What a paired page registers for a key without push (ADR 0181): the device, its action key and the scope the
    /// countdown needs (`share.send` only when asked). Never a token, public key, topic or environment, and never a
    /// notice scope: nothing is pushed to such a device.
    static func keyOnlyRegistration(
        identity: Identity, actionKey: Curve25519.Signing.PrivateKey, name: String, platform: String, shares: Bool,
        widgets: [String] = []
    ) -> [String: Any] {
        [
            "device": identity.device, "name": name, "platform": platform,
            "action_key": actionKey.publicKey.rawRepresentation.base64URL,
            "action_scopes": (shares ? ["attention", "share.send"] : ["attention"]) + widgetScopes(widgets),
        ]
    }

    /// Forget a workspace's keys: pushes sealed for it can no longer be opened, and nothing signs for it.
    func delete(workspace: String) {
        SecItemDelete(query(Self.account(for: workspace)) as CFDictionary)
        SecItemDelete(query(Self.account(for: workspace), service: Self.actionService) as CFDictionary)
    }

    /// Forget every key; after a reinstall (the Keychain outlives the app) so each key is made anew.
    func deleteAll() {
        SecItemDelete(query() as CFDictionary)
        SecItemDelete(query(service: Self.actionService) as CFDictionary)
        SecItemDelete(query(service: Self.farewellService) as CFDictionary)
    }
}

/// The countdown steps' claims, in the group the app shares with its extension; adding an item is atomic.
extension PushKeyStore: CountdownClaimStore {
    private static let claimService = "team.heinzel.countdown"

    private func attributes(_ value: String) -> [String: Any] {
        [kSecValueData as String: Data(value.utf8),
         kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
    }

    private func claim(_ key: String? = nil) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.claimService,
            kSecAttrAccessGroup as String: accessGroup, kSecAttrSynchronizable as String: false,
        ]
        if let key { query[kSecAttrAccount as String] = key }
        return query
    }

    func add(_ key: String, _ value: String) -> Bool {
        SecItemAdd(claim(key).merging(attributes(value)) { $1 } as CFDictionary, nil) == errSecSuccess
    }

    func value(_ key: String) -> String? {
        var request = claim(key)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess, let data = item as? Data
        else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func set(_ key: String, _ value: String) {
        SecItemUpdate(claim(key) as CFDictionary, attributes(value) as CFDictionary)
    }

    func remove(_ key: String) { SecItemDelete(claim(key) as CFDictionary) }

    func keys() -> [String] {
        var request = claim()
        request[kSecReturnAttributes as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitAll
        var items: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &items) == errSecSuccess,
              let found = items as? [[String: Any]] else { return [] }
        return found.compactMap { $0[kSecAttrAccount as String] as? String }
    }
}
