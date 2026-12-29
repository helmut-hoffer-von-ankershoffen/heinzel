#if os(macOS)
import CryptoKit
import Foundation

/// The signed Mac app's end of the browser bridge for the person's Chrome cookie import (bead ei58y, ADR 0173).
///
/// Core sends bridge frames `{id, command, agent, args}`; this answers `{id, ok, result}` or `{id, ok, error}`. It
/// takes the person's cookie commands only, for the agent `person:cookie-import`:
///
///     cookies_probe   {}                                         -> {imports: true, lists}
///     cookies_consent {purpose: "list", seconds}                 -> {allowed: false} or {allowed: true, grant}
///     cookies_profiles {grant}                                   -> {state: "listed", profiles: [{id, name}]}
///     cookies_sites   {grant, profile}                           -> {state: "listed", sites: [{site, cookies}], skipped}
///                                                                   or, for both, {state} alone: why there is no list
///     cookies_consent {purpose, profile?, sites: [{site, cookies, kind}], seconds}
///                                                                -> {allowed: false} or {allowed: true, grant}
///     cookies_import  {grant, profile, sites}                    -> {sites: [{site, imported, skipped}], ledger}
///     cookies_ack     {grant}                                    -> {}   Core wrote its undo record of that import
///     cookies_remove  {grant, cookies: [{url, name}]}            -> {removed}
///     cookies_end     {grant}                                    -> {}
///
/// `lists` tells hz that this app knows the two commands for lists (`ChromeCookieList`); an hz from before ignores it.
/// The probe looks at nothing, so hz may send it at any time.
///
/// A list is shown only after a press in this app's own window, on every version of macOS. The person allows Heinzel at
/// Chrome's data, not every program that can reach this bridge, and site names tell which bank or clinic somebody uses.
/// The grant of that press goes back in the answer to whoever asked, and hz keeps no copy of it, so the next program that
/// asks brings the question up again and gets nothing by itself.
///
/// Who decides an import is the person, in this app's own dialog (`ask`): only its click issues a grant, and the grant is
/// bound to the purpose, the profile and the sites that dialog listed. `cookies_set` (cookie values from outside)
/// is refused always: this app reads Chrome's key and decrypts itself, and no value enters or leaves it over the
/// bridge. Every command for tabs is refused here too: the app takes those on a socket of its own (`BrowserAgentTaker`).
///
/// No cookie stays in the browser that Core has no undo record for: an import is taken out again unless Core
/// acknowledges it (`cookies_ack`, sent only after Core's ledger file is written). It is undone when the answer could
/// not be sent, when `cookies_end` comes without an acknowledgement (Core refused the answer or gave up waiting),
/// when no acknowledgement comes within `ackWait` (the asking program is gone), and at the next start when the app
/// ended in between: the names of what an import writes are kept in a private file until the acknowledgement. An
/// import that is not written within Core's own wait stops and takes back what it wrote.
actor ChromeCookieTaker {
    static let agent = "person:cookie-import"
    static let dialogSites = 25
    static let maxConsentSeconds = 100
    static let maxCookies = 500
    static let cooldown: TimeInterval = 10
    /// Core waits 60 seconds for an answer; an import that is not ready to write by then writes nothing.
    static let importDeadline: TimeInterval = 45
    /// An import still writing after this long stops and takes back what it wrote: Core has stopped waiting.
    static let writeDeadline: TimeInterval = 50
    /// Core waits 60 seconds for a list too; by then this app says that macOS has not answered yet.
    static let listDeadline: TimeInterval = 45
    /// How long Core has to acknowledge an import after its answer; it writes one small file in between.
    static let ackWait: TimeInterval = 15
    static let agentsAct = "Heinzels and other agents that use the built-in browser can then act as you on these sites."
    static let kinds = ["email": "email", "money": "bank or payments", "sign-in": "sign-in provider"]

    struct Failure: Error, Equatable {
        let code: String
        let message: String

        static let invalid = Failure(code: "invalid", message: "Invalid cookie hand-over.")
        static let noGrant = Failure(code: "invalid", message: "This cookie hand-over has no grant from the dialog.")
        static let unreleased = Failure(
            code: "failed", message: "Only the released, signed Heinzel app looks at Chrome's data; this build does not."
        )
        static let noTabs = Failure(code: "failed", message: "The Heinzel Mac app does not open tabs for agents.")
        static let noValues = Failure(
            code: "invalid", message: "The Heinzel Mac app takes no cookie values; it imports from Chrome itself."
        )
    }

    struct ConsentSite: Sendable, Equatable {
        let site: String
        let cookies: Int
        let kind: String?
    }

    struct Consent: Sendable, Equatable {
        let purpose: ChromeCookieGrants.Purpose
        let profile: String?
        let seconds: Int
        let sites: [ConsentSite]
    }

    /// What the native dialog shows.
    struct Dialog: Sendable, Equatable {
        let title: String
        let message: String
        let detail: String
        let confirm: String
    }

    struct Removal: Sendable, Equatable, Hashable {
        let url: String
        let name: String
    }

    /// Cookies of the browser that an import would replace: their names, and how to put them back as they were.
    /// `restore` leaves one alone that is no longer as the import wrote it: the site has given a newer one since.
    struct Held: Sendable {
        var names: Set<Removal> = []
        var restore: @Sendable () async -> Void = {}
    }

    /// Which cookies to put back once an import is taken back: those it replaced, where the browser still has the import's
    /// own. A site that has given a newer one since, or signed the person out, keeps its word.
    static func toPutBack(_ replaced: [(new: ChromeCookieImport.Cookie, old: HTTPCookie)], now: [HTTPCookie]) -> [HTTPCookie] {
        replaced.filter { pair in
            now.contains {
                $0.value == pair.new.value
                    && ChromeCookieImport.same($0, host: pair.new.host, name: pair.new.name, path: pair.new.path)
            }
        }.map(\.old)
    }

    /// Everything outside this type: the dialog, the Keychain, the browser's cookie store, the clock, and whether
    /// this running app is the released, signed one the Keychain's "Always Allow" may bind to.
    struct Effects: Sendable {
        var ask: @Sendable (Dialog, Int) async -> Bool
        var password: @Sendable () throws -> Data
        var write: @Sendable (_ site: String, _ cookies: [ChromeCookieImport.Cookie]) async -> Set<Int>
        var remove: @Sendable ([Removal]) async -> Int
        /// Those of these cookies the browser has already: the person's own sign-ins, or an earlier import's.
        var held: @Sendable ([ChromeCookieImport.Cookie]) async -> Held
        /// Take the names' file for this app alone and answer how to let it go; nil while another copy of the app has it.
        var claim: @Sendable () -> (@Sendable () -> Void)?
        var now: @Sendable () -> Date
        var released: @Sendable () -> Bool
        /// Wait this many seconds (the acknowledgement's time).
        var wait: @Sendable (TimeInterval) async -> Void
        /// The names of an import's cookies that Core has not acknowledged, kept across a restart of the app
        /// (a private file; names and places, never a value). Saving none forgets them.
        var loadPending: @Sendable () -> [Removal]
        /// False when they are not on disk; what was kept before is then still there.
        var savePending: @Sendable ([Removal]) -> Bool
        /// Does the read of a list, on a thread of its own: macOS may hold it until the person has answered.
        var look: @Sendable (@Sendable () -> ChromeCookieList.Answer) -> ChromeCookieList.Answer = { $0() }
    }

    private let rules: ChromeCookieSites?
    private let chrome: URL
    private let grants: ChromeCookieGrants
    private let effects: Effects
    private var asking = false
    /// An import is being written: its names are on disk, and the cookies are not a left-over of an earlier start.
    private var importing = false
    private var quietUntil = Date.distantPast
    /// The import Core has not acknowledged yet: the frame it answered, its grant, and what it wrote.
    private var unacknowledged: (id: String, grant: String, cookies: [Removal], held: Held)?
    /// Lets the file of the names go; set from the start of an import until it stays or is taken back.
    private var letGo: (@Sendable () -> Void)?
    /// An import is being taken back; the next one waits for it, since both change the same file and the same cookies.
    private var undoing: Task<Void, Never>?
    /// The read of a list that goes on now; macOS may hold it, also after hz was told so.
    private var reading: (number: Int, question: ChromeCookieList.Question, answer: Task<ChromeCookieList.Answer, Never>)?
    private var readings = 0

    init(rules: ChromeCookieSites?, chrome: URL, grants: ChromeCookieGrants = ChromeCookieGrants(), effects: Effects) {
        self.rules = rules
        self.chrome = chrome
        self.grants = grants
        self.effects = effects
    }

    // MARK: frames

    /// The answer frame to one frame of Core, or nil for a frame that is none of the bridge protocol.
    func answer(frame data: Data) async -> Data? {
        guard let frame = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              Set(frame.keys) == ["id", "command", "agent", "args"], let id = frame["id"] as? String,
              let command = frame["command"] as? String, let agent = frame["agent"] as? [String: Any],
              let args = frame["args"] as? [String: Any] else { return nil }
        var out: [String: Any] = ["id": id]
        do {
            guard command.hasPrefix("cookies_") else { throw Failure.noTabs }
            guard agent["id"] as? String == Self.agent, agent["kind"] as? String == "person" else {
                throw Failure.invalid
            }
            out["ok"] = true
            out["result"] = try await run(command, args, id: id)
        } catch {
            let failure = error as? Failure ?? Self.failure(error)
            out["ok"] = false
            out["result"] = nil
            out["error"] = ["code": failure.code, "message": failure.message]
        }
        return try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
    }

    /// The answer to the import `id` did not reach Core, so Core has no undo record: take its cookies out again.
    func undelivered(id: String) async {
        if unacknowledged?.id == id { await undo() }
    }

    /// No acknowledgement of the import under `grant` came in time: whoever asked is gone, so it is taken out again.
    func overdue(grant: String) async {
        if unacknowledged?.grant == grant { await undo() }
    }

    /// At the start: an import the app did not see acknowledged before it ended is taken out again. Never the one this
    /// app is writing or waits for: that has its own ways out (`undo`).
    func recover() async {
        guard !importing, unacknowledged == nil, undoing == nil, !effects.loadPending().isEmpty, let done = effects.claim() else { return }
        defer { done() }
        let left = effects.loadPending()  // read again: only now nobody else writes it
        _ = await effects.remove(left)
        guard !importing, unacknowledged == nil else { return }  // one began meanwhile and keeps its own names there
        _ = effects.savePending([])
    }

    private func undo() async {
        await undoing?.value
        guard let last = unacknowledged else { return }
        unacknowledged = nil
        let work = Task {
            // What the import brought goes; what it replaced is as it was, so the person stays signed in there.
            let brought = last.cookies.filter { !last.held.names.contains($0) }
            if !brought.isEmpty { _ = await effects.remove(brought) }
            await last.held.restore()
            _ = effects.savePending([])
        }
        undoing = work
        await work.value
        undoing = nil
        settled()
    }

    /// Let the file of the names go once nothing waits for it any more.
    private func settled() {
        guard !importing, unacknowledged == nil, undoing == nil else { return }
        letGo?()
        letGo = nil
    }

    static func failure(_ error: Error) -> Failure {
        let text: String
        switch error as? ChromeCookieImport.Refusal {
        case .notGranted: return .noGrant
        case .malformed, .badProfile, .badSite: return .invalid
        case .keychainMissing:
            text = "Chrome keeps no Safe Storage password in this Mac's Keychain; open Chrome once, then try again."
        case .keychainDenied: text = "macOS did not allow reading Chrome's key, so nothing was imported."
        case .keychain: text = "macOS could not read Chrome's key, so nothing was imported."
        case .noDatabase: text = "This Chrome profile has no cookie file, so nothing was imported."
        case .oldDatabase: text = "This Chrome profile's cookie file is from an old Chrome; update Chrome, then try again."
        case .blocked:
            text = "macOS keeps Heinzel out of Chrome's data, so nothing was imported. Allow it in System Settings, "
                + "Privacy & Security, Files & Folders, then try again."
        case .unreadableDatabase, .none:
            text = "Chrome's cookie file could not be read just now, so nothing was imported. Open Chrome, quit it, then try again."
        }
        return Failure(code: "failed", message: text)
    }

    // MARK: commands

    private func run(_ command: String, _ args: [String: Any], id: String) async throws -> [String: Any] {
        switch command {
        case "cookies_probe":
            guard args.isEmpty else { throw Failure.invalid }
            return ["imports": true, "lists": rules != nil && effects.released()]
        case "cookies_profiles":
            guard Set(args.keys) == ["grant"], let grant = args["grant"] as? String else { throw Failure.invalid }
            return try await list(.profiles, grant: grant)
        case "cookies_sites":
            guard Set(args.keys) == ["grant", "profile"], let grant = args["grant"] as? String,
                  let profile = args["profile"] as? String, ChromeCookieImport.isProfile(profile) else { throw Failure.invalid }
            return try await list(.sites(profile), grant: grant)
        case "cookies_consent": return try await consent(args)
        case "cookies_import": return try await importCookies(args, id: id)
        case "cookies_remove": return try await remove(args)
        case "cookies_ack":
            guard Set(args.keys) == ["grant"], let grant = args["grant"] as? String else { throw Failure.invalid }
            // Core's ledger holds this import now: it stays, and its names are forgotten here.
            guard unacknowledged?.grant == grant else { throw Failure.noGrant }
            unacknowledged = nil
            _ = effects.savePending([])
            settled()
            return [:]
        case "cookies_end":
            guard Set(args.keys) == ["grant"], let grant = args["grant"] as? String else { throw Failure.invalid }
            // The end of an import nobody acknowledged: Core refused its answer or stopped waiting.
            if unacknowledged?.grant == grant { await undo() }
            grants.end(grant)
            return [:]
        case "cookies_set": throw Failure.noValues
        default: throw Failure.invalid
        }
    }

    /// Chrome's profiles or a profile's sites, for the grant of a press that is still good. One read at a time, away from
    /// this actor: while macOS holds it, a second request for the same waits for the same read, so the person is never
    /// asked twice at once, and the probe answers.
    private func list(_ question: ChromeCookieList.Question, grant: String) async throws -> [String: Any] {
        guard let rules, effects.released() else { throw Failure.unreleased }
        guard grants.shows(grant, now: effects.now()) else { return ["state": "ungranted"] }
        let read: Task<ChromeCookieList.Answer, Never>
        if let reading, reading.question == question {
            read = reading.answer
        } else {
            readings += 1
            let number = readings, before = reading?.answer, look = effects.look, chrome = chrome, now = effects.now()
            read = Task {
                _ = await before?.value
                let answer = await withCheckedContinuation { done in
                    DispatchQueue.global(qos: .userInitiated).async {
                        done.resume(returning: look { ChromeCookieList.answer(question, chrome: chrome, rules: rules, now: now) })
                    }
                }
                self.ended(number)
                return answer
            }
            reading = (number, question, read)
        }
        let wait = effects.wait
        let (answers, first) = AsyncStream.makeStream(of: ChromeCookieList.Answer.self)
        Task { first.yield(await read.value) }
        let late = Task {
            await wait(Self.listDeadline)
            first.yield(.waiting)
        }
        defer { late.cancel() }
        for await answer in answers { return answer.wire }
        return ChromeCookieList.Answer.waiting.wire
    }

    /// A read that ended is no answer to a later request: the person may have allowed it meanwhile.
    private func ended(_ number: Int) {
        if reading?.number == number { reading = nil }
    }

    private func consent(_ args: [String: Any]) async throws -> [String: Any] {
        guard let rules else {
            throw Failure(code: "failed", message: "This Heinzel app has no list of site names, so it imports nothing.")
        }
        guard let request = Self.consentRequest(args, rules: rules) else {
            throw Failure(code: "invalid", message: "Invalid cookie consent.")
        }
        if request.purpose == .list, !effects.released() { throw Failure.unreleased }
        if request.purpose == .import, !effects.released() {
            throw Failure(
                code: "failed",
                message: "Only the released, signed Heinzel app reads Chrome's key; this build does not, so nothing was imported."
            )
        }
        if asking { throw Failure(code: "rate", message: "The app is already asking about cookies.") }
        if effects.now() < quietUntil {
            throw Failure(code: "rate", message: "The app asks about cookies again in a few seconds.")
        }
        asking = true
        if request.purpose != .list { grants.clear() }  // a new question ends an earlier grant to change something
        let allowed = await effects.ask(Self.dialog(request), request.seconds)
        asking = false
        guard allowed else {
            quietUntil = effects.now().addingTimeInterval(Self.cooldown)  // no loop of questions after a Cancel
            return ["allowed": false]
        }
        let token = grants.issue(
            purpose: request.purpose, profile: request.profile, sites: request.sites.map(\.site), now: effects.now()
        )
        return ["allowed": true, "grant": token]
    }

    private func importCookies(_ args: [String: Any], id: String) async throws -> [String: Any] {
        guard let rules, effects.released(), !importing else { throw Failure.noGrant }
        if letGo == nil {
            guard let claimed = effects.claim() else {
                throw Failure(code: "rate", message: "Another copy of the Heinzel app is importing. Try again in a minute.")
            }
            letGo = claimed
        }
        importing = true
        defer {
            importing = false
            settled()
        }
        let started = effects.now()
        let late = Failure(code: "timeout", message: "The import took too long, so nothing was imported. Try again.")
        let (request, outcome) = try ChromeCookieImport.prepare(
            args, grants: grants, rules: rules, chrome: chrome, password: effects.password, now: started
        )
        guard effects.now().timeIntervalSince(started) <= Self.importDeadline else { throw late }
        await undo()  // an earlier import nobody acknowledged does not stay once a granted one follows
        // The names of everything this import may bring are on disk before the first cookie is; what is there already is
        // not among them, so a start after a crash never signs the person out of a site they were signed in to.
        let coming = request.sites.flatMap { outcome.cookies[$0] ?? [] }
        let planned = coming.map { Removal(url: $0.url, name: $0.name) }
        let held = await effects.held(coming)
        guard effects.savePending(planned.filter { !held.names.contains($0) }) else {
            throw Failure(code: "failed", message: "The app could not note what to undo, so nothing was imported.")
        }
        var refused: [String: Set<Int>] = [:]
        var written: [Removal] = []
        for site in request.sites {
            guard let cookies = outcome.cookies[site], !cookies.isEmpty else { continue }
            let failed = await effects.write(site, cookies).intersection(cookies.indices)
            refused[site] = failed
            written += cookies.enumerated().filter { !failed.contains($0.offset) }
                .map { Removal(url: $0.element.url, name: $0.element.name) }
            guard effects.now().timeIntervalSince(started) <= Self.writeDeadline else {
                unacknowledged = (id, request.grant, written, held)
                await undo()
                throw late
            }
        }
        unacknowledged = (id, request.grant, written, held)
        // Not on disk: the planned names are, and they cover these.
        _ = effects.savePending(written.filter { !held.names.contains($0) })
        let grant = request.grant, wait = effects.wait
        Task { [weak self] in
            await wait(Self.ackWait)
            await self?.overdue(grant: grant)
        }
        return ChromeCookieImport.answer(sites: request.sites, outcome: outcome, refused: refused)
    }

    private func remove(_ args: [String: Any]) async throws -> [String: Any] {
        guard let rules, Set(args.keys) == ["grant", "cookies"], let grant = args["grant"] as? String,
              let items = args["cookies"] as? [[String: Any]], (1...Self.maxCookies).contains(items.count)
        else { throw Failure.invalid }
        var removals: [Removal] = []
        var sites: Set<String> = []
        for item in items {
            guard Set(item.keys) == ["url", "name"], let url = item["url"] as? String, let name = item["name"] as? String,
                  name.utf8.count <= ChromeCookieImport.valueLimit, let host = Self.host(ofURL: url),
                  let site = rules.site(of: host) else { throw Failure(code: "invalid", message: "Invalid cookie removal.") }
            removals.append(Removal(url: url, name: name))
            sites.insert(site)
        }
        guard grants.covers(grant, removing: sites, now: effects.now()) else { throw Failure.noGrant }
        return ["removed": await effects.remove(removals)]
    }

    // MARK: shapes and words

    /// The host of `http(s)://host/path` in Core's ledger alphabet, or nil.
    static func host(ofURL url: String) -> String? {
        guard url.utf8.count <= 2048 else { return nil }
        for scheme in ["https://", "http://"] where url.hasPrefix(scheme) {
            let rest = url.dropFirst(scheme.count)
            guard let slash = rest.firstIndex(of: "/") else { return nil }
            let host = String(rest[..<slash])
            return ChromeCookieImport.isSiteName(host) ? host : nil
        }
        return nil
    }

    /// The path of such a url, from its first slash.
    static func path(ofURL url: String) -> String {
        guard let scheme = url.range(of: "://"), let slash = url[scheme.upperBound...].firstIndex(of: "/") else {
            return "/"
        }
        return String(url[slash...])
    }

    /// The checked consent request, or nil: exact keys, a known purpose, an import with its profile, 1 to 25
    /// different sites that are each a registrable domain, sensitive ones first. One to show lists names no site.
    static func consentRequest(_ args: [String: Any], rules: ChromeCookieSites) -> Consent? {
        if args["purpose"] as? String == ChromeCookieGrants.Purpose.list.rawValue {
            guard Set(args.keys) == ["purpose", "seconds"], let seconds = args["seconds"] as? Int,
                  (1...maxConsentSeconds).contains(seconds) else { return nil }
            return Consent(purpose: .list, profile: nil, seconds: seconds, sites: [])
        }
        var keys: Set<String> = ["purpose", "seconds", "sites"]
        if args["profile"] != nil { keys.insert("profile") }
        guard Set(args.keys) == keys, let purpose = (args["purpose"] as? String).flatMap(ChromeCookieGrants.Purpose.init),
              let seconds = args["seconds"] as? Int, (1...maxConsentSeconds).contains(seconds),
              let items = args["sites"] as? [[String: Any]], (1...dialogSites).contains(items.count) else { return nil }
        let profile = args["profile"] as? String
        if args["profile"] != nil { guard let profile, ChromeCookieImport.isProfile(profile) else { return nil } }
        guard (purpose == .import) == (profile != nil) else { return nil }
        var sites: [ConsentSite] = []
        for item in items {
            guard Set(item.keys) == ["cookies", "kind", "site"], let site = item["site"] as? String,
                  ChromeCookieImport.isSiteName(site), rules.site(of: site) == site,
                  !sites.contains(where: { $0.site == site }), let cookies = item["cookies"] as? Int,
                  (0...100_000).contains(cookies) else { return nil }
            let kind = item["kind"] as? String
            guard item["kind"] is NSNull || kind.map({ kinds[$0] != nil }) == true else { return nil }
            sites.append(ConsentSite(site: site, cookies: cookies, kind: kind))
        }
        sites.sort { ($0.kind == nil ? 1 : 0, $0.site) < ($1.kind == nil ? 1 : 0, $1.site) }
        return Consent(purpose: purpose, profile: profile, seconds: seconds, sites: sites)
    }

    /// The question before any list.
    static let listDialog = Dialog(
        title: "Sites from Chrome", message: "Show the sites Chrome has sign-ins for?",
        detail: [
            "Heinzel then lists your Chrome profiles, their sites and how many cookies each site has, for five minutes and "
                + "only for the page or terminal that asked. It shows no cookie and imports nothing.",
            "macOS may ask too, or block Heinzel until you allow it in System Settings, Privacy & Security, Files & Folders. "
                + "Heinzel can then read all of Chrome's data until you switch it off there again.",
            "Only allow this if you just asked for it yourself.",
        ].joined(separator: "\n\n"),
        confirm: "Show"
    )

    /// The words of the dialog: every site the grant covers, its count and kind, and what the import means.
    static func dialog(_ consent: Consent) -> Dialog {
        if consent.purpose == .list { return listDialog }
        let shown = consent.sites.map { item in
            "\(item.site): \(item.cookies == 1 ? "1 cookie" : "\(item.cookies) cookies")"
                + (item.kind.flatMap { kinds[$0] }.map { " (\($0))" } ?? "")
        }
        let count = consent.sites.count == 1 ? "1 site" : "\(consent.sites.count) sites"
        guard consent.purpose == .import else {
            return Dialog(
                title: "Remove imported sign-ins", message: "Remove the imported sign-ins of \(count)?",
                detail: (["From the built-in browser:"] + shown + [
                    "", "You are signed out of these sites there.", "Only allow this if you just asked for it yourself.",
                ]).joined(separator: "\n"),
                confirm: "Remove"
            )
        }
        let sensitive = consent.sites.filter { $0.kind != nil }.count
        var detail = ["From Chrome\(consent.profile.map { " (profile \($0))" } ?? "") into the built-in browser only:"]
        detail += shown
        detail += ["", "You are then signed in there as in Chrome. \(agentsAct)"]
        if sensitive > 0 {
            detail.append("\(sensitive == 1 ? "1 site reaches" : "\(sensitive) sites reach") email, money or other accounts.")
        }
        detail += [
            "macOS then asks for Chrome's key and names Heinzel. Heinzel decrypts these cookies itself; the key and "
                + "the cookie values leave this app for nothing but its own built-in browser.",
            "If you ever chose \u{201C}Always Allow\u{201D} for Python on \u{201C}Chrome Safe Storage\u{201D}, remove Python "
                + "there: Keychain Access, login, Chrome Safe Storage, Access Control.",
            "Only allow this if you just started this import yourself.",
        ]
        return Dialog(
            title: "Import sign-ins from Chrome", message: "Import Chrome sign-ins for \(count)?",
            detail: detail.joined(separator: "\n"), confirm: "Import"
        )
    }

    /// Whether this build may ask for Chrome's key: Developer ID signed, hardened runtime, and none of the
    /// entitlements that let other code run or attach under its identity. A Debug or ad-hoc build is bound to its
    /// code hash only and a debugger of the same user may attach to it, so it never asks.
    static func released(developerID: Bool, hardenedRuntime: Bool, entitlements: [String: Any]) -> Bool {
        let open = [
            "com.apple.security.get-task-allow", "com.apple.security.cs.disable-library-validation",
            "com.apple.security.cs.allow-dyld-environment-variables", "com.apple.security.cs.allow-unsigned-executable-memory",
            "com.apple.security.cs.disable-executable-page-protection", "com.apple.security.cs.debugger",
        ]
        return developerID && hardenedRuntime && !open.contains { entitlements[$0] as? Bool == true }
    }
}

