import CryptoKit
import Foundation
import WebKit

// Standalone probe of the cookie hand-off (bead qb6uo): the batch Python signed and sealed for one device opens here
// with CryptoKit only from a pinned Mac key, in order and once, and lands in a WebKit cookie store, read back. The Mac
// end seals only to its pinned phone key. No app, no network, no Keychain; throwaway stores.
@main
struct CookieHandoffTests {
    static func fixture() -> [String: Any] {
        let path = CommandLine.arguments.count > 1
            ? CommandLine.arguments[1] : "apple/tests/fixtures/cookie-handoff-sealed.json"
        let data = try! Data(contentsOf: URL(fileURLWithPath: path))
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    static func seed(_ label: String) -> Data { Data(SHA256.hash(data: Data(label.utf8))) }

    static func grants() -> CookieDefaultsGrants {
        CookieDefaultsGrants(UserDefaults(suiteName: "cookie-handoff-probe-\(UUID().uuidString)")!)
    }

    static func refused(_ expected: CookieHandoff.Refusal, _ body: () throws -> Any) {
        do {
            _ = try body()
            preconditionFailure("expected \(expected)")
        } catch { precondition(error as? CookieHandoff.Refusal == expected, "expected \(expected), got \(error)") }
    }

    static func testThePythonSealedBatchOpensFromThePinnedMacAlone() -> CookieHandoff.Batch {
        let fixture = fixture()
        let key = try! Curve25519.KeyAgreement.PrivateKey(rawRepresentation: seed(fixture["label"] as! String))
        let mac = try! Curve25519.Signing.PrivateKey(rawRepresentation: seed(fixture["mac_label"] as! String))
        precondition(key.publicKey.rawRepresentation.base64URL == fixture["public_key"] as! String)
        precondition(mac.publicKey.rawRepresentation.base64URL == fixture["mac_public_key"] as! String)
        let device = fixture["device"] as! String
        let sealed = fixture["sealed"] as! String
        let at = Date(timeIntervalSince1970: fixture["at"] as! Double)
        let now = at.addingTimeInterval(60)

        // No pin, no batch: nothing is even read, so nothing can ask the person.
        let pins = CookieMemoryPins()
        let ledger = CookieMemoryLedger()
        refused(.unknownSender) { try CookieHandoff.open(sealed, key: key, device: device, senders: pins,
                                                          ledger: ledger, now: now) }
        // A recipient pin under the sender's id is not a sender.
        _ = pins.add(CookiePin(id: CookieHandoffTrust.keyID(mac.publicKey), role: .recipient,
                               key: mac.publicKey.rawRepresentation, name: "x"))
        refused(.unknownSender) { try CookieHandoff.open(sealed, key: key, device: device, senders: pins,
                                                          ledger: ledger, now: now) }
        pins.remove(CookieHandoffTrust.keyID(mac.publicKey))
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Fixture Mac", in: pins)
        // Pinning the same key again is a no-op.
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Fixture Mac", in: pins)

        // The flag is off: refused before anything else.
        refused(.disabled) { try CookieHandoff.receive(sealed, key: key, device: device, senders: pins,
                                                        ledger: ledger, now: now, enabled: false) }
        let batch = try! CookieHandoff.receive(sealed, key: key, device: device, senders: pins, ledger: ledger,
                                               now: now, enabled: true)
        precondition(batch.site == "cookie-fixture.example" && batch.senderName == "Fixture Mac")
        precondition(batch.seq == 1 && batch.id == fixture["batch"] as! String)
        precondition(batch.cookies.map(\.name) == ["hz_test", "hz_session"])
        precondition(batch.cookies[0].domain == ".cookie-fixture.example" && !batch.cookies[0].httpOnly)
        precondition(batch.cookies[1].domain == nil && batch.cookies[1].httpOnly && batch.cookies[1].expires == nil)
        // Another device or key cannot open it; a stale or future batch is refused.
        precondition((try? CookieHandoff.open(sealed, key: key, device: "other", senders: pins, ledger: ledger,
                                              now: now)) == nil)
        precondition((try? CookieHandoff.open(sealed, key: .init(), device: device, senders: pins, ledger: ledger,
                                              now: now)) == nil)
        for late in [at.addingTimeInterval(24 * 3600 + 1), at.addingTimeInterval(-301)] {
            refused(.stale) { try CookieHandoff.open(sealed, key: key, device: device, senders: pins, ledger: ledger,
                                                      now: late) }
        }
        precondition((try? CookieHandoff.open("not base64!", key: key, device: device, senders: pins,
                                              ledger: ledger, now: now)) == nil)
        let huge = String(repeating: "A", count: CookieHandoff.maxSealed + 1)
        precondition((try? CookieHandoff.open(huge, key: key, device: device, senders: pins, ledger: ledger,
                                              now: now)) == nil)
        // Consent is one use: once answered (here: declined), the same batch never asks again.
        precondition(!CookieHandoff.answer(batch, .decline, ledger: ledger, grants: grants()))
        refused(.replayed) { try CookieHandoff.open(sealed, key: key, device: device, senders: pins, ledger: ledger,
                                                     now: now) }
        return batch
    }

    /// A batch sealed for `recipient` whose payload is signed by `signer` for (`signedDevice`, `signedKey`).
    static func forge(
        _ object: [String: Any], signer: Curve25519.Signing.PrivateKey, claim: Curve25519.Signing.PublicKey? = nil,
        recipient: Curve25519.KeyAgreement.PublicKey, device: String,
        signedDevice: String? = nil, signedKey: Curve25519.KeyAgreement.PublicKey? = nil
    ) -> String {
        let payload = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        let signature = try! signer.signature(for: CookieHandoffTrust.signed(
            payload: payload, device: signedDevice ?? device, recipient: signedKey ?? recipient
        ))
        let envelope = try! JSONSerialization.data(withJSONObject: [
            "payload": payload.base64URL, "sig": signature.base64URL,
            "key": CookieHandoffTrust.keyID(claim ?? signer.publicKey),
        ])
        var sender = try! HPKE.Sender(recipientKey: recipient, ciphersuite: CookieHandoff.suite,
                                      info: CookieHandoff.info(device: device))
        return (sender.encapsulatedKey + (try! sender.seal(envelope))).base64URL
    }

    static func body(site: String = "a.example", seq: Int = 1, batch: String? = nil,
                     cookies: [[String: Any]] = [cookie("https://a.example/")]) -> [String: Any] {
        ["v": 2, "type": "cookies", "at": 60.0, "site": site, "seq": seq,
         "batch": batch ?? Data((0..<16).map { _ in UInt8.random(in: 0...255) }).base64URL, "cookies": cookies]
    }

    static func cookie(_ url: String, domain: String? = nil) -> [String: Any] {
        var field: [String: Any] = ["url": url, "name": "n", "value": "v", "path": "/", "secure": true,
                                    "httpOnly": true, "sameSite": "lax"]
        if let domain { field["domain"] = domain }
        return field
    }

    static func testOnlyThePinnedMacSigningForThisPhoneIsAccepted() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let mac = Curve25519.Signing.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        let pins = CookieMemoryPins()
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Mac", in: pins)
        let now = Date(timeIntervalSince1970: 120)
        func open(_ sealed: String, ledger: CookieReplayLedger = CookieMemoryLedger()) throws -> CookieHandoff.Batch {
            try CookieHandoff.open(sealed, key: key, device: device, senders: pins, ledger: ledger, now: now)
        }
        precondition((try? open(forge(body(), signer: mac, recipient: key.publicKey, device: device))) != nil)
        // Anyone with the phone's public key can seal; a key that is not pinned is no sender.
        let stranger = Curve25519.Signing.PrivateKey()
        refused(.unknownSender) { try open(forge(body(), signer: stranger, recipient: key.publicKey, device: device)) }
        // Naming the pinned key does not help without its signature.
        refused(.badSignature) {
            try open(forge(body(), signer: stranger, claim: mac.publicKey, recipient: key.publicKey, device: device))
        }
        // A batch the Mac signed for another device or another phone key, re-sealed for this one.
        refused(.badSignature) {
            try open(forge(body(), signer: mac, recipient: key.publicKey, device: device,
                           signedDevice: "00000000-0000-4000-8000-000000000000"))
        }
        refused(.badSignature) {
            try open(forge(body(), signer: mac, recipient: key.publicKey, device: device,
                           signedKey: Curve25519.KeyAgreement.PrivateKey().publicKey))
        }
        // Order: a seen batch id, or a seq not above the last for this sender and site, is refused.
        let ledger = CookieMemoryLedger()
        let first = try! open(forge(body(seq: 5), signer: mac, recipient: key.publicKey, device: device),
                              ledger: ledger)
        precondition(CookieHandoff.answer(first, .allow, ledger: ledger, grants: grants()))
        for seq in [4, 5] {
            refused(.replayed) {
                try open(forge(body(seq: seq), signer: mac, recipient: key.publicKey, device: device), ledger: ledger)
            }
        }
        refused(.replayed) {
            try open(forge(body(seq: 6, batch: first.id), signer: mac, recipient: key.publicKey, device: device),
                     ledger: ledger)
        }
        precondition((try? open(forge(body(seq: 6), signer: mac, recipient: key.publicKey, device: device),
                                ledger: ledger)) != nil)
        // Another site has its own order.
        precondition((try? open(forge(body(site: "b.example", seq: 1, cookies: [cookie("https://b.example/")]),
                                      signer: mac, recipient: key.publicKey, device: device), ledger: ledger)) != nil)
        // Site and cookies: one label is no site; a foreign or plain-HTTP cookie refuses all of it.
        refused(.badSite) {
            try open(forge(body(site: "example", cookies: [cookie("https://example/")]), signer: mac,
                           recipient: key.publicKey, device: device))
        }
        for stranger in [cookie("https://b.example/"), cookie("https://evila.example/"),
                         cookie("https://a.example/", domain: ".example")] {
            refused(.foreignCookie) {
                try open(forge(body(cookies: [cookie("https://a.example/"), stranger]), signer: mac,
                               recipient: key.publicKey, device: device))
            }
        }
        refused(.malformed) {
            try open(forge(body(cookies: [cookie("http://a.example/")]), signer: mac, recipient: key.publicKey,
                           device: device))
        }
    }

