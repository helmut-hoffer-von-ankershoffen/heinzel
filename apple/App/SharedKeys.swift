#if os(macOS)
import CryptoKit
import Foundation
import Security

/// An AI's API key on all Macs of one person, through iCloud Keychain (ADR 0212). The key lies only there and in each
/// Mac's own login keychain. It passes from one to the other inside this signed app and over the standard input of
/// `hz system credential set`: never to a page (beyond the one it was typed into), a port, an argument, a file or a
/// log. What a page gets are facts: from which Mac, when, and which Macs hold a copy.
///
/// Every Mac writes only its own facts, so two of them never overwrite each other. A key that is taken back stays named
/// as ended, without a value: a Mac that slept meanwhile still finds that out.

/// Where hz keeps the key of one AI, as `hz ai access key-place` answers: never what a page or another Mac says.
struct SharedKeyPlace: Codable, Equatable, Sendable {
    let option: String
    let title: String
    let service: String
    let name: String
    /// Whether it is in this Mac's own keychain, where the app can ask for it.
    let keychain: Bool
}

/// The key the Macs may take now, without the key.
struct SharedKeyOffer: Codable, Equatable, Sendable {
    let key: UUID
    let option: String
    let mac: String
    let from: String
    let at: Date
}

/// A key that was taken back: every Mac that took it removes its copy.
struct SharedKeyEnd: Codable, Equatable, Sendable {
    let key: UUID
    let option: String
    let from: String
    let at: Date
}

/// What one Mac says about its own copy.
struct SharedKeyCopy: Codable, Equatable, Sendable {
    enum State: String, Codable, Sendable {
        /// It works with the shared key.
        case uses
        /// It removed its copy after the key was taken back.
        case gone
        /// Another key was typed there since; that one is not touched.
        case own
    }

    let mac: String
    let name: String
    let option: String
    let key: UUID
    var state: State
    var at: Date
    /// When this Mac's keychain entry was last written: a later time means that another key is there now.
    var written: Date?
    /// When hz was done with a take whose entry the login keychain didn't show: one written later is another key.
    var done: Date?
}

/// The two shelves in iCloud Keychain: facts are read all the time, a key only at a press.
enum SharedKeyShelf: String, Sendable {
    case facts = "team.heinzel.ai-key.facts.v1"
    case keys = "team.heinzel.ai-key.keys.v1"
}

protocol SharedKeyStore: Sendable {
    func all(_ shelf: SharedKeyShelf) throws -> [String: Data]
    func read(_ account: String, _ shelf: SharedKeyShelf) throws -> Data?
    func write(_ account: String, _ data: Data, _ shelf: SharedKeyShelf) throws
    func remove(_ account: String, _ shelf: SharedKeyShelf) throws
}

/// This Mac's login keychain, where hz keeps the key.
protocol SharedKeyLogin: Sendable {
    /// When the entry was last written; nil only where there is none, an error where macOS doesn't say. It asks nothing
    /// for this.
    func written(_ place: SharedKeyPlace) throws -> Date?
    /// The key itself: macOS asks for the login password first, because hz wrote the entry and not this app.
    func key(_ place: SharedKeyPlace) throws -> Data
}

enum SharedKeyProblem: String, Error, Equatable, Sendable {
    /// This app's build can't use iCloud Keychain.
    case build
    /// iCloud Keychain didn't answer or didn't take it.
    case cloud
    /// macOS's question was answered with no.
    case refused
    /// macOS doesn't say whether a key is in the login keychain: nothing is concluded from that.
    case keychain
    /// There is no key on this Mac to hand on: type it here once.
    case type
    /// hz keeps this Mac's keys outside the login keychain: there the app can't tell whose key it is, nor remove it.
    case elsewhere
    /// The other Mac's key hasn't arrived here yet.
    case arriving
    /// It was taken back, or replaced, before the press.
    case ended
    /// hz on this Mac didn't take or remove it.
    case hz
    /// Not the person's own press, or an old one.
    case press
}

