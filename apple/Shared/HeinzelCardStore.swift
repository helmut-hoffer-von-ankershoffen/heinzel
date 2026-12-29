import Foundation

/// What the widget "From my Heinzels" keeps of hz's last good answers, for one workspace of this device. The app and
/// the widget share it. Kept in two parts: what a locked device may read, and the whole card, which on iPhone and iPad
/// can only be read while the device is unlocked. Nothing of it goes into a backup, and all of it goes when the device
/// is unpaired, signs out or opens another workspace.
struct HeinzelCardStore: Sendable {
    /// How long private parts are shown without a word from hz: a device unpaired while offline cannot know it.
    static let privateStays: TimeInterval = 24 * 3600

    struct Kept: Codable, Equatable, Sendable {
        /// When hz last said that this is how it stands.
        var seen: Date
        var tag: String?
        let body: Data
    }

    /// A press on its way, and one that did not arrive.
    struct Pressed: Codable, Equatable, Sendable {
        /// How long a press may take before it counts as lost.
        static let patience: TimeInterval = 20
        /// How long "Not counted" stands.
        static let told: TimeInterval = 600

        let revision: String
        let numbers: [String: Double]
        let words: [String: String]
        let at: Date
        var lost = false

        var expected: [String: HeinzelCardValue] {
            numbers.mapValues { .number($0) }.merging(words.mapValues { .words($0) }) { number, _ in number }
        }

        init(revision: String, expect: [String: HeinzelCardValue], at: Date) {
            self.revision = revision
            self.at = at
            numbers = expect.compactMapValues { if case .number(let value) = $0 { return value } else { return nil } }
            words = expect.compactMapValues { if case .words(let value) = $0 { return value } else { return nil } }
        }
    }

    enum Choice: Equatable, Hashable, Sendable {
        case card(String)
        /// What "Let my Heinzels choose" shows, 1 to 4.
        case place(Int)
    }

    let folder: URL

    /// `scope` is the widgets' name of the workspace, never anything a person could read.
    init?(root: URL?, scope: String?) {
        guard let root, let scope, scope.wholeMatch(of: /[a-f0-9]{64}/) != nil else { return nil }
        folder = root.appending(path: scope, directoryHint: .isDirectory)
    }

    // MARK: - Cards

    @discardableResult func keep(_ data: Data, for choice: Choice, tag: String?, seen: Date) throws -> HeinzelCard {
        let card = try HeinzelCardReading.card(data, now: seen)
        if case .card(let id) = choice, card.id != id { throw HeinzelCardProblem.damaged("id") }
        try write(Kept(seen: seen, tag: tag, body: HeinzelCardReading.withoutPrivate(data)), "open-" + card.id, secret: false)
        do {
            try write(Kept(seen: seen, tag: tag, body: data), "card-" + card.id, secret: card.hasPrivate)
        } catch {
            // A locked device takes no private part: an older one may not stand in for it.
            remove("card-" + card.id)
        }
        if case .place(let place) = choice { try write(card.id, "place-\(place)", secret: false) }
        // hz's own answer ends what the app only expected.
        forgetPress(card.id)
        return card
    }

    /// The card as it may be shown at `now`: the whole one, or without its private parts while the device is locked
    /// and once hz was not heard for a day.
    func card(for choice: Choice, now: Date = .now) -> (card: HeinzelCard, kept: Kept, whole: Bool)? {
        guard let id = id(for: choice) else { return nil }
        if let kept: Kept = read("card-" + id), let card = try? HeinzelCardReading.card(kept.body, now: kept.seen),
           !card.hasPrivate || now.timeIntervalSince(kept.seen) < Self.privateStays {
            return (card, kept, true)
        }
        guard let kept: Kept = read("open-" + id), let card = try? HeinzelCardReading.card(kept.body, now: kept.seen) else { return nil }
        return (card, kept, false)
    }