    static func testTheMacSealsOnlyToItsPinnedPhoneKey() {
        let phone = Curve25519.KeyAgreement.PrivateKey()
        let mac = Curve25519.Signing.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        let macPins = CookieMemoryPins()
        var seqs: [String: Int] = [:]
        let sender = CookieHandoffSender(signing: mac, pins: macPins) { device, site in
            seqs[device + site, default: 0] += 1
            return seqs[device + site]!
        }
        let now = Date(timeIntervalSince1970: 120)
        let cookies = [cookie("https://a.example/")]
        do {
            _ = try sender.seal(device: device, site: "a.example", kind: nil, cookies: cookies, now: now)
            preconditionFailure("sealed to a device nobody pinned")
        } catch { precondition(error as? CookieHandoffSender.Refusal == .notPinned) }
        try! CookiePinning.pinPhone(device: device, key: phone.publicKey, name: "Phone", in: macPins)
        // Another key for the same device (what a rewritten device record would offer) does not replace the pin.
        do {
            try CookiePinning.pinPhone(device: device, key: Curve25519.KeyAgreement.PrivateKey().publicKey,
                                       name: "Phone", in: macPins)
            preconditionFailure("a pin was replaced")
        } catch { precondition(error as? CookiePinning.Refusal == .alreadyPinned) }
        let phonePins = CookieMemoryPins()
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Mac", in: phonePins)
        let ledger = CookieMemoryLedger()
        for expected in 1...2 {
            let sealed = try! sender.seal(device: device, site: "a.example", kind: "money", cookies: cookies, now: now)
            let batch = try! CookieHandoff.open(sealed, key: phone, device: device, senders: phonePins, ledger: ledger,
                                                now: now)
            precondition(batch.seq == expected && batch.kind == "money")
            precondition(CookieHandoff.answer(batch, .allow, ledger: ledger, grants: grants()))
        }
    }

