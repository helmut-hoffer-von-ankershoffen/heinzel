import CryptoKit
import Foundation
import Security

/// The device's push identity (ADR 0176): a random device id and an X25519 key pair, kept in the Keychain group the
/// app shares with its notification service extension only. Never synced; readable after the first unlock, so the
/// extension can open a push that arrives while the device is locked.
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
    }

    private func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.service,
         kSecAttrAccount as String: account, kSecAttrAccessGroup as String: accessGroup,
         kSecAttrSynchronizable as String: false]
    }

    /// The identity, if one exists.
    func load() -> Identity? {
        var request = query("identity")
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              data.count == 32 + 36, let device = String(data: data.suffix(36), encoding: .utf8),
              UUID(uuidString: device) != nil,
              let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: data.prefix(32)) else { return nil }
        return Identity(device: device.lowercased(), agreement: key)
    }

    /// The identity, made once.
    func loadOrCreate() -> Identity? {
        if let identity = load() { return identity }
        let identity = Identity(device: UUID().uuidString.lowercased(), agreement: Curve25519.KeyAgreement.PrivateKey())
        var attributes = query("identity")
        attributes[kSecValueData as String] = identity.agreement.rawRepresentation + Data(identity.device.utf8)
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(attributes as CFDictionary, nil)
        if status == errSecDuplicateItem { return load() }
        return status == errSecSuccess ? identity : nil
    }

    /// Forget the identity: pushes sealed for it can no longer be opened.
    func delete() { SecItemDelete(query("identity") as CFDictionary) }
}