/// One press of the person, good for one act, once, for a short time.
struct SharedKeyPress {
    enum Act: String { case share, take, back, everywhere }
    static let lasts: TimeInterval = 60
    /// One click reaches the app twice, as it goes down and as it is done: the second is no press of its own.
    static let apart: TimeInterval = 1

    private var open: [UUID: (act: Act, option: String, at: Date)] = [:]
    private var last: Date?

    mutating func pressed(_ act: Act, option: String, at now: Date) -> UUID? {
        if let last, (0..<Self.apart).contains(now.timeIntervalSince(last)) { return nil }
        last = now
        open = open.filter { now.timeIntervalSince($0.value.at) < Self.lasts }
        let id = UUID()
        open[id] = (act, option, now)
        return id
    }

    mutating func take(_ id: UUID?, _ act: Act, option: String, at now: Date) -> Bool {
        guard let id, let found = open.removeValue(forKey: id) else { return false }
        let age = now.timeIntervalSince(found.at)
        return found.act == act && found.option == option && age >= 0 && age < Self.lasts
    }
}

@MainActor
final class SharedKeys {
    struct Machine: Sendable {
        let id: String
        let name: String
    }

    /// Runs the installed hz with arguments and, for a key, its standard input; nil when it can't be run.
    typealias Run = (_ arguments: [String], _ input: Data?) async -> (status: Int32, output: Data)?

    private let store: any SharedKeyStore
    private let login: any SharedKeyLogin
    private let machine: Machine
    private let run: Run
    private let now: () -> Date
    private var places: [String: (place: SharedKeyPlace, at: Date)] = [:]
    private var press = SharedKeyPress()
    private var settling = false
    // What iCloud Keychain refused is never only skipped: it is remembered here, counts at once, and each look tries again.
    /// This Mac's lines that it didn't take yet, by AI; nil for a line that it didn't remove.
    private var unlisted: [String: SharedKeyCopy?] = [:]
    /// The keys that it didn't remove yet, by AI: their accounts.
    private var undropped: [String: Set<String>] = [:]
    /// The offers that it refused, by key, with the offer before each: it may have such a one all the same.
    private var refused: [UUID: SharedKeyOffer?] = [:]
    /// This Mac's lines from before a taking back that iCloud Keychain stopped, by AI: whether its key is still shared is
    /// known only when iCloud Keychain can be read again.
    private var stopped: [String: SharedKeyCopy] = [:]

    init(store: any SharedKeyStore, login: any SharedKeyLogin, machine: Machine, now: @escaping () -> Date = { .now },
         run: @escaping Run) {
        self.store = store
        self.login = login
        self.machine = machine
        self.now = now
        self.run = run
    }

    // MARK: what the page is told

    /// Facts only: no key, no credential's name.
    struct Facts: Codable, Equatable {
        struct Offer: Codable, Equatable {
            let from: String
            let at: Date
            /// This Mac shared it.
            let mine: Bool
            /// This Mac works with it.
            let used: Bool
            /// It was shared after the key this Mac has was written, so it is offered here.
            let newer: Bool
        }

        struct Copy: Codable, Equatable {
            enum State: String, Codable {
                case uses
                /// It still works with a key from before the one offered now.
                case older
                /// Its key was taken back, and it hasn't removed its copy yet.
                case waits
                case gone, own
            }
            let name: String
            let here: Bool
            let state: State
            let at: Date
        }

        var offer: Offer?
        var copies: [Copy]
        /// Whether hz keeps the key in this Mac's login keychain; else no key is shared from here or taken.
        var readable: Bool
        /// Whether a key is in this Mac's keychain.
        var here: Bool
    }

