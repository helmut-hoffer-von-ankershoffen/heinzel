import Foundation

/// The signed app's Chrome import (bead ei58y) on synthetic Chrome folders the Python test made, with its made-up
/// password: never the person's profile or Keychain.
///
///     probe sites LIST                         hosts on stdin, one a line -> {host: site or null}
///     probe import CHROME PASSWORD NOW LIST SITES_JSON   -> {written, answer}
///     probe list CHROME NOW LIST PROFILE                 -> {profiles, sites}, each as the app answers hz
///     probe clean FOLDER                                 removes what an older app left in FOLDER
///     probe checks CHROME PASSWORD NOW LIST OLD_CHROME   -> "ok" after every refusal held
@main
struct ChromeCookieImportTests {
    /// What the fake dialog, Keychain, browser and clock saw, shared with the taker's `@Sendable` effects.
    final class Seen: @unchecked Sendable {
        private let lock = NSLock()
        private var _asked = 0, _dialogs: [ChromeCookieTaker.Dialog] = [], _written: [String: [[String: Any]]] = [:]
        private var _removed: [ChromeCookieTaker.Removal] = [], _now = Date(), _allow = true, _released = true
        private var _slowKeychain: TimeInterval = 0, _slowWrite: TimeInterval = 0
        private var _pending: [ChromeCookieTaker.Removal] = [], _keeps = true
        private var _meanwhile: (@Sendable () async -> Void)?

        private var _browser: [ChromeCookieTaker.Removal: String] = [:]
        /// What the built-in browser holds: whose sign-in each cookie is.
        var browser: [ChromeCookieTaker.Removal: String] {
            get { lock.withLock { _browser } }
            set { lock.withLock { _browser = newValue } }
        }