    func id(for choice: Choice) -> String? {
        switch choice {
        case .card(let id): return HeinzelCardReading.isID(id) ? id : nil
        case .place(let place):
            guard let id: String = read("place-\(place)"), HeinzelCardReading.isID(id) else { return nil }
            return id
        }
    }

    /// hz still says the same; only the time moves on.
    func confirm(_ choice: Choice, seen: Date) {
        guard let id = id(for: choice) else { return }
        for name in ["open-" + id, "card-" + id] {
            guard var kept: Kept = read(name), kept.seen < seen else { continue }
            kept.seen = seen
            try? write(kept, name, secret: name.hasPrefix("card-") && ((try? HeinzelCardReading.card(kept.body, now: seen))?.hasPrivate ?? true))
        }
    }

    /// hz said this card, or this place, is no more.
    func drop(_ choice: Choice) {
        if case .place(let place) = choice { return remove("place-\(place)") }
        guard let id = id(for: choice) else { return }
        for name in ["open-", "card-", "press-"] { remove(name + id) }
    }

    // MARK: - The picker's list

    func keep(list data: Data, seen: Date) throws {
        let list = try HeinzelCardReading.list(data, now: seen)
        // As with a card: one list a locked device can read, without the titles of private cards, and the whole one.
        try write(Kept(seen: seen, tag: nil, body: HeinzelCardReading.withoutPrivate(data)), "list", secret: false)
        do {
            try write(Kept(seen: seen, tag: nil, body: data), "titles", secret: list.cards.contains(where: \.isPrivate))
        } catch {
            remove("titles")
        }
        // A card hz no longer has on this device goes with its pictures' last user.
        let known = Set(list.cards.map(\.id))
        for name in names() where name.hasPrefix("card-") || name.hasPrefix("open-") || name.hasPrefix("press-") {
            let id = String(name.split(separator: "-", maxSplits: 1)[1])
            if !known.contains(id) { remove(name) }
        }
        prunePictures()
    }

    func list() -> HeinzelCardList? {
        guard let kept: Kept = read("titles") ?? read("list") else { return nil }
        return try? HeinzelCardReading.list(kept.body, now: kept.seen)
    }

    // MARK: - Pictures

    func keep(picture data: Data, id: String, secret: Bool) throws {
        guard HeinzelCardReading.isID(id), data.count <= HeinzelCardPictures.maxBytes, HeinzelCardPictures.isPicture(data)
        else { throw HeinzelCardProblem.damaged("picture") }
        try write(data, "picture-" + id, secret: secret)
    }

    func picture(_ id: String) -> Data? { HeinzelCardReading.isID(id) ? read("picture-" + id) : nil }

    private func prunePictures() {
        let used = Set(names().filter { $0.hasPrefix("card-") }.flatMap { name -> [String] in
            guard let kept: Kept = read(name), let card = try? HeinzelCardReading.card(kept.body, now: kept.seen) else { return [] }
            return card.pictures
        })
        // While the device is locked some cards cannot be read: then nothing is taken away.
        guard names().filter({ $0.hasPrefix("card-") }).allSatisfy({ (read($0) as Kept?) != nil }) else { return }
        for name in names() where name.hasPrefix("picture-") && !used.contains(String(name.dropFirst(8))) { remove(name) }
    }

    // MARK: - Presses

    func press(_ pressed: Pressed, card id: String) { try? write(pressed, "press-" + id, secret: true) }

    func pressed(_ id: String, now: Date = .now) -> Pressed? {
        guard var pressed: Pressed = read("press-" + id) else { return nil }
        let age = now.timeIntervalSince(pressed.at)
        if age > Pressed.patience { pressed.lost = true }
        guard age >= -5, age < (pressed.lost ? Pressed.told : Pressed.patience) else { return nil }
        return pressed
    }

    func lost(_ id: String) {
        guard var pressed: Pressed = read("press-" + id) else { return }
        pressed.lost = true
        press(pressed, card: id)
    }

