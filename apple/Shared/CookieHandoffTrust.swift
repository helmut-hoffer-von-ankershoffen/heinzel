import CryptoKit
import Foundation
import Security

/// Who may seal cookies for whom (bead qb6uo, review changes 1 to 3). When the person first switches the hand-off on
/// for a device, the Mac app pins the phone's hand-off key and the phone pins the Mac app's signing key, each in its
/// own Keychain: trust on first use, with no code to compare (owner 2026-12-20). From then on the Mac seals only to
/// its pin and the phone opens only what its pinned Mac signed; another key for a pinned device or Mac is refused, so a
/// program that later rewrites Core's device list or serves the page changes nothing.
enum CookieHandoffTrust {
    static let signatureLabel = Data("heinzel-cookies-sig-v1".utf8)

    /// The bytes the Mac signs: the label, the device id and the recipient key's SHA-256, each after a zero byte, then
    /// the exact payload. A batch signed for one phone cannot be re-sealed for another.
    static func signed(payload: Data, device: String, recipient: Curve25519.KeyAgreement.PublicKey) -> Data {
        signatureLabel + Data([0]) + Data(device.utf8) + Data([0])
            + Data(SHA256.hash(data: recipient.rawRepresentation)) + Data([0]) + payload
    }

    /// A signing key's id: the first 12 bytes of its SHA-256, base64url; the batch names its signer by it.
    static func keyID(_ key: Curve25519.Signing.PublicKey) -> String {
        Data(SHA256.hash(data: key.rawRepresentation).prefix(12)).base64URL
    }
}

/// One pinned key: the Mac's record of a phone (`recipient`, by device id) or the phone's record of a Mac (`sender`,
/// by key id). The name shown on a sheet is this record's, never a name a batch or Core sends.
struct CookiePin: Codable, Equatable, Sendable {
    enum Role: String, Codable, Sendable { case sender, recipient }

    let id: String
    let role: Role
    let key: Data
    let name: String
}

protocol CookiePinStore {
    func pinned(_ id: String) -> CookiePin?
    /// Adds a pin; false when one with this id exists (a pin is never replaced silently).
    func add(_ pin: CookiePin) -> Bool
    func remove(_ id: String)
}

enum CookiePinning {
    enum Refusal: Error, Equatable { case alreadyPinned, storeFailed }

    /// The Mac's side, at first enable: the phone's key under its device id.
    static func pinPhone(
        device: String, key: Curve25519.KeyAgreement.PublicKey, name: String, in store: CookiePinStore
    ) throws {
        let record = CookiePin(id: device, role: .recipient, key: key.rawRepresentation, name: name)
        try pin(record, in: store)
    }

    /// The phone's side, at first enable: the Mac app's signing key under its key id.
    static func pinMac(key: Curve25519.Signing.PublicKey, name: String, in store: CookiePinStore) throws {
        let record = CookiePin(
            id: CookieHandoffTrust.keyID(key), role: .sender, key: key.rawRepresentation, name: name
        )
        try pin(record, in: store)
    }

    private static func pin(_ pin: CookiePin, in store: CookiePinStore) throws {
        if let existing = store.pinned(pin.id) {
            // The same key again is a no-op; another key needs Forget first, never an overwrite.
            guard existing.key == pin.key, existing.role == pin.role else { throw Refusal.alreadyPinned }
            return
        }
        guard store.add(pin) else { throw Refusal.storeFailed }
    }

    /// The phone forgets a Mac: its pin and every "always allow" it held; its batches are then refused.
    static func forgetSender(_ id: String, pins: CookiePinStore, grants: CookieConsentGrants) {
        pins.remove(id)
        grants.revokeAll(sender: id)
    }

    /// The phone key a Mac seals to: only the pin, never a key from Core's device record.
    static func recipient(device: String, in store: CookiePinStore) -> Curve25519.KeyAgreement.PublicKey? {
        guard let pin = store.pinned(device), pin.role == .recipient else { return nil }
        return try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: pin.key)
    }
}

