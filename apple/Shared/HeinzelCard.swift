import CryptoKit
import Foundation

/// The general widget "From my Heinzels": hz sends a finished tree of parts, the app only draws it. No code comes with
/// it, and a new widget needs no new app. What a card may hold is read and checked in `HeinzelCardReading.swift`.
enum HeinzelCardSize: String, CaseIterable, Sendable {
    case small, medium, large, extraLarge, circular, rectangular, inline

    /// The Lock Screen's sizes, which stand where others can read them.
    var onLockScreen: Bool { [.circular, .rectangular, .inline].contains(self) }

    /// Which face stands in when hz sent none for this size, the closest first. A Lock Screen size has no stand-in.
    var stands: [HeinzelCardSize] {
        switch self {
        case .small: return [.small, .medium]
        case .medium: return [.medium, .small, .large]
        case .large: return [.large, .medium, .small]
        case .extraLarge: return [.extraLarge, .large, .medium, .small]
        case .circular, .rectangular, .inline: return [self]
        }
    }

    /// Whether a link inside the face can be tapped; a small widget and the Lock Screen have one tap for all of it.
    var takesLinks: Bool { [.medium, .large, .extraLarge].contains(self) }
}

struct HeinzelCard: Equatable, Sendable {
    struct Later: Equatable, Sendable {
        let at: Date
        let faces: [HeinzelCardSize: HeinzelCardFace]
    }

    /// hz speaks a newer version than this app: what the app knows is drawn, and the card says so.
    let newer: Bool
    let workspaceID: String
    let generatedAt: Date
    let id: String
    let title: String
    /// The Heinzel that made it, for the app's own "from NAME" that no part can cover.
    let maker: String
    let revision: String
    let isPrivate: Bool
    /// The language of its own words; the app's words beside them follow it.
    var language = HeinzelCardLanguage.en
    /// nil: it does not grow old, like a countdown.
    let freshUntil: Date?
    /// From when its oldest value is.
    let asOf: Date?
    let lookAgain: Date?
    /// The chat that belongs to it: where `chat` leads.
    let chat: String?
    let waiting: String?
    let opens: HeinzelCardTarget?
    let faces: [HeinzelCardSize: HeinzelCardFace]
    let later: [Later]
    /// Something in it is private, also in what this app did not understand: it is kept apart, ends a day after hz was
    /// last heard, and its buttons ask for the device to be unlocked.
    var hasPrivate = false

    func face(for size: HeinzelCardSize) -> HeinzelCardFace? { Self.face(for: size, in: faces) }

    static func face(for size: HeinzelCardSize, in faces: [HeinzelCardSize: HeinzelCardFace]) -> HeinzelCardFace? {
        size.stands.lazy.compactMap { faces[$0] }.first
    }

    private var everyFace: [HeinzelCardFace] { Array(faces.values) + later.flatMap(\.faces.values) }

    /// The pictures it names, each once, in a stable order.
    var pictures: [String] { Set(everyFace.flatMap(\.root.pictures)).sorted() }

    /// The address a tap named by its mark, only when this very card holds it.
    func address(mark: String) -> URL? {
        let targets = [opens] + everyFace.flatMap { [$0.opens] + $0.root.targets }
        return targets.lazy.compactMap { target -> URL? in
            guard case .address(let url)? = target, HeinzelCardTarget.mark(url) == mark else { return nil }
            return url
        }.first
    }

    /// The same card as it will look after a press, as hz said it beforehand; nothing is reckoned here.
    func expecting(_ values: [String: HeinzelCardValue]) -> HeinzelCard {
        HeinzelCard(newer: newer, workspaceID: workspaceID, generatedAt: generatedAt, id: id, title: title, maker: maker,
                    revision: revision, isPrivate: isPrivate, language: language, freshUntil: freshUntil, asOf: asOf, lookAgain: lookAgain, chat: chat,
                    waiting: waiting, opens: opens, faces: faces.mapValues { $0.expecting(values) },
                    later: later.map { Later(at: $0.at, faces: $0.faces.mapValues { $0.expecting(values) }) }, hasPrivate: hasPrivate)
    }

