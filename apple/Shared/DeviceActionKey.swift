import Foundation
import Security

extension DeviceActionSigner {
    /// The signer of a workspace (its notices scope), or nil: no push keychain in this build or process, push off
    /// for the workspace, or no paired page has asked to register a key. Never makes a key. Whether hz still takes
    /// it is hz's answer to the signed request.
    static func ready(workspace: String) -> DeviceActionSigner? {
        guard let store = PushKeyStore.current, let identity = store.load(workspace: workspace),
              let key = store.actionKey(workspace: workspace) else { return nil }
        return DeviceActionSigner(device: identity.device, signing: key)
    }
}

/// What hz still has to hear from this device, one item for each registration it left.
extension PushKeyStore: PushFarewellStore {
    func farewells() -> [PushFarewell] {
        var request = query(service: Self.farewellService)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitAll
        var items: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &items) == errSecSuccess, let found = items as? [Data] else { return [] }
        return found.compactMap { try? JSONDecoder().decode(PushFarewell.self, from: $0) }
    }

    func keep(_ farewell: PushFarewell) {
        guard let data = try? JSONEncoder().encode(farewell) else { return }
        var item = query(farewell.device, service: Self.farewellService)
        item[kSecValueData as String] = data
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(item as CFDictionary, nil)
    }

    func drop(_ farewell: PushFarewell) {
        SecItemDelete(query(farewell.device, service: Self.farewellService) as CFDictionary)
    }
}
