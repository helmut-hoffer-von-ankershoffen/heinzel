import Foundation

/// The signed app's Chrome import (bead ei58y) on synthetic Chrome folders the Python test made, with its made-up
/// password: never the person's profile or Keychain.
///
///     probe sites LIST                         hosts on stdin, one a line -> {host: site or null}
///     probe import CHROME PASSWORD NOW LIST SITES_JSON   -> {written, answer}
///     probe checks CHROME PASSWORD NOW LIST OLD_CHROME   -> "ok" after every refusal held
@main
struct ChromeCookieImportTests {
    /// What the fake dialog, Keychain, browser and clock saw, shared with the taker's `@Sendable` effects.
    final class Seen: @unchecked Sendable {
        private let lock = NSLock()
        private var _asked = 0, _dialogs: [ChromeCookieTaker.Dialog] = [], _written: [String: [[String: Any]]] = [:]
        private var _removed: [ChromeCookieTaker.Removal] = [], _now = Date(), _allow = true, _released = true
        private var _slowKeychain: TimeInterval = 0

        var asked: Int { lock.withLock { _asked } }
        var dialogs: [ChromeCookieTaker.Dialog] { lock.withLock { _dialogs } }
        var removed: [ChromeCookieTaker.Removal] { lock.withLock { _removed } }
        var writtenNames: Set<String> {
            lock.withLock { Set(_written.values.flatMap { $0 }.compactMap { $0["name"] as? String }) }
        }
        var now: Date {
            get { lock.withLock { _now } }
            set { lock.withLock { _now = newValue } }
        }
        var allow: Bool {
            get { lock.withLock { _allow } }
            set { lock.withLock { _allow = newValue } }
        }
        var released: Bool {
            get { lock.withLock { _released } }
            set { lock.withLock { _released = newValue } }
        }
        var slowKeychain: TimeInterval {
            get { lock.withLock { _slowKeychain } }
            set { lock.withLock { _slowKeychain = newValue } }
        }
        func ask(_ dialog: ChromeCookieTaker.Dialog) -> Bool { lock.withLock { _dialogs.append(dialog); return _allow } }
        func password(_ secret: Data) -> Data {
            lock.withLock { _asked += 1; _now = _now.addingTimeInterval(_slowKeychain); return secret }
        }
        func write(_ site: String, _ cookies: [ChromeCookieImport.Cookie]) {
            lock.withLock { _written[site, default: []] += cookies.map(\.wire) }
        }
        func remove(_ cookies: [ChromeCookieTaker.Removal]) { lock.withLock { _removed += cookies } }
        func reset() { lock.withLock { _written = [:]; _removed = []; _dialogs = [] } }
    }

    static func main() async throws {
        let arguments = CommandLine.arguments
        precondition(arguments.count >= 3, "usage: probe MODE ...")
        switch arguments[1] {
        case "sites": try sites(list: arguments[2])
        case "import":
            try importOnce(
                chrome: URL(filePath: arguments[2]), password: Data(arguments[3].utf8),
                now: Date(timeIntervalSince1970: Double(arguments[4])!), rules: rules(arguments[5]),
                sites: try JSONSerialization.jsonObject(with: Data(arguments[6].utf8)) as! [String]
            )
        case "checks":
            let chrome = URL(filePath: arguments[2]), password = Data(arguments[3].utf8)
            let now = Date(timeIntervalSince1970: Double(arguments[4])!), list = try rules(arguments[5])
            try refusals(chrome: chrome, password: password, now: now, rules: list, old: URL(filePath: arguments[6]))
            try await taker(chrome: chrome, password: password, now: now, rules: list)
            print("ok")
        default: preconditionFailure("unknown mode")
        }
    }

    static func rules(_ path: String) throws -> ChromeCookieSites {
        ChromeCookieSites(list: try String(contentsOf: URL(filePath: path), encoding: .utf8))
    }

    static func emit(_ value: Any) throws {
        let out = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
        print(String(data: out, encoding: .utf8)!)
    }