    func facts(option: String) async throws -> Facts {
        let place = try await place(option)
        await settle(option: option)
        let shelf = try shelf(option)
        let written = place.keychain ? try login.written(place) : nil
        let mine = shelf.copies[machine.id]
        let offer = shelf.current.map { offer in
            let used = mine?.key == offer.key && mine?.state == .uses
            let older = written.map { $0 < offer.at } ?? true
            return Facts.Offer(from: offer.from, at: offer.at, mine: offer.mac == machine.id, used: used,
                               newer: place.keychain && !used && older)
        }
        return Facts(
            offer: offer,
            copies: shelf.copies.values.map { copy in
                let ended = copy.state == .uses ? shelf.ends[copy.key] : nil
                let state: Facts.Copy.State = switch copy.state {
                case .gone: .gone
                case .own: .own
                case .uses: ended != nil ? .waits : copy.key == shelf.current?.key ? .uses : .older
                }
                return .init(name: copy.name, here: copy.mac == machine.id, state: state, at: ended?.at ?? copy.at)
            }.sorted { ($0.here ? 0 : 1, $0.name, $0.at) < ($1.here ? 0 : 1, $1.name, $1.at) },
            readable: place.keychain, here: written != nil
        )
    }

    // MARK: the person's presses

    func pressed(_ act: SharedKeyPress.Act, option: String) -> UUID? { press.pressed(act, option: option, at: now()) }

    /// Offers this Mac's key to the others: the one just typed, else the kept one, for which macOS asks.
    func share(option: String, typed: String?, press id: UUID?) async throws {
        guard press.take(id, .share, option: option, at: now()) else { throw SharedKeyProblem.press }
        let place = try await place(option)
        guard place.keychain else { throw SharedKeyProblem.elsewhere }
        var key: Data
        if let typed {
            // Copied from a page, it may have a break in it: hz takes that out too, and every Mac gets the same key.
            key = Data(typed.filter { !$0.isWhitespace }.utf8)
        } else {
            guard try login.written(place) != nil else { throw SharedKeyProblem.type }
            let login = login
            key = try await Task.detached { try login.key(place) }.value
        }
        defer { key.resetBytes(in: key.startIndex..<key.endIndex) }
        guard !key.isEmpty, key.count <= 4096 else { throw SharedKeyProblem.type }
        let offer = SharedKeyOffer(key: UUID(), option: option, mac: machine.id, from: machine.name, at: now())
        let account = Shelf.keyAccount(option, offer.key)
        let before = try shelf(option)
        let written = try login.written(place)
        do {
            try store.write(account, key, .keys)
            try write(copy(of: offer.key, option: option, written: written))
            try store.write(Shelf.offerAccount(option), encoded(offer), .facts)
        } catch {
            // Nothing half done: without the offer no other Mac sees the key, and it doesn't stay behind either.
            refused[offer.key] = .some(before.offer)
            keep(before.copies[machine.id], option)
            try? drop([account], option)
            _ = try? self.shelf(option)
            throw SharedKeyProblem.cloud
        }
        // The keys before this one, also where iCloud Keychain can't list them now.
        let older = Set(before.copies.values.map(\.key) + [before.offer?.key].compactMap(\.self))
        try? drop(older.map { Shelf.keyAccount(option, $0) }, option)
        try? drop(keyAccounts(option).filter { $0 != account }, option)
    }

    /// Takes the offered key for this Mac's hz.
    func take(option: String, press id: UUID?) async throws {
        guard press.take(id, .take, option: option, at: now()) else { throw SharedKeyProblem.press }
        let place = try await place(option)
        guard place.keychain else { throw SharedKeyProblem.elsewhere }
        let shelf = try shelf(option)
        guard let offer = shelf.current else { throw SharedKeyProblem.ended }
        guard var key = try store.read(Shelf.keyAccount(option, offer.key), .keys) else { throw SharedKeyProblem.arriving }
        defer { key.resetBytes(in: key.startIndex..<key.endIndex) }
        // The other Macs learn of the copy before it is there, so that none is ever missing on their list.
        let before = try login.written(place)
        var line = copy(of: offer.key, option: option, written: nil)
        do { try write(line) } catch {
            keep(shelf.copies[machine.id], option)
            throw error
        }
        let set = await run(["system", "credential", "set", place.name, "--service", place.service], key)
        // The keychain itself says whether the key is there: hz may keep it and then end badly, or too late. Where it
        // doesn't say, the line above stays with the time hz was done, and the next look finds out.
        let written: Date?
        do { written = try login.written(place) } catch {
            line.done = now()
            keep(line, option)
            throw error
        }
        guard set?.status == 0 || (written != nil && written != before) else {
            keep(shelf.copies[machine.id], option)
            throw SharedKeyProblem.hz
        }
        // The key is there and in the list: only when it was written may still be missing in iCloud Keychain.
        keep(copy(of: offer.key, option: option, written: written), option)
        await settle(option: option) // taken back while it was being taken
    }