    /// Its title, or no more than that it is private where others can read along.
    func name(hidden: Bool) -> String { isPrivate && (hidden || title.isEmpty) ? language("Private widget") : title }

    /// The same card with nothing private in it. A moment at which nothing open changes is left out: it would tell that
    /// something private does.
    func withoutPrivate() -> HeinzelCard {
        let bare = faces.mapValues { $0.withoutPrivate(card: hasPrivate) }
        let moments = later.map { Later(at: $0.at, faces: $0.faces.mapValues { $0.withoutPrivate(card: hasPrivate) }) }
        return HeinzelCard(newer: newer, workspaceID: workspaceID, generatedAt: generatedAt, id: id, title: isPrivate ? "" : title, maker: maker,
                    revision: revision, isPrivate: isPrivate, language: language, freshUntil: freshUntil, asOf: asOf, lookAgain: lookAgain, chat: chat,
                    waiting: waiting, opens: opens, faces: bare, later: Self.changing(moments, from: bare), hasPrivate: hasPrivate)
    }

    private static func changing(_ later: [Later], from faces: [HeinzelCardSize: HeinzelCardFace]) -> [Later] {
        func shown(_ faces: [HeinzelCardSize: HeinzelCardFace]) -> [HeinzelCardFace?] { HeinzelCardSize.allCases.map { face(for: $0, in: faces) } }
        return later.reduce(into: []) { kept, moment in if shown(moment.faces) != shown(kept.last?.faces ?? faces) { kept.append(moment) } }
    }

    /// The button with this key, wherever it stands.
    func button(_ key: String) -> HeinzelCardButton? { everyFace.lazy.compactMap { $0.root.button(key) }.first }
}

/// The language a card's words are in: the app's few words on it are said in the same one.
enum HeinzelCardLanguage: String, Sendable {
    case en, de

    /// Dates and numbers follow the card's language too, with the customs of the person's region.
    var locale: Locale { locale(for: .current) }

    /// A region where this language isn't at home, such as German in the US, would write 1.5 for 1,5: there the language alone decides.
    func locale(for person: Locale) -> Locale {
        guard person.language.languageCode?.identifier != rawValue else { return person }
        guard let region = person.region, Self.atHome.contains("\(rawValue)_\(region.identifier)") else { return Locale(identifier: rawValue) }
        var parts = Locale.Components(locale: person)
        parts.languageComponents = Locale.Language.Components(languageCode: Locale.LanguageCode(rawValue), region: region)
        return Locale(components: parts)
    }

    private static let atHome = Set(Locale.availableIdentifiers)

    /// The app's own words in this language; "%@" is what is put in, in order.
    func callAsFunction(_ english: String, _ values: String...) -> String {
        let words = self == .de ? Self.german[english] ?? english : english
        return values.reduce(words) { said, value in
            guard let gap = said.range(of: "%@") else { return said }
            return said.replacingCharacters(in: gap, with: value.replacingOccurrences(of: "%@", with: "% @"))
        }
    }

    static let german = [
        "%@ in all": "%@ insgesamt",
        "%@ of %@": "%@ von %@",
        "%@ of %@ days": "%@ von %@ Tagen",
        "%@ values from %@ to %@, last %@": "%@ Werte von %@ bis %@, zuletzt %@",
        "and %@ more": "und %@ mehr",
        "Chart": "Diagram\u{6D}",
        "down": "gesunken",
        "from %@": "von %@",
        "from a Heinzel": "von einem Heinzel",
        "From my Heinzels": "Von meinen Heinzeln",
        "Gauge": "Anzeige",
        "good": "gut",
        "needs attention": "braucht Aufmerksamkeit",
        "no value": "kein Wert",
        "no values": "keine Werte",
        "No values yet": "Noch keine Werte",
        "Not counted": "Nicht gezählt",
        "Open Heinzel": "Heinzel öffnen",
        "Open Heinzel to go on": "Zum Weitermachen Heinzel öffnen",
        "Open Heinzel to keep this up to date": "Heinzel öffnen, damit es aktuell bleibt",
        "Open in Heinzel": "In Heinzel öffnen",
        "Picture": "Bild",
        "Private": "Privat",
        "Private. Open Heinzel to see it.": "Privat. Zum Ansehen Heinzel öffnen.",
        "Private widget": "Privates Widget",
        "Progress": "Fortschritt",
        "This widget has no Lock Screen size.": "Für den Sperrbildschirm hat es keine Größe.",
        "unchanged": "unverändert",
        "up": "gestiegen",
        "Update the app to see all of this": "Bitte die App aktualisieren",
        "worth a look": "einen Blick wert",
    ]
}