/// What the phone accepted from each sender: the highest `seq` per (sender, site) and the batch ids seen within the
/// window. A batch is recorded once the person answered it, Allow or not, so it never asks twice.
protocol CookieReplayLedger: AnyObject {
    func isNew(sender: String, site: String, seq: Int, batch: String) -> Bool
    func record(sender: String, site: String, seq: Int, batch: String, at: Date, allowed: Bool)
    /// Whether the person allowed a batch of this sender and site before: only then is "always allow" offered.
    func hasAllowed(sender: String, site: String) -> Bool
}

extension CookieReplayLedger {
    func record(_ batch: CookieHandoff.Batch, allowed: Bool) {
        record(sender: batch.sender, site: batch.site, seq: batch.seq, batch: batch.id, at: batch.at, allowed: allowed)
    }
}

/// The ledger as one value; `CookieDefaultsLedger` keeps it in the app's own defaults.
struct CookieReplayState: Codable, Equatable, Sendable {
    var seqs: [String: Int] = [:]
    var seen: [String: Double] = [:]
    var allowed: Set<String> = []

    static func scope(_ sender: String, _ site: String) -> String { sender + "\u{0}" + site }

    func isNew(sender: String, site: String, seq: Int, batch: String) -> Bool {
        seen[batch] == nil && seq > (seqs[Self.scope(sender, site)] ?? 0)
    }

    func hasAllowed(sender: String, site: String) -> Bool { allowed.contains(Self.scope(sender, site)) }

    mutating func record(sender: String, site: String, seq: Int, batch: String, at: Date, allowed: Bool) {
        let scope = Self.scope(sender, site)
        seqs[scope] = max(seqs[scope] ?? 0, seq)
        if allowed { self.allowed.insert(scope) }
        // A batch id older than the window can no longer open (`maxAge`), so it need not be kept.
        let horizon = at.timeIntervalSince1970 - CookieHandoff.maxAge - CookieHandoff.maxSkew
        seen = seen.filter { $0.value >= horizon }
        seen[batch] = at.timeIntervalSince1970
    }
}

final class CookieMemoryLedger: CookieReplayLedger {
    private(set) var state = CookieReplayState()

    func isNew(sender: String, site: String, seq: Int, batch: String) -> Bool {
        state.isNew(sender: sender, site: site, seq: seq, batch: batch)
    }

    func record(sender: String, site: String, seq: Int, batch: String, at: Date, allowed: Bool) {
        state.record(sender: sender, site: site, seq: seq, batch: batch, at: at, allowed: allowed)
    }

    func hasAllowed(sender: String, site: String) -> Bool { state.hasAllowed(sender: sender, site: site) }
}

final class CookieDefaultsLedger: CookieReplayLedger {
    static let key = "HeinzelCookieHandoffLedger"
    private let defaults: UserDefaults

    init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }

    private var state: CookieReplayState {
        get {
            defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode(CookieReplayState.self, from: $0) }
                ?? CookieReplayState()
        }
        set { defaults.set(try? JSONEncoder().encode(newValue), forKey: Self.key) }
    }

    func isNew(sender: String, site: String, seq: Int, batch: String) -> Bool {
        state.isNew(sender: sender, site: site, seq: seq, batch: batch)
    }

    func record(sender: String, site: String, seq: Int, batch: String, at: Date, allowed: Bool) {
        var next = state
        next.record(sender: sender, site: site, seq: seq, batch: batch, at: at, allowed: allowed)
        state = next
    }

    func hasAllowed(sender: String, site: String) -> Bool { state.hasAllowed(sender: sender, site: site) }
}

/// "Always allow this site from this Mac" (owner 2026-12-20): a standing consent per (pinned sender, site), offered
/// only after the person allowed one batch of that pair, listed with the handed-off sites and revocable there.
/// A batch it covers still passes every check of `CookieHandoff.open`; only the sheet is skipped.
protocol CookieConsentGrants: AnyObject {
    func isAlwaysAllowed(sender: String, site: String) -> Bool
    func allowAlways(sender: String, site: String)
    func revoke(sender: String, site: String)
    /// Every grant of a sender: when its pin is forgotten.
    func revokeAll(sender: String)
    /// The grants as (sender, site), for the handed-off sites list.
    func all() -> [(sender: String, site: String)]
}

final class CookieDefaultsGrants: CookieConsentGrants {
    static let key = "HeinzelCookieHandoffAlwaysAllow"
    private let defaults: UserDefaults

