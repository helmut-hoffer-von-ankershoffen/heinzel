import AppKit
import SwiftUI

/// Draws the card views of the widget "From my Heinzels" without a simulator.
///     cards sheet FOLDER_WITH_CARDS OUT_FOLDER    one sheet of pictures for each card
///     cards fuzz                                  2,000 random trees: each is read or refused, each read one is drawn
@main
struct HeinzelCardDrawing {
    static let now = HeinzelCardReading.date("2026-12-26T16:05:00Z")!

    static func size(_ size: HeinzelCardSize) -> CGSize {
        switch size {
        case .small: return CGSize(width: 158, height: 158)
        case .medium: return CGSize(width: 338, height: 158)
        case .large: return CGSize(width: 338, height: 354)
        case .extraLarge: return CGSize(width: 715, height: 354)
        case .circular: return CGSize(width: 76, height: 76)
        case .rectangular: return CGSize(width: 172, height: 76)
        case .inline: return CGSize(width: 234, height: 26)
        }
    }

    @MainActor static func main() throws {
        let words = CommandLine.arguments.dropFirst()
        switch words.first {
        case "sheet": try sheets(from: URL(filePath: words[2]), to: URL(filePath: words[3]), note: words.last == "soon" ? .soon : words.last == "open" ? .open : nil)
        case "fuzz": try fuzz(words.count > 1 ? Int(words[2])! : 2000)
        case "file": try weigh(card: HeinzelCardReading.card(Data(contentsOf: URL(filePath: words[2])), now: now), 0)
        case "weigh": try weigh(Int(words[2])!, deepest: Int(words[3])!, parts: Int(words[4])!)
        default: fatalError("sheet or fuzz")
        }
    }

    /// The samples stand at the time they were written for.
    static func time(_ data: Data) -> Date {
        let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        return HeinzelCardReading.date(body?["generated_at"] as? String ?? "") ?? now
    }

    // MARK: - Pictures

    @MainActor static func widget(_ shown: HeinzelCardShown, _ look: HeinzelCardLook) -> some View {
        let room = size(look.size), lock = look.size.onLockScreen
        var ground = AnyShapeStyle(Color(white: 0.25))
        if look.mode == .colour {
            var face: HeinzelCardFace?
            if case .card(_, let faces, _, _) = shown { face = HeinzelCard.face(for: look.size, in: faces) }
            ground = HeinzelCardFaceView.ground(face, look: look)
        }
        return HeinzelCardPage(shown: shown, look: look)
            .padding(lock ? (look.size == .circular ? 8 : 4) : 16)
            .frame(width: room.width, height: room.height)
            .background(ground)
            .clipShape(RoundedRectangle(cornerRadius: lock ? (look.size == .circular ? 38 : 10) : 22, style: .continuous))
            .environment(\.colorScheme, look.dark || look.mode != .colour ? .dark : .light)
    }

    @MainActor static func write(_ view: some View, to file: URL, scale: Double = 2) throws {
        let renderer = ImageRenderer(content: view)
        renderer.scale = scale
        guard let image = renderer.cgImage, let data = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
        else { throw CocoaError(.fileWriteUnknown) }
        try data.write(to: file)
    }

