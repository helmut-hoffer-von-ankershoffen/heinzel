import Foundation

/// Why something from hz is not taken; the last good card then stays.
enum HeinzelCardProblem: Error, Equatable {
    case damaged(String)
    case tooMuch(String)
}

/// Reads what hz sends and checks all of it again before it is drawn or kept: sizes, depth, counts, finite numbers,
/// times, ids, addresses. Damage refuses the whole answer. Only what a newer hz may add is let through and left out.
struct HeinzelCardReading {
    static let version = 1
    static let maxBytes = 131_072
    /// Weighed with random cards: the system ends a widget at about 30 MB, and within these a face stays under 20.
    static let maxNodes = 100
    static let maxDepth = 5
    /// A button or a link is a small thing: words, signs, numbers, a picture.
    static let tooMuchToTap: Set<String> = ["list", "grid", "layers", "chart", "days"]
    static let maxWords = 200
    static let maxPoints = 200
    static let maxDays = 371
    static let maxLater = 24
    static let maxCards = 60
    static let maxPictures = 8
    /// Ten years: a time further away is a mistake.
    static let farthest: TimeInterval = 3653 * 86_400

    typealias Object = [String: Any]

    static func card(_ data: Data, now: Date = .now) throws -> HeinzelCard {
        let body = try object(data)
        let reading = HeinzelCardReading(newer: try spoken(body), now: now)
        let faces = try reading.faces(body["faces"])
        guard !faces.isEmpty else { throw HeinzelCardProblem.damaged("faces") }
        let later = try reading.list(body["later"] ?? [Any](), "later", most: maxLater).map { entry -> HeinzelCard.Later in
            let entry = try reading.object(entry, "later")
            return HeinzelCard.Later(at: try reading.time(entry["at"], "later.at"), faces: try reading.faces(entry["faces"]))
        }.sorted { $0.at < $1.at }
        let card = HeinzelCard(
            newer: reading.newer, workspaceID: try workspace(body), generatedAt: try reading.time(body["generated_at"], "generated_at"),
            id: try reading.id(body["id"], "id"), title: try reading.words(body["title"], "title"),
            maker: try reading.words(body["maker"] ?? "", "maker"), revision: try reading.id(body["revision"], "revision"),
            isPrivate: try reading.flag(body["private"], "private"),
            // Of a language the app has no words for, it says its own.
            language: (body["language"] as? String).flatMap(HeinzelCardLanguage.init) ?? .en,
            freshUntil: try reading.optional(body["fresh_until"]) { try reading.time($0, "fresh_until") },
            asOf: try reading.optional(body["as_of"]) { try reading.time($0, "as_of") },
            lookAgain: try reading.optional(body["look_again"]) { try reading.look($0) },
            chat: try reading.session(body["chat"], "chat"), waiting: try reading.session(body["waiting"], "waiting"),
            opens: try reading.target(body["opens"], "opens"), faces: faces, later: later, hasPrivate: hides(body, orMarks: true))
        guard card.pictures.count <= maxPictures else { throw HeinzelCardProblem.tooMuch("pictures") }
        return card
    }

    static func list(_ data: Data, now: Date = .now) throws -> HeinzelCardList {
        let body = try object(data)
        let reading = HeinzelCardReading(newer: try spoken(body), now: now)
        let cards = try reading.list(body["cards"], "cards", most: maxCards).map { entry -> HeinzelCardListing in
            let entry = try reading.object(entry, "card")
            let sizes = try reading.list(entry["faces"], "faces", most: 20).compactMap { HeinzelCardSize(rawValue: $0 as? String ?? "") }
            return HeinzelCardListing(
                id: try reading.id(entry["id"], "id"), title: try reading.words(entry["title"], "title"),
                maker: try reading.words(entry["maker"] ?? "", "maker"), sizes: HeinzelCardSize.allCases.filter(sizes.contains),
                revision: try reading.id(entry["revision"], "revision"), chosen: try reading.flag(entry["chosen"], "chosen"),
                isPrivate: try reading.flag(entry["private"], "private"))
        }
        guard Set(cards.map(\.id)).count == cards.count else { throw HeinzelCardProblem.damaged("id twice") }
        return HeinzelCardList(workspaceID: try workspace(body), cards: cards)
    }

