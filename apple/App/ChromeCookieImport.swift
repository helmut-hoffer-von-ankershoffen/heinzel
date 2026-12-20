#if os(macOS)
import CommonCrypto
import Foundation
import Security
import SQLite3

/// Chrome's cookies of the chosen sites, read and decrypted inside this signed app (bead ei58y, ADR 0173).
///
/// hz's Python never asks the Keychain and never sees a value when the flag `app_cookie_import` is on: it sends
/// `cookies_import {grant, profile, sites}` and keeps only the names this answers. The app asks macOS for "Chrome
/// Safe Storage" itself, so the Keychain's "Always Allow" binds to this app's code signature, not to a Python
/// interpreter any script can run. The key lives only for one import and is wiped after it.
///
/// Only a grant this app's own dialog issued (`ChromeCookieGrants`) opens an import, and only for its sites: whoever
/// sends the request learns names, counts and nothing else. The decrypted cookies are in the wire form Core's
/// `WireCookie` and the iPhone hand-off (`CookieHandoffSender.seal`, bead qb6uo) both take, so the hand-off seals
/// them here, in the same process, and Core carries ciphertext only.
enum ChromeCookieImport {
    static let service = "Chrome Safe Storage"
    static let account = "Chrome"
    static let salt = Data("saltysalt".utf8)
    static let rounds: UInt32 = 1003
    static let keyLength = 16
    static let iv = Data(repeating: 0x20, count: 16)
    /// The cookie database version from which a value starts with the SHA-256 of its host.
    static let hashedFrom = 24
    /// Sites one dialog shows; Core asks in parts of at most this many.
    static let maxSites = 25
    static let valueLimit = 4096
    static let windowsEpoch: Double = 11_644_473_600

    enum Refusal: Error, Equatable {
        case malformed, notGranted, badProfile, badSite, keychainMissing, keychainDenied, keychain(OSStatus)
        case noDatabase, unreadableDatabase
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

    /// The decrypted cookies of each chosen site, wire form, and what was left out per site.
    struct Outcome {
        var cookies: [String: [[String: Any]]]
        var skipped: [String: Int]
    }

    // MARK: the request

