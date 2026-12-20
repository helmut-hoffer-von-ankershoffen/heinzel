import CryptoKit
import Foundation
#if canImport(WebKit)
import WebKit
#endif

/// Imported cookies of one site, sealed on the Mac for this device alone (bead qb6uo). The same suite and layout as a
/// push (ADR 0176, `PushSeal`), with its own `info`: "heinzel-cookies-v1", a zero byte and the device id. The key is
/// the workspace's push identity in this device's Keychain (`PushKeyStore`), so nothing else can open a batch: not
/// hz, not the bridge, not a log. The app writes what it opened into its own browser's store, never the workspace's.
enum CookieHandoff {
    static let suite = HPKE.Ciphersuite.Curve25519_SHA256_ChachaPoly
    static let encapsulatedKeyLength = 32
    static let maxSealed = 65536
    static let maxCookies = 100
    static let valueLimit = 4096
    /// How long a sealed batch may wait for the device: a day; an older one is not written.
    static let maxAge: TimeInterval = 24 * 3600
    static let maxSkew: TimeInterval = 300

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

    struct Batch: Equatable, Sendable {
        let site: String
        let at: Date
        let cookies: [Cookie]
    }

    enum Refusal: Error, Equatable {
        case malformed, unsupported, stale, notChosen, foreignCookie
    }

    static func info(device: String) -> Data { Data("heinzel-cookies-v1".utf8) + Data([0]) + Data(device.utf8) }

    /// Whether a host is the site or below it; a cookie domain may carry its leading dot.
    static func belongs(_ host: String, to site: String) -> Bool {
        let host = host.hasPrefix(".") ? String(host.dropFirst()) : host
        return host == site || host.hasSuffix("." + site)
    }

    /// The batch, opened with this device's key and checked whole: its age, that the person chose its site on this
    /// device, and that every cookie belongs to that site. One stranger refuses all of it.
    static func open(
        _ sealed: String, key: Curve25519.KeyAgreement.PrivateKey, device: String, chosen: Set<String>, now: Date
    ) throws -> Batch {
        guard sealed.utf8.count <= maxSealed, let data = Data(base64URL: sealed),
              data.count > encapsulatedKeyLength else { throw Refusal.malformed }
        var recipient = try HPKE.Recipient(
            privateKey: key, ciphersuite: suite, info: info(device: device),
            encapsulatedKey: data.prefix(encapsulatedKeyLength)
        )
        let plain = try recipient.open(data.dropFirst(encapsulatedKeyLength))
        guard let object = try JSONSerialization.jsonObject(with: plain) as? [String: Any] else { throw Refusal.malformed }
        guard object["v"] as? Int == 1, object["type"] as? String == "cookies" else { throw Refusal.unsupported }
        guard let seconds = object["at"] as? Double, let site = object["site"] as? String,
              let list = object["cookies"] as? [[String: Any]], (1...maxCookies).contains(list.count)
        else { throw Refusal.malformed }
        let at = Date(timeIntervalSince1970: seconds)
        guard now.timeIntervalSince(at) <= maxAge, at.timeIntervalSince(now) <= maxSkew else { throw Refusal.stale }
        guard chosen.contains(site) else { throw Refusal.notChosen }
        return Batch(site: site, at: at, cookies: try list.map { try cookie($0, site: site) })
    }

    private static func cookie(_ field: [String: Any], site: String) throws -> Cookie {
        guard let text = field["url"] as? String, let url = URL(string: text), url.scheme == "https",
              let host = url.host()?.lowercased(), let name = field["name"] as? String, !name.isEmpty,
              let value = field["value"] as? String, name.utf8.count <= valueLimit, value.utf8.count <= valueLimit,
              let path = field["path"] as? String, path.hasPrefix("/"),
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

    /// The cookie as WebKit stores it; a host-only cookie keeps its host, a domain cookie its dotted domain.
    static func httpCookie(_ cookie: Cookie) -> HTTPCookie? {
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
        if let expires = cookie.expires { properties[.expires] = expires } else { properties[.discard] = "TRUE" }
        return HTTPCookie(properties: properties)
    }

    #if canImport(WebKit)
    /// Writes the batch into the browser's store (`IntegratedBrowser.guestStore()`); the count written.
    @MainActor
    static func write(_ batch: Batch, into store: WKHTTPCookieStore) async -> Int {
        var written = 0
        for cookie in batch.cookies {
            guard let made = httpCookie(cookie) else { continue }
            await store.setCookie(made)
            written += 1
        }
        return written
    }
    #endif
}