    /// The same body with every private part taken out, for storage a locked device can read. Works on the text hz
    /// sent, so nothing this app does not know can stay behind in a private part.
    static func withoutPrivate(_ data: Data) throws -> Data {
        func strip(_ value: Any) -> Any {
            if let list = value as? [Any] { return list.map(strip) }
            guard var object = value as? Object else { return value }
            // Only a plain "not private" counts as that; anything unclear is hidden.
            let isPrivate = object["private"].map { !(($0 as? NSNumber).map { isFlag($0) && !$0.boolValue } ?? false) } ?? false
            if object["is"] != nil, isPrivate { return hidden }
            // Something of a newer hz that is private and no part: nothing of it can be told from the rest.
            if isPrivate, object["root"] == nil { return ["private": true] }
            object = object.mapValues(strip)
            // Neither the colours of a face nor how many hidden parts there are may tell what they hide.
            if let root = object["root"], isPrivate || hides(root) { object["ground"] = nil; object["tint"] = nil }
            for name in ["parts", "rows"] {
                guard let parts = object[name] as? [Any], parts.contains(where: isHidden) else { continue }
                // A holder of nothing else is itself no more than hidden.
                if ["column", "row", "layers", "grid", "list"].contains(kind(object)), parts.allSatisfy({ isHidden($0) || isGap($0) }) { return hidden }
                object[name] = together(parts)
                object["more"] = nil
            }
            return object
        }
        let hidden: Object = ["is": "hidden"]
        func kind(_ part: Any) -> String { (part as? Object)?["is"] as? String ?? "" }
        func isHidden(_ part: Any) -> Bool { kind(part) == "hidden" }
        func isGap(_ part: Any) -> Bool { ["space", "rule"].contains(kind(part)) }
        func together(_ parts: [Any]) -> [Any] {
            parts.reduce(into: []) { kept, part in
                if isHidden(part), let last = kept.lastIndex(where: { !isGap($0) }), isHidden(kept[last]) { kept.removeSubrange(last...) }
                kept.append(part)
            }
        }
        // What a button leads to may be the words of a hidden part, of this face or of another.
        func unexpecting(_ value: Any) -> Any {
            if let list = value as? [Any] { return list.map(unexpecting) }
            guard let object = value as? Object else { return value }
            return object.filter { $0.key != "expect" }.mapValues(unexpecting)
        }
        // The title of a private card, in the card itself and in the picker's list, is private too.
        func untitled(_ object: Object) -> Object {
            guard object["private"].map({ ($0 as? NSNumber).map { !isFlag($0) || $0.boolValue } ?? true }) ?? false else { return object }
            return object.merging(["title": ""]) { $1 }
        }
        func at(_ moment: Object) -> Date { (moment["at"] as? String).flatMap(date) ?? .distantFuture }
        /// What stands at each size: a size without a face of its own shows the nearest one.
        func shown(_ faces: Any?) -> [NSObject?] {
            HeinzelCardSize.allCases.map { size in size.stands.lazy.compactMap { (faces as? Object)?[$0.rawValue] as? NSObject }.first }
        }
        let sent = try object(data)
        var body: Object = [:]
        for (name, value) in untitled(sent) { body[name] = name == "cards" ? ((value as? [Object]) ?? []).map(untitled) : strip(value) }
        if hides(sent, orMarks: true) {
            body = body.mapValues(unexpecting)
            // A moment at which nothing open changes would tell that something private does.
            var last = body["faces"]
            body["later"] = (body["later"] as? [Object])?.sorted { at($0) < at($1) }.filter { moment in
                defer { last = moment["faces"] }
                return shown(moment["faces"]) != shown(last)
            }
        }
        return try JSONSerialization.data(withJSONObject: body, options: .sortedKeys)
    }

    /// Whether something in it is hidden, or (`orMarks`) marked in any way but a plain "not private": also in what
    /// this app does not know, which it then keeps as if it were.
    private static func hides(_ value: Any, orMarks: Bool = false) -> Bool {
        if let list = value as? [Any] { return list.contains { hides($0, orMarks: orMarks) } }
        guard let object = value as? Object else { return false }
        if object["is"] as? String == "hidden" { return true }
        if orMarks, let mark = object["private"], !((mark as? NSNumber).map { isFlag($0) && !$0.boolValue } ?? false) { return true }
        return object.values.contains { hides($0, orMarks: orMarks) }
    }