    /// Takes the key back from the other Macs. This one keeps it as its own key; `everywhere` removes it here too.
    func takeBack(option: String, everywhere: Bool, press id: UUID?) async throws {
        guard press.take(id, everywhere ? .everywhere : .back, option: option, at: now()) else { throw SharedKeyProblem.press }
        let shelf = try shelf(option)
        // Every key a Mac still works with, also an older one than the one offered now.
        var keys = Set(shelf.copies.values.filter { $0.state == .uses }.map(\.key))
        if let offer = shelf.offer { keys.insert(offer.key) }
        var mine = shelf.copies[machine.id]
        // First of all this Mac's copy becomes its own: a look after a failure below, or after the app ended there,
        // removes the copy of an ended key, and this one stays.
        if !everywhere, var own = mine, own.state == .uses {
            own.state = .own
            own.at = now()
            do { try write(own) } catch {
                stopped[option] = mine // it may be there all the same
                throw error
            }
        }
        do {
            // This Mac's own key last: until that one is ended, the page has the switch to take the rest back.
            for key in keys.sorted(by: { $0 != mine?.key && $1 == mine?.key }) where shelf.ends[key] == nil {
                try store.write(Shelf.endAccount(option, key),
                                encoded(SharedKeyEnd(key: key, option: option, from: machine.name, at: now())), .facts)
            }
        } catch {
            // This Mac's key is still shared then: its line says so again, and the page offers to take it back. Where
            // iCloud Keychain can't be read now either, that is done at the first look that can.
            if !everywhere { stopped[option] = mine }
            _ = try? self.shelf(option)
            throw error
        }
        try drop(keyAccounts(option), option)
        try store.remove(Shelf.offerAccount(option), .facts)
        guard everywhere else { return }
        try await removeHere(option: option)
        // hz keeps its keys elsewhere by now and removed the one there: the shared one still waits in the login keychain.
        guard try await place(option).keychain else { return }
        mine?.state = .gone
        mine?.written = nil
        mine?.done = nil
        mine?.at = now()
        if let mine { keep(mine, option) }
    }

    // MARK: what happened meanwhile

    /// Removes this Mac's copy of every key that was taken back. Runs at start, when the app comes to the front, and
    /// every few minutes; it needs no press, because the press was made on the Mac that took the key back.
    func settle() async {
        guard !settling, let facts = try? store.all(.facts) else { return }
        settling = true
        defer { settling = false }
        let owed = Set(unlisted.keys).union(undropped.keys).union(stopped.keys)
        for option in Shelf.options(in: facts).union(owed) { await settle(option: option) }
    }

    /// Also says what became of this Mac's copy meanwhile, as when another key was typed or it was removed in a terminal.
    private func settle(option: String) async {
        if let line = unlisted[option] { keep(line, option) }
        try? drop([], option)
        guard let shelf = try? shelf(option) else { return }
        if !shelf.ends.isEmpty {
            // Taking it back may have failed before the key itself was gone from iCloud Keychain.
            let ended = Set(shelf.ends.keys.map { Shelf.keyAccount(option, $0) })
            try? drop(keyAccounts(option).filter(ended.contains), option)
        }
        guard var mine = shelf.copies[machine.id],
              mine.state != .gone, let place = try? await place(option) else { return }
        let written: Date?
        do { written = try login.written(place) } catch { return } // macOS doesn't say: looked at again next time
        // A key of its own is never removed by a look: the line only says so once it is gone.
        if mine.state == .own, written != nil || !place.keychain { return }
        if mine.written == nil, let written, (-2..<Self.takeLasts).contains(written.timeIntervalSince(mine.at)),
           mine.done.map({ written <= $0 }) ?? true {
            // The take was cut short after hz kept the key. From now on a key typed here is told from the shared one.
            mine.written = written
            keep(mine, option)
        }
        if written == nil {
            mine.state = .gone
        } else if written != mine.written {
            // Not the shared key: typed here since, or there already when a take was cut short before hz kept it. It
            // stays, whatever becomes of the shared one.
            mine.state = .own
        } else if shelf.ends[mine.key] != nil {
            guard place.keychain else { return } // hz looks elsewhere now and would remove another key: this one waits
            do { try await removeHere(option: option) } catch { return } // tried again at the next look
            mine.state = .gone
        } else { return }
        mine.at = now()
        mine.written = nil
        mine.done = nil
        keep(mine, option)
    }

