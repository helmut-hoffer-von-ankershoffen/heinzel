import CryptoKit
import Foundation
#if canImport(WebKit)
import WebKit
#endif

/// Imported cookies of one site, sealed on the Mac for this device alone and signed by the Mac app (bead qb6uo). The
/// same HPKE suite and layout as a push (ADR 0176, `PushSeal`), with its own `info`: "heinzel-cookies-v1", a zero byte
/// and the device id. Inside the seal, in a fixed layout: the signer's key id, an Ed25519 signature bound to this
/// device and its key (`CookieHandoffTrust.signed`), and the exact payload bytes. The phone verifies the signature
/// against the Mac key it pinned itself for the workspace (`CookiePinning`), never a key Core names, then the order
/// (`seq`, batch id) and the age;
/// only a batch that passes all of it may ask the person. Allow approves that one batch, once; after one allowed batch
/// of a sender and site the person may choose "always allow" for that pair (owner 2026-12-20, `CookieConsentGrants`).
///
/// Dark: the whole hand-off is behind the flag `cookie_handoff` (`enabled`), off in Release until the Mac side reads
/// Chrome's cookies in the signed Swift app (bead ei58y). A flag in Core is not the gate: nothing opens without a
/// pinned sender, whatever Core says.
enum CookieHandoff {
    static let suite = HPKE.Ciphersuite.Curve25519_SHA256_ChachaPoly
    static let encapsulatedKeyLength = 32
    static let maxSealed = 65536
    static let maxCookies = 100
    static let valueLimit = 4096
    static let pathLimit = 1024
    static let version = 2
    /// How long a sealed batch may wait for the device: a day; an older one is not written.
    static let maxAge: TimeInterval = 24 * 3600
    static let maxSkew: TimeInterval = 300

    /// The flag's name, as Core registers it (`heinzel.spec._feature_flags.FEATURES`).
    static let flag = "cookie_handoff"
    /// The Release switch of the hand-off on this device: off until bead ei58y's Swift Keychain move ships. Debug
    /// builds read `HeinzelFeatureCookieHandoff` from the launch arguments instead, for the demo and the Simulator.
    static let enabledInRelease = false

    static var enabled: Bool {
        #if DEBUG
        UserDefaults.standard.bool(forKey: "HeinzelFeatureCookieHandoff")
        #else
        enabledInRelease
        #endif
    }

    struct Cookie: Equatable, Sendable {
        let url: URL
        let name: String
        let value: String
        let path: String
        let domain: String?
        let secure: Bool
        let httpOnly: Bool
        let sameSite: String
        let expires: Date?
    }

    /// One verified batch: who signed it (the pin's id and name), which batch of that sender, and the cookies.
    struct Batch: Equatable, Sendable {
        let site: String
        let kind: String?
        let at: Date
        let id: String
        let seq: Int
        let sender: String
        let senderName: String
        let cookies: [Cookie]
    }

    enum Refusal: Error, Equatable {
        case disabled, malformed, unsupported, unknownSender, badSignature, stale, replayed, badSite, foreignCookie
    }

    static func info(device: String) -> Data { Data("heinzel-cookies-v1".utf8) + Data([0]) + Data(device.utf8) }

    /// Whether a host is the site or below it; a cookie domain may carry its leading dot.
    static func belongs(_ host: String, to site: String) -> Bool {
        let host = host.hasPrefix(".") ? String(host.dropFirst()) : host
        return host == site || host.hasSuffix("." + site)
    }