        /// Whether the names of an import can be kept on disk.
        var keeps: Bool {
            get { lock.withLock { _keeps } }
            set { lock.withLock { _keeps = newValue } }
        }
        /// What happens while the browser takes the cookies.
        var meanwhile: (@Sendable () async -> Void)? {
            get { lock.withLock { _meanwhile } }
            set { lock.withLock { _meanwhile = newValue } }
        }
        var pending: [ChromeCookieTaker.Removal] {
            get { lock.withLock { _pending } }
            set { lock.withLock { _pending = newValue } }
        }
        var slowWrite: TimeInterval {
            get { lock.withLock { _slowWrite } }
            set { lock.withLock { _slowWrite = newValue } }
        }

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
            lock.withLock {
                _written[site, default: []] += cookies.map(\.wire)
                for cookie in cookies { _browser[.init(url: cookie.url, name: cookie.name)] = "Chrome's" }
                _now = _now.addingTimeInterval(_slowWrite)
            }
        }
        func remove(_ cookies: [ChromeCookieTaker.Removal]) {
            lock.withLock {
                _removed += cookies
                for cookie in cookies { _browser[cookie] = nil }
            }
        }
        private var _undoing: (@Sendable () async -> Void)?, _later = false
        /// What happens while an import is taken back.
        var undoing: (@Sendable () async -> Void)? {
            get { lock.withLock { _undoing } }
            set { lock.withLock { _undoing = newValue } }
        }
        var later: Bool {
            get { lock.withLock { _later } }
            set { lock.withLock { _later = newValue } }
        }
        func held(_ coming: [ChromeCookieImport.Cookie]) -> ChromeCookieTaker.Held {
            let names = coming.map { ChromeCookieTaker.Removal(url: $0.url, name: $0.name) }
            let there = browser.filter { names.contains($0.key) }
            return .init(names: Set(there.keys)) { self.browser.merge(there) { $1 } }
        }
        func reset() { lock.withLock { _written = [:]; _removed = []; _dialogs = []; _browser = [:] } }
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
        case "list":
            let chrome = URL(filePath: arguments[2]), now = Date(timeIntervalSince1970: Double(arguments[3])!)
            let list = try rules(arguments[4])
            let ask = { ChromeCookieList.answer($0, chrome: chrome, rules: list, now: now).wire }
            try emit(["profiles": ask(.profiles), "sites": ask(.sites(arguments[5]))])
        case "clean": ChromeCookieDatabase.removeOldCopies(in: URL(filePath: arguments[2]))
        case "socket": try await socket(origin: URL(string: arguments[2])!, rules: rules(arguments[3]))
        case "checks":
            let chrome = URL(filePath: arguments[2]), password = Data(arguments[3].utf8)
            let now = Date(timeIntervalSince1970: Double(arguments[4])!), list = try rules(arguments[5])
            try refusals(chrome: chrome, password: password, now: now, rules: list, old: URL(filePath: arguments[6]))
            try await taker(chrome: chrome, password: password, now: now, rules: list)
            try await lists(chrome: chrome, now: now, rules: list)
            try busy(chrome: chrome)
            try pending(in: chrome.deletingLastPathComponent().appending(path: "pending"))
            print("ok")
        default: preconditionFailure("unknown mode")
        }
    }

    /// A Chrome that is writing gets one more try, and only one; every other refusal is final at once.
    static func busy(chrome: URL) throws {
        var tries = 0
        func read(until: Int, _ refusal: ChromeCookieImport.Refusal) -> ChromeCookieImport.Refusal? {
            tries = 0
            do {
                try ChromeCookieDatabase.with(profile: chrome.appending(path: "Default")) { _ in
                    tries += 1
                    if tries < until { throw refusal }
                }
                return nil
            } catch { return error as? ChromeCookieImport.Refusal }
        }
        precondition(read(until: 2, .unreadableDatabase) == nil && tries == 2, "a busy Chrome got no second try")
        precondition(read(until: 9, .unreadableDatabase) == .unreadableDatabase && tries == 2, "more than one more try")
        precondition(read(until: 9, .blocked) == .blocked && tries == 1, "a refusal was tried again")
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

        // The cookie the built-in browser's store gets keeps what Chrome stored: HttpOnly stays unreadable by a page's
        // script, a host-only cookie (as `__Host-` needs) has no leading dot, a session cookie no expiry.
        typealias Cookie = ChromeCookieImport.Cookie
        let host = Cookie(host: "example.org", domain: nil, name: "__Host-token", value: "v", path: "/", secure: true,
                          httpOnly: true, sameSite: "strict", expires: nil)
        guard let hostOnly = host.httpCookie else { preconditionFailure("Foundation refused a __Host- cookie") }
        precondition(hostOnly.isHTTPOnly && hostOnly.isSecure && hostOnly.domain == "example.org" && hostOnly.path == "/")
        precondition(hostOnly.sameSitePolicy == .sameSiteStrict && hostOnly.isSessionOnly && hostOnly.expiresDate == nil)
        let wide = Cookie(host: "example.org", domain: ".example.org", name: "pref", value: "v", path: "/a", secure: false,
                          httpOnly: false, sameSite: "lax", expires: now.timeIntervalSince1970 + 60)
        guard let domainWide = wide.httpCookie else { preconditionFailure("Foundation refused a domain cookie") }
        precondition(!domainWide.isHTTPOnly && !domainWide.isSecure && domainWide.domain == ".example.org")
        precondition(domainWide.sameSitePolicy == .sameSiteLax && !domainWide.isSessionOnly && domainWide.path == "/a")
        let cross = Cookie(host: "example.org", domain: nil, name: "x", value: "v", path: "/", secure: true,
                           httpOnly: true, sameSite: "no_restriction", expires: nil)
        precondition(cross.httpCookie?.sameSitePolicy?.rawValue.lowercased() == "none" && cross.httpCookie?.isHTTPOnly == true)
        let plain = Cookie(host: "example.org", domain: nil, name: "y", value: "v", path: "/", secure: false,
                           httpOnly: false, sameSite: "unspecified", expires: nil)
        precondition(plain.httpCookie != nil && plain.httpCookie?.sameSitePolicy == nil)
        precondition(ChromeCookieImport.same(domainWide, host: "example.org", name: "pref", path: "/a"))
        precondition(!ChromeCookieImport.same(domainWide, host: "www.example.org", name: "pref", path: "/a"))

        // An import that is taken back puts back what it replaced, but not over what the site has given since.
        func session(_ value: String) -> Cookie {
            Cookie(host: "example.org", domain: nil, name: "sid", value: value, path: "/", secure: true, httpOnly: true,
                   sameSite: "lax", expires: nil)
        }
        let old = session("the person's").httpCookie!, ours = session("Chrome's")
        precondition(ChromeCookieTaker.toPutBack([(ours, old)], now: [ours.httpCookie!]).map(\.value) == ["the person's"])
        precondition(ChromeCookieTaker.toPutBack([(ours, old)], now: [session("newer").httpCookie!]).isEmpty, "a newer one")
        precondition(ChromeCookieTaker.toPutBack([(ours, old)], now: []).isEmpty, "the site signed the person out")

        // The build that may ask for Chrome's key: Developer ID, hardened runtime, nothing that lets other code in.
        precondition(ChromeCookieTaker.released(developerID: true, hardenedRuntime: true, entitlements: ["com.apple.security.device.audio-input": true]))
        // As the released app is signed: its camera, for a photo in a chat, lets nobody in.
        precondition(ChromeCookieTaker.released(developerID: true, hardenedRuntime: true, entitlements: [
            "com.apple.security.device.audio-input": true, "com.apple.security.device.camera": true,
        ]))
        precondition(!ChromeCookieTaker.released(developerID: false, hardenedRuntime: true, entitlements: [:]))
        precondition(!ChromeCookieTaker.released(developerID: true, hardenedRuntime: false, entitlements: [:]))
        for open in ["com.apple.security.get-task-allow", "com.apple.security.cs.disable-library-validation",
                     "com.apple.security.cs.allow-dyld-environment-variables"] {
            precondition(!ChromeCookieTaker.released(developerID: true, hardenedRuntime: true, entitlements: [open: true]))
        }
    }

    /// The private file of the names: 0600, whole or as it was before, and gone when there is nothing to undo.
    static func pending(in folder: URL) throws {
        let file = folder.appending(path: "app/pending.json")  // neither folder is there yet
        let one = ChromeCookieTaker.Removal(url: "https://mail.example.org/", name: "sid")
        let two = ChromeCookieTaker.Removal(url: "https://example.org/", name: "pref")
        precondition(ChromeCookiePending.load(from: file).isEmpty && ChromeCookiePending.save([one], in: file))
        precondition(ChromeCookiePending.load(from: file) == [one])
        let manager = FileManager.default
        let mode = try manager.attributesOfItem(atPath: file.path)[.posixPermissions] as? Int
        precondition(mode == 0o600, "the file is not private")
        try manager.setAttributes([.posixPermissions: 0o500], ofItemAtPath: folder.appending(path: "app").path)
        precondition(!ChromeCookiePending.save([two], in: file), "a folder it can't write to")
        precondition(ChromeCookiePending.load(from: file) == [one], "the names from before are still there")
        try manager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.appending(path: "app").path)
        precondition(ChromeCookiePending.save([one, two], in: file) && ChromeCookiePending.load(from: file) == [one, two])
        let left = try manager.contentsOfDirectory(atPath: folder.appending(path: "app").path)
        precondition(left == ["pending.json"], "half a file is left")
        precondition(ChromeCookiePending.save([], in: file) && ChromeCookiePending.load(from: file).isEmpty)
        precondition(!ChromeCookiePending.save([one], in: nil))
        // One process has it, or nobody: a second claim gets nothing until the first lets go.
        let claimed = ChromeCookiePending.claim(file)
        precondition(claimed != nil && ChromeCookiePending.claim(file) == nil && ChromeCookiePending.claim(nil) == nil)
        claimed?()
        let next = ChromeCookiePending.claim(file)
        precondition(next != nil)
        next?()
    }

    /// The app's end of the socket at `origin`: prints the token of its attach, waits until hz knows it, connects and
    /// says what became of it.
    @MainActor static func socket(origin: URL, rules: ChromeCookieSites) async throws {
        setvbuf(stdout, nil, _IOLBF, 0)
        let effects = ChromeCookieTaker.Effects(
            ask: { _, _ in false }, password: { Data() }, write: { _, _ in [] }, remove: { _ in 0 }, held: { _ in .init() },
            claim: { {} }, now: { Date() }, released: { false }, wait: { _ in }, loadPending: { [] }, savePending: { _ in true }
        )
        let socket = ChromeCookieSocket(patience: 0.5, again: (quick: 2, pause: 0.05, rest: 0.2)) {
            ChromeCookieTaker(rules: rules, chrome: origin, effects: effects)
        }
        precondition(!socket.isOpen)
        let earlier = socket.offer(), token = socket.offer()
        precondition(earlier != token && token.utf8.count == 43, "each attach has a token of its own")
        print(token)
        _ = readLine()
        socket.connect(origin: origin)
        // While the socket is open Core takes no other token, so an attach meanwhile gets the same one.
        for _ in 0..<40 where socket.offer() != token { try await Task.sleep(for: .milliseconds(50)) }
        var steady = true
        for _ in 0..<5 { steady = steady && socket.offer() == token }
        precondition(socket.isOpen == steady)
        print(steady ? "open" : "refused")
        // Not on this actor: the socket goes on trying there.
        while await Task.detached(operation: { readLine() }).value != nil {
            _ = socket.offer()
            socket.connect(origin: URL(string: "http://127.0.0.1:1")!)  // another service: the one before is let go
            print("left")
            try await Task.sleep(for: .milliseconds(500))
        }
    }

    /// What macOS does to a read: it may hold it until the person has answered.
    final class Gate: @unchecked Sendable {
        private let lock = NSLock(), opened = DispatchSemaphore(value: 0)
        private var _looks = 0, _closed = false, _late = false
        var looks: Int { lock.withLock { _looks } }
        var closed: Bool {
            get { lock.withLock { _closed } }
            set { lock.withLock { _closed = newValue } }
        }
        /// Whether the time for an answer is over.
        var late: Bool {
            get { lock.withLock { _late } }
            set { lock.withLock { _late = newValue } }
        }
        func look(_ read: @Sendable () -> ChromeCookieList.Answer) -> ChromeCookieList.Answer {
            lock.withLock { _looks += 1 }
            if closed { opened.wait() }
            return read()
        }
        func open() {
            closed = false
            opened.signal()
        }
    }

    /// The two commands for lists: who may ask, what is answered, and that a read macOS holds holds up nothing else.
    static func lists(chrome: URL, now: Date, rules: ChromeCookieSites) async throws {
        let gate = Gate(), seen = Seen()
        let effects = ChromeCookieTaker.Effects(
            ask: { dialog, _ in seen.ask(dialog) }, password: { seen.password(Data()) }, write: { _, _ in [] },
            remove: { _ in 0 }, held: { _ in .init() }, claim: { {} }, now: { seen.now }, released: { seen.released },
            wait: { seconds in
                precondition(seconds == ChromeCookieTaker.listDeadline)
                while !gate.late, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(5)) }
            },
            loadPending: { [] }, savePending: { _ in true }, look: { gate.look($0) }
        )
        let taker = ChromeCookieTaker(rules: rules, chrome: chrome, effects: effects)
        seen.now = now
        @Sendable func send(_ command: String, _ args: [String: Any], kind: String = "person") async -> [String: Any] {
            let frame: [String: Any] = [
                "id": "1", "command": command, "args": args,
                "agent": ["id": kind == "person" ? "person:cookie-import" : "heinzel:x", "name": "x", "kind": kind],
            ]
            let answer = await taker.answer(frame: try! JSONSerialization.data(withJSONObject: frame))!
            let out = try! JSONSerialization.jsonObject(with: answer) as! [String: Any]
            return out["result"] as? [String: Any] ?? out["error"] as! [String: Any]
        }
        /// The state of a list, or the code of a refusal.
        @Sendable func ask(
            _ command: String, _ profile: String? = nil, grant: String?, kind: String = "person", more: Bool = false
        ) async -> String {
            var args: [String: Any] = profile.map { ["profile": $0] } ?? [:]
            if let grant { args["grant"] = grant }
            if more { args["names"] = true }
            let said = await send(command, args, kind: kind)
            return said["state"] as? String ?? said["code"] as? String ?? "\(said.keys.sorted())"
        }
        @Sendable func press(_ args: [String: Any] = ["purpose": "list", "seconds": 100]) async -> String? {
            await send("cookies_consent", args)["grant"] as? String
        }
        func check(_ held: Bool, _ what: String) { precondition(held, what) }

        // Without a press in this app's own window nobody gets a list, and nothing looks at Chrome.
        for _ in 0..<3 { check(await ask("cookies_probe", grant: nil) == "[\"imports\", \"lists\"]", "the probe") }
        await taker.recover()
        let foreign = String(repeating: "f", count: 43)
        check(await ask("cookies_profiles", grant: nil) == "invalid", "profiles without a grant")
        check(await ask("cookies_sites", "Default", grant: nil) == "invalid", "sites without a grant")
        check(await ask("cookies_profiles", grant: foreign) == "ungranted", "profiles for a made-up grant")
        check(await ask("cookies_sites", "Default", grant: foreign) == "ungranted", "sites for a made-up grant")
        check(seen.dialogs.isEmpty, "a request for a list asked the person by itself")
        seen.allow = false
        check(await press() == nil && seen.dialogs == [ChromeCookieTaker.listDialog], "a Cancel gave a grant")
        seen.allow = true
        check(await send("cookies_consent", ["purpose": "list", "seconds": 100])["code"] as? String == "rate", "no pause after a Cancel")
        seen.now = now.addingTimeInterval(ChromeCookieTaker.cooldown)
        for args: [String: Any] in [
            ["purpose": "list"], ["purpose": "list", "seconds": 101], ["purpose": "list", "seconds": 100, "profile": "Default"],
            ["purpose": "list", "seconds": 100, "sites": [["site": "example.org", "cookies": 1, "kind": NSNull()]]],
        ] { check(await send("cookies_consent", args)["code"] as? String == "invalid", "a question for a list with more in it") }
        check(seen.dialogs.count == 1, "one of these brought a window up")
        seen.released = false
        check(await press() == nil && seen.dialogs.count == 1, "an unreleased build asked")
        seen.released = true
        let grant = await press()!
        check(seen.dialogs.last?.message == "Show the sites Chrome has sign-ins for?", "the question")
        check(await ask("cookies_profiles", grant: foreign) == "ungranted", "a press served another caller")
        check(await ask("cookies_profiles", grant: grant, kind: "heinzel") == "invalid", "an agent got a list")
        check(await ask("cookies_profiles", "Default", grant: grant) == "invalid", "a request for profiles with more in it")
        for profile in [nil, "../Default", "Profile 0", ""] {
            check(await ask("cookies_sites", profile, grant: grant) == "invalid", "a profile that is none")
        }
        check(await ask("cookies_sites", "Default", grant: grant, more: true) == "invalid", "a request for more than sites")
        seen.released = false
        check(await ask("cookies_profiles", grant: grant) == "failed", "an unreleased build looked at Chrome")
        seen.released = true
        check(gate.looks == 0, "a refused request looked at Chrome")

        // A grant opens what its question named: no list for an import's or a removal's, nothing else for a list's.
        let some: [[String: Any]] = [["site": "example.org", "cookies": 1, "kind": NSNull()]]
        let importing = await press(["purpose": "import", "profile": "Default", "sites": some, "seconds": 100])!
        check(await ask("cookies_profiles", grant: importing) == "ungranted", "an import's grant opened a list")
        let removing = await press(["purpose": "remove", "sites": some, "seconds": 100])!
        check(await ask("cookies_sites", "Default", grant: removing) == "ungranted", "a removal's grant opened a list")
        let gone: [String: Any] = ["grant": grant, "cookies": [["url": "https://example.org/", "name": "n"]]]
        check(await send("cookies_remove", gone)["code"] as? String == "invalid", "a list's grant removed a cookie")
        let bring: [String: Any] = ["grant": grant, "profile": "Default", "sites": ["example.org"]]
        check(await send("cookies_import", bring)["code"] as? String == "invalid" && seen.asked == 0, "a list's grant imported")

        // The page's grant outlives the question about its import, and ends when hz ends it or after five minutes.
        check(await ask("cookies_profiles", grant: grant) == "listed", "the profiles")
        check(await ask("cookies_sites", "Default", grant: grant) == "listed" && gate.looks == 2, "the sites")
        seen.now = seen.now.addingTimeInterval(ChromeCookieGrants.lifetime)
        check(await ask("cookies_sites", "Default", grant: grant) == "ungranted" && gate.looks == 2, "a grant past its time")
        let second = await press()!
        _ = await send("cookies_end", ["grant": second])
        check(await ask("cookies_profiles", grant: second) == "ungranted" && gate.looks == 2, "a grant that was ended")
        let third = await press()!
        let dialogs = seen.dialogs.count
        check(await ask("cookies_sites", "Profile 9", grant: third) == "missing", "a folder Chrome does not list")
        check(await ask("cookies_sites", "Profile 1", grant: third) == "listed", "a profile without cookies")
        let looks = gate.looks

        // macOS holds the read: hz hears so in time, the same request again does not start another read, and the probe
        // answers meanwhile. Once the person has allowed it, the next request reads anew.
        gate.closed = true
        async let first = ask("cookies_profiles", grant: third)
        while gate.looks == looks { try await Task.sleep(for: .milliseconds(5)) }
        check(await ask("cookies_probe", grant: nil) == "[\"imports\", \"lists\"]", "a probe waited for macOS")
        gate.late = true
        check(await first == "waiting", "a read that macOS holds was not told")
        check(await ask("cookies_profiles", grant: third) == "waiting" && gate.looks == looks + 1, "macOS was asked twice at once")
        gate.late = false
        async let next = ask("cookies_sites", "Default", grant: third)  // another list waits for its turn
        try await Task.sleep(for: .milliseconds(50))
        check(gate.looks == looks + 1, "two reads at once")
        gate.open()
        check(await next == "listed" && gate.looks == looks + 2, "the read after the person's answer")
        check(await ask("cookies_profiles", grant: third) == "listed" && gate.looks == looks + 3, "an old answer was given again")
        check(seen.asked == 0 && seen.dialogs.count == dialogs, "a list asked for Chrome's key or showed a dialog of its own")

        // macOS keeps the app out after the sites were listed: the import says so, and asks for no key.
        let closed = chrome.appending(path: "Default/Network").path
        guard geteuid() != 0 else { return }
        chmod(closed, 0)
        defer { chmod(closed, 0o755) }
        check(await ask("cookies_sites", "Default", grant: third) == "blocked", "a closed folder is a refusal")
        let grants = ChromeCookieGrants()
        let granted = grants.issue(purpose: .import, profile: "Default", sites: ["example.org"], now: now)
        do {
            _ = try ChromeCookieImport.prepare(
                ["grant": granted, "profile": "Default", "sites": ["example.org"]], grants: grants, rules: rules, chrome: chrome,
                password: { seen.password(Data()) }, now: now
            )
            preconditionFailure("an import read a closed folder")
        } catch ChromeCookieImport.Refusal.blocked {}
        check(seen.asked == 0, "it asked for Chrome's key nevertheless")
        let told = ChromeCookieTaker.failure(ChromeCookieImport.Refusal.blocked).message
        check(told.contains("System Settings, Privacy & Security, Files & Folders"), "where to allow it")
    }

    static func taker(chrome: URL, password: Data, now: Date, rules: ChromeCookieSites) async throws {
        let seen = Seen()
        seen.now = now
        let names = chrome.deletingLastPathComponent().appending(path: "app/names.json")
        let effects = ChromeCookieTaker.Effects(
            ask: { dialog, _ in seen.ask(dialog) },
            password: { seen.password(password) },
            write: { site, cookies in
                await seen.meanwhile?()
                seen.write(site, cookies)
                return []
            },
            remove: { cookies in
                await seen.undoing?()
                seen.remove(cookies)
                return cookies.count
            },
            held: { coming in seen.held(coming) },
            claim: { ChromeCookiePending.claim(names) },
            now: { seen.now },
            released: { seen.released },
            wait: { _ in try? await Task.sleep(for: .seconds(3600)) },  // the tests call `overdue` themselves
            loadPending: { seen.pending },
            savePending: { names in
                guard seen.keeps else { return false }
                seen.pending = names
                return true
            }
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
        check(try await done("cookies_probe", [:]) as? [String: Bool] == ["imports": true, "lists": true], "the probe")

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

        let all: Set<String> = ["sid", "pref", "__Host-token", "cart"]
        check(Set(seen.pending.map(\.name)) == all, "the names of an unacknowledged import are kept")

        // The answer did not reach Core: what was written is taken out again.
        await taker.undelivered(id: importID)
        check(Set(seen.removed.map(\.name)) == all && seen.pending.isEmpty, "an unanswered import is undone")
        seen.reset()

        /// One more granted import of both sites; its grant.
        func importAgain() async throws -> String {
            let token = try await done("cookies_consent", consent("import", sites))["grant"] as! String
            _ = try await done("cookies_import", ["grant": token, "profile": "Default", "sites": sites])
            return token
        }

        // Core acknowledged (its ledger is written): the import stays, whatever comes later.
        let kept = try await importAgain()
        check(try await refused("cookies_ack", ["grant": String(repeating: "x", count: 43)]) == "invalid", "another ack")
        check(try await done("cookies_ack", ["grant": kept]).isEmpty && seen.pending.isEmpty, "the acknowledgement")
        _ = try await done("cookies_end", ["grant": kept])
        await taker.overdue(grant: kept)
        check(seen.removed.isEmpty, "an acknowledged import stays")

        // A second import of the same sites that is taken back leaves the first one as it was.
        let over = try await importAgain()
        _ = try await done("cookies_end", ["grant": over])
        check(seen.removed.isEmpty && seen.browser.count == 4, "an earlier import went with a later one")
        seen.reset()

        // The end without an acknowledgement (Core refused the answer or stopped waiting): undone.
        let ended = try await importAgain()
        _ = try await done("cookies_end", ["grant": ended])
        check(Set(seen.removed.map(\.name)) == all && seen.pending.isEmpty, "an import that ended unacknowledged is undone")
        check(try await refused("cookies_ack", ["grant": ended]) == "invalid", "a late acknowledgement")
        seen.reset()

        // No acknowledgement in time (the asking program is gone): undone.
        let silent = try await importAgain()
        await taker.overdue(grant: silent)
        check(Set(seen.removed.map(\.name)) == all && seen.pending.isEmpty, "an import nobody acknowledged is undone")
        seen.reset()

        // The app ended before the acknowledgement: at its next start the kept names are taken out.
        seen.pending = [ChromeCookieTaker.Removal(url: "https://mail.example.org/", name: "sid")]
        await ChromeCookieTaker(rules: rules, chrome: chrome, effects: effects).recover()
        check(seen.removed.map(\.name) == ["sid"] && seen.pending.isEmpty, "a left-over import is undone at the start")
        seen.reset()

        // A new attach while an import is written, or waits for its acknowledgement, takes nothing out: the names on disk
        // are that import's own, not a left-over.
        let attached = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        seen.meanwhile = { await taker.recover() }
        _ = try await done("cookies_import", ["grant": attached, "profile": "Default", "sites": sites])
        seen.meanwhile = nil
        await taker.recover()
        check(seen.removed.isEmpty && Set(seen.pending.map(\.name)) == all, "a running import was cleaned up")
        _ = try await done("cookies_ack", ["grant": attached])
        seen.reset()

        // The person is signed in to one of the sites already. An import that is taken back leaves that as it was, and so
        // does a start after the app ended between the note and the first cookie.
        let own = ChromeCookieTaker.Removal(url: "https://mail.example.org/", name: "sid")
        seen.browser = [own: "the person's"]
        let taken = try await importAgain()
        check(seen.browser.count == 4 && seen.browser[own] == "Chrome's", "the import signs in as in Chrome")
        check(!seen.pending.contains(own) && seen.pending.count == 3, "a sign-in that was there is noted for the undo")
        _ = try await done("cookies_end", ["grant": taken])
        check(seen.browser == [own: "the person's"], "an import that was taken back signed the person out")
        seen.pending = Array(all.subtracting(["sid"])).map { .init(url: "https://example.org/", name: $0) }
        await ChromeCookieTaker(rules: rules, chrome: chrome, effects: effects).recover()
        check(seen.browser == [own: "the person's"] && seen.pending.isEmpty, "a start signed the person out")
        seen.reset()

        // The next import begins while the last one is still being taken back: it waits, and keeps its cookies and its note.
        let going = try await importAgain()
        let coming = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        let frame = try JSONSerialization.data(withJSONObject: [
            "id": "next", "command": "cookies_import", "agent": person,
            "args": ["grant": coming, "profile": "Default", "sites": sites],
        ] as [String: Any])
        seen.undoing = {
            seen.undoing = nil
            Task { _ = await taker.answer(frame: frame); seen.later = true }
            try? await Task.sleep(for: .milliseconds(200))
        }
        _ = try await done("cookies_end", ["grant": going])
        for _ in 0..<100 where !seen.later { try await Task.sleep(for: .milliseconds(20)) }
        check(seen.later && seen.browser.count == 4 && seen.pending.count == 4, "the next import lost its cookies or its note")
        _ = try await done("cookies_ack", ["grant": coming])
        seen.reset()

        // A second copy of the app: it takes a running import of the first for no left-over, and imports nothing itself.
        let second = ChromeCookieTaker(rules: rules, chrome: chrome, effects: effects)
        let first = try await importAgain()
        await second.recover()
        check(seen.removed.isEmpty && seen.browser.count == 4, "a second copy took a running import out")
        let ask: [String: Any] = ["id": "1", "command": "cookies_consent", "agent": person, "args": consent("import", sites)]
        let allowedThere = await second.answer(frame: try JSONSerialization.data(withJSONObject: ask))
        let there = (try JSONSerialization.jsonObject(with: allowedThere!) as! [String: Any])["result"] as! [String: Any]
        let there2: [String: Any] = ["id": "2", "command": "cookies_import", "agent": person,
                                     "args": ["grant": there["grant"]!, "profile": "Default", "sites": sites]]
        let asked = seen.asked
        let refusedThere = await second.answer(frame: try JSONSerialization.data(withJSONObject: there2))
        check(String(decoding: refusedThere!, as: UTF8.self).contains("Another copy of the Heinzel app"), "two at once")
        check(seen.asked == asked, "it asked for Chrome's key nevertheless")
        _ = try await done("cookies_ack", ["grant": first])
        check(seen.browser.count == 4 && seen.pending.isEmpty, "the first import stays")
        let free = ChromeCookiePending.claim(names)
        check(free != nil, "the file of the names is free again")
        free?()
        seen.reset()

        // What to undo can't be noted (a full disk): nothing is written.
        let unnoted = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        seen.keeps = false
        check(try await refused("cookies_import", ["grant": unnoted, "profile": "Default", "sites": sites]) == "failed",
              "an import nobody could undo")
        check(seen.writtenNames.isEmpty && seen.removed.isEmpty, "it wrote nothing")
        seen.keeps = true
        seen.reset()

        // An import still writing when Core has stopped waiting stops and takes back what it wrote.
        let slowly = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        seen.slowWrite = 60
        check(try await refused("cookies_import", ["grant": slowly, "profile": "Default", "sites": sites]) == "timeout",
              "a slow write was answered")
        check(!seen.removed.isEmpty && Set(seen.removed.map(\.name)) == seen.writtenNames && seen.pending.isEmpty,
              "what a slow import wrote is taken back")
        seen.slowWrite = 0
        seen.reset()
        let asksSoFar = seen.asked

        // An import grant removes nothing.
        let other = try await done("cookies_consent", consent("import", sites))["grant"] as! String
        let one: [[String: Any]] = [["url": "https://mail.example.org/", "name": "sid"]]
        check(try await refused("cookies_remove", ["grant": other, "cookies": one]) == "invalid", "an import grant removed")

        // A Keychain question that outlasts Core's wait writes nothing.
        seen.slowKeychain = 50
        check(try await refused("cookies_import", ["grant": other, "profile": "Default", "sites": sites]) == "timeout",
              "a late import wrote")
        check(seen.writtenNames.isEmpty && seen.asked == asksSoFar + 1, "nothing written")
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
        check(seen.asked == asksSoFar + 1, "a removal grant reads no key")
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