    /// The checked `cookies_import` frame: a grant token, a profile Chrome names, 1 to 25 different site names.
    static func request(_ frame: [String: Any]) throws -> Request {
        guard Set(frame.keys) == ["grant", "profile", "sites"], let grant = frame["grant"] as? String,
              grant.utf8.count == 43, grant.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || "-_".contains($0)) }),
              let profile = frame["profile"] as? String, let sites = frame["sites"] as? [String],
              (1...maxSites).contains(sites.count), Set(sites).count == sites.count
        else { throw Refusal.malformed }
        guard isProfile(profile) else { throw Refusal.badProfile }
        guard sites.allSatisfy(isSiteName) else { throw Refusal.badSite }
        return Request(grant: grant, profile: profile, sites: sites)
    }

    static func isProfile(_ name: String) -> Bool {
        if name == "Default" { return true }
        guard name.hasPrefix("Profile "), let number = Int(name.dropFirst(8)), (1...999).contains(number) else {
            return false
        }
        return name == "Profile \(number)"
    }

    /// A site name of two or more labels in lower case; Core sends registrable domains only.
    static func isSiteName(_ site: String) -> Bool {
        let labels = site.split(separator: ".", omittingEmptySubsequences: false)
        return site.utf8.count <= 253 && labels.count >= 2 && labels.allSatisfy { label in
            !label.isEmpty && label.allSatisfy { $0.isASCII && ($0.isLowercase || $0.isNumber || $0 == "-") }
        }
    }

    static func belongs(_ host: String, to site: String) -> Bool {
        let bare = host.lowercased().drop { $0 == "." }
        return bare == site || bare.hasSuffix("." + site)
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

    /// The 16-byte cookie key: PBKDF2-HMAC-SHA1 of the password, salt `saltysalt`, 1003 rounds.
    static func deriveKey(_ password: Data) -> Data {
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
        precondition(status == kCCSuccess, "PBKDF2 with fixed parameters cannot fail")
        return key
    }

    /// The plain value of one cookie, or nil when it is not Chrome's macOS format, does not decrypt, belongs to
    /// another host or is no text.
    static func decrypt(_ encrypted: Data, key: Data, host: String, version: Int) -> String? {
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
        defer { wipe(&out) }
        guard status == kCCSuccess else { return nil }
        var plain = out.prefix(moved)
        if version >= hashedFrom {
            guard plain.count >= 32, Data(plain.prefix(32)) == sha256(Data(host.utf8)) else { return nil }
            plain = plain.dropFirst(32)
        }
        return String(data: Data(plain), encoding: .utf8)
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

    /// The profile's cookie database, copied with its journal into a folder only the person can enter, read
    /// read-only there and deleted afterwards: a running Chrome is neither locked nor changed. Only rows of `sites`.
    static func read(profile folder: URL, sites: [String]) throws -> (version: Int, rows: [Row]) {
        let manager = FileManager.default
        guard let source = [folder.appending(path: "Network/Cookies"), folder.appending(path: "Cookies")].first(where: {
            (try? $0.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])).map {
                $0.isRegularFile == true && $0.isSymbolicLink != true
            } ?? false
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
        let version = Int(try query(database, "SELECT value FROM meta WHERE key = 'version'").first?[0].text ?? "0") ?? 0
        let columns = "host_key, name, path, expires_utc, is_secure, is_httponly, samesite, has_expires, is_persistent, "
            + "top_frame_site_key, value, encrypted_value"
        let rows = try query(database, "SELECT \(columns) FROM cookies").compactMap { item -> Row? in
            guard let host = item[0].text, sites.contains(where: { belongs(host, to: $0) }) else { return nil }
            let persistent = (item[7].integer ?? 0) != 0 && (item[8].integer ?? 0) != 0
            let raw = item[3].integer ?? 0
            return Row(
                host: host, name: item[1].text ?? "", path: item[2].text.flatMap { $0.isEmpty ? nil : $0 } ?? "/",
                expires: persistent && raw > 0 ? Double(raw) / 1_000_000 - windowsEpoch : nil,
                secure: (item[4].integer ?? 0) != 0, httpOnly: (item[5].integer ?? 0) != 0,
                sameSite: Int(item[6].integer ?? -1), partitioned: !(item[9].text ?? "").isEmpty,
                value: item[10].text ?? "", encrypted: item[11].blob ?? Data()
            )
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

    /// The wire form of one cookie, every attribute as Chrome stored it: Core's `wire_cookie`, the hand-off's input.
    static func wire(_ row: Row, value: String) -> [String: Any] {
        let host = row.host.lowercased()
        let bare = String(host.drop { $0 == "." })
        var wire: [String: Any] = [
            "url": "\(row.secure ? "https" : "http")://\(bare)\(row.path)", "name": row.name, "value": value,
            "path": row.path, "secure": row.secure, "httpOnly": row.httpOnly,
            "sameSite": ["-1": "unspecified", "0": "no_restriction", "1": "lax", "2": "strict"][String(row.sameSite)]
                ?? "unspecified",
        ]
        if host.hasPrefix(".") { wire["domain"] = host }
        if let expires = row.expires { wire["expirationDate"] = expires }
        return wire
    }

    /// Ask the Keychain once, decrypt the sites' usable cookies, wipe the key and the password.
    static func decrypt(
        profile folder: URL, sites: [String], password: () throws -> Data, now: Date
    ) throws -> Outcome {
        let (version, rows) = try read(profile: folder, sites: sites)
        var secret = try password()
        var key = deriveKey(secret)
        defer { wipe(&secret); wipe(&key) }
        var outcome = Outcome(cookies: [:], skipped: [:])
        for row in rows {
            guard let site = sites.first(where: { belongs(row.host, to: $0) }) else { continue }
            let usable = !row.partitioned && (row.expires.map { $0 > now.timeIntervalSince1970 } ?? true)
            let value = usable ? (row.encrypted.isEmpty ? row.value : decrypt(row.encrypted, key: key, host: row.host, version: version)) : nil
            guard let value, value.utf8.count <= valueLimit, row.name.utf8.count <= valueLimit else {
                outcome.skipped[site, default: 0] += 1
                continue
            }
            outcome.cookies[site, default: []].append(wire(row, value: value))
        }
        return outcome
    }

    /// The answer to Core: counts and the ledger (url, name, domain, path) of the cookies the browser took; never a
    /// value. `refused` names the cookies the browser did not take, by site and index.
    static func answer(sites: [String], outcome: Outcome, refused: [String: Set<Int>] = [:]) -> [String: Any] {
        var counts: [[String: Any]] = []
        var ledger: [[String: Any]] = []
        for site in sites {
            let cookies = outcome.cookies[site] ?? []
            let failed = refused[site] ?? []
            for (index, cookie) in cookies.enumerated() where !failed.contains(index) {
                let url = cookie["url"] as? String ?? ""
                let host = URL(string: url)?.host() ?? ""
                ledger.append([
                    "url": url, "name": cookie["name"] as? String ?? "",
                    "domain": cookie["domain"] as? String ?? host, "path": cookie["path"] as? String ?? "/",
                ])
            }
            counts.append([
                "site": site, "imported": cookies.count - failed.count,
                "skipped": (outcome.skipped[site] ?? 0) + failed.count,
            ])
        }
        return ["sites": counts, "ledger": ledger]
    }

    /// The whole `cookies_import`: the grant this app's dialog issued, the profile Chrome lists, the decrypt and the
    /// write (`write` puts one site's cookies into the browser and names the indexes it refused), then names only.
    static func handle(
        _ frame: [String: Any], grants: ChromeCookieGrants, chrome: URL, password: () throws -> Data, now: Date,
        write: (_ site: String, _ cookies: [[String: Any]]) -> Set<Int>
    ) throws -> [String: Any] {
        let request = try request(frame)
        guard grants.take(request.grant, profile: request.profile, sites: request.sites, now: now) else {
            throw Refusal.notGranted
        }
        let folder = chrome.appending(path: request.profile)
        guard (try? folder.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else {
            throw Refusal.badProfile
        }
        var outcome = try decrypt(profile: folder, sites: request.sites, password: password, now: now)
        var refused: [String: Set<Int>] = [:]
        for site in request.sites {
            if let cookies = outcome.cookies[site], !cookies.isEmpty { refused[site] = write(site, cookies) }
        }
        let names = answer(sites: request.sites, outcome: outcome, refused: refused)
        outcome.cookies.removeAll()
        return names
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