    // MARK: - One answer

    private let newer: Bool
    private let now: Date

    private static func object(_ data: Data) throws -> Object {
        guard data.count <= maxBytes else { throw HeinzelCardProblem.tooMuch("bytes") }
        guard let body = try? JSONSerialization.jsonObject(with: data) as? Object else { throw HeinzelCardProblem.damaged("json") }
        return body
    }

    /// Whether hz speaks a newer version than this app.
    private static func spoken(_ body: Object) throws -> Bool {
        guard let version = body["version"] as? NSNumber, !isFlag(version), let number = Int(exactly: version.doubleValue),
              (1...1000).contains(number) else { throw HeinzelCardProblem.damaged("version") }
        return number > Self.version
    }

    private static func workspace(_ body: Object) throws -> String {
        guard let id = body["workspace_id"] as? String, id.wholeMatch(of: /[a-f0-9]{64}/) != nil
        else { throw HeinzelCardProblem.damaged("workspace_id") }
        return id
    }

    private static func isFlag(_ number: NSNumber) -> Bool { CFGetTypeID(number) == CFBooleanGetTypeID() }

    private func faces(_ value: Any?) throws -> [HeinzelCardSize: HeinzelCardFace] {
        var faces: [HeinzelCardSize: HeinzelCardFace] = [:]
        for (name, value) in try object(value, "faces") {
            guard let size = HeinzelCardSize(rawValue: name) else { continue }
            let face = try object(value, name)
            var left = Self.maxNodes
            faces[size] = HeinzelCardFace(
                root: try node(face["root"], depth: 1, left: &left), ground: try ground(face["ground"], "ground"),
                tint: try color(face["tint"], "tint"), opens: try target(face["opens"], "opens"), hasPrivateColours: try flag(face["private"], "private"))
        }
        return faces
    }

    // MARK: - Parts

    private func node(_ value: Any?, depth: Int, within: (many: Bool, tap: Bool) = (false, false), left: inout Int) throws -> HeinzelCardNode {
        guard depth <= Self.maxDepth else { throw HeinzelCardProblem.tooMuch("depth") }
        left -= 1
        guard left >= 0 else { throw HeinzelCardProblem.tooMuch("parts") }
        let raw = try object(value, "part")
        guard let name = raw["is"] as? String, name.utf8.count <= 40 else { throw HeinzelCardProblem.damaged("is") }
        // Each measures all its parts to find their places; one in the other multiplies that.
        let many = name == "list" || name == "grid", tap = name == "button" || name == "link"
        guard !(many && within.many), !(within.tap && Self.tooMuchToTap.contains(name)) else { throw HeinzelCardProblem.tooMuch("nested") }
        // Two things to tap in one place: nobody could know which one is meant.
        guard !(tap && within.tap) else { throw HeinzelCardProblem.damaged("tap") }
        do {
            let style = try style(raw)
            let kind = try kind(name, raw, depth: depth, within: (within.many || many, within.tap || tap), left: &left)
            return HeinzelCardNode(kind: kind, style: style)
        } catch let problem as HeinzelCardProblem {
            // A newer hz may give a known part a value this app cannot read; too much stays too much.
            guard newer, case .damaged = problem else { throw problem }
            // Private stays private, also in a part that could not be read.
            let isPrivate = raw["private"].map { !((($0 as? NSNumber).map { Self.isFlag($0) && !$0.boolValue }) ?? false) } ?? false
            return HeinzelCardNode(kind: .unknown(try? other(raw)), style: HeinzelCardStyle(isPrivate: isPrivate))
        }
    }

    private func other(_ raw: Object) throws -> String? { try optional(raw["else"]) { try words($0, "else") } }

