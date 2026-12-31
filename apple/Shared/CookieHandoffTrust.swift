import CryptoKit
import Foundation
import Security

/// Who may seal cookies for whom (bead qb6uo, review changes 1 to 3). When the person first switches the hand-off on
/// for a device, the Mac app pins the phone's hand-off key (by device id) and the phone pins the Mac app's signing key
/// (by the paired workspace id), each in its own Keychain: trust on first use, with no code to compare (owner
/// 2026-12-20). One key per device and one per workspace: any other key is refused until the person forgets the pin,
/// so a program that later rewrites Core's device list or serves the page changes nothing. A pin is made only from a
/// tap in native UI, never on a message of the page alone.
enum CookieHandoffTrust {
    static let signatureLabel = Data("heinzel-cookies-sig-v1".utf8)
    static let keyIDLength = 12
    static let signatureLength = 64

    /// The bytes the Mac signs: the label, the device id and the recipient key's SHA-256, each after a zero byte, then
    /// the exact payload. A batch signed for one phone cannot be re-sealed for another.
    static func signed(payload: Data, device: String, recipient: Curve25519.KeyAgreement.PublicKey) -> Data {
        signatureLabel + Data([0]) + Data(device.utf8) + Data([0])
            + Data(SHA256.hash(data: recipient.rawRepresentation)) + Data([0]) + payload
    }

    static func keyIDBytes(_ key: Curve25519.Signing.PublicKey) -> Data {
        Data(SHA256.hash(data: key.rawRepresentation).prefix(keyIDLength))
    }

    /// A signing key's id: the first 12 bytes of its SHA-256, base64url; ledger and grants name a sender by it.
    static func keyID(_ key: Curve25519.Signing.PublicKey) -> String { keyIDBytes(key).base64URL }

    /// The sealed plaintext: a fixed layout (12 bytes key id, 64 bytes signature, then the payload), so nothing is
    /// parsed before the signature is checked.
    static func envelope(keyID: Data, signature: Data, payload: Data) -> Data { keyID + signature + payload }
}

/// One pinned key: the Mac's record of a phone (`recipient`, by device id) or the phone's record of a Mac (`sender`,
/// by workspace id). The name shown on a sheet is this record's, never a name a batch or Core sends.
struct CookiePin: Codable, Equatable, Sendable {
    enum Role: String, Codable, Sendable { case sender, recipient }

    let id: String
    let role: Role
    let key: Data
    let name: String

    var signingKey: Curve25519.Signing.PublicKey? {
        role == .sender ? try? Curve25519.Signing.PublicKey(rawRepresentation: key) : nil
    }
}

protocol CookiePinStore {
    /// Absence is safe to forget. A record that cannot be read is not.
    func lookup(_ id: String) throws -> CookiePin?
    /// Adds a pin; false when one with this id exists (a pin is never replaced silently).
    func add(_ pin: CookiePin) -> Bool
    /// True only when the record is gone, including a retry after it was already removed.
    @discardableResult func remove(_ id: String) -> Bool
}

extension CookiePinStore {
    /// An unavailable record never authorizes anything.
    func pinned(_ id: String) -> CookiePin? { try? lookup(id) }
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

    /// The phone's side, at first enable from a tap in native UI: the Mac app's signing key under the paired
    /// workspace's id, one per workspace. A new pin starts with no grants and no earlier Allow for that key (a restored
    /// phone brings its defaults back but not its Keychain pins).
    static func pinMac(
        workspace: String, key: Curve25519.Signing.PublicKey, name: String, in store: CookiePinStore,
        grants: CookieConsentGrants, ledger: CookieReplayLedger
    ) throws {
        let record = CookiePin(id: workspace, role: .sender, key: key.rawRepresentation, name: name)
        if try pin(record, in: store) {
            grants.revokeAll(sender: CookieHandoffTrust.keyID(key))
            ledger.forgetAllowed(sender: CookieHandoffTrust.keyID(key))
        }
    }

    /// True when the pin was made now; false when the same key was already pinned.
    @discardableResult
    private static func pin(_ pin: CookiePin, in store: CookiePinStore) throws -> Bool {
        if let existing = try store.lookup(pin.id) {
            // The same key again is a no-op; another key needs Forget first, never an overwrite.
            guard existing.key == pin.key, existing.role == pin.role else { throw Refusal.alreadyPinned }
            return false
        }
        guard store.add(pin) else { throw Refusal.storeFailed }
        return true
    }