struct HeinzelCardFace: Equatable, Sendable {
    let root: HeinzelCardNode
    let ground: HeinzelCardGround?
    let tint: HeinzelCardColour?
    let opens: HeinzelCardTarget?
    /// The colours follow a private value although no part of the face is private.
    var hasPrivateColours = false

    func expecting(_ values: [String: HeinzelCardValue]) -> HeinzelCardFace {
        HeinzelCardFace(root: root.expecting(values), ground: ground, tint: tint, opens: opens, hasPrivateColours: hasPrivateColours)
    }

    /// Where something is hidden, the colours are the usual ones: a red ground could tell what the number would. And no
    /// button says what it leads to, which may be a hidden part's words; `card`: something is hidden in another face.
    func withoutPrivate(card: Bool = false) -> HeinzelCardFace {
        let bare = root.withoutPrivate(), hides = hasPrivateColours || bare.all.contains { $0.kind == .hidden }
        return HeinzelCardFace(root: hides || card ? bare.withoutExpect() : bare, ground: hides ? nil : ground, tint: hides ? nil : tint, opens: opens)
    }
}

/// Where a tap leads. An address never leaves the app as an address: the widget hands over only its mark.
enum HeinzelCardTarget: Equatable, Sendable {
    /// `waiting`: the chat in which something waited longest for the person. It only opens.
    case card, chat, waiting, address(URL)

    static func mark(_ url: URL) -> String {
        SHA256.hash(data: Data(url.absoluteString.utf8)).prefix(8).map { String(format: "%02x", $0) }.joined()
    }

    /// https and a host name; no user, password, port or number address.
    static func address(_ text: String) -> URL? {
        guard text.utf8.count <= 1000, let parts = URLComponents(string: text), parts.scheme == "https", parts.user == nil,
              parts.password == nil, parts.port == nil, let host = parts.host,
              host.wholeMatch(of: /(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]/.ignoresCase()) != nil
        else { return nil }
        return parts.url
    }
}

enum HeinzelCardValue: Equatable, Sendable {
    case number(Double), words(String)
}

struct HeinzelCardStyle: Equatable, Sendable {
    var color: HeinzelCardColour?
    var ground: HeinzelCardGround?
    var corner: Double?
    var pad: Double?
    var wide: Double?
    var tall: Double?
    var grow = false
    var weight: HeinzelCardWeight?
    var say: String?
    /// Read from mail, calendar, people, health or money: never drawn where a locked device shows it.
    var isPrivate = false
    /// 0 as it is, 1 gone; words stay readable whatever it says.
    var dim = 0.0
    var key: String?
}

enum HeinzelCardWeight: String, Sendable { case regular, medium, bold }
enum HeinzelCardRole: String, Sendable { case hero, title, body, note, small }

enum HeinzelCardAlign: String, Sendable {
    case start, center, end, top, bottom, topStart, topEnd, bottomStart, bottomEnd
}

/// A button and what it will show after the press, as far as hz said it.
struct HeinzelCardButton: Equatable, Sendable {
    let key: String
    let parts: [HeinzelCardNode]
    let expect: [String: HeinzelCardValue]
}

struct HeinzelCardSeries: Equatable, Sendable {
    struct Point: Equatable, Sendable {
        let label: String
        /// nil is a gap, never 0.
        let value: Double?
    }

    let name: String
    let color: HeinzelCardColour?
    let points: [Point]
}

struct HeinzelCardChart: Equatable, Sendable {
    enum Form: String, Sendable { case bars, line, area, dots }
    enum Axes: String, Sendable { case none, x, xy }

    let form: Form
    let series: [HeinzelCardSeries]
    let low: Double?
    let high: Double?
    let goal: Double?
    let mark: Int?
    let axes: Axes
}