    static func testTheLifetimePolicy() {
        let now = Date(timeIntervalSince1970: 1_000_000)
        let far = now.addingTimeInterval(400 * 24 * 3600)
        let soon = now.addingTimeInterval(3600)
        let capped = CookieLifetimePolicy(mode: .capped)
        // Owner 2026-12-20: the default keeps the source expiry; a session cookie stays session-only.
        let kept = CookieLifetimePolicy.ownerDefault
        precondition(kept.mode == .original)
        precondition(kept.expiry(of: nil, kind: "money", now: now) == nil)
        precondition(kept.expiry(of: far, kind: nil, now: now) == far)
        precondition(kept.expiry(of: far, kind: "email", now: now) == far)
        precondition(capped.expiry(of: nil, kind: nil, now: now) == nil)
        precondition(capped.expiry(of: far, kind: nil, now: now) == now.addingTimeInterval(30 * 24 * 3600))
        precondition(capped.expiry(of: soon, kind: "sign-in", now: now) == soon)
        precondition(capped.expiry(of: far, kind: "money", now: now) == nil)
        precondition(capped.expiry(of: far, kind: "email", now: now) == nil)
        precondition(CookieLifetimePolicy(mode: .original).expiry(of: far, kind: "money", now: now) == far)
        precondition(CookieLifetimePolicy(mode: .sessionOnly).expiry(of: far, kind: nil, now: now) == nil)
        let defaults = UserDefaults(suiteName: "cookie-handoff-probe-\(UUID().uuidString)")!
        precondition(CookieLifetimePolicy.current(defaults) == .ownerDefault)
        defaults.set("sessionOnly", forKey: CookieLifetimePolicy.settingKey)
        precondition(CookieLifetimePolicy.current(defaults).mode == .sessionOnly)
        defaults.set("forever", forKey: CookieLifetimePolicy.settingKey)
        precondition(CookieLifetimePolicy.current(defaults) == .ownerDefault)
    }

