import CryptoKit
import Foundation
import Security

/// Who may seal cookies for whom (bead qb6uo, review changes 1 to 3). Neither end takes the other's key from Core:
/// when the person first switches the hand-off on for a device, the Mac app pins the phone's hand-off key and the
/// phone pins the Mac app's signing key, each in its own Keychain, after the person compared one short code shown on
/// both screens (`CookiePinning.code`). From then on the Mac seals only to its pin and the phone opens only what its
/// pinned Mac signed, so a program that rewrites Core's device list or serves the page changes nothing.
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
    enum Refusal: Error, Equatable { case badKey, alreadyPinned, storeFailed }

    /// The six digits both screens show before either end pins: from the Mac signing key, the phone's hand-off key
    /// and the device id, so a key swapped on the way shows another code on one of the screens.
    static func code(
        mac: Curve25519.Signing.PublicKey, phone: Curve25519.KeyAgreement.PublicKey, device: String
    ) -> String {
        let digest = SHA256.hash(
            data: Data("heinzel-cookies-pin-v1".utf8) + Data([0]) + mac.rawRepresentation + Data([0])
                + phone.rawRepresentation + Data([0]) + Data(device.utf8)
        )
        let number = Data(digest).prefix(4).reduce(UInt32(0)) { $0 << 8 | UInt32($1) } % 1_000_000
        return String(format: "%06u", number)
    }

    /// The Mac's side, after the person confirmed the code: the phone's key under its device id.
    static func pinPhone(
        device: String, key: Curve25519.KeyAgreement.PublicKey, name: String, in store: CookiePinStore
    ) throws {
        let record = CookiePin(id: device, role: .recipient, key: key.rawRepresentation, name: name)
        try pin(record, in: store)
    }

    /// The phone's side, after the person confirmed the code: the Mac app's signing key under its key id.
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
    func record(sender: String, site: String, seq: Int, batch: String, at: Date)
}

extension CookieReplayLedger {
    func record(_ batch: CookieHandoff.Batch) {
        record(sender: batch.sender, site: batch.site, seq: batch.seq, batch: batch.id, at: batch.at)
    }
}

/// The ledger as one value; `CookieDefaultsLedger` keeps it in the app's own defaults.
struct CookieReplayState: Codable, Equatable, Sendable {
    var seqs: [String: Int] = [:]
    var seen: [String: Double] = [:]

    static func scope(_ sender: String, _ site: String) -> String { sender + "\u{0}" + site }

    func isNew(sender: String, site: String, seq: Int, batch: String) -> Bool {
        seen[batch] == nil && seq > (seqs[Self.scope(sender, site)] ?? 0)
    }

    mutating func record(sender: String, site: String, seq: Int, batch: String, at: Date) {
        let scope = Self.scope(sender, site)
        seqs[scope] = max(seqs[scope] ?? 0, seq)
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

    func record(sender: String, site: String, seq: Int, batch: String, at: Date) {
        state.record(sender: sender, site: site, seq: seq, batch: batch, at: at)
    }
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

    func record(sender: String, site: String, seq: Int, batch: String, at: Date) {
        var next = state
        next.record(sender: sender, site: site, seq: seq, batch: batch, at: at)
        state = next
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