    /// The phone forgets a workspace's Mac: its pin, every "always allow" it held and its earlier Allows, so a new pin
    /// starts asking per batch again. Its order (`seq`, seen ids) is kept: an old batch stays refused.
    @discardableResult
    static func forgetSender(
        workspace: String, pins: CookiePinStore, grants: CookieConsentGrants, ledger: CookieReplayLedger
    ) -> Bool {
        do {
            guard let pin = try pins.lookup(workspace) else { return true }
            guard pin.id == workspace, let key = pin.signingKey else { return false }
            // One Mac can have several addresses. They share permissions; different Macs never do.
            let sender = CookieHandoffTrust.keyID(key)
            grants.revokeAll(sender: sender)
            ledger.forgetAllowed(sender: sender)
            return pins.remove(workspace)
        } catch {
            // Keep the record for a later retry. Without it we could not find this Mac's grants.
            return false
        }
    }

    /// The native menu sees only this workspace's remembered permissions. No account data or site access.
    struct Permission: Identifiable {
        let sender: String
        let site: String
        var id: String { CookieReplayState.scope(sender, site) }

        /// A menu left open while a workspace changed must never act on the replacement.
        func revoke(workspace: String, pins: CookiePinStore, grants: CookieConsentGrants) {
            guard let key = pins.pinned(workspace)?.signingKey, CookieHandoffTrust.keyID(key) == sender else { return }
            grants.revoke(sender: sender, site: site)
        }
    }

    static func permissions(workspace: String, pins: CookiePinStore, grants: CookieConsentGrants) -> [Permission] {
        guard let key = pins.pinned(workspace)?.signingKey else { return [] }
        let sender = CookieHandoffTrust.keyID(key)
        return grants.all().compactMap {
            $0.sender == sender && CookieHandoff.isSiteName($0.site) ? Permission(sender: sender, site: $0.site) : nil
        }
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
    /// Drops the earlier Allows of a sender (Forget, or a new pin); its order is kept.
    func forgetAllowed(sender: String)
}

extension CookieReplayLedger {
    func isNew(_ batch: CookieHandoff.Batch) -> Bool {
        isNew(sender: batch.sender, site: batch.site, seq: batch.seq, batch: batch.id)
    }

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

    mutating func forgetAllowed(sender: String) { allowed = allowed.filter { !$0.hasPrefix(sender + "\u{0}") } }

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
    func forgetAllowed(sender: String) { state.forgetAllowed(sender: sender) }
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

    func forgetAllowed(sender: String) {
        var next = state
        next.forgetAllowed(sender: sender)
        state = next
    }
}

/// The batches waiting for the person's answer: at most one per (sender, site), the newest. An older batch than the
/// one waiting is dropped, and a newer one replaces it, so a sheet never brings back older cookies.
struct CookieWaitingBatches {
    private(set) var waiting: [String: CookieHandoff.Batch] = [:]

    /// True when the batch now waits; false when a newer one of its sender and site already does.
    mutating func offer(_ batch: CookieHandoff.Batch) -> Bool {
        let scope = CookieReplayState.scope(batch.sender, batch.site)
        if let current = waiting[scope], current.seq >= batch.seq { return false }
        waiting[scope] = batch
        return true
    }

    /// The waiting batch of a sender and site, removed.
    mutating func take(sender: String, site: String) -> CookieHandoff.Batch? {
        waiting.removeValue(forKey: CookieReplayState.scope(sender, site))
    }
}

/// "Always allow this site from this Mac" (owner 2026-12-20): a standing consent per (pinned sender, site), offered
/// only after the person allowed one batch of that pair, listed with the handed-off sites and revocable there.
/// A batch it covers still passes every check of `CookieHandoff.open`; only the sheet is skipped.
protocol CookieConsentGrants: AnyObject {
    func isAlwaysAllowed(sender: String, site: String) -> Bool
    func allowAlways(sender: String, site: String)
    func revoke(sender: String, site: String)
    /// Every grant of a sender: when its pin is forgotten or made anew.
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

    func lookup(_ id: String) -> CookiePin? { pins[id] }

    func add(_ pin: CookiePin) -> Bool {
        guard pins[pin.id] == nil else { return false }
        pins[pin.id] = pin
        return true
    }

    @discardableResult func remove(_ id: String) -> Bool { pins[id] = nil; return true }
}

/// Pins in this app's own Keychain group, in the data-protection Keychain on macOS too (never the login keychain,
/// where another program of the same user could replace an item): not the push or widget group the extensions share,
/// never synced, readable only while the device is unlocked.
struct CookieKeychainPins: CookiePinStore {
    static let service = "team.heinzel.cookie-pin"
    /// The app's own group, `$(AppIdentifierPrefix)$(PRODUCT_BUNDLE_IDENTIFIER)`.
    let accessGroup: String