    @MainActor static func sheets(from folder: URL, to out: URL, note always: HeinzelCardNote? = nil) throws {
        var pictures: [String: Image] = [:]
        for file in try FileManager.default.contentsOfDirectory(at: folder.appending(path: "pictures"), includingPropertiesForKeys: nil) {
            pictures[file.deletingPathExtension().lastPathComponent] = NSImage(contentsOf: file).map(Image.init(nsImage:))
        }
        for file in try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        where file.pathExtension == "json" && file.lastPathComponent != "cards.json" {
            let data = try Data(contentsOf: file)
            let now = Self.time(data).addingTimeInterval(300), card = try HeinzelCardReading.card(data, now: now)
            func look(_ size: HeinzelCardSize, _ mode: HeinzelCardLook.Mode = .colour, dark: Bool = false) -> HeinzelCardLook {
                HeinzelCardLook(size: size, mode: mode, dark: dark, hidesPrivate: size.onLockScreen, now: now, pictures: pictures, still: true,
                                press: { _, view in view }, link: { _, view in view })
            }
            func one(_ look: HeinzelCardLook, _ note: HeinzelCardNote? = nil) -> some View {
                widget(.card(card, faces: card.faces, seen: card.generatedAt, note: always ?? note), look)
            }
            try write(HStack(alignment: .top, spacing: 14) {
                ForEach([false, true], id: \.self) { dark in
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(spacing: 14) { one(look(.small, dark: dark)); one(look(.small, .tinted, dark: dark), .old) }
                        one(look(.medium, dark: dark))
                        one(look(.large, dark: dark), .old)
                        HStack(spacing: 14) { one(look(.circular, .vibrant)); one(look(.rectangular, .vibrant)) }
                        one(look(.inline, .vibrant))
                    }
                }
            }
            .padding(20).background(Color(white: 0.55)), to: out.appending(path: file.deletingPathExtension().lastPathComponent + ".png"))
            print("drawn", file.lastPathComponent, footprint(), "MB")
        }
        let messages: [HeinzelCardMessage] = [.loading, .choose, .empty, .notYet, .gone, .open, .unreachable, .unfit]
        try write(VStack(alignment: .leading, spacing: 14) {
            ForEach(messages.indices, id: \.self) { index in
                HStack(spacing: 14) {
                    ForEach([HeinzelCardSize.small, .medium, .rectangular, .circular], id: \.self) { size in
                        widget(.message(messages[index]), HeinzelCardLook(size: size, mode: size.onLockScreen ? .vibrant : .colour, dark: index % 2 == 1))
                    }
                }
            }
        }
        .padding(20).background(Color(white: 0.55)), to: out.appending(path: "messages.png"))
    }

    // MARK: - Random trees

    struct Dice: RandomNumberGenerator {
        var state: UInt64
        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var mixed = state
            mixed = (mixed ^ (mixed >> 30)) &* 0xBF58_476D_1CE4_E5B9
            mixed = (mixed ^ (mixed >> 27)) &* 0x94D0_49BB_1331_11EB
            return mixed ^ (mixed >> 31)
        }
    }

    @MainActor static func fuzz(_ count: Int) throws {
        var read = 0, refused = 0, kept = 0, most = 0
        let start = footprint()
        for seed in 0..<count { try autoreleasepool {
            var random = HeinzelCardRandom(dice: Dice(state: UInt64(seed)), wild: seed % 2 == 1)
            let body = random.card()
            let data = try JSONSerialization.data(withJSONObject: body, options: .fragmentsAllowed)
            do {
                let card = try HeinzelCardReading.card(data, now: now)
                read += 1
                let bare = try HeinzelCardReading.withoutPrivate(data), open: HeinzelCard
                do { open = try HeinzelCardReading.card(bare, now: now) } catch { preconditionFailure("seed \(seed) is refused without its private parts: \(error)") }
                precondition(open.faces.values.allSatisfy { !$0.root.all.contains { $0.style.isPrivate } }, "private stayed, seed \(seed)")
                precondition(!String(decoding: bare, as: UTF8.self).contains(HeinzelCardRandom.secret), "secret, seed \(seed)")
                kept += 1
                let size = HeinzelCardSize.allCases[seed % HeinzelCardSize.allCases.count]
                let look = HeinzelCardLook(size: size, mode: [.colour, .tinted, .vibrant][seed % 3], dark: seed % 4 < 2,
                                           hidesPrivate: seed % 5 == 0, now: now, letters: [1, 1.35][seed % 2])
                let shown = card.expecting(["a": .number(3), "b": .words("done")])
                let renderer = ImageRenderer(content: widget(.card(shown, faces: shown.faces, seen: card.generatedAt, note: nil), look))
                precondition(renderer.cgImage != nil, "no picture, seed \(seed)")
            } catch is HeinzelCardProblem { refused += 1 }
            most = max(most, footprint() - start)
        } }
        precondition(read > count / 4 && refused > count / 10, "read \(read), refused \(refused)")
        print("PASS: \(count) random cards, \(read) drawn, \(refused) refused, \(kept) without private parts, at most \(most) MB more memory")
    }

    /// One random card in a program of its own: its parts, the seconds and the memory of drawing it.
    @MainActor static func weigh(_ seed: Int, deepest: Int, parts: Int) throws {
        var random = HeinzelCardRandom(dice: Dice(state: UInt64(seed)), wild: false)
        (random.deepest, random.most) = (deepest, parts)
        let body = random.card()
        if CommandLine.arguments.contains("json") { return print(String(decoding: try JSONSerialization.data(withJSONObject: body, options: .prettyPrinted), as: UTF8.self)) }
        let card = try HeinzelCardReading.card(JSONSerialization.data(withJSONObject: body), now: now)
        try weigh(card: card, seed)
    }

    @MainActor static func weigh(card: HeinzelCard, _ seed: Int) throws {
        // What the first picture of any program costs is not the card's.
        let first = Data(#"{"version":1,"generated_at":"2026-12-26T16:00:00Z","id":"a","title":"","maker":"","revision":"r","workspace_id":"\#(String(repeating: "a", count: 64))","faces":{"small":{"root":{"is":"column","parts":[{"is":"text","words":"a 👩‍👩‍👧 日本語のことば"},{"is":"text","words":"👩‍👩‍👧 日本語のことば","role":"hero","weight":"bold"},{"is":"progress","from":"2026-12-26T00:00:00Z","until":"2026-12-27T00:00:00Z"},{"is":"clock","at":"2026-12-27T00:00:00Z","shows":"timer"},{"is":"picture","id":"p","words":"p"},{"is":"wave","level":0.5},{"is":"number","value":1},{"is":"icon","name":"star"},{"is":"chart","form":"bars","series":[{"points":[["a",1]]}]},{"is":"gauge","value":1}]}}}}"#.utf8)
        let plain = try HeinzelCardReading.card(first, now: now)
        for size in [HeinzelCardSize.small, .large, .small, .large, .medium] {
            var look = HeinzelCardLook()
            look.size = size
            _ = ImageRenderer(content: widget(.card(plain, faces: plain.faces, seen: now, note: nil), look)).cgImage
        }
        for size in [HeinzelCardSize.small, .large] {
            guard let face = HeinzelCard.face(for: size, in: card.faces) else { continue }
            let before = footprint(), began = Date.now
            var look = HeinzelCardLook()
            (look.size, look.now, look.still) = (size, now, true)
            let renderer = ImageRenderer(content: widget(.card(card, faces: card.faces, seen: card.generatedAt, note: nil), look))
            // Laid out but not painted: a widget hands its layout to the system, which paints it elsewhere.
            renderer.render { _, _ in }
            let laid = footprint() - before
            _ = renderer.cgImage
            print(seed, size, face.root.all.count, "parts", String(format: "%.2f s", Date.now.timeIntervalSince(began)), laid, "MB laid out,", footprint() - before, "MB painted",
                  Dictionary(grouping: face.root.all) { String("\($0.kind)".prefix { $0 != "(" }) }.map { "\($0.key):\($0.value.count)" }.sorted().joined(separator: " "))
        }
    }

    /// The memory this program holds, in MB: the system ends a widget that takes more than about 30.
    static func footprint() -> Int {
        var info = task_vm_info_data_t(), count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
        }
        return result == KERN_SUCCESS ? Int(info.phys_footprint) / 1_048_576 : 0
    }
}