    /// The batch, opened with this device's key and checked whole, in this order: the signature against the Mac key
    /// pinned for this workspace (nothing is parsed before it), the payload, the age, that it is newer than every batch
    /// of that sender and site, the site and every cookie. Nothing is recorded: `answer` records it.
    static func open(
        _ sealed: String, key: Curve25519.KeyAgreement.PrivateKey, device: String, workspace: String,
        senders: CookiePinStore, ledger: CookieReplayLedger, now: Date
    ) throws -> Batch {
        guard sealed.utf8.count <= maxSealed, let data = Data(base64URL: sealed),
              data.count > encapsulatedKeyLength else { throw Refusal.malformed }
        var recipient = try HPKE.Recipient(
            privateKey: key, ciphersuite: suite, info: info(device: device),
            encapsulatedKey: data.prefix(encapsulatedKeyLength)
        )
        let plain = Data(try recipient.open(data.dropFirst(encapsulatedKeyLength)))
        let head = CookieHandoffTrust.keyIDLength + CookieHandoffTrust.signatureLength
        guard plain.count > head else { throw Refusal.malformed }
        let named = plain.prefix(CookieHandoffTrust.keyIDLength)
        let signature = plain.dropFirst(CookieHandoffTrust.keyIDLength).prefix(CookieHandoffTrust.signatureLength)
        let payload = Data(plain.dropFirst(head))
        guard let pin = senders.pinned(workspace), let signer = pin.signingKey,
              CookieHandoffTrust.keyIDBytes(signer) == named else { throw Refusal.unknownSender }
        let keyID = CookieHandoffTrust.keyID(signer)
        let bound = CookieHandoffTrust.signed(payload: payload, device: device, recipient: key.publicKey)
        guard signer.isValidSignature(signature, for: bound) else { throw Refusal.badSignature }

        guard let object = try JSONSerialization.jsonObject(with: payload) as? [String: Any] else {
            throw Refusal.malformed
        }
        guard object["v"] as? Int == version, object["type"] as? String == "cookies" else { throw Refusal.unsupported }
        guard let seconds = object["at"] as? Double, let site = object["site"] as? String,
              let batchID = object["batch"] as? String, Data(base64URL: batchID)?.count == 16,
              let seq = object["seq"] as? Int, seq >= 1,
              let list = object["cookies"] as? [[String: Any]], (1...maxCookies).contains(list.count)
        else { throw Refusal.malformed }
        let kind = object["kind"] as? String
        let at = Date(timeIntervalSince1970: seconds)
        guard now.timeIntervalSince(at) <= maxAge, at.timeIntervalSince(now) <= maxSkew else { throw Refusal.stale }
        guard ledger.isNew(sender: keyID, site: site, seq: seq, batch: batchID) else { throw Refusal.replayed }
        guard isSiteName(site) else { throw Refusal.badSite }
        return Batch(
            site: site, kind: kind, at: at, id: batchID, seq: seq, sender: keyID, senderName: pin.name,
            cookies: try list.map { try cookie($0, site: site) }
        )
    }

    /// The app's one way in: refused whole while the flag is off, then `open`. Only its result may raise the consent
    /// sheet (`consent`); `answer` records the outcome for that one batch.
    static func receive(
        _ sealed: String, key: Curve25519.KeyAgreement.PrivateKey, device: String, workspace: String,
        senders: CookiePinStore, ledger: CookieReplayLedger, now: Date, enabled: Bool = CookieHandoff.enabled
    ) throws -> Batch {
        guard enabled else { throw Refusal.disabled }
        return try open(sealed, key: key, device: device, workspace: workspace, senders: senders, ledger: ledger,
                        now: now)
    }

    /// What the phone does with a verified batch: write it (a standing grant covers it) or ask, offering "always
    /// allow" only once the person allowed a batch of this sender and site before.
    enum Consent: Equatable, Sendable {
        case granted
        case ask(offerAlways: Bool)
    }

    static func consent(for batch: Batch, ledger: CookieReplayLedger, grants: CookieConsentGrants) -> Consent {
        if grants.isAlwaysAllowed(sender: batch.sender, site: batch.site) { return .granted }
        return .ask(offerAlways: ledger.hasAllowed(sender: batch.sender, site: batch.site))
    }

    enum Answer: Equatable, Sendable { case allow, allowAlways, decline }

