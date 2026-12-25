#if os(macOS)
import CommonCrypto
import Foundation
import Security
import SQLite3

/// Chrome's cookies of the chosen sites, read and decrypted inside this signed app (bead ei58y, ADR 0173).
///
/// hz's Python never asks the Keychain and never sees a value (ADR 0189): it sends
/// `cookies_import {grant, profile, sites}` and keeps only the names this answers. The app asks macOS for "Chrome
/// Safe Storage" itself, so the Keychain's "Always Allow" binds to this app's code signature, not to a Python
/// interpreter any script can run. The key lives only for one import and is wiped after it.
///
/// Only a grant this app's own dialog issued (`ChromeCookieGrants`) opens an import, once, for its profile and its
/// sites: whoever sends the request learns names, counts and nothing else. A site is a registrable domain by the
/// Public Suffix List (`ChromeCookieSites`), and a cookie is written only if Core's ledger can name it (`nameable`),
/// so no cookie comes into the browser that Core's check of the answer would refuse and leave without an undo.
/// The decrypted cookies are in the wire form Core's `WireCookie` and the iPhone hand-off
/// (`CookieHandoffSender.seal`, bead qb6uo) both take (`Cookie.wire`), so the hand-off seals them here, in the same
/// process, and Core carries ciphertext only.
enum ChromeCookieImport {
    static let service = "Chrome Safe Storage"
    static let account = "Chrome"
    static let salt = Data("saltysalt".utf8)
    static let rounds: UInt32 = 1003
    static let keyLength = 16
    static let iv = Data(repeating: 0x20, count: 16)
    /// The cookie database version from which a value starts with the SHA-256 of its host (Chrome 130, 2024).
    /// Older databases are refused: without that hash nothing but "it is text" would tell a wrong key.
    static let hashedFrom = 24
    /// Core's `LedgerEntry` limits: a cookie outside them is not written, because Core could not name it.
    static let pathLimit = 1024
    /// Sites one dialog shows; Core asks in parts of at most this many.
    static let maxSites = 25
    static let valueLimit = 4096
    static let windowsEpoch: Double = 11_644_473_600

    enum Refusal: Error, Equatable {
        case malformed, notGranted, badProfile, badSite, keychainMissing, keychainDenied, keychain(OSStatus)
        case noDatabase, unreadableDatabase, oldDatabase
        /// macOS keeps this app out of Chrome's data until the person allows it.
        case blocked
    }

    struct Request: Equatable, Sendable {
        let grant: String
        let profile: String
        let sites: [String]
    }

    /// One row of Chrome's cookie table; `encrypted` and `value` are never printed or logged.
    struct Row: Sendable {
        let host: String
        let name: String
        let path: String
        let expires: Double?
        let secure: Bool
        let httpOnly: Bool
        let sameSite: Int
        let partitioned: Bool
        let value: String
        let encrypted: Data
    }

    /// One decrypted cookie, every attribute as Chrome stored it. `value` is never printed or logged.
    struct Cookie: Sendable, Equatable {
        /// The host without a leading dot, lower case.
        let host: String
        /// `.example.org` for a domain cookie; nil for a host-only one.
        let domain: String?
        let name: String
        let value: String
        let path: String
        let secure: Bool
        let httpOnly: Bool
        let sameSite: String
        let expires: Double?

        var url: String { "\(secure ? "https" : "http")://\(host)\(path)" }

        /// Core's `wire_cookie`, the hand-off's input.
        var wire: [String: Any] {
            var wire: [String: Any] = [
                "url": url, "name": name, "value": value, "path": path, "secure": secure, "httpOnly": httpOnly,
                "sameSite": sameSite,
            ]
            if let domain { wire["domain"] = domain }
            if let expires { wire["expirationDate"] = expires }
            return wire
        }

        /// The cookie as the built-in browser's store takes it, every attribute as Chrome stored it; nil when
        /// Foundation refuses it or does not keep an attribute (an HttpOnly cookie must never come out readable
        /// by a page's script). A host-only cookie has its host as domain, without a leading dot.
        var httpCookie: HTTPCookie? {
            var properties: [HTTPCookiePropertyKey: Any] = [
                .name: name, .value: value, .path: path, .domain: domain ?? host,
            ]
            if secure { properties[.secure] = "TRUE" }
            if httpOnly { properties[HTTPCookiePropertyKey("HttpOnly")] = "TRUE" }
            let policy = ["no_restriction": "none", "lax": "lax", "strict": "strict"][sameSite]
            if let policy { properties[.sameSitePolicy] = policy }
            if let expires {
                properties[.expires] = Date(timeIntervalSince1970: expires)
            } else {
                properties[.discard] = "TRUE"
            }
            guard let made = HTTPCookie(properties: properties), made.isHTTPOnly == httpOnly, made.isSecure == secure,
                  made.domain == (domain ?? host), made.sameSitePolicy?.rawValue.lowercased() == policy else { return nil }
            return made
        }