    static func sites(list: String) throws {
        let rules = try rules(list)
        var result: [String: Any] = [:]
        while let host = readLine(strippingNewline: true) { result[host] = rules.site(of: host) ?? NSNull() }
        try emit(result)
    }

    /// One granted import: decrypt, write (the browser refuses "pref"), answer names only.
    static func importOnce(chrome: URL, password: Data, now: Date, rules: ChromeCookieSites, sites: [String]) throws {
        let grants = ChromeCookieGrants()
        let token = grants.issue(purpose: .import, profile: "Default", sites: sites, now: now)
        var written: [String: [[String: Any]]] = [:]
        let frame: [String: Any] = ["grant": token, "profile": "Default", "sites": sites]
        let answer = try ChromeCookieImport.handle(
            frame, grants: grants, rules: rules, chrome: chrome, password: { password }, now: now
        ) { site, cookies in
            written[site] = cookies.map(\.wire)
            return Set(cookies.indices.filter { cookies[$0].name == "pref" }).union([99])  // 99: no such cookie
        }
        let text = String(data: try JSONSerialization.data(withJSONObject: answer), encoding: .utf8)!
        precondition(!text.contains("\"value\"") && !text.contains("secret-"), "the answer names cookies, never values")
        try emit(["written": written, "answer": answer])
    }