struct HeinzelCardNode: Equatable, Sendable {
    enum Clock: String, Sendable { case timer, until, since, time, date }
    enum Change: String, Sendable { case up, down, same }
    enum GaugeForm: String, Sendable { case ring, arc, bar }
    enum Shape: String, Sendable { case box, round, circle, capsule }

    enum Kind: Equatable, Sendable {
        case column(parts: [HeinzelCardNode], gap: Double, align: HeinzelCardAlign)
        case row(parts: [HeinzelCardNode], gap: Double, align: HeinzelCardAlign)
        case layers(parts: [HeinzelCardNode], align: HeinzelCardAlign)
        case grid(parts: [HeinzelCardNode], columns: Int, gap: Double)
        case space(Double?)
        case rule
        case text(words: String, role: HeinzelCardRole, lines: Int, mono: Bool)
        case clock(at: Date, shows: Clock, role: HeinzelCardRole)
        case number(value: Double?, unit: String, change: Change?, role: HeinzelCardRole, digits: Int?)
        case icon(name: String?, role: HeinzelCardRole)
        case gauge(value: Double?, low: Double, high: Double, form: GaugeForm, label: String)
        case progress(from: Date, until: Date, ring: Bool)
        case chart(HeinzelCardChart)
        case days(values: [Double?], columns: Int?, rows: Int?)
        case list(rows: [HeinzelCardNode], more: Int)
        case picture(id: String, fill: Bool, words: String)
        case shape(Shape)
        case wave(Double)
        case button(HeinzelCardButton)
        case link(to: HeinzelCardTarget, parts: [HeinzelCardNode])
        /// A private part whose content is not on this device's readable storage.
        case hidden
        /// A kind this app does not know: `else`, or nothing and the note about the update.
        case unknown(String?)
    }

    let kind: Kind
    var style = HeinzelCardStyle()

    var parts: [HeinzelCardNode] {
        switch kind {
        case .column(let parts, _, _), .row(let parts, _, _), .layers(let parts, _), .grid(let parts, _, _),
             .list(let parts, _), .link(_, let parts): return parts
        case .button(let button): return button.parts
        default: return []
        }
    }

    /// This node and all below it.
    var all: [HeinzelCardNode] { [self] + parts.flatMap(\.all) }

    var pictures: [String] { all.compactMap { if case .picture(let id, _, _) = $0.kind { return id } else { return nil } } }

    var targets: [HeinzelCardTarget] { all.compactMap { if case .link(let to, _) = $0.kind { return to } else { return nil } } }

    var needsUpdate: Bool { all.contains { if case .unknown(nil) = $0.kind { return true } else { return false } } }

    var hasPrivate: Bool { all.contains { $0.style.isPrivate || $0.kind == .hidden } }

    var hasWords: Bool {
        all.contains {
            switch $0.kind {
            case .text, .clock, .number, .hidden, .unknown, .icon: return true
            default: return false
            }
        }
    }

    func withoutPrivate() -> HeinzelCardNode {
        if style.isPrivate || kind == .hidden { return HeinzelCardNode(kind: .hidden) }
        let bare = changed([:]) { $0.withoutPrivate() }
        guard bare.parts.contains(where: { $0.kind == .hidden }) else { return bare }
        if bare.isPlain, bare.parts.allSatisfy({ $0.kind == .hidden || $0.isGap }) { return HeinzelCardNode(kind: .hidden) }
        return bare.with(parts: Self.together(bare.parts), more: 0)
    }

    /// Hidden parts beside each other become one, also over an empty gap or a line: how many there are would tell an
    /// empty private list from a full one.
    private static func together(_ parts: [HeinzelCardNode]) -> [HeinzelCardNode] {
        parts.reduce(into: []) { kept, part in
            if part.kind == .hidden, let last = kept.lastIndex(where: { !$0.isGap }), kept[last].kind == .hidden { kept.removeSubrange(last...) }
            kept.append(part)
        }
    }

    /// Only holds its parts together; nothing can be tapped there.
    private var isPlain: Bool {
        switch kind {
        case .column, .row, .layers, .grid, .list: return true
        default: return false
        }
    }