/// Random cards: half of them within the contract, half with anything anywhere.
struct HeinzelCardRandom {
    static let secret = "secret-word"
    var dice: HeinzelCardDrawing.Dice
    let wild: Bool
    /// A wild card goes over every limit now and then.
    var left = 0
    var most = HeinzelCardReading.maxNodes
    var deepest = HeinzelCardReading.maxDepth
    var within = (many: false, tap: false)

    init(dice: HeinzelCardDrawing.Dice, wild: Bool) {
        (self.dice, self.wild) = (dice, wild)
        if wild, chance(0.1) { deepest += 3 }
    }

    mutating func one<T>(_ values: [T]) -> T { values.randomElement(using: &dice)! }
    mutating func chance(_ share: Double) -> Bool { Double.random(in: 0...1, using: &dice) < share }

    /// The value, or now and then in a wild card something else.
    mutating func or(_ value: Any) -> Any {
        guard wild, chance(0.012) else { return value }
        return one([NSNull(), -1, 1e300, "\u{202E}x", String(repeating: "w", count: 201), [1, [2]], ["is": "text"], true, "", 0.5, "https://user@example.org"] as [Any])
    }

    mutating func words() -> String {
        one(["Merged", "6 of 8", "Überraschungsbesuch am Nachmittag", "a", "", "**bold** [x](https://example.org)", "日本語のことば", "👩‍👩‍👧 family", String(repeating: "long ", count: 40)])
    }

    mutating func color() -> Any {
        one([one(["ink", "quiet", "accent", "good", "warn", "bad", "ground", "card"]), ["light": "#808080", "dark": "#7f7f7f"], ["light": "#ffffff", "dark": "#000000"]] as [Any])
    }

    mutating func number() -> Double { one([0, 1, -3, 5.25, 1_234_567.891, 1e15, -1e15, 0.0001, 42]) }

    mutating func parts(_ depth: Int) -> [Any] { (0..<Int.random(in: 0...5, using: &dice)).map { _ in node(depth + 1) } }