    static func refusals(chrome: URL, password: Data, now: Date, rules: ChromeCookieSites, old: URL) throws {
        let sites = ["example.org", "example.co.uk"]
        typealias Refusal = ChromeCookieImport.Refusal
        let frame: [String: Any] = ["grant": String(repeating: "g", count: 43), "profile": "Default", "sites": sites]
        precondition((try? ChromeCookieImport.request(frame, rules: rules)) != nil)
        // Frames: only the three known fields, a profile Chrome names, 1 to 25 sites, each a registrable domain.
        for (bad, why) in [
            (frame.merging(["cookies": []]) { $1 }, Refusal.malformed),
            (frame.merging(["profile": "../Default"]) { $1 }, .badProfile),
            (frame.merging(["sites": ["org"]]) { $1 }, .badSite),
            (frame.merging(["sites": ["co.uk"]]) { $1 }, .badSite),
            (frame.merging(["sites": ["github.io"]]) { $1 }, .badSite),
            (frame.merging(["sites": ["mail.example.org"]]) { $1 }, .badSite),
            (frame.merging(["sites": ["Example.org"]]) { $1 }, .badSite),
            (frame.merging(["sites": (0...25).map { "s\($0).example" }]) { $1 }, .malformed),
        ] {
            do {
                _ = try ChromeCookieImport.request(bad, rules: rules)
                preconditionFailure("accepted \(why)")
            } catch let error as Refusal { precondition(error == why, "\(error) is not \(why)") }
        }

        // The grant: this app's own, live, for an import, this profile and these sites, and once.
        var asked = 0
        let source = { () throws -> Data in asked += 1; return password }
        let attempt = { (book: ChromeCookieGrants, request: [String: Any], at: Date) throws -> [String: Any] in
            try ChromeCookieImport.handle(
                request, grants: book, rules: rules, chrome: chrome, password: source, now: at
            ) { _, _ in [] }
        }
        let fresh = { (purpose: ChromeCookieGrants.Purpose, profile: String?) -> (ChromeCookieGrants, [String: Any]) in
            let book = ChromeCookieGrants()
            let token = book.issue(purpose: purpose, profile: profile, sites: sites, now: now)
            return (book, frame.merging(["grant": token]) { $1 })
        }
        let (granted, good) = fresh(.import, "Default")
        for (name, book, request) in [("another book", ChromeCookieGrants(), good), ("another token", granted, frame)] {
            do { _ = try attempt(book, request, now); preconditionFailure("\(name) opened an import") } catch Refusal.notGranted {}
        }
        // Each misuse names the live token of a book of its own; the token was named, so that grant is gone and
        // the right request does not open it afterwards either.
        let misuse: [(String, ChromeCookieGrants.Purpose, String?, [String: Any], Date)] = [
            ("another site", .import, "Default", ["sites": ["mybank.de"]], now),
            ("too late", .import, "Default", [:], now.addingTimeInterval(301)),
            ("another profile", .import, "Profile 1", [:], now),
            ("a removal grant", .remove, nil, [:], now),
        ]
        for (name, purpose, profile, change, at) in misuse {
            let (own, ownFrame) = fresh(purpose, profile)
            do {
                _ = try attempt(own, ownFrame.merging(change) { $1 }, at)
                preconditionFailure("\(name) opened an import")
            } catch Refusal.notGranted {}
            do { _ = try attempt(own, ownFrame, now); preconditionFailure("\(name): used, yet it opened an import") } catch Refusal.notGranted {}
        }
        precondition(asked == 0, "the Keychain is asked only for a granted import")
        _ = try attempt(granted, good, now)
        precondition(asked == 1, "one Keychain ask per import")
        do { _ = try attempt(granted, good, now); preconditionFailure("a grant opened a second import") } catch Refusal.notGranted {}
        precondition(asked == 1, "a replayed grant reads no key")

        // A removal grant covers its sites until it ends; an import grant removes nothing.
        let book = ChromeCookieGrants()
        let removal = book.issue(purpose: .remove, profile: nil, sites: sites, now: now)
        precondition(book.covers(removal, removing: ["example.org"], now: now))
        precondition(book.covers(removal, removing: ["example.org"], now: now), "a removal has several batches")
        precondition(!book.covers(removal, removing: ["mybank.de"], now: now))
        precondition(!book.covers(removal, removing: ["example.org"], now: now.addingTimeInterval(301)))
        let importing = book.issue(purpose: .import, profile: "Default", sites: sites, now: now)
        precondition(!book.covers(importing, removing: ["example.org"], now: now))
        precondition(!book.covers(removal, removing: ["example.org"], now: now), "a new grant replaces the old one")
        book.end(importing)
        precondition(!book.take(importing, profile: "Default", sites: sites, now: now), "an ended grant opens nothing")

        // The real Keychain call, for an item that does not exist: a clean refusal, no prompt, no secret.
        do {
            _ = try ChromeCookieImport.keychainPassword(service: "Heinzel Test No Such Item \(UUID())", account: "none")
            preconditionFailure("a missing item was found")
        } catch Refusal.keychainMissing {}
        do { _ = try ChromeCookieImport.deriveKey(Data()); preconditionFailure("an empty password made a key") } catch Refusal.keychain {}

        // A wrong password decrypts nothing: every cookie is skipped, none written.
        let wrong = try ChromeCookieImport.decrypt(
            profile: chrome.appending(path: "Default"), sites: sites, rules: rules, password: { Data("wrong".utf8) }, now: now
        )
        precondition(wrong.cookies.isEmpty && wrong.skipped.values.reduce(0, +) == 5)

        // A cookie file from before the host hash is refused before the Keychain is asked.
        asked = 0
        do {
            _ = try ChromeCookieImport.decrypt(
                profile: old.appending(path: "Default"), sites: sites, rules: rules, password: source, now: now
            )
            preconditionFailure("an old cookie file was read")
        } catch Refusal.oldDatabase {}
        precondition(asked == 0)

        // The build that may ask for Chrome's key: Developer ID, hardened runtime, nothing that lets other code in.
        precondition(ChromeCookieTaker.released(developerID: true, hardenedRuntime: true, entitlements: ["com.apple.security.device.audio-input": true]))
        precondition(!ChromeCookieTaker.released(developerID: false, hardenedRuntime: true, entitlements: [:]))
        precondition(!ChromeCookieTaker.released(developerID: true, hardenedRuntime: false, entitlements: [:]))
        for open in ["com.apple.security.get-task-allow", "com.apple.security.cs.disable-library-validation",
                     "com.apple.security.cs.allow-dyld-environment-variables"] {
            precondition(!ChromeCookieTaker.released(developerID: true, hardenedRuntime: true, entitlements: [open: true]))
        }
    }