    /// Records the person's answer (or the standing grant) for this one batch; true when it may be written. The order
    /// is checked again first: a batch answered before, or older than one answered since it opened, is never written.
    /// "Always allow" counts only where it was offered; before that it is one Allow.
    static func answer(
        _ batch: Batch, _ answer: Answer, ledger: CookieReplayLedger, grants: CookieConsentGrants
    ) -> Bool {
        guard ledger.isNew(batch) else { return false }
        let consent = consent(for: batch, ledger: ledger, grants: grants)
        let allowed = answer != .decline
        if answer == .allowAlways, consent == .ask(offerAlways: true) {
            grants.allowAlways(sender: batch.sender, site: batch.site)
        }
        ledger.record(batch, allowed: allowed)
        return allowed
    }

    /// A lower-case DNS name of two labels or more. The phone has no suffix list; the Mac app's sender also requires
    /// exactly one registrable domain (`CookieHandoffSender.registrable`).
    static func isSiteName(_ site: String) -> Bool {
        let labels = site.split(separator: ".", omittingEmptySubsequences: false)
        return site.count <= 253 && labels.count >= 2 && labels.allSatisfy { label in
            !label.isEmpty && label.allSatisfy { $0.isASCII && ($0.isLowercase || $0.isNumber || $0 == "-") }
        }
    }

    private static func cookie(_ field: [String: Any], site: String) throws -> Cookie {
        guard let text = field["url"] as? String, let url = URL(string: text), url.scheme == "https",
              let host = url.host()?.lowercased(), let name = field["name"] as? String, !name.isEmpty,
              let value = field["value"] as? String, name.utf8.count <= valueLimit, value.utf8.count <= valueLimit,
              let path = field["path"] as? String, path.hasPrefix("/"), path.utf8.count <= pathLimit,
              let secure = field["secure"] as? Bool, let httpOnly = field["httpOnly"] as? Bool,
              let sameSite = field["sameSite"] as? String,
              ["unspecified", "no_restriction", "lax", "strict"].contains(sameSite)
        else { throw Refusal.malformed }
        let domain = field["domain"] as? String
        guard belongs(host, to: site), domain.map({ belongs($0, to: site) }) ?? true else { throw Refusal.foreignCookie }
        let expires = (field["expirationDate"] as? Double).map(Date.init(timeIntervalSince1970:))
        return Cookie(url: url, name: name, value: value, path: path, domain: domain, secure: secure,
                      httpOnly: httpOnly, sameSite: sameSite, expires: expires)
    }

    /// The cookie as WebKit stores it, its expiry as the lifetime policy allows; a host-only cookie keeps its host,
    /// a domain cookie its dotted domain.
    static func httpCookie(_ cookie: Cookie, expires: Date?) -> HTTPCookie? {
        var properties: [HTTPCookiePropertyKey: Any] = [
            .name: cookie.name, .value: cookie.value, .path: cookie.path,
            .domain: cookie.domain ?? cookie.url.host()!.lowercased(), .originURL: cookie.url,
        ]
        if cookie.secure { properties[.secure] = "TRUE" }
        if cookie.httpOnly { properties[HTTPCookiePropertyKey("HttpOnly")] = "TRUE" }
        switch cookie.sameSite {
        case "lax": properties[.sameSitePolicy] = HTTPCookieStringPolicy.sameSiteLax.rawValue
        case "strict": properties[.sameSitePolicy] = HTTPCookieStringPolicy.sameSiteStrict.rawValue
        default: break
        }
        if let expires { properties[.expires] = expires } else { properties[.discard] = "TRUE" }
        return HTTPCookie(properties: properties)
    }

    /// A cookie as the ledger names it: name, domain and path, so Remove never takes a same-named cookie of another
    /// domain or path that the person got by signing in on the phone.
    struct Key: Hashable, Sendable {
        let name: String
        let domain: String
        let path: String