    static func testTheLedgerKeepsItsState() {
        let defaults = UserDefaults(suiteName: "cookie-handoff-probe-\(UUID().uuidString)")!
        let at = Date(timeIntervalSince1970: 1_000_000)
        CookieDefaultsLedger(defaults).record(sender: "s", site: "a.example", seq: 3, batch: "b1", at: at, allowed: true)
        let again = CookieDefaultsLedger(defaults)
        precondition(!again.isNew(sender: "s", site: "a.example", seq: 3, batch: "b2"))
        precondition(!again.isNew(sender: "s", site: "a.example", seq: 9, batch: "b1"))
        precondition(again.isNew(sender: "s", site: "a.example", seq: 4, batch: "b2"))
        precondition(again.isNew(sender: "t", site: "a.example", seq: 1, batch: "b3"))
        precondition(again.hasAllowed(sender: "s", site: "a.example") && !again.hasAllowed(sender: "t", site: "a.example"))
    }

    @MainActor
    static func testTheBatchLandsInTheStoreAndIsReadBack(_ batch: CookieHandoff.Batch) async {
        let store = WKWebsiteDataStore.nonPersistent()
        let now = Date()
        let written = await CookieHandoff.write(batch, into: store, policy: .ownerDefault, now: now)
        precondition(written == [
            CookieHandoff.Key(name: "hz_test", domain: ".cookie-fixture.example", path: "/"),
            CookieHandoff.Key(name: "hz_session", domain: "cookie-fixture.example", path: "/"),
        ], "read back: \(written)")
        let stored = await store.httpCookieStore.allCookies()
        let test = stored.first { $0.name == "hz_test" }!
        precondition(test.value == "fixture-signed-in-7f3a" && test.domain == ".cookie-fixture.example" && test.isSecure)
        // The default keeps the source expiry (2100), so it is not cut to 30 days; WebKit's own cap is about 400 days.
        precondition(test.expiresDate!.timeIntervalSince(now) > 300 * 24 * 3600, "expiry \(test.expiresDate!)")
        let session = stored.first { $0.name == "hz_session" }!
        precondition(session.isHTTPOnly && session.isSessionOnly && session.domain == "cookie-fixture.example")
    }