    private func style(_ raw: Object) throws -> HeinzelCardStyle {
        HeinzelCardStyle(
            color: try color(raw["color"], "color"), ground: try ground(raw["ground"], "ground"),
            corner: try optional(raw["corner"]) { try number($0, "corner", 0...60) },
            pad: try optional(raw["pad"]) { try number($0, "pad", 0...60) },
            wide: try optional(raw["wide"]) { try number($0, "wide", 1...800) },
            tall: try optional(raw["tall"]) { try number($0, "tall", 1...800) },
            grow: try flag(raw["grow"], "grow"),
            weight: try optional(raw["weight"]) { try word($0, "weight") },
            say: try optional(raw["say"]) { try words($0, "say") }, isPrivate: try flag(raw["private"], "private"),
            dim: try optional(raw["dim"]) { try number($0, "dim", 0...1) } ?? 0,
            key: try optional(raw["key"]) { try id($0, "key") })
    }

    // One case for each kind of part: splitting it would only hide the list.
    private func kind(_ name: String, _ raw: Object, depth: Int, within: (many: Bool, tap: Bool), left: inout Int) throws -> HeinzelCardNode.Kind {
        let gap = try optional(raw["gap"]) { try number($0, "gap", 0...60) } ?? 6
        func parts(_ field: String = "parts") throws -> [HeinzelCardNode] {
            try list(raw[field], field, most: Self.maxNodes).map { try node($0, depth: depth + 1, within: within, left: &left) }
        }
        func align(_ usual: HeinzelCardAlign) throws -> HeinzelCardAlign { try optional(raw["align"]) { try word($0, "align") } ?? usual }
        func role(_ usual: HeinzelCardRole) throws -> HeinzelCardRole { try optional(raw["role"]) { try word($0, "role") } ?? usual }
        switch name {
        case "column": return .column(parts: try parts(), gap: gap, align: try align(.start))
        case "row": return .row(parts: try parts(), gap: gap, align: try align(.center))
        case "layers": return .layers(parts: try parts(), align: try align(.center))
        case "grid": return .grid(parts: try parts(), columns: try whole(raw["columns"], "columns", 1...12), gap: gap)
        case "space": return .space(try optional(raw["size"]) { try number($0, "size", 0...400) })
        case "rule": return .rule
        case "text":
            return .text(words: try words(raw["words"], "words"), role: try role(.body),
                         lines: try optional(raw["lines"]) { try whole($0, "lines", 1...4) } ?? 1, mono: try flag(raw["mono"], "mono"))
        case "clock":
            return .clock(at: try time(raw["at"], "at"), shows: try word(raw["shows"], "shows"), role: try role(.body))
        case "number":
            return .number(value: try optional(raw["value"]) { try number($0, "value") }, unit: try words(raw["unit"] ?? "", "unit"),
                           change: try optional(raw["change"]) { try word($0, "change") }, role: try role(.title),
                           digits: try optional(raw["digits"]) { try whole($0, "digits", 0...3) })
        case "icon":
            let icon = try words(raw["name"], "name")
            return .icon(name: HeinzelCardIcons.names.contains(icon) ? icon : nil, role: try role(.body))
        case "gauge":
            let low = try optional(raw["low"]) { try number($0, "low") } ?? 0
            let high = try optional(raw["high"]) { try number($0, "high") } ?? 1
            guard low < high else { throw HeinzelCardProblem.damaged("low") }
            return .gauge(value: try optional(raw["value"]) { try number($0, "value") }, low: low, high: high,
                          form: try optional(raw["form"]) { try word($0, "form") } ?? .ring, label: try words(raw["label"] ?? "", "label"))
        case "progress":
            let from = try time(raw["from"], "from"), until = try time(raw["until"], "until")
            guard from < until else { throw HeinzelCardProblem.damaged("until") }
            let form: HeinzelCardNode.GaugeForm = try optional(raw["form"]) { try word($0, "form") } ?? .bar
            return .progress(from: from, until: until, ring: form == .ring)
        case "chart": return .chart(try chart(raw))
        case "days":
            let values = try list(raw["values"], "values", most: Self.maxDays).map { value in
                try optional(value) { try number($0, "values", 0...1) }
            }
            let columns = try optional(raw["columns"]) { try whole($0, "columns", 1...Self.maxDays) }
            return .days(values: values, columns: columns, rows: try optional(raw["rows"]) { try whole($0, "rows", 1...Self.maxDays) })
        case "list":
            return .list(rows: try parts("rows"), more: try optional(raw["more"]) { try whole($0, "more", 0...99_999) } ?? 0)
        case "picture":
            let fit = try optional(raw["fit"]) { try words($0, "fit") } ?? "fill"
            guard ["fill", "whole"].contains(fit) else { throw HeinzelCardProblem.damaged("fit") }
            return .picture(id: try id(raw["id"], "id"), fill: fit == "fill", words: try words(raw["words"] ?? "", "words"))
        case "shape": return .shape(try word(raw["form"], "form"))
        case "wave": return .wave(try number(raw["level"], "level", 0...1))
        case "button":
            let expect = try optional(raw["expect"]) { try expected($0) } ?? [:]
            return .button(HeinzelCardButton(key: try id(raw["key"], "key"), parts: try parts(), expect: expect))
        case "link":
            guard let to = try target(raw["to"], "to") else { throw HeinzelCardProblem.damaged("to") }
            return .link(to: to, parts: try parts())
        case "hidden": return .hidden
        default: return .unknown(try other(raw))
        }
    }