    func forgetPress(_ id: String) { remove("press-" + id) }

    // MARK: - Files

    /// Everything of every workspace.
    static func wipe(root: URL?) {
        guard let root else { return }
        try? FileManager.default.removeItem(at: root)
    }

    /// Everything of other workspaces than this one.
    func wipeOthers() {
        let root = folder.deletingLastPathComponent()
        for other in (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
        where other.lastPathComponent != folder.lastPathComponent && other.lastPathComponent.count == 64 { try? FileManager.default.removeItem(at: other) }
    }

    private func names() -> [String] {
        ((try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [])
            .filter { $0.pathExtension == "json" }.map { $0.deletingPathExtension().lastPathComponent }
    }

    private func file(_ name: String) -> URL { folder.appending(path: name + ".json") }

    private func remove(_ name: String) { try? FileManager.default.removeItem(at: file(name)) }

    private func read<T: Decodable>(_ name: String) -> T? {
        guard let data = try? Data(contentsOf: file(name)) else { return nil }
        return try? JSONDecoder().decode(T.self, from: data)
    }

    private func write(_ value: some Encodable, _ name: String, secret: Bool) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var root = folder.deletingLastPathComponent()
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try root.setResourceValues(values)
        var options: Data.WritingOptions = [.atomic]
        #if !os(macOS)
        options.insert(secret ? .completeFileProtection : .completeFileProtectionUntilFirstUserAuthentication)
        #endif
        try JSONEncoder().encode(value).write(to: file(name), options: options)
    }
}

/// Pictures are opened small: a widget has little memory.
enum HeinzelCardPictures {
    static let maxBytes = 409_600

    /// PNG or JPEG by their first bytes; whatever else comes is not opened.
    static func isPicture(_ data: Data) -> Bool {
        data.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) || data.starts(with: [0xFF, 0xD8, 0xFF])
    }
}

/// What the widget and the app say to each other in links. A link names a card and the mark of an address in it, never
/// the address: any other app can send such a link, so it opens only what the card held here really has.
enum HeinzelCardRoute {
    static let chat = "chat"
    static let waiting = "waiting"

    static func url(scope: String, card: String, target: HeinzelCardTarget?) -> URL? {
        guard scope.wholeMatch(of: /[a-f0-9]{64}/) != nil, HeinzelCardReading.isID(card) else { return nil }
        var mark = chat
        if case .address(let address)? = target { mark = HeinzelCardTarget.mark(address) }
        if target == .waiting { mark = waiting }
        return URL(string: "heinzel://app/card/\(scope)/\(card)/\(mark)")
    }

    static func parts(_ url: URL) -> (scope: String, card: String, mark: String)? {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false), parts.scheme == "heinzel", parts.host == "app",
              parts.user == nil, parts.password == nil, parts.port == nil, parts.query == nil, parts.fragment == nil,
              let found = parts.percentEncodedPath.wholeMatch(of: /\/card\/([a-f0-9]{64})\/([A-Za-z0-9_-]{1,80})\/(chat|waiting|[a-f0-9]{16})/)
        else { return nil }
        return (String(found.1), String(found.2), String(found.3))
    }

    enum Destination: Equatable { case address(URL), route(NativeRoute) }

    /// An unknown card opens only the workspace, an address the card no longer has only its chat.
    static func destination(_ url: URL, store: (String) -> HeinzelCardStore?) -> Destination? {
        guard let parts = parts(url) else { return nil }
        guard let card = store(parts.scope)?.card(for: .card(parts.card))?.card else { return .route(.workspace) }
        // Nothing waits any more: the app as it is.
        if parts.mark == waiting { return .route(card.waiting.map { .chat(workspace: parts.scope, id: $0) } ?? .workspace) }
        if parts.mark != chat, let address = card.address(mark: parts.mark) { return .address(address) }
        return .route(card.chat.map { .chat(workspace: parts.scope, id: $0) } ?? .workspace)
    }
}