    private func removeHere(option: String) async throws {
        let place = try await place(option)
        let removed = await run(["system", "credential", "remove", place.name, "--service", place.service], nil)
        // The keychain itself says whether it is gone: hz fails when it was removed a moment before.
        guard place.keychain ? try login.written(place) == nil : removed?.status == 0 else { throw SharedKeyProblem.hz }
    }

    // MARK: helpers

    /// For how long hz's answer holds: an update of a plugin may name another credential.
    private static let placeLasts: TimeInterval = 300

    /// How long after its press a take can still write the key: hz gets a minute for it (`LocalService.command`). An entry
    /// written later than that is another key.
    private static let takeLasts: TimeInterval = 90

    /// Which credential the option has, from this Mac's own hz.
    private func place(_ option: String) async throws -> SharedKeyPlace {
        if let known = places[option], (0..<Self.placeLasts).contains(now().timeIntervalSince(known.at)) { return known.place }
        guard option.wholeMatch(of: /[a-z0-9][a-z0-9-]{0,63}/) != nil,
              let answer = await run(["ai", "access", "key-place", option, "--json"], nil), answer.status == 0,
              let place = try? JSONDecoder().decode(SharedKeyPlace.self, from: answer.output), place.option == option,
              place.service.wholeMatch(of: /[a-z0-9][a-z0-9_.-]{0,127}/) != nil,
              place.name.wholeMatch(of: /[a-z0-9][a-z0-9_.-]{0,127}/) != nil else { throw SharedKeyProblem.hz }
        places[option] = (place, now())
        return place
    }

    private func copy(of key: UUID, option: String, written: Date?) -> SharedKeyCopy {
        SharedKeyCopy(mac: machine.id, name: machine.name, option: option, key: key, state: .uses, at: now(), written: written)
    }

    private func write(_ copy: SharedKeyCopy) throws {
        try store.write(Shelf.copyAccount(copy.option, copy.mac), encoded(copy), .facts)
        unlisted[copy.option] = nil
    }

    /// Writes this Mac's line, or removes it for nil: now, or at the next look that iCloud Keychain takes it.
    private func keep(_ copy: SharedKeyCopy?, _ option: String) {
        do {
            if let copy { try write(copy) } else { try store.remove(Shelf.copyAccount(option, machine.id), .facts) }
            unlisted[option] = nil
        } catch { unlisted[option] = .some(copy) }
    }

    /// The facts of one AI, with what this Mac knows of its own copy and its own offers.
    private func shelf(_ option: String) throws -> Shelf {
        var shelf = try Shelf(store.all(.facts), option: option)
        if let mine = stopped.removeValue(forKey: option), shelf.ends[mine.key] == nil {
            keep(mine, option)
            shelf.copies[machine.id] = mine
        }
        if let line = unlisted[option] { shelf.copies[machine.id] = line }
        if let offer = shelf.offer, let before = refused[offer.key] {
            // The person was told that it isn't shared. This Mac's line first, or the end would cost it its own key.
            if unlisted[option] == nil { try? withdraw(offer, before) }
            shelf.offer = before
        }
        return shelf
    }

    /// Takes back an offer that iCloud Keychain refused and has all the same: a Mac may have taken its key meanwhile.
    private func withdraw(_ offer: SharedKeyOffer, _ before: SharedKeyOffer?) throws {
        let end = SharedKeyEnd(key: offer.key, option: offer.option, from: machine.name, at: now())
        try store.write(Shelf.endAccount(offer.option, offer.key), encoded(end), .facts)
        let account = Shelf.offerAccount(offer.option)
        if let before { try store.write(account, encoded(before), .facts) } else { try store.remove(account, .facts) }
    }