        init(name: String, domain: String, path: String) {
            self.name = name
            self.domain = domain
            self.path = path
        }

        init(_ cookie: HTTPCookie) { self.init(name: cookie.name, domain: cookie.domain, path: cookie.path) }
    }

    #if canImport(WebKit)
    /// Writes the batch into the browser's one store (`IntegratedBrowser.guestStore()`), with a web view of that
    /// store alive for the write (WebKit keeps a cookie only then), and reads it back: the keys of the cookies that
    /// really are in the store with the value sent. A cookie WebKit refused is not among them.
    @MainActor
    static func write(
        _ batch: Batch, into store: WKWebsiteDataStore, policy: CookieLifetimePolicy, now: Date
    ) async -> Set<Key> {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = store
        let holder = WKWebView(frame: .zero, configuration: configuration)
        let gate = CookieHandoffNavigationGate(allowing: nil)
        holder.navigationDelegate = gate
        var sent: [Key: String] = [:]
        for cookie in batch.cookies {
            let expires = policy.expiry(of: cookie.expires, kind: batch.kind, now: now)
            guard let made = httpCookie(cookie, expires: expires) else { continue }
            await store.httpCookieStore.setCookie(made)
            sent[Key(made)] = made.value
        }
        let stored = await store.httpCookieStore.allCookies()
        withExtendedLifetime((holder, gate)) {}
        return Set(stored.filter { sent[Key($0)] == $0.value }.map(Key.init))
    }
    #endif
}

#if canImport(WebKit)
/// Keeps a web view that exists for the cookie hand-off on the one page it was given: the holder view loads nothing
/// (`allowing: nil`), the fixture page loads its own HTML once. Every other navigation is cancelled, so a script or a
/// link cannot take the view (and the cookies in its store) to another site.
final class CookieHandoffNavigationGate: NSObject, WKNavigationDelegate {
    private let allowedURL: URL?
    private var allowedOnce: Bool

    init(allowing url: URL?) {
        allowedURL = url
        allowedOnce = url != nil
    }

    func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard allowedOnce, action.targetFrame?.isMainFrame == true, action.request.url == allowedURL else {
            return .cancel
        }
        allowedOnce = false
        return .allow
    }
}
#endif

/// How long a handed-off cookie may live on the phone (bead qb6uo, Q3). Applied on the phone, never taken from the
/// batch; a session cookie stays session-only in every mode. The default keeps the source expiry (owner 2026-12-20);
/// `capped` (30 days, session-only for money and email sites) and `sessionOnly` stay as settings. Shortening a cookie
/// here does not end the session at the site.
struct CookieLifetimePolicy: Equatable, Sendable {
    enum Mode: String, Sendable { case capped, original, sessionOnly }

    /// The default, in one line (owner 2026-12-20: keep the source expiry; WebKit itself caps at about 400 days).
    static let ownerDefault = CookieLifetimePolicy(mode: .original)
    /// The setting a person may choose; unset or unknown means `ownerDefault`.
    static let settingKey = "HeinzelCookieHandoffLifetime"
    static let cap: TimeInterval = 30 * 24 * 3600
    /// Session-only for these kinds (`ConsentSite.kind`, Core's `category_of`).
    static let strictKinds: Set<String> = ["money", "email"]

    let mode: Mode

    static func current(_ defaults: UserDefaults = .standard) -> CookieLifetimePolicy {
        defaults.string(forKey: settingKey).flatMap(Mode.init(rawValue:)).map(CookieLifetimePolicy.init) ?? ownerDefault
    }

    /// The expiry to store; nil is a session cookie.
    func expiry(of original: Date?, kind: String?, now: Date) -> Date? {
        guard let original else { return nil }
        switch mode {
        case .original: return original
        case .sessionOnly: return nil
        case .capped:
            if let kind, Self.strictKinds.contains(kind) { return nil }
            return min(original, now.addingTimeInterval(Self.cap))
        }
    }
}
