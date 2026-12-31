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

    /// The paired workspace the phone pins the Mac under.
    static let ws = "workspace-a"

    static func defaults() -> UserDefaults { UserDefaults(suiteName: "cookie-handoff-probe-\(UUID().uuidString)")! }

    static func pin(_ mac: Curve25519.Signing.PrivateKey, in pins: CookiePinStore, workspace: String = ws,
                    grants: CookieConsentGrants = grants(), ledger: CookieReplayLedger = CookieMemoryLedger()) throws {
        try CookiePinning.pinMac(workspace: workspace, key: mac.publicKey, name: "Mac", in: pins, grants: grants,
                                 ledger: ledger)
    }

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
        refused(.unknownSender) { try CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins,
                                                          ledger: ledger, now: now) }
        // A recipient pin under the workspace id is not a sender.
        _ = pins.add(CookiePin(id: ws, role: .recipient, key: mac.publicKey.rawRepresentation, name: "x"))
        refused(.unknownSender) { try CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins,
                                                          ledger: ledger, now: now) }
        pins.remove(ws)
        try! CookiePinning.pinMac(workspace: ws, key: mac.publicKey, name: "Fixture Mac", in: pins, grants: grants(),
                                  ledger: ledger)
        // Pinning the same key again is a no-op.
        try! CookiePinning.pinMac(workspace: ws, key: mac.publicKey, name: "Fixture Mac", in: pins, grants: grants(),
                                  ledger: ledger)
        // Pinned for another workspace only: not a sender here.
        refused(.unknownSender) { try CookieHandoff.open(sealed, key: key, device: device, workspace: "workspace-b",
                                                          senders: pins, ledger: ledger, now: now) }

        // The flag is off: refused before anything else.
        refused(.disabled) { try CookieHandoff.receive(sealed, key: key, device: device, workspace: ws, senders: pins,
                                                        ledger: ledger, now: now, enabled: false) }
        let batch = try! CookieHandoff.receive(sealed, key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
                                               now: now, enabled: true)
        precondition(batch.site == "cookie-fixture.example" && batch.senderName == "Fixture Mac")
        precondition(batch.seq == 1 && batch.id == fixture["batch"] as! String)
        precondition(batch.cookies.map(\.name) == ["hz_test", "hz_session"])
        precondition(batch.cookies[0].domain == ".cookie-fixture.example" && !batch.cookies[0].httpOnly)
        precondition(batch.cookies[1].domain == nil && batch.cookies[1].httpOnly && batch.cookies[1].expires == nil)
        // Another device or key cannot open it; a stale or future batch is refused.
        precondition((try? CookieHandoff.open(sealed, key: key, device: "other", workspace: ws, senders: pins, ledger: ledger,
                                              now: now)) == nil)
        precondition((try? CookieHandoff.open(sealed, key: .init(), device: device, workspace: ws, senders: pins, ledger: ledger,
                                              now: now)) == nil)
        for late in [at.addingTimeInterval(24 * 3600 + 1), at.addingTimeInterval(-301)] {
            refused(.stale) { try CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
                                                      now: late) }
        }
        precondition((try? CookieHandoff.open("not base64!", key: key, device: device, workspace: ws, senders: pins,
                                              ledger: ledger, now: now)) == nil)
        let huge = String(repeating: "A", count: CookieHandoff.maxSealed + 1)
        precondition((try? CookieHandoff.open(huge, key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
                                              now: now)) == nil)
        // Consent is one use: once answered (here: declined), the same batch never asks again.
        precondition(!CookieHandoff.answer(batch, .decline, ledger: ledger, grants: grants()))
        refused(.replayed) { try CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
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
        let envelope = CookieHandoffTrust.envelope(
            keyID: CookieHandoffTrust.keyIDBytes(claim ?? signer.publicKey), signature: signature, payload: payload
        )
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
        try! pin(mac, in: pins)
        let now = Date(timeIntervalSince1970: 120)
        func open(_ sealed: String, ledger: CookieReplayLedger = CookieMemoryLedger()) throws -> CookieHandoff.Batch {
            try CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
        }
        precondition((try? open(forge(body(), signer: mac, recipient: key.publicKey, device: device))) != nil)
        // A truncated envelope is refused before anything is parsed.
        refused(.malformed) {
            var sender = try HPKE.Sender(recipientKey: key.publicKey, ciphersuite: CookieHandoff.suite,
                                         info: CookieHandoff.info(device: device))
            return try open((sender.encapsulatedKey + (try sender.seal(Data(repeating: 1, count: 76)))).base64URL)
        }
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
        let counter = CookieSeqCounter(defaults())
        let sender = CookieHandoffSender(signing: mac, pins: macPins, counter: counter,
                                         registrable: { !["co.uk", "github.io"].contains($0) }, enabled: true)
        let now = Date(timeIntervalSince1970: 0.001)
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
        // The Mac checks what the phone cannot: flag, registrable domain, count, HTTPS and belonging.
        func refusedSeal(_ expected: CookieHandoffSender.Refusal, _ sender: CookieHandoffSender = sender,
                         site: String = "a.example", cookies: [[String: Any]] = cookies) {
            do {
                _ = try sender.seal(device: device, site: site, kind: nil, cookies: cookies, now: now)
                preconditionFailure("sealed, expected \(expected)")
            } catch { precondition(error as? CookieHandoffSender.Refusal == expected, "\(error)") }
        }
        var off = sender
        off.enabled = false
        refusedSeal(.disabled, off)
        refusedSeal(.badSite, site: "co.uk", cookies: [cookie("https://x.co.uk/")])
        refusedSeal(.badSite, site: "github.io", cookies: [cookie("https://x.github.io/")])
        refusedSeal(.badSite, site: "example", cookies: [cookie("https://example/")])
        refusedSeal(.badCookies, cookies: [])
        refusedSeal(.badCookies, cookies: Array(repeating: cookie("https://a.example/"), count: 101))
        refusedSeal(.badCookies, cookies: [cookie("http://a.example/")])
        refusedSeal(.foreignCookie, cookies: [cookie("https://a.example/"), cookie("https://b.example/")])
        refusedSeal(.foreignCookie, cookies: [cookie("https://a.example/", domain: ".example")])
        let phonePins = CookieMemoryPins()
        try! pin(mac, in: phonePins)
        let ledger = CookieMemoryLedger()
        for expected in 1...2 {
            let sealed = try! sender.seal(device: device, site: "a.example", kind: "money", cookies: cookies, now: now)
            let batch = try! CookieHandoff.open(sealed, key: phone, device: device, workspace: ws, senders: phonePins, ledger: ledger,
                                                now: now)
            precondition(batch.seq == expected && batch.kind == "money", "seq \(batch.seq)")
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
        let defaults = defaults()
        precondition(CookieLifetimePolicy.current(defaults) == .ownerDefault)
        defaults.set("sessionOnly", forKey: CookieLifetimePolicy.settingKey)
        precondition(CookieLifetimePolicy.current(defaults).mode == .sessionOnly)
        defaults.set("forever", forKey: CookieLifetimePolicy.settingKey)
        precondition(CookieLifetimePolicy.current(defaults) == .ownerDefault)
    }

    static func testTheLedgerKeepsItsState() {
        let defaults = defaults()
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
        let sender = CookieHandoffTrust.keyID(mac.publicKey)
        let ledger = CookieMemoryLedger()
        let grants = grants()
        // Trust on first use: the first enable pins the Mac with no code; the same key again is a no-op.
        try! pin(mac, in: pins, grants: grants, ledger: ledger)
        try! pin(mac, in: pins, grants: grants, ledger: ledger)
        let now = Date(timeIntervalSince1970: 120)
        var seq = 0
        func next(_ site: String = "a.example") -> CookieHandoff.Batch {
            seq += 1
            let sealed = forge(body(site: site, seq: seq, cookies: [cookie("https://\(site)/")]), signer: mac,
                               recipient: key.publicKey, device: device)
            return try! CookieHandoff.open(sealed, key: key, device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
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
                                         device: device), key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
                                   now: now)
        }
        // Another Mac never inherits it.
        precondition(!grants.isAlwaysAllowed(sender: "another-mac", site: "a.example"))
        // Revoked in the handed-off sites list: the next batch asks again.
        grants.revoke(sender: sender, site: "a.example")
        precondition(CookieHandoff.consent(for: next(), ledger: ledger, grants: grants) == .ask(offerAlways: true))
        // Forgetting the Mac drops its pin, every grant and its earlier Allows; its batches are then refused unread.
        grants.allowAlways(sender: sender, site: "a.example")
        CookiePinning.forgetSender(workspace: ws, pins: pins, grants: grants, ledger: ledger)
        precondition(grants.all().isEmpty)
        refused(.unknownSender) {
            try CookieHandoff.open(forge(body(seq: 99), signer: mac, recipient: key.publicKey, device: device),
                                   key: key, device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
        }
        // Pinned again: the first batch asks per batch again, its old order still holds.
        try! pin(mac, in: pins, grants: grants, ledger: ledger)
        precondition(CookieHandoff.consent(for: next(), ledger: ledger, grants: grants) == .ask(offerAlways: false))
        // A restored phone brings grants back but not the pin: a new pin of that key starts without them.
        grants.allowAlways(sender: sender, site: "a.example")
        let restored = CookieMemoryPins()
        try! pin(mac, in: restored, grants: grants, ledger: ledger)
        precondition(grants.all().isEmpty)
    }

    static func testPermissionsOnlyRemoveTheChosenGrantAndReportAFailedForget() {
        let pins = CookieMemoryPins()
        let store = defaults()
        let grants = CookieDefaultsGrants(store)
        let ledger = CookieDefaultsLedger(store)
        let a = Curve25519.Signing.PrivateKey()
        let b = Curve25519.Signing.PrivateKey()
        let first = CookieHandoffTrust.keyID(a.publicKey)
        let other = CookieHandoffTrust.keyID(b.publicKey)
        try! pin(a, in: pins, grants: grants, ledger: ledger)
        try! pin(b, in: pins, workspace: "workspace-b", grants: grants, ledger: ledger)
        try! pin(a, in: pins, workspace: "alias", grants: grants, ledger: ledger)
        for sender in [first, other] {
            for site in ["a.example", "b.example"] { grants.allowAlways(sender: sender, site: site) }
        }
        let menu = CookiePinning.permissions(workspace: ws, pins: pins, grants: grants)
        precondition(menu.map(\.site) == ["a.example", "b.example"])
        precondition(CookiePinning.permissions(workspace: "unknown", pins: pins, grants: grants).isEmpty)
        menu[0].revoke(workspace: "workspace-b", pins: pins, grants: grants)
        precondition(grants.all().count == 4)
        menu[0].revoke(workspace: ws, pins: pins, grants: grants)
        precondition(!CookieDefaultsGrants(store).isAlwaysAllowed(sender: first, site: "a.example"))
        precondition(grants.isAlwaysAllowed(sender: first, site: "b.example"))
        precondition(grants.isAlwaysAllowed(sender: other, site: "a.example"))

        struct RefusingRemoval: CookiePinStore {
            let store: CookieMemoryPins
            func lookup(_ id: String) -> CookiePin? { store.pinned(id) }
            func add(_ pin: CookiePin) -> Bool { false }
            func remove(_ id: String) -> Bool { false }
        }
        ledger.record(sender: first, site: "a.example", seq: 5, batch: "unique", at: .now, allowed: true)
        struct Unavailable: CookiePinStore {
            func lookup(_ id: String) throws -> CookiePin? { throw CookiePinning.Refusal.storeFailed }
            func add(_ pin: CookiePin) -> Bool { false }
            func remove(_ id: String) -> Bool { preconditionFailure("An unreadable record must remain for retry") }
        }
        precondition(!CookiePinning.forgetSender(workspace: ws, pins: Unavailable(), grants: grants, ledger: ledger))
        precondition(CookiePinning.forgetSender(workspace: "missing", pins: pins, grants: grants, ledger: ledger))
        precondition(grants.isAlwaysAllowed(sender: first, site: "b.example"))
        precondition(ledger.hasAllowed(sender: first, site: "a.example"))
        precondition(!CookiePinning.forgetSender(workspace: ws, pins: RefusingRemoval(store: pins),
                                               grants: grants, ledger: ledger))
        precondition(!grants.isAlwaysAllowed(sender: first, site: "b.example"))
        precondition(!ledger.hasAllowed(sender: first, site: "a.example"))
        precondition(!ledger.isNew(sender: first, site: "a.example", seq: 5, batch: "another"))
        precondition(CookiePinning.forgetSender(workspace: ws, pins: pins, grants: grants, ledger: ledger))
        precondition(pins.pinned(ws) == nil && pins.pinned("workspace-b") != nil)
        precondition(pins.pinned("alias") != nil)
        precondition(CookiePinning.permissions(workspace: "alias", pins: pins, grants: grants).isEmpty)
        precondition(grants.all().count == 2 && grants.all().allSatisfy { $0.sender == other })
    }

    static func testASecondMacKeyForAPinnedWorkspaceIsRefusedUntilForget() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        let first = Curve25519.Signing.PrivateKey()
        let second = Curve25519.Signing.PrivateKey()
        let pins = CookieMemoryPins()
        let grants = grants()
        let ledger = CookieMemoryLedger()
        try! pin(first, in: pins, grants: grants, ledger: ledger)
        do {
            try pin(second, in: pins, grants: grants, ledger: ledger)
            preconditionFailure("a second Mac key was pinned for the workspace")
        } catch { precondition(error as? CookiePinning.Refusal == .alreadyPinned) }
        let now = Date(timeIntervalSince1970: 120)
        refused(.unknownSender) {
            try CookieHandoff.open(forge(body(), signer: second, recipient: key.publicKey, device: device), key: key,
                                   device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
        }
        // Another workspace may pin its own Mac; it does not become a sender here.
        try! pin(second, in: pins, workspace: "workspace-b", grants: grants, ledger: ledger)
        refused(.unknownSender) {
            try CookieHandoff.open(forge(body(), signer: second, recipient: key.publicKey, device: device), key: key,
                                   device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
        }
        CookiePinning.forgetSender(workspace: ws, pins: pins, grants: grants, ledger: ledger)
        try! pin(second, in: pins, grants: grants, ledger: ledger)
        precondition((try? CookieHandoff.open(forge(body(), signer: second, recipient: key.publicKey, device: device),
                                              key: key, device: device, workspace: ws, senders: pins, ledger: ledger,
                                              now: now)) != nil)
    }

    static func testAnswerChecksTheOrderAgain() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let mac = Curve25519.Signing.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        let pins = CookieMemoryPins()
        try! pin(mac, in: pins)
        let ledger = CookieMemoryLedger()
        let grants = grants()
        let now = Date(timeIntervalSince1970: 120)
        func open(_ seq: Int) -> CookieHandoff.Batch {
            try! CookieHandoff.open(forge(body(seq: seq), signer: mac, recipient: key.publicKey, device: device),
                                    key: key, device: device, workspace: ws, senders: pins, ledger: ledger, now: now)
        }
        // Both open while neither is answered; allowing 5 then 4 must not write the older cookies last.
        let five = open(5)
        let four = open(4)
        precondition(CookieHandoff.answer(five, .allow, ledger: ledger, grants: grants))
        precondition(!CookieHandoff.answer(four, .allow, ledger: ledger, grants: grants))
        // The same batch answered twice is written once.
        precondition(!CookieHandoff.answer(five, .allow, ledger: ledger, grants: grants))
        // Waiting batches: one per sender and site, the newest.
        var waiting = CookieWaitingBatches()
        let six = open(6)
        let seven = open(7)
        precondition(waiting.offer(seven))
        precondition(!waiting.offer(six))
        precondition(waiting.take(sender: seven.sender, site: seven.site) == seven)
        precondition(waiting.take(sender: seven.sender, site: seven.site) == nil)
    }

    static func testTheMacCounterOnlyGrows() {
        let store = defaults()
        let counter = CookieSeqCounter(store)
        let now = Date(timeIntervalSince1970: 1_000)
        let a = counter.next(device: "d", site: "a.example", now: now)
        let b = counter.next(device: "d", site: "a.example", now: now)
        precondition(a == 1_000_000 && b == 1_000_001)
        // A lost counter (reinstall that kept the key) still starts above what the phone saw, as time moved on.
        store.removeObject(forKey: CookieSeqCounter.key)
        precondition(CookieSeqCounter(store).next(device: "d", site: "a.example", now: now.addingTimeInterval(1)) > b)
    }

    static func testThePinsAreInTheAppsOwnDataProtectionKeychain() {
        // Not the login keychain on macOS, not a group the extensions share: the query names both.
        let query = CookieKeychainPins(accessGroup: "ABCDEFGHIJ.team.heinzel.apple").query("workspace-a")
        precondition(query[kSecUseDataProtectionKeychain as String] as? Bool == true)
        precondition(query[kSecAttrAccessGroup as String] as? String == "ABCDEFGHIJ.team.heinzel.apple")
        precondition(query[kSecAttrSynchronizable as String] as? Bool == false)
    }

    static func main() async {
        let batch = testThePythonSealedBatchOpensFromThePinnedMacAlone()
        testOnlyThePinnedMacSigningForThisPhoneIsAccepted()
        testTheMacSealsOnlyToItsPinnedPhoneKey()
        testAlwaysAllowIsOfferedAfterOneAllowedBatchAndIsRevocable()
        testPermissionsOnlyRemoveTheChosenGrantAndReportAFailedForget()
        testASecondMacKeyForAPinnedWorkspaceIsRefusedUntilForget()
        testAnswerChecksTheOrderAgain()
        testTheMacCounterOnlyGrows()
        testThePinsAreInTheAppsOwnDataProtectionKeychain()
        testTheLifetimePolicy()
        testTheLedgerKeepsItsState()
        await testTheBatchLandsInTheStoreAndIsReadBack(batch)
        print("cookie handoff probe passed")
    }
}