    private func encoded(_ value: some Encodable) throws -> Data { try JSONEncoder().encode(value) }

    /// The accounts of the option's keys in iCloud Keychain.
    private func keyAccounts(_ option: String) throws -> [String] {
        try store.all(.keys).keys.filter { $0.hasPrefix(Shelf.keyPrefix(option)) }
    }

    /// Removes these keys from iCloud Keychain, and those it didn't remove before; what it refuses now stays remembered.
    private func drop(_ accounts: [String], _ option: String) throws {
        let all = undropped[option, default: []].union(accounts)
        var left: Set<String> = [], problem: (any Error)?
        for account in all {
            do { try store.remove(account, .keys) } catch { left.insert(account); problem = error }
        }
        undropped[option] = left.isEmpty ? nil : left
        if let problem { throw problem }
    }

    /// The facts of one AI, sorted. What can't be read is skipped: another version of the app may write more.
    private struct Shelf {
        var offer: SharedKeyOffer?
        var ends: [UUID: SharedKeyEnd] = [:]
        var copies: [String: SharedKeyCopy] = [:]

        /// The offer unless it was taken back: two Macs may write in the same minute, and the end counts.
        var current: SharedKeyOffer? { offer.flatMap { ends[$0.key] == nil ? $0 : nil } }

        init(_ facts: [String: Data], option: String) throws {
            let decoder = JSONDecoder()
            for (account, data) in facts {
                if account == Self.offerAccount(option) {
                    offer = try? decoder.decode(SharedKeyOffer.self, from: data)
                } else if account.hasPrefix("end:\(option):"), let end = try? decoder.decode(SharedKeyEnd.self, from: data) {
                    ends[end.key] = end
                } else if account.hasPrefix("mac:\(option):"), let copy = try? decoder.decode(SharedKeyCopy.self, from: data) {
                    copies[copy.mac] = copy
                }
            }
        }

        static func options(in facts: [String: Data]) -> Set<String> {
            Set(facts.keys.compactMap { account in
                let parts = account.split(separator: ":")
                return parts.count >= 2 ? String(parts[1]) : nil
            })
        }

        static func offerAccount(_ option: String) -> String { "offer:\(option)" }
        static func endAccount(_ option: String, _ key: UUID) -> String { "end:\(option):\(key.uuidString)" }
        static func copyAccount(_ option: String, _ mac: String) -> String { "mac:\(option):\(mac)" }
        static func keyPrefix(_ option: String) -> String { "key:\(option):" }
        static func keyAccount(_ option: String, _ key: UUID) -> String { keyPrefix(option) + key.uuidString }
    }
}

// MARK: the keychains

/// iCloud Keychain, in a group of its own that only the signed Mac app has: not the iPhone app, a widget or hz.
struct SharedKeyCloud: SharedKeyStore {
    let group: String

    /// The store of this build; nil when it isn't signed for iCloud Keychain.
    static func current(_ info: [String: Any]?) -> SharedKeyCloud? {
        guard info?["HeinzelCloudSignIn"] as? String == "YES", let group = info?["HeinzelKeyKeychainGroup"] as? String,
              group.wholeMatch(of: /[A-Z0-9]{10}\.team\.heinzel\.ai-key/) != nil else { return nil }
        return SharedKeyCloud(group: group)
    }