    static func testAlwaysAllowIsOfferedAfterOneAllowedBatchAndIsRevocable() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let mac = Curve25519.Signing.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        let pins = CookieMemoryPins()
        // Trust on first use: the first enable pins the Mac with no code; the same key again is a no-op.
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Mac", in: pins)
        try! CookiePinning.pinMac(key: mac.publicKey, name: "Mac", in: pins)
        let sender = CookieHandoffTrust.keyID(mac.publicKey)
        let ledger = CookieMemoryLedger()
        let grants = grants()
        let now = Date(timeIntervalSince1970: 120)
        var seq = 0
        func next(_ site: String = "a.example") -> CookieHandoff.Batch {
            seq += 1
            let sealed = forge(body(site: site, seq: seq, cookies: [cookie("https://\(site)/")]), signer: mac,
                               recipient: key.publicKey, device: device)
            return try! CookieHandoff.open(sealed, key: key, device: device, senders: pins, ledger: ledger, now: now)
        }
        // The first batch is per batch only; asking "always" there counts as one Allow.
        let first = next()
        precondition(CookieHandoff.consent(for: first, ledger: ledger, grants: grants) == .ask(offerAlways: false))
        precondition(CookieHandoff.answer(first, .allowAlways, ledger: ledger, grants: grants))
        precondition(!grants.isAlwaysAllowed(sender: sender, site: "a.example"))
        // A declined batch does not unlock the offer for another site.
        let other = next("b.example")
        precondition(!CookieHandoff.answer(other, .decline, ledger: ledger, grants: grants))
        precondition(CookieHandoff.consent(for: next("b.example"), ledger: ledger, grants: grants)
            == .ask(offerAlways: false))
        // After one allowed batch of this Mac and site, the sheet offers it; choosing it grants that pair only.
        let second = next()
        precondition(CookieHandoff.consent(for: second, ledger: ledger, grants: grants) == .ask(offerAlways: true))
        precondition(CookieHandoff.answer(second, .allowAlways, ledger: ledger, grants: grants))
        precondition(grants.all().map(\.site) == ["a.example"])
        let third = next()
        precondition(CookieHandoff.consent(for: third, ledger: ledger, grants: grants) == .granted)
        precondition(CookieHandoff.answer(third, .allow, ledger: ledger, grants: grants))
        // A granted pair still gets every check: the same batch again is refused.
        refused(.replayed) {
            try CookieHandoff.open(forge(body(seq: third.seq, batch: third.id), signer: mac, recipient: key.publicKey,
                                         device: device), key: key, device: device, senders: pins, ledger: ledger,
                                   now: now)
        }
        // Another Mac never inherits it.
        precondition(!grants.isAlwaysAllowed(sender: "another-mac", site: "a.example"))
        // Revoked in the handed-off sites list: the next batch asks again.
        grants.revoke(sender: sender, site: "a.example")
        precondition(CookieHandoff.consent(for: next(), ledger: ledger, grants: grants) == .ask(offerAlways: true))
        // Forgetting the Mac drops its pin and every grant; its batches are then refused unread.
        grants.allowAlways(sender: sender, site: "a.example")
        CookiePinning.forgetSender(sender, pins: pins, grants: grants)
        precondition(grants.all().isEmpty)
        refused(.unknownSender) {
            try CookieHandoff.open(forge(body(seq: 99), signer: mac, recipient: key.publicKey, device: device),
                                   key: key, device: device, senders: pins, ledger: ledger, now: now)
        }
    }

    static func main() async {
        let batch = testThePythonSealedBatchOpensFromThePinnedMacAlone()
        testOnlyThePinnedMacSigningForThisPhoneIsAccepted()
        testTheMacSealsOnlyToItsPinnedPhoneKey()
        testAlwaysAllowIsOfferedAfterOneAllowedBatchAndIsRevocable()
        testTheLifetimePolicy()
        testTheLedgerKeepsItsState()
        await testTheBatchLandsInTheStoreAndIsReadBack(batch)
        print("cookie handoff probe passed")
    }
}