    private func chart(_ raw: Object) throws -> HeinzelCardChart {
        var left = Self.maxPoints
        let series = try list(raw["series"], "series", most: 12).map { value -> HeinzelCardSeries in
            let one = try object(value, "series")
            let points = try list(one["points"], "points", most: Self.maxPoints).map { value -> HeinzelCardSeries.Point in
                let pair = try list(value, "point", most: 2)
                guard pair.count == 2 else { throw HeinzelCardProblem.damaged("point") }
                return .init(label: try words(pair[0], "label"), value: try optional(pair[1]) { try number($0, "point") })
            }
            left -= points.count
            guard left >= 0 else { throw HeinzelCardProblem.tooMuch("points") }
            return HeinzelCardSeries(name: try words(one["name"] ?? "", "name"), color: try color(one["color"], "color"), points: points)
        }
        let low = try optional(raw["low"]) { try number($0, "low") }
        let high = try optional(raw["high"]) { try number($0, "high") }
        if let low, let high, low >= high { throw HeinzelCardProblem.damaged("low") }
        return HeinzelCardChart(
            form: try word(raw["form"], "form"), series: series, low: low, high: high,
            goal: try optional(raw["goal"]) { try number($0, "goal") },
            mark: try optional(raw["mark"]) { try whole($0, "mark", 0...(Self.maxPoints - 1)) },
            axes: try optional(raw["axes"]) { try word($0, "axes") } ?? .none)
    }

    private func expected(_ value: Any) throws -> [String: HeinzelCardValue] {
        let raw = try object(value, "expect")
        guard raw.count <= 20 else { throw HeinzelCardProblem.tooMuch("expect") }
        return try Dictionary(uniqueKeysWithValues: raw.map { key, value in
            (try id(key, "expect"), value is String ? .words(try words(value, "expect")) : .number(try number(value, "expect")))
        })
    }

    // MARK: - Single values

    private func optional<T>(_ value: Any?, _ read: (Any) throws -> T) rethrows -> T? {
        guard let value, !(value is NSNull) else { return nil }
        return try read(value)
    }

    private func object(_ value: Any?, _ field: String) throws -> Object {
        guard let object = value as? Object else { throw HeinzelCardProblem.damaged(field) }
        return object
    }

    private func list(_ value: Any?, _ field: String, most: Int) throws -> [Any] {
        guard let list = value as? [Any] else { throw HeinzelCardProblem.damaged(field) }
        guard list.count <= most else { throw HeinzelCardProblem.tooMuch(field) }
        return list
    }

    /// Plain words: no control signs, and none that turn the direction of what stands around them.
    private func words(_ value: Any?, _ field: String) throws -> String {
        guard let text = value as? String else { throw HeinzelCardProblem.damaged(field) }
        guard text.unicodeScalars.count <= Self.maxWords else { throw HeinzelCardProblem.tooMuch(field) }
        let turning: Set<UInt32> = [0x200E, 0x200F, 0x061C, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069]
        guard text.unicodeScalars.allSatisfy({
            $0.properties.generalCategory != .control && !turning.contains($0.value)
                && ![.lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory)
        }) else { throw HeinzelCardProblem.damaged(field) }
        return text
    }