    private func query(_ shelf: SharedKeyShelf, _ account: String? = nil) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: shelf.rawValue,
            kSecAttrAccessGroup as String: group, kSecAttrSynchronizable as String: true,
            kSecUseDataProtectionKeychain as String: true,
        ]
        if let account { query[kSecAttrAccount as String] = account }
        return query
    }

    /// The facts by account; of the keys only the accounts, so that no look at the list ever loads one.
    func all(_ shelf: SharedKeyShelf) throws -> [String: Data] {
        var query = query(shelf)
        query[kSecMatchLimit as String] = kSecMatchLimitAll
        query[kSecReturnAttributes as String] = true
        if shelf == .facts { query[kSecReturnData as String] = true }
        var result: CFTypeRef?
        switch SecItemCopyMatching(query as CFDictionary, &result) {
        case errSecItemNotFound: return [:]
        case errSecSuccess: break
        case errSecMissingEntitlement: throw SharedKeyProblem.build
        default: throw SharedKeyProblem.cloud
        }
        guard let items = result as? [[String: Any]] else { throw SharedKeyProblem.cloud }
        return items.reduce(into: [:]) { found, item in
            guard let account = item[kSecAttrAccount as String] as? String else { return }
            found[account] = item[kSecValueData as String] as? Data ?? Data()
        }
    }

    func read(_ account: String, _ shelf: SharedKeyShelf) throws -> Data? {
        var query = query(shelf, account)
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        switch SecItemCopyMatching(query as CFDictionary, &result) {
        case errSecSuccess: return result as? Data
        case errSecItemNotFound: return nil
        case errSecMissingEntitlement: throw SharedKeyProblem.build
        default: throw SharedKeyProblem.cloud
        }
    }

    func write(_ account: String, _ data: Data, _ shelf: SharedKeyShelf) throws {
        // A key only while the Mac is unlocked; the facts also after a restart, so that a Mac nobody sits at removes
        // a key that was taken back.
        let accessible = shelf == .keys ? kSecAttrAccessibleWhenUnlocked : kSecAttrAccessibleAfterFirstUnlock
        let values: [String: Any] = [kSecValueData as String: data, kSecAttrAccessible as String: accessible]
        let query = query(shelf, account)
        var status = SecItemUpdate(query as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query.merging(values) { _, new in new } as CFDictionary, nil)
        }
        if status == errSecMissingEntitlement { throw SharedKeyProblem.build }
        guard status == errSecSuccess else { throw SharedKeyProblem.cloud }
    }

    func remove(_ account: String, _ shelf: SharedKeyShelf) throws {
        let status = SecItemDelete(query(shelf, account) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw SharedKeyProblem.cloud }
    }
}

/// This Mac's login keychain, where hz's Python keeps credentials under `heinzel/<service>`.
struct SharedKeyLoginKeychain: SharedKeyLogin {
    private func query(_ place: SharedKeyPlace) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "heinzel/\(place.service)",
         kSecAttrAccount as String: place.name, kSecMatchLimit as String: kSecMatchLimitOne]
    }

    func written(_ place: SharedKeyPlace) throws -> Date? {
        var query = query(place)
        query[kSecReturnAttributes as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        return try Self.written(status, result as? [String: Any])
    }

    /// What macOS's answer says: only "not found" means that there is no entry, as a key counts as removed by it.
    static func written(_ status: OSStatus, _ item: [String: Any]?) throws -> Date? {
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let date = item?[kSecAttrModificationDate as String] as? Date else {
            throw SharedKeyProblem.keychain
        }
        return date
    }

    func key(_ place: SharedKeyPlace) throws -> Data {
        var query = query(place)
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        switch SecItemCopyMatching(query as CFDictionary, &result) {
        case errSecSuccess:
            guard let data = result as? Data else { throw SharedKeyProblem.type }
            return data
        case errSecItemNotFound: throw SharedKeyProblem.type
        default: throw SharedKeyProblem.refused
        }
    }
}

extension SharedKeys.Machine {
    /// This Mac: its hardware's id behind a hash, so that a restored or copied home folder is not taken for it.
    static var this: Self? {
        var id = uuid_t(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        var wait = timespec(tv_sec: 1, tv_nsec: 0)
        let found = withUnsafeMutablePointer(to: &id) { pointer in
            pointer.withMemoryRebound(to: UInt8.self, capacity: 16) { gethostuuid($0, &wait) }
        }
        guard found == 0 else { return nil }
        let digest = SHA256.hash(data: Data("heinzel-shared-key:\(UUID(uuid: id).uuidString)".utf8))
        let name = Host.current().localizedName ?? "Mac"
        return Self(id: digest.prefix(12).map { String(format: "%02x", $0) }.joined(), name: String(name.prefix(64)))
    }
}
#endif
