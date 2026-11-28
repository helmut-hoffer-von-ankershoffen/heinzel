import CryptoKit
import Foundation
import Security

/// The device's push identities (ADR 0176): one random device id and X25519 key pair per workspace, so a notice from
/// one hz install opens only with that install's key and its actions go back to that workspace only. Kept in the
/// Keychain group the app shares with its notification service extension only; never synced; readable after the first
/// unlock, so the extension can open a push that arrives while the device is locked.
struct PushKeyStore {
    static let service = "team.heinzel.push"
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

    private func query(_ account: String? = nil) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.service,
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

    /// Forget a workspace's identity: pushes sealed for it can no longer be opened.
    func delete(workspace: String) { SecItemDelete(query(Self.account(for: workspace)) as CFDictionary) }

    /// Forget every identity; after a reinstall (the Keychain outlives the app) so each key is made anew.
    func deleteAll() { SecItemDelete(query() as CFDictionary) }
}