    private func word<T: RawRepresentable>(_ value: Any?, _ field: String) throws -> T where T.RawValue == String {
        guard let text = value as? String, let known = T(rawValue: text) else { throw HeinzelCardProblem.damaged(field) }
        return known
    }

    private func id(_ value: Any?, _ field: String) throws -> String {
        guard let text = value as? String, Self.isID(text) else { throw HeinzelCardProblem.damaged(field) }
        return text
    }

    static func isID(_ text: String) -> Bool { text.wholeMatch(of: /[A-Za-z0-9_-]{1,80}/) != nil }

    private func number(_ value: Any?, _ field: String, _ range: ClosedRange<Double> = -1e15...1e15) throws -> Double {
        guard let number = value as? NSNumber, !Self.isFlag(number), number.doubleValue.isFinite, range.contains(number.doubleValue)
        else { throw HeinzelCardProblem.damaged(field) }
        return number.doubleValue
    }

    private func whole(_ value: Any?, _ field: String, _ range: ClosedRange<Int>) throws -> Int {
        guard let whole = Int(exactly: try number(value, field)), range.contains(whole) else { throw HeinzelCardProblem.damaged(field) }
        return whole
    }

    private func flag(_ value: Any?, _ field: String) throws -> Bool {
        try optional(value) {
            guard let number = $0 as? NSNumber, Self.isFlag(number) else { throw HeinzelCardProblem.damaged(field) }
            return number.boolValue
        } ?? false
    }

    private func time(_ value: Any?, _ field: String) throws -> Date {
        guard let text = value as? String, text.utf8.count <= 40, let date = Self.date(text), abs(date.timeIntervalSince(now)) <= Self.farthest else { throw HeinzelCardProblem.damaged(field) }
        return date
    }

    static func date(_ text: String) -> Date? {
        (try? Date(text, strategy: Date.ISO8601FormatStyle(includingFractionalSeconds: true)))
            ?? (try? Date(text, strategy: Date.ISO8601FormatStyle()))
    }

    /// When to ask again: a time, or seconds from now.
    private func look(_ value: Any) throws -> Date {
        value is String ? try time(value, "look_again") : now.addingTimeInterval(try number(value, "look_again", 0...172_800))
    }

    private func target(_ value: Any?, _ field: String) throws -> HeinzelCardTarget? {
        try optional(value) {
            let text = $0 as? String
            if text == "chat" { return .chat }
            if text == "waiting" { return .waiting }
            // A place only a newer hz knows leads to the card.
            if text?.wholeMatch(of: /[a-z_]{1,20}/) != nil { return .card }
            guard let text, let url = HeinzelCardTarget.address(text) else { throw HeinzelCardProblem.damaged(field) }
            return .address(url)
        }
    }

    private func session(_ value: Any?, _ field: String) throws -> String? {
        try optional(value) {
            guard let id = $0 as? String, NativeRoute.isSessionID(id) else { throw HeinzelCardProblem.damaged(field) }
            return id
        }
    }

    private func color(_ value: Any?, _ field: String) throws -> HeinzelCardColour? {
        try optional(value) {
            if $0 is String { return .role(try word($0, field)) }
            let pair = try object($0, field)
            guard let light = HeinzelCardRGB(hex: pair["light"] as? String), let dark = HeinzelCardRGB(hex: pair["dark"] as? String)
            else { throw HeinzelCardProblem.damaged(field) }
            return .pair(light: light, dark: dark)
        }
    }

    private func ground(_ value: Any?, _ field: String) throws -> HeinzelCardGround? {
        try optional(value) {
            if let raw = $0 as? Object, raw["from"] != nil || raw["to"] != nil {
                guard let from = try color(raw["from"], field), let to = try color(raw["to"], field)
                else { throw HeinzelCardProblem.damaged(field) }
                return .blend(from: from, to: to, angle: try optional(raw["angle"]) { try number($0, field, -360...360) } ?? 180)
            }
            return .plain(try color($0, field)!)
        }
    }
}