    init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }

    private var scopes: Set<String> {
        get { Set(defaults.stringArray(forKey: Self.key) ?? []) }
        set { defaults.set(newValue.sorted(), forKey: Self.key) }
    }

    func isAlwaysAllowed(sender: String, site: String) -> Bool {
        scopes.contains(CookieReplayState.scope(sender, site))
    }

    func allowAlways(sender: String, site: String) { scopes.insert(CookieReplayState.scope(sender, site)) }
    func revoke(sender: String, site: String) { scopes.remove(CookieReplayState.scope(sender, site)) }
    func revokeAll(sender: String) { scopes = scopes.filter { !$0.hasPrefix(sender + "\u{0}") } }

    func all() -> [(sender: String, site: String)] {
        scopes.sorted().compactMap { scope in
            let parts = scope.split(separator: "\u{0}", maxSplits: 1).map(String.init)
            return parts.count == 2 ? (parts[0], parts[1]) : nil
        }
    }
}

final class CookieMemoryPins: CookiePinStore {
    private var pins: [String: CookiePin] = [:]

    func pinned(_ id: String) -> CookiePin? { pins[id] }

    func add(_ pin: CookiePin) -> Bool {
        guard pins[pin.id] == nil else { return false }
        pins[pin.id] = pin
        return true
    }

    func remove(_ id: String) { pins[id] = nil }
}

/// Pins in this app's own Keychain: no shared access group (the notification extension never sees them), never
/// synced, readable only while the device is unlocked.
struct CookieKeychainPins: CookiePinStore {
    static let service = "team.heinzel.cookie-pin"

    private func query(_ id: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.service,
         kSecAttrAccount as String: id, kSecAttrSynchronizable as String: false]
    }

    func pinned(_ id: String) -> CookiePin? {
        var request = query(id)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess, let data = item as? Data,
              let pin = try? JSONDecoder().decode(CookiePin.self, from: data), pin.id == id else { return nil }
        return pin
    }

    func add(_ pin: CookiePin) -> Bool {
        guard let data = try? JSONEncoder().encode(pin) else { return false }
        var attributes = query(pin.id)
        attributes[kSecValueData as String] = data
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(attributes as CFDictionary, nil) == errSecSuccess
    }

    func remove(_ id: String) { SecItemDelete(query(id) as CFDictionary) }
}

/// The Mac app's end: its Ed25519 signing key and a counter per (device, site). It seals only to a pinned phone key.
struct CookieHandoffSender {
    enum Refusal: Error, Equatable { case notPinned, badSite, tooLarge }

    let signing: Curve25519.Signing.PrivateKey
    let pins: CookiePinStore
    /// The next `seq` for a device and site, kept by the Mac app; it must only grow.
    let nextSeq: (_ device: String, _ site: String) -> Int

    /// The cookies (wire form, as the importer reads them) of one site, signed and sealed for one pinned device.
    func seal(device: String, site: String, kind: String?, cookies: [[String: Any]], now: Date) throws -> String {
        guard let recipient = CookiePinning.recipient(device: device, in: pins) else { throw Refusal.notPinned }
        guard CookieHandoff.isSiteName(site) else { throw Refusal.badSite }
        var object: [String: Any] = [
            "v": CookieHandoff.version, "type": "cookies", "site": site, "at": now.timeIntervalSince1970,
            "batch": Data((0..<16).map { _ in UInt8.random(in: 0...255) }).base64URL,
            "seq": nextSeq(device, site), "cookies": cookies,
        ]
        if let kind { object["kind"] = kind }
        let payload = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        let signature = try signing.signature(
            for: CookieHandoffTrust.signed(payload: payload, device: device, recipient: recipient)
        )
        let envelope = try JSONSerialization.data(withJSONObject: [
            "payload": payload.base64URL, "sig": signature.base64URL,
            "key": CookieHandoffTrust.keyID(signing.publicKey),
        ], options: [.sortedKeys])
        var sender = try HPKE.Sender(
            recipientKey: recipient, ciphersuite: CookieHandoff.suite, info: CookieHandoff.info(device: device)
        )
        let sealed = (sender.encapsulatedKey + (try sender.seal(envelope))).base64URL
        guard sealed.utf8.count <= CookieHandoff.maxSealed else { throw Refusal.tooLarge }
        return sealed
    }
}