    mutating func node(_ depth: Int) -> Any {
        left -= 1
        let leaves = ["text", "text", "number", "clock", "icon", "gauge", "progress", "chart", "days", "picture", "shape", "wave", "space", "rule", "unheard"].filter { !within.tap || !HeinzelCardReading.tooMuchToTap.contains($0) }
        let holders = ["column", "row"] + (within.tap ? [] : ["layers", "button", "link"]) + (within.many || within.tap ? [] : ["grid", "list"])
        let name = depth >= deepest || left < depth * 6 ? one(leaves) : one(chance(0.5) ? holders : leaves)
        var node: [String: Any] = ["is": or(name)]
        let outside = within
        if !wild || chance(0.95) { within = (outside.many || name == "grid" || name == "list", outside.tap || name == "button" || name == "link") }
        defer { within = outside }
        switch name {
        case "column", "row", "layers": node["parts"] = parts(depth); node["gap"] = or(8); node["align"] = or(one(["start", "center", "end", "top", "bottomEnd"]))
        case "grid": node["parts"] = parts(depth); node["columns"] = or(one([1, 2, 3, 7]))
        case "list": node["rows"] = parts(depth); node["more"] = or(3)
        case "button": node["parts"] = parts(depth); node["key"] = or("plus"); node["expect"] = ["a": 6, "b": "x"]
        case "link": node["parts"] = parts(depth); node["to"] = or(one(["chat", "https://example.org/a?b=c"]))
        case "text": node["words"] = or(words()); node["role"] = or(one(["hero", "title", "body", "note", "small"])); node["lines"] = or(2)
        case "number": node["value"] = or(chance(0.2) ? NSNull() : number()); node["unit"] = or(words()); node["change"] = or(one(["up", "down", "same"]))
        case "clock": node["at"] = or(one(["2026-12-26T18:00:00Z", "2026-12-20T18:00:00.123Z", "2027-05-01T00:00:00+00:00"])); node["shows"] = or(one(["timer", "until", "since", "time", "date"]))
        case "icon": node["name"] = or(one(["star.fill", "no.such.icon"]))
        case "gauge": node["value"] = or(number()); node["low"] = or(0); node["high"] = or(10); node["form"] = or(one(["ring", "arc", "bar"])); node["label"] = or(words())
        case "progress": node["from"] = or("2026-12-26T10:00:00Z"); node["until"] = or("2026-12-27T10:00:00Z"); node["form"] = or(one(["ring", "bar"]))
        case "chart":
            node["form"] = or(one(["bars", "line", "area", "dots"])); node["axes"] = or(one(["none", "x", "xy"])); node["goal"] = or(number())
            node["series"] = (0..<Int.random(in: 0...3, using: &dice)).map { _ -> Any in
                let points = (0..<one([0, 1, 2, 7, 60])).map { index -> Any in [String(index), chance(0.2) ? NSNull() : number()] as [Any] }
                return ["name": words(), "color": color(), "points": or(points)] as [String: Any]
            }
        case "days": node["values"] = (0..<one([0, 1, 30, 371])).map { _ -> Any in chance(0.1) ? NSNull() : Double.random(in: 0...1, using: &dice) }; node[one(["rows", "columns"])] = or(7)
        case "picture": node["id"] = or("heron"); node["fit"] = or(one(["fill", "whole"])); node["words"] = or(words())
        case "shape": node["form"] = or(one(["box", "round", "circle", "capsule"]))
        case "wave": node["level"] = or(Double.random(in: 0...1, using: &dice))
        case "unheard" where chance(0.5): node["else"] = or(words())
        default: break
        }
        if chance(0.3) { node["color"] = or(color()) }
        if chance(0.2) { node["ground"] = or(chance(0.5) ? color() : ["from": color(), "to": color(), "angle": 45]) }
        if chance(0.2) { node["pad"] = or(10); node["corner"] = or(12) }
        if chance(0.1) { node["wide"] = or(one([1, 40, 800])) }
        if chance(0.1) { node["tall"] = or(one([1, 40, 800])) }
        if chance(0.2) { node["grow"] = or(true) }
        if chance(0.2) { node["dim"] = or(0.9) }
        if chance(0.2) { node["say"] = or(words()) }
        if chance(0.3) { node["key"] = or(one(["a", "b"])) }
        if chance(0.12) { node["private"] = true; if name == "text" { node["words"] = Self.secret } }
        return or(node)
    }

    mutating func card() -> Any {
        var faces: [String: Any] = [:]
        for size in HeinzelCardSize.allCases where chance(0.6) || size == .small || size == .medium {
            left = wild && chance(0.1) ? most * 2 : most
            faces[size.rawValue] = or(["root": node(1), "ground": or(chance(0.5) ? NSNull() : ["from": color(), "to": color()]), "opens": or("chat")] as [String: Any])
        }
        return or(["version": or(one([1, 1, 2])), "workspace_id": String(repeating: "a", count: 64), "generated_at": or("2026-12-26T16:00:00Z"),
                   "id": or("card"), "title": or("Card"), "maker": or("Mika"), "revision": or("r1"), "fresh_until": or("2026-12-26T17:00:00Z"),
                   "look_again": or(900), "faces": faces, "later": or([Any]())] as [String: Any])
    }
}