    private var isGap: Bool {
        switch kind {
        case .space, .rule: return true
        default: return false
        }
    }

    private func with(parts: [HeinzelCardNode], more: Int) -> HeinzelCardNode {
        let changed: Kind
        switch kind {
        case .column(_, let gap, let align): changed = .column(parts: parts, gap: gap, align: align)
        case .row(_, let gap, let align): changed = .row(parts: parts, gap: gap, align: align)
        case .layers(_, let align): changed = .layers(parts: parts, align: align)
        case .grid(_, let columns, let gap): changed = .grid(parts: parts, columns: columns, gap: gap)
        case .list: changed = .list(rows: parts, more: more)
        case .link(let to, _): changed = .link(to: to, parts: parts)
        case .button(let button): changed = .button(HeinzelCardButton(key: button.key, parts: parts, expect: button.expect))
        default: changed = kind
        }
        return HeinzelCardNode(kind: changed, style: style)
    }

    func withoutExpect() -> HeinzelCardNode {
        if case .button(let button) = kind {
            return HeinzelCardNode(kind: .button(HeinzelCardButton(key: button.key, parts: button.parts, expect: [:])), style: style)
        }
        return changed([:]) { $0.withoutExpect() }
    }

    func button(_ key: String) -> HeinzelCardButton? {
        all.lazy.compactMap { if case .button(let found) = $0.kind, found.key == key { return found } else { return nil } }.first
    }

    func expecting(_ values: [String: HeinzelCardValue]) -> HeinzelCardNode { changed(values) { $0.expecting(values) } }

    /// This node with the values for its key, and its parts as `part` makes them.
    private func changed(_ values: [String: HeinzelCardValue], _ part: (HeinzelCardNode) -> HeinzelCardNode) -> HeinzelCardNode {
        func each(_ parts: [HeinzelCardNode]) -> [HeinzelCardNode] { parts.map(part) }
        let expected = style.key.flatMap { values[$0] }
        let changed: Kind
        switch (kind, expected) {
        case (.column(let parts, let gap, let align), _): changed = .column(parts: each(parts), gap: gap, align: align)
        case (.row(let parts, let gap, let align), _): changed = .row(parts: each(parts), gap: gap, align: align)
        case (.layers(let parts, let align), _): changed = .layers(parts: each(parts), align: align)
        case (.grid(let parts, let columns, let gap), _): changed = .grid(parts: each(parts), columns: columns, gap: gap)
        case (.list(let rows, let more), _): changed = .list(rows: each(rows), more: more)
        case (.link(let to, let parts), _): changed = .link(to: to, parts: each(parts))
        case (.button(let button), _):
            changed = .button(HeinzelCardButton(key: button.key, parts: each(button.parts), expect: button.expect))
        case (.text(_, let role, let lines, let mono), .words(let words)?):
            changed = .text(words: words, role: role, lines: lines, mono: mono)
        case (.icon(_, let role), .words(let name)?):
            changed = .icon(name: HeinzelCardIcons.names.contains(name) ? name : nil, role: role)
        case (.number(_, let unit, let change, let role, let digits), .number(let value)?):
            changed = .number(value: value, unit: unit, change: change, role: role, digits: digits)
        case (.gauge(_, let low, let high, let form, let label), .number(let value)?):
            changed = .gauge(value: value, low: low, high: high, form: form, label: label)
        case (.wave, .number(let level)?): changed = .wave(min(1, max(0, level)))
        default: changed = kind
        }
        return HeinzelCardNode(kind: changed, style: style)
    }
}

/// One line of the picker.
struct HeinzelCardListing: Equatable, Sendable {
    let id: String
    let title: String
    let maker: String
    let sizes: [HeinzelCardSize]
    let revision: String
    let chosen: Bool
    let isPrivate: Bool

    var name: String { title.isEmpty ? (isPrivate ? "Private widget" : "Untitled") : title }
}

struct HeinzelCardList: Equatable, Sendable {
    /// "Let my Heinzels choose" offers so many places.
    static let places = 4

    let workspaceID: String
    let cards: [HeinzelCardListing]
}