/// What answers hz's commands behind one of the app's sockets: the cookie import, or the tabs of agents.
protocol BridgeTaker: Sendable {
    /// Before the first frame of a service.
    func recover() async
    /// The answer to one frame; nil when there is nothing to answer.
    func answer(frame data: Data) async -> Data?
    /// The answer to this command never reached hz.
    func undelivered(id: String) async
}

extension ChromeCookieTaker: BridgeTaker {}

/// The app's end of the socket to Core: a token for each attach, the proof that both sides know it, and dialling again.
///
/// The token goes to Core over `hz ui attach`, whose control socket only this person can reach, and never over the port:
/// whoever listens there while hz is down sees random values. Core proves first that it knows the token, for this one
/// connection and this port; only then does the app prove the same, and only then does it answer anything. The app has
/// two: one for the cookie import, and one with the place `tabs`, a token and a taker of its own for agents (ADR 0162).
@MainActor
final class ChromeCookieSocket {
    nonisolated static let path = "api/browser-bridge"
    nonisolated static let hello = "hz-browser-bridge"
    nonisolated static let version = 1

    private let taker: () -> any BridgeTaker
    /// Which place of the bridge this socket asks for; none is the cookie import's.
    private let place: String?
    /// How many seconds the other side has to prove itself; one that says nothing does not hold the app.
    private let patience: Double
    /// A socket that is refused or finds no service is tried again after `pause` seconds, `quick` times in a row: a
    /// restart of the service takes less than a minute, and Core keeps the app's place for the first seconds. After
    /// that every `rest` seconds.
    private let again: (quick: Int, pause: Double, rest: Double)
    private var token = ""
    /// The token and the service of the socket that is open now.
    private var live: (token: String, origin: URL)?
    private var session: Task<Void, Never>?