    static func taker(chrome: URL, password: Data, now: Date, rules: ChromeCookieSites) async throws {
        let seen = Seen()
        seen.now = now
        let effects = ChromeCookieTaker.Effects(
            ask: { dialog, _ in seen.ask(dialog) },
            password: { seen.password(password) },
            write: { site, cookies in seen.write(site, cookies); return [] },
            remove: { cookies in seen.remove(cookies); return cookies.count },
            now: { seen.now },
            released: { seen.released }
        )
        let taker = ChromeCookieTaker(rules: rules, chrome: chrome, effects: effects)
        let person: [String: Any] = ["id": "person:cookie-import", "name": "cookie-import", "kind": "person"]
        var counter = 0
        func send(_ command: String, _ args: [String: Any], agent: [String: Any]? = nil) async throws -> [String: Any] {
            counter += 1
            let frame: [String: Any] = ["id": "c\(counter)", "command": command, "agent": agent ?? person, "args": args]
            let data = try JSONSerialization.data(withJSONObject: frame)
            guard let answer = await taker.answer(frame: data) else { preconditionFailure("no answer to \(command)") }
            let out = try JSONSerialization.jsonObject(with: answer) as! [String: Any]
            precondition(out["id"] as? String == "c\(counter)")
            precondition(Set(out.keys) == (out["ok"] as? Bool == true ? ["id", "ok", "result"] : ["id", "ok", "error"]))
            return out
        }
        func code(_ answer: [String: Any]) -> String? { (answer["error"] as? [String: Any])?["code"] as? String }
        func result(_ answer: [String: Any]) -> [String: Any] { answer["result"] as? [String: Any] ?? [:] }
        func consent(_ purpose: String, _ sites: [String], profile: String? = "Default") -> [String: Any] {
            var args: [String: Any] = [
                "purpose": purpose, "seconds": 5,
                "sites": sites.map { ["site": $0, "cookies": 2, "kind": $0 == "mybank.de" ? "money" : NSNull()] as [String: Any] },
            ]
            if let profile { args["profile"] = profile }
            return args
        }
        let sites = ["example.org", "example.co.uk"]

        /// The error code a command is refused with; "" when it was not refused.
        func refused(_ command: String, _ args: [String: Any], agent: [String: Any]? = nil) async throws -> String {
            code(try await send(command, args, agent: agent)) ?? ""
        }
        func done(_ command: String, _ args: [String: Any]) async throws -> [String: Any] {
            let answer = try await send(command, args)
            precondition(answer["ok"] as? Bool == true, "\(command) was refused: \(answer)")
            return result(answer)
        }
        func check(_ held: Bool, _ what: String) { precondition(held, what) }
        let heinzel: [String: Any] = ["id": "heinzel:x", "name": "x", "kind": "heinzel"]

        // Not a frame of the protocol: no answer. A tab command, another agent, cookie values: refused.
        let stray = await taker.answer(frame: Data("[1]".utf8))
        check(stray == nil, "a frame outside the protocol got an answer")
        check(try await refused("open", ["url": "https://example.org/"], agent: heinzel) == "failed", "a tab command")
        check(try await refused("cookies_probe", [:], agent: heinzel) == "invalid", "a cookie command of an agent")
        check(try await refused("cookies_set", ["grant": "g", "cookies": []]) == "invalid", "cookie values")
        check(try await done("cookies_probe", [:])["imports"] as? Bool == true, "the probe")

        // The dialog is not shown for a public suffix, a host below a site, an import without a profile, a removal
        // with one, an extra field, or by a build that is not the released one.
        for bad in [consent("import", ["co.uk"]), consent("import", ["mail.example.org"]), consent("import", sites, profile: nil),
                    consent("remove", sites), consent("import", sites).merging(["extra": 1]) { $1 }] {
            check(try await refused("cookies_consent", bad) == "invalid", "a consent that is none")
        }
        seen.released = false
        check(try await refused("cookies_consent", consent("import", sites)) == "failed", "an unreleased build asked")
        check(seen.dialogs.isEmpty && seen.asked == 0, "nothing was shown or read")
        seen.released = true

        // Allowed: the dialog lists every site; the grant opens one import of that profile, names only.
        let allowed = try await done("cookies_consent", consent("import", sites + ["mybank.de"]))
        let grant = allowed["grant"] as! String
        check(allowed["allowed"] as? Bool == true && grant.utf8.count == 43, "a grant")
        let dialog = seen.dialogs[0]
        check(dialog.confirm == "Import" && dialog.detail.contains(ChromeCookieTaker.agentsAct), "the consequence")
        check(dialog.detail.contains("mybank.de: 2 cookies (bank or payments)") && dialog.detail.contains("profile Default"),
              "every site and the profile")
        let request: [String: Any] = ["grant": grant, "profile": "Default", "sites": sites]
        let imported = try await send("cookies_import", request)
        let importID = imported["id"] as! String
        let text = String(data: try JSONSerialization.data(withJSONObject: imported), encoding: .utf8)!
        check(imported["ok"] as? Bool == true && !text.contains("secret-") && !text.contains("\"value\""), "names only")
        check((result(imported)["ledger"] as? [[String: Any]])?.count == 4 && seen.asked == 1, "four cookies, one ask")
        check(seen.writtenNames == ["sid", "pref", "__Host-token", "cart"], "the browser took them")
        check(try await refused("cookies_import", request) == "invalid", "a grant opened a second import")
        check(seen.asked == 1, "a replayed grant reads no key")

        // The answer did not reach Core: what was written is taken out again.
        await taker.undelivered(id: importID)
        check(Set(seen.removed.map(\.name)) == ["sid", "pref", "__Host-token", "cart"], "an unanswered import is undone")
        seen.reset()

        // An import grant removes nothing.
        let other = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        let one: [[String: Any]] = [["url": "https://mail.example.org/", "name": "sid"]]
        check(try await refused("cookies_remove", ["grant": other, "cookies": one]) == "invalid", "an import grant removed")

        // A Keychain question that outlasts Core's wait writes nothing.
        seen.slowKeychain = 50
        check(try await refused("cookies_import", ["grant": other, "profile": "Default", "sites": sites]) == "timeout",
              "a late import wrote")
        check(seen.writtenNames.isEmpty && seen.asked == 2, "nothing written")
        seen.slowKeychain = 0

        // Cancel: no grant, and no second question for a few seconds.
        seen.allow = false
        check(try await done("cookies_consent", consent("import", sites))["allowed"] as? Bool == false, "a Cancel")
        seen.allow = true
        check(try await refused("cookies_consent", consent("import", sites)) == "rate", "a question right after a Cancel")
        seen.now = seen.now.addingTimeInterval(11)

        // A removal: its own grant, only urls of its sites, several batches, ended by cookies_end.
        let removing = try await done("cookies_consent", consent("remove", ["example.org"], profile: nil))["grant"] as! String
        check(seen.dialogs.last?.confirm == "Remove", "the removal dialog")
        check(try await refused("cookies_import", ["grant": removing, "profile": "Default", "sites": ["example.org"]]) == "invalid",
              "a removal grant imported")
        check(seen.asked == 2, "a removal grant reads no key")
        let again = try await done("cookies_consent", consent("remove", ["example.org"], profile: nil))["grant"] as! String
        for _ in 0..<2 {
            check(try await done("cookies_remove", ["grant": again, "cookies": one])["removed"] as? Int == 1, "a batch")
        }
        for url in ["https://www.mybank.de/", "https://x.example.org.evil.test/", "https://example.org"] {
            let outside: [[String: Any]] = [["url": url, "name": "sid"]]
            check(try await refused("cookies_remove", ["grant": again, "cookies": outside]) == "invalid", "outside the grant")
        }
        check(try await done("cookies_end", ["grant": again]).isEmpty, "the end")
        check(try await refused("cookies_remove", ["grant": again, "cookies": one]) == "invalid", "an ended grant removed")
        check(seen.removed.count == 2, "two batches of one cookie")
    }
}