        /// Where the cookie is, for Core's ledger: never the value.
        var ledger: [String: Any] { ["url": url, "name": name, "domain": domain ?? host, "path": path] }
    }

    /// Whether a cookie in the browser's store is the one at `host`, `name` and `path` (a leading dot aside).
    static func same(_ stored: HTTPCookie, host: String, name: String, path: String) -> Bool {
        stored.name == name && stored.path == path
            && stored.domain.lowercased().drop(while: { $0 == "." }) == Substring(host)
    }

    /// The decrypted cookies of each chosen site and what was left out per site.
    struct Outcome: Sendable {
        var cookies: [String: [Cookie]]
        var skipped: [String: Int]
    }

    // MARK: the request

    /// The checked `cookies_import` frame: a grant token, a profile Chrome names, 1 to 25 different sites, each a
    /// registrable domain by the Public Suffix List (`co.uk`, `github.io` and `mail.example.org` are refused).
    static func request(_ frame: [String: Any], rules: ChromeCookieSites) throws -> Request {
        guard Set(frame.keys) == ["grant", "profile", "sites"], let grant = frame["grant"] as? String,
              grant.utf8.count == 43, grant.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || "-_".contains($0)) }),
              let profile = frame["profile"] as? String, let sites = frame["sites"] as? [String],
              (1...maxSites).contains(sites.count), Set(sites).count == sites.count
        else { throw Refusal.malformed }
        guard isProfile(profile) else { throw Refusal.badProfile }
        guard sites.allSatisfy({ isSiteName($0) && rules.site(of: $0) == $0 }) else { throw Refusal.badSite }
        return Request(grant: grant, profile: profile, sites: sites)
    }

    static func isProfile(_ name: String) -> Bool {
        if name == "Default" { return true }
        guard name.hasPrefix("Profile "), let number = Int(name.dropFirst(8)), (1...999).contains(number) else {
            return false
        }
        return name == "Profile \(number)"
    }

    /// A name in Core's alphabet for sites and ledger hosts: lower-case letters, digits, dots and hyphens.
    static func isSiteName(_ site: String) -> Bool {
        (1...253).contains(site.utf8.count) && !site.hasPrefix(".") && !site.hasSuffix(".") && !site.contains("..")
            && site.allSatisfy { $0.isASCII && ($0.isLowercase || $0.isNumber || $0 == "-" || $0 == ".") }
    }

    /// The cookie Core's ledger can name, or nil: the host in the ledger's alphabet and inside `site`, a path that
    /// starts with `/`, name, value and path within Core's limits. Anything else is skipped before it is written.
    static func nameable(_ row: Row, value: String, site: String, rules: ChromeCookieSites) -> Cookie? {
        let host = row.host.lowercased()
        let bare = String(host.drop { $0 == "." })
        guard isSiteName(bare), rules.site(of: bare) == site, row.path.hasPrefix("/"),
              row.path.utf8.count <= pathLimit, row.name.utf8.count <= valueLimit, value.utf8.count <= valueLimit,
              !(row.name + row.path).unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7f })
        else { return nil }
        return Cookie(
            host: bare, domain: host.hasPrefix(".") ? "." + bare : nil, name: row.name, value: value, path: row.path,
            secure: row.secure, httpOnly: row.httpOnly,
            sameSite: [-1: "unspecified", 0: "no_restriction", 1: "lax", 2: "strict"][row.sameSite] ?? "unspecified",
            expires: row.expires
        )
    }

    // MARK: the Keychain and the cipher

    /// Chrome's Safe Storage password from the login Keychain; macOS asks the person first, naming this app.
    static func keychainPassword(service: String = service, account: String = account) throws -> Data {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
            kSecAttrAccount as String: account, kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        switch status {
        case errSecSuccess:
            guard let data = item as? Data else { throw Refusal.keychain(status) }
            return data
        case errSecItemNotFound: throw Refusal.keychainMissing
        case errSecUserCanceled, errSecAuthFailed, errSecInteractionNotAllowed, -60005: throw Refusal.keychainDenied
        default: throw Refusal.keychain(status)
        }
    }

    /// The 16-byte cookie key: PBKDF2-HMAC-SHA1 of the password, salt `saltysalt`, 1003 rounds. An empty password
    /// (no item Chrome wrote) is a refusal, never a crash.
    static func deriveKey(_ password: Data) throws -> Data {
        guard !password.isEmpty else { throw Refusal.keychain(errSecParam) }
        var key = Data(count: keyLength)
        let status = key.withUnsafeMutableBytes { out in
            password.withUnsafeBytes { secret in
                salt.withUnsafeBytes { saltBytes in
                    CCKeyDerivationPBKDF(
                        CCPBKDFAlgorithm(kCCPBKDF2), secret.baseAddress?.assumingMemoryBound(to: CChar.self),
                        password.count, saltBytes.baseAddress?.assumingMemoryBound(to: UInt8.self), salt.count,
                        CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA1), rounds,
                        out.baseAddress?.assumingMemoryBound(to: UInt8.self), keyLength
                    )
                }
            }
        }
        guard status == kCCSuccess else { throw Refusal.keychain(errSecParam) }
        return key
    }

    /// The plain value of one cookie, or nil when it is not Chrome's macOS format, does not decrypt, does not start
    /// with the SHA-256 of its host (a wrong key, or a value moved from another host) or is no text.
    static func decrypt(_ encrypted: Data, key: Data, host: String) -> String? {
        let prefix = encrypted.prefix(3)
        guard prefix == Data("v10".utf8) || prefix == Data("v11".utf8) else { return nil }
        let body = encrypted.dropFirst(3)
        guard !body.isEmpty, body.count % kCCBlockSizeAES128 == 0, key.count == keyLength else { return nil }
        var out = Data(count: body.count + kCCBlockSizeAES128)
        var moved = 0
        let status = out.withUnsafeMutableBytes { outBytes in
            body.withUnsafeBytes { inBytes in
                key.withUnsafeBytes { keyBytes in
                    iv.withUnsafeBytes { ivBytes in
                        CCCrypt(
                            CCOperation(kCCDecrypt), CCAlgorithm(kCCAlgorithmAES), CCOptions(kCCOptionPKCS7Padding),
                            keyBytes.baseAddress, keyLength, ivBytes.baseAddress, inBytes.baseAddress, body.count,
                            outBytes.baseAddress, outBytes.count, &moved
                        )
                    }
                }
            }
        }
        // The slices end with this closure, so the buffer is zeroed in place, not a copy of it.
        let text = { () -> String? in
            guard status == kCCSuccess, moved >= 32, moved <= out.count,
                  out.prefix(32) == sha256(Data(host.utf8)) else { return nil }
            return String(data: out[32..<moved], encoding: .utf8)
        }()
        wipe(&out)
        return text
    }

    static func sha256(_ data: Data) -> Data {
        var digest = Data(count: Int(CC_SHA256_DIGEST_LENGTH))
        digest.withUnsafeMutableBytes { out in
            data.withUnsafeBytes { _ = CC_SHA256($0.baseAddress, CC_LONG(data.count), out.baseAddress?.assumingMemoryBound(to: UInt8.self)) }
        }
        return digest
    }

    static func wipe(_ data: inout Data) {
        data.resetBytes(in: 0..<data.count)
    }

    // MARK: Chrome's database

    /// What is at `url`, a link not followed; nil for nothing. A look that macOS does not allow is a refusal of its own,
    /// never taken for a missing file.
    static func entry(at url: URL) throws -> stat? {
        var found = stat()
        guard lstat(url.path, &found) != 0 else { return found }
        switch errno {
        case ENOENT, ENOTDIR: return nil
        case EPERM, EACCES: throw Refusal.blocked
        default: throw Refusal.unreadableDatabase
        }
    }

    /// Why a read of Chrome's data failed: macOS did not allow it, or anything else.
    static func refusal(_ error: Error) -> Refusal {
        if let known = error as? Refusal { return known }
        var next: NSError? = error as NSError
        while let error = next {
            if error.domain == NSPOSIXErrorDomain, [EPERM, EACCES].contains(Int32(error.code)) { return .blocked }
            if error.domain == NSCocoaErrorDomain,
               [NSFileReadNoPermissionError, NSFileWriteNoPermissionError].contains(error.code) { return .blocked }
            next = error.userInfo[NSUnderlyingErrorKey] as? NSError
        }
        return .unreadableDatabase
    }

    /// Whose each cookie of the profile is and until when, for the list of sites: no name and no value is read.
    static func hosts(profile folder: URL) throws -> [(host: String, expires: Double?, partitioned: Bool)] {
        do {
            return try withCopy(of: folder) { database in
                let columns = "host_key, expires_utc, has_expires, is_persistent, top_frame_site_key"
                return try query(database, "SELECT \(columns) FROM cookies").compactMap { item in
                    guard let host = item[0].text else { return nil }
                    let expires = expiry(item[1], has: item[2], persistent: item[3])
                    return (host, expires, !(item[4].text ?? "").isEmpty)
                }
            }
        } catch { throw refusal(error) }
    }

    /// Unix seconds; nil for a cookie that ends with the browser session.
    private static func expiry(_ raw: Cell, has: Cell, persistent: Cell) -> Double? {
        guard (has.integer ?? 0) != 0, (persistent.integer ?? 0) != 0, let raw = raw.integer, raw > 0 else { return nil }
        return Double(raw) / 1_000_000 - windowsEpoch
    }

    /// The profile's cookie database, copied with its journal into a folder only the person can enter, read
    /// read-only there and deleted afterwards: a running Chrome is neither locked nor changed. Only rows of `sites`.
    static func read(
        profile folder: URL, sites: [String], rules: ChromeCookieSites
    ) throws -> (version: Int, rows: [(site: String, row: Row)]) {
        do {
            return try withCopy(of: folder) { try rows(in: $0, sites: sites, rules: rules) }
        } catch { throw refusal(error) }
    }

    /// Do `work` on a private copy of the profile's cookie database, which is gone afterwards.
    private static func withCopy<Found>(of folder: URL, _ work: (OpaquePointer?) throws -> Found) throws -> Found {
        let manager = FileManager.default
        guard let source = try [folder.appending(path: "Network/Cookies"), folder.appending(path: "Cookies")].first(where: {
            // Neither the file nor the folder it is in may be a link to somewhere else.
            try entry(at: $0.deletingLastPathComponent()).map { $0.st_mode & S_IFMT } == S_IFDIR
                && entry(at: $0).map { $0.st_mode & S_IFMT } == S_IFREG
        }) else { throw Refusal.noDatabase }
        let directory = manager.temporaryDirectory.appending(path: "chrome-cookies-\(UUID().uuidString)")
        try manager.createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? manager.removeItem(at: directory) }
        let copy = directory.appending(path: "Cookies")
        try manager.copyItem(at: source, to: copy)
        for suffix in ["-wal", "-journal"] {
            let journal = URL(filePath: source.path + suffix)
            if manager.fileExists(atPath: journal.path) {
                try manager.copyItem(at: journal, to: URL(filePath: copy.path + suffix))
            }
        }
        var database: OpaquePointer?
        guard sqlite3_open_v2(copy.path, &database, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else {
            sqlite3_close(database)
            throw Refusal.unreadableDatabase
        }
        defer { sqlite3_close(database) }
        return try work(database)
    }

    private static func rows(
        in database: OpaquePointer?, sites: [String], rules: ChromeCookieSites
    ) throws -> (version: Int, rows: [(site: String, row: Row)]) {
        let version = Int(try query(database, "SELECT value FROM meta WHERE key = 'version'").first?[0].text ?? "0") ?? 0
        let columns = "host_key, name, path, expires_utc, is_secure, is_httponly, samesite, has_expires, is_persistent, "
            + "top_frame_site_key, value, encrypted_value"
        let chosen = Set(sites)
        let rows = try query(database, "SELECT \(columns) FROM cookies").compactMap { item -> (site: String, row: Row)? in
            guard let host = item[0].text, let site = rules.site(of: host), chosen.contains(site) else { return nil }
            return (site, Row(
                host: host, name: item[1].text ?? "", path: item[2].text.flatMap { $0.isEmpty ? nil : $0 } ?? "/",
                expires: expiry(item[3], has: item[7], persistent: item[8]),
                secure: (item[4].integer ?? 0) != 0, httpOnly: (item[5].integer ?? 0) != 0,
                sameSite: Int(item[6].integer ?? -1), partitioned: !(item[9].text ?? "").isEmpty,
                value: item[10].text ?? "", encrypted: item[11].blob ?? Data()
            ))
        }
        return (version, rows)
    }

    private enum Cell {
        case integer(Int64), text(String), blob(Data), null
        var integer: Int64? { if case let .integer(value) = self { value } else { nil } }
        var text: String? { if case let .text(value) = self { value } else { nil } }
        var blob: Data? { if case let .blob(value) = self { value } else { nil } }
    }

    private static func query(_ database: OpaquePointer?, _ sql: String) throws -> [[Cell]] {
        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK else {
            throw Refusal.unreadableDatabase
        }
        defer { sqlite3_finalize(statement) }
        var rows: [[Cell]] = []
        while true {
            let step = sqlite3_step(statement)
            if step == SQLITE_DONE { return rows }
            guard step == SQLITE_ROW else { throw Refusal.unreadableDatabase }
            rows.append((0..<sqlite3_column_count(statement)).map { index in
                switch sqlite3_column_type(statement, index) {
                case SQLITE_INTEGER: return .integer(sqlite3_column_int64(statement, index))
                case SQLITE_TEXT: return .text(String(cString: sqlite3_column_text(statement, index)))
                case SQLITE_BLOB:
                    let count = Int(sqlite3_column_bytes(statement, index))
                    guard count > 0, let bytes = sqlite3_column_blob(statement, index) else { return .blob(Data()) }
                    return .blob(Data(bytes: bytes, count: count))
                default: return .null
                }
            })
        }
    }

    // MARK: the import

    /// The value of a row. Chrome on a Mac encrypts every value together with its host, so a plain one is not Chrome's:
    /// nothing says for which host it is, and it is skipped.
    private static func opened(_ row: Row, key: Data) -> String? {
        row.encrypted.isEmpty ? (row.value.isEmpty ? "" : nil) : decrypt(row.encrypted, key: key, host: row.host)
    }

    /// Ask the Keychain once and decrypt the sites' usable cookies. The derived key and this function's copy of the
    /// password are zeroed afterwards (best effort: Foundation may hold other copies until it frees them); the
    /// values live on in the returned cookies until the caller drops them.
    static func decrypt(
        profile folder: URL, sites: [String], rules: ChromeCookieSites, password: () throws -> Data, now: Date
    ) throws -> Outcome {
        let (version, rows) = try read(profile: folder, sites: sites, rules: rules)
        guard version >= hashedFrom else { throw Refusal.oldDatabase }
        var secret = try password()
        defer { wipe(&secret) }
        var key = try deriveKey(secret)
        defer { wipe(&key) }
        var outcome = Outcome(cookies: [:], skipped: [:])
        for (site, row) in rows {
            let usable = !row.partitioned && (row.expires.map { $0 > now.timeIntervalSince1970 } ?? true)
            let value = usable ? opened(row, key: key) : nil
            guard let value, let cookie = nameable(row, value: value, site: site, rules: rules) else {
                outcome.skipped[site, default: 0] += 1
                continue
            }
            outcome.cookies[site, default: []].append(cookie)
        }
        return outcome
    }

    /// The answer to Core: counts and the ledger (url, name, domain, path) of the cookies the browser took; never a
    /// value. `refused` names the cookies the browser did not take, by site and index; an index no cookie has is
    /// ignored.
    static func answer(sites: [String], outcome: Outcome, refused: [String: Set<Int>] = [:]) -> [String: Any] {
        var counts: [[String: Any]] = []
        var ledger: [[String: Any]] = []
        for site in sites {
            let cookies = outcome.cookies[site] ?? []
            let failed = (refused[site] ?? []).intersection(cookies.indices)
            for (index, cookie) in cookies.enumerated() where !failed.contains(index) { ledger.append(cookie.ledger) }
            counts.append([
                "site": site, "imported": cookies.count - failed.count,
                "skipped": (outcome.skipped[site] ?? 0) + failed.count,
            ])
        }
        return ["sites": counts, "ledger": ledger]
    }

    /// Everything of a `cookies_import` before the browser: the frame's shape, the grant this app's dialog issued
    /// (taken, so it opens nothing again), the profile Chrome lists, and only then the Keychain and the decrypt.
    static func prepare(
        _ frame: [String: Any], grants: ChromeCookieGrants, rules: ChromeCookieSites, chrome: URL,
        password: () throws -> Data, now: Date
    ) throws -> (request: Request, outcome: Outcome) {
        let request = try request(frame, rules: rules)
        guard grants.take(request.grant, profile: request.profile, sites: request.sites, now: now) else {
            throw Refusal.notGranted
        }
        let folder = chrome.appending(path: request.profile)
        guard try entry(at: folder).map({ $0.st_mode & S_IFMT }) == S_IFDIR else { throw Refusal.badProfile }
        let outcome = try decrypt(profile: folder, sites: request.sites, rules: rules, password: password, now: now)
        return (request, outcome)
    }

    /// The whole `cookies_import`: `prepare`, the write (`write` puts one site's cookies into the browser and names
    /// the indexes it refused), then names only.
    static func handle(
        _ frame: [String: Any], grants: ChromeCookieGrants, rules: ChromeCookieSites, chrome: URL,
        password: () throws -> Data, now: Date, write: (_ site: String, _ cookies: [Cookie]) -> Set<Int>
    ) throws -> [String: Any] {
        let (request, outcome) = try prepare(
            frame, grants: grants, rules: rules, chrome: chrome, password: password, now: now
        )
        var refused: [String: Set<Int>] = [:]
        for site in request.sites {
            if let cookies = outcome.cookies[site], !cookies.isEmpty { refused[site] = write(site, cookies) }
        }
        return answer(sites: request.sites, outcome: outcome, refused: refused)
    }
}