    /// `taker` is made at the first connection, not before: it reads the site list and this app's signature.
    init(
        patience: Double = 5, again: (quick: Int, pause: Double, rest: Double) = (60, 1, 30),
        place: String? = nil, taker: @escaping () -> any BridgeTaker
    ) {
        self.patience = patience
        self.again = again
        self.place = place
        self.taker = taker
    }

    nonisolated static func random() -> String {
        SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Whether Core serves this app now.
    var isOpen: Bool { live != nil }

    /// The token for the next attach: a new one, so an earlier one is worth nothing afterwards; the one in use while the
    /// socket is open, since Core takes no other then.
    func offer() -> String {
        token = live?.token ?? Self.random()
        return token
    }

    /// Serve the service at `origin`, which took the token last offered; a newer call replaces an older one. When its
    /// socket ends it is opened again, since a service that restarts itself hands the token on.
    func connect(origin: URL) {
        if let live, live.token == token, live.origin == origin { return }
        session?.cancel()
        live = nil
        guard var parts = URLComponents(url: origin.appending(path: Self.path), resolvingAgainstBaseURL: false),
              parts.host == "127.0.0.1", parts.scheme == "http", let port = parts.port else { return }
        parts.scheme = "ws"
        guard let url = parts.url else { return }
        var request = URLRequest(url: url)
        request.setValue("http://127.0.0.1:\(port)", forHTTPHeaderField: "Origin")
        let token = token, taker = taker(), patience = patience, again = again
        let hello = Hello(place: place, token: token, where: "127.0.0.1:\(port)")
        let opened: @MainActor @Sendable () -> Void = { [weak self] in self?.opened(token, origin) }
        let ended: @MainActor @Sendable () -> Void = { [weak self] in self?.live = nil }
        session = Task {
            await taker.recover()
            var refused = 0
            while !Task.isCancelled {
                let served = await Self.serve(
                    request, as: hello, taker: taker, patience: patience, opened: opened
                )
                if !Task.isCancelled { ended() }
                refused = served ? 0 : refused + 1
                try? await Task.sleep(for: .seconds(refused < again.quick ? again.pause : again.rest))
            }
        }
    }

    private func opened(_ token: String, _ origin: URL) {
        if !Task.isCancelled { live = (token, origin) }
    }

    /// That `side` (`hz` or `app`) knows `token`, for this one connection; the same as `proof` in `_browser_bridge.py`.
    nonisolated static func proof(_ token: String, _ side: String, _ place: String, _ theirs: String, _ ours: String) -> String {
        let said = ["heinzel-cookie-bridge-v1", side, place, theirs, ours].joined(separator: "\n")
        return HMAC<SHA256>.authenticationCode(for: Data(said.utf8), using: SymmetricKey(data: Data(token.utf8)))
            .map { String(format: "%02x", $0) }.joined()
    }

    /// One session for all tries: one for each is never given back, about 10 KB, all day while there is no hz.
    private nonisolated static let tries = URLSession(configuration: .ephemeral)

    /// Who dials: the place it asks for, the token it proves and the port the proof is bound to.
    struct Hello: Sendable {
        let place: String?
        let token: String
        let `where`: String
    }

    /// Serve one socket until it ends; whether Core proved itself and took this app.
    nonisolated static func serve(
        _ request: URLRequest, as hello: Hello, taker: any BridgeTaker, patience: Double,
        opened: @MainActor @Sendable () -> Void
    ) async -> Bool {
        let socket = tries.webSocketTask(with: request)
        socket.maximumMessageSize = 1 << 20
        socket.resume()
        // Waiting for a frame doesn't end with the task: only closing the socket ends it, and frees the app's place at hz.
        return await withTaskCancellationHandler {
            let served = await talk(over: socket, as: hello, taker: taker, patience: patience, opened: opened)
            socket.cancel(with: .goingAway, reason: nil)
            return served
        } onCancel: {
            socket.cancel(with: .goingAway, reason: nil)
        }
    }

    private nonisolated static func talk(
        over socket: URLSessionWebSocketTask, as me: Hello, taker: any BridgeTaker, patience: Double,
        opened: @MainActor @Sendable () -> Void
    ) async -> Bool {
        let late = Task {
            try await Task.sleep(for: .seconds(patience))
            socket.cancel(with: .goingAway, reason: nil)
        }
        defer { late.cancel() }
        func say(_ frame: [String: Any]) async -> Bool {
            guard let data = try? JSONSerialization.data(withJSONObject: frame) else { return false }
            return (try? await socket.send(.string(String(decoding: data, as: UTF8.self)))) != nil
        }
        func hear() async -> [String: Any] {
            guard case let .string(text)? = try? await socket.receive() else { return [:] }
            return (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? [:]
        }
        let nonce = random()
        var first: [String: Any] = ["hello": hello, "version": version, "nonce": nonce]
        first["place"] = me.place
        guard await say(first) else { return false }
        let answer = await hear()
        guard Set(answer.keys) == ["nonce", "proof"], let theirs = answer["nonce"] as? String,
              let shown = answer["proof"] as? String, shown == proof(me.token, "hz", me.where, nonce, theirs),
              await say(["proof": proof(me.token, "app", me.where, nonce, theirs)]) else { return false }
        let ready = await hear()
        guard ready["ready"] as? Bool == true, ready["version"] as? Int == version else { return false }
        late.cancel()
        await opened()
        await withTaskGroup(of: Void.self) { commands in
            // Each command answers on its own, so a probe is not held up by an open dialog.
            while !Task.isCancelled, case let .string(text)? = try? await socket.receive() {
                let frame = Data(text.utf8)
                commands.addTask {
                    guard let reply = await taker.answer(frame: frame) else { return }
                    do {
                        try await socket.send(.string(String(decoding: reply, as: UTF8.self)))
                    } catch {
                        // Core never saw this answer, so it has no undo record: take an import out again.
                        let id = ((try? JSONSerialization.jsonObject(with: reply)) as? [String: Any])?["id"] as? String
                        if let id { await taker.undelivered(id: id) }
                    }
                }
            }
            commands.cancelAll()
        }
        return true
    }
}

/// The names of an import nobody acknowledged yet, in a private file: names and places, never a value.
enum ChromeCookiePending {
    /// Where the names of an unacknowledged import wait across a restart: this person's Application Support, 0600.
    static func pendingFile() -> URL? {
        guard let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
            return nil
        }
        return folder.appending(path: Bundle.main.bundleIdentifier ?? "team.heinzel.apple")
            .appending(path: "chrome-cookie-import-pending.json")
    }

    static func load(from place: URL? = pendingFile()) -> [ChromeCookieTaker.Removal] {
        guard let file = place, let data = try? Data(contentsOf: file), data.count <= 4 << 20,
              let items = (try? JSONSerialization.jsonObject(with: data)) as? [[String: String]] else { return [] }
        return items.compactMap { item in
            guard let url = item["url"], let name = item["name"], ChromeCookieTaker.host(ofURL: url) != nil else { return nil }
            return ChromeCookieTaker.Removal(url: url, name: name)
        }
    }

    /// Whether the names are on disk now; if not, those kept before still are. No names: the file goes.
    static func save(_ removals: [ChromeCookieTaker.Removal], in place: URL? = pendingFile()) -> Bool {
        guard let file = place else { return false }
        let manager = FileManager.default
        guard !removals.isEmpty else {
            try? manager.removeItem(at: file)
            return !manager.fileExists(atPath: file.path)
        }
        let folder = file.deletingLastPathComponent()
        let fresh = folder.appending(path: ".\(file.lastPathComponent).\(UUID().uuidString)")
        let items = removals.map { ["url": $0.url, "name": $0.name] }
        guard let data = try? JSONSerialization.data(withJSONObject: items),
              (try? manager.createDirectory(at: folder, withIntermediateDirectories: true)) != nil,
              manager.createFile(atPath: fresh.path, contents: nil, attributes: [.posixPermissions: 0o600]),
              let handle = try? FileHandle(forWritingTo: fresh) else { return false }
        defer { try? manager.removeItem(at: fresh) }  // nothing is left of it after the rename
        guard (try? handle.write(contentsOf: data)) != nil, (try? handle.synchronize()) != nil,
              (try? handle.close()) != nil else { return false }
        return rename(fresh.path, file.path) == 0
    }

    /// Take the file for this process alone, by a lock beside it that ends with the process; nil while another copy of
    /// the app has it. The answer lets it go.
    static func claim(_ place: URL? = pendingFile()) -> (@Sendable () -> Void)? {
        guard let file = place else { return nil }
        let folder = file.deletingLastPathComponent()
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let lock = open(folder.appending(path: "\(file.lastPathComponent).lock").path, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0o600)
        guard lock >= 0 else { return nil }
        guard flock(lock, LOCK_EX | LOCK_NB) == 0 else {
            close(lock)
            return nil
        }
        return { close(lock) }
    }
}
#endif