    /// The store of this build: the team prefix of its push group and its bundle id; nil (no pins, so nothing opens)
    /// when the build has neither.
    static var current: CookieKeychainPins? {
        guard let push = PushKeyStore.current?.accessGroup, let bundle = Bundle.main.bundleIdentifier,
              let prefix = push.split(separator: ".").first else { return nil }
        return CookieKeychainPins(accessGroup: "\(prefix).\(bundle)")
    }

    func query(_ id: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: Self.service,
         kSecAttrAccount as String: id, kSecAttrSynchronizable as String: false,
         kSecAttrAccessGroup as String: accessGroup, kSecUseDataProtectionKeychain as String: true]
    }

    func lookup(_ id: String) throws -> CookiePin? {
        var request = query(id)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &item)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = item as? Data,
              let pin = try? JSONDecoder().decode(CookiePin.self, from: data), pin.id == id else {
            throw CookiePinning.Refusal.storeFailed
        }
        return pin
    }

    func add(_ pin: CookiePin) -> Bool {
        guard let data = try? JSONEncoder().encode(pin) else { return false }
        var attributes = query(pin.id)
        attributes[kSecValueData as String] = data
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(attributes as CFDictionary, nil) == errSecSuccess
    }

    @discardableResult
    func remove(_ id: String) -> Bool {
        let status = SecItemDelete(query(id) as CFDictionary)
        return status == errSecSuccess || status == errSecItemNotFound
    }
}

/// The Mac app's order of batches per (device, site). Each `seq` is above the last one kept and at least the time in
/// milliseconds, so a lost counter (a reinstall that kept the signing key) still sends batches the phone accepts.
final class CookieSeqCounter {
    static let key = "HeinzelCookieHandoffSeq"
    private let defaults: UserDefaults

    init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }

    func next(device: String, site: String, now: Date) -> Int {
        var all = defaults.dictionary(forKey: Self.key) as? [String: Int] ?? [:]
        let scope = device + "\u{0}" + site
        let seq = max((all[scope] ?? 0) + 1, Int(now.timeIntervalSince1970 * 1000))
        all[scope] = seq
        defaults.set(all, forKey: Self.key)
        return seq
    }
}

/// The Mac app's end: its Ed25519 signing key and its counter. It seals only to a pinned phone key, only with the
/// flag on, and checks what the phone checks, plus the registrable domain the phone cannot (it has no suffix list).
struct CookieHandoffSender {
    enum Refusal: Error, Equatable { case disabled, notPinned, badSite, badCookies, foreignCookie, tooLarge }

    let signing: Curve25519.Signing.PrivateKey
    let pins: CookiePinStore
    let counter: CookieSeqCounter
    /// Whether a site is exactly one registrable domain: the importer's Public Suffix List check (bead ei58y).
    let registrable: (String) -> Bool
    var enabled: Bool = CookieHandoff.enabled

    /// The cookies (wire form, as the importer reads them) of one site, signed and sealed for one pinned device.
    func seal(device: String, site: String, kind: String?, cookies: [[String: Any]], now: Date) throws -> String {
        guard enabled else { throw Refusal.disabled }
        guard let recipient = CookiePinning.recipient(device: device, in: pins) else { throw Refusal.notPinned }
        guard CookieHandoff.isSiteName(site), registrable(site) else { throw Refusal.badSite }
        guard (1...CookieHandoff.maxCookies).contains(cookies.count) else { throw Refusal.badCookies }
        for cookie in cookies {
            guard let text = cookie["url"] as? String, let url = URL(string: text), url.scheme == "https",
                  let host = url.host()?.lowercased() else { throw Refusal.badCookies }
            let domain = cookie["domain"] as? String
            guard CookieHandoff.belongs(host, to: site), domain.map({ CookieHandoff.belongs($0, to: site) }) ?? true
            else { throw Refusal.foreignCookie }
        }
        var object: [String: Any] = [
            "v": CookieHandoff.version, "type": "cookies", "site": site, "at": now.timeIntervalSince1970,
            "batch": Data((0..<16).map { _ in UInt8.random(in: 0...255) }).base64URL,
            "seq": counter.next(device: device, site: site, now: now), "cookies": cookies,
        ]
        if let kind { object["kind"] = kind }
        let payload = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        let signature = try signing.signature(
            for: CookieHandoffTrust.signed(payload: payload, device: device, recipient: recipient)
        )
        let envelope = CookieHandoffTrust.envelope(
            keyID: CookieHandoffTrust.keyIDBytes(signing.publicKey), signature: signature, payload: payload
        )
        var sender = try HPKE.Sender(
            recipientKey: recipient, ciphersuite: CookieHandoff.suite, info: CookieHandoff.info(device: device)
        )
        let sealed = (sender.encapsulatedKey + (try sender.seal(envelope))).base64URL
        guard sealed.utf8.count <= CookieHandoff.maxSealed else { throw Refusal.tooLarge }
        return sealed
    }
}