/// The one grant this app's own consent dialog issued: its purpose, the Chrome profile and the sites the dialog
/// showed, five minutes at most.
///
/// A request names a grant; only the live one this app made itself, for the same purpose, the same profile and sites
/// the dialog listed, opens anything. An import grant opens one import: `take` ends it the moment its token is named,
/// whether or not the rest matched, so a token cannot be replayed, tried against another profile or kept for a second
/// Keychain read. A removal grant covers the batches of one removal and ends with `end`. Every access is under a lock.
final class ChromeCookieGrants: @unchecked Sendable {
    enum Purpose: String, Sendable { case `import`, remove }

    struct Grant {
        let token: String
        let purpose: Purpose
        let profile: String?
        let sites: Set<String>
        let until: Date
    }

    static let lifetime: TimeInterval = 300
    private let lock = NSLock()
    private var grant: Grant?

    /// A new grant after the person's click in the dialog; it replaces any earlier one.
    func issue(purpose: Purpose, profile: String?, sites: [String], now: Date) -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        let token = Data(bytes).base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        let made = Grant(token: token, purpose: purpose, profile: profile, sites: Set(sites),
                         until: now.addingTimeInterval(Self.lifetime))
        lock.withLock { grant = made }
        return token
    }

    /// End any grant: a new question in the dialog starts from none.
    func clear() {
        lock.withLock { grant = nil }
    }

    private static func same(_ expected: String, _ given: String) -> Bool {
        let left = Array(expected.utf8), right = Array(given.utf8)
        guard left.count == right.count else { return false }
        return zip(left, right).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0  // constant time
    }

    /// The live grant `token` names, or nil; a grant past its time is forgotten. Call under the lock.
    private func live(_ token: String, now: Date) -> Grant? {
        if let current = grant, current.until <= now { grant = nil }
        guard let current = grant, Self.same(current.token, token) else { return nil }
        return current
    }

    /// Whether `token` is the live import grant for exactly this profile and only sites the dialog showed. The grant
    /// is gone afterwards either way: one grant, one import.
    func take(_ token: String, profile: String, sites: [String], now: Date) -> Bool {
        lock.withLock {
            guard let current = live(token, now: now) else { return false }
            grant = nil
            return current.purpose == .import && current.profile == profile && !sites.isEmpty
                && Set(sites).isSubset(of: current.sites)
        }
    }

    /// Whether `token` is the live removal grant and every site is one the dialog showed; it stays for the next
    /// batch of the same removal, until `end` or its time.
    func covers(_ token: String, removing sites: Set<String>, now: Date) -> Bool {
        lock.withLock {
            guard let current = live(token, now: now) else { return false }
            return current.purpose == .remove && !sites.isEmpty && sites.isSubset(of: current.sites)
        }
    }

    func end(_ token: String) {
        lock.withLock { if let current = grant, Self.same(current.token, token) { grant = nil } }
    }
}
#endif
