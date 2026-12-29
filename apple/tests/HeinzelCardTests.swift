import Foundation

/// The widget "From my Heinzels" without a system around it: what is read and refused, kept and forgotten, where a
/// tap leads, what a press shows, and which entries a timeline has. `HeinzelCardTests FOLDER_WITH_CARDS`.
@main
struct HeinzelCardTests {
    static let now = HeinzelCardReading.date("2026-12-26T16:05:00Z")!
    static let scope = String(repeating: "b", count: 64)

    static func data(_ body: [String: Any]) -> Data { try! JSONSerialization.data(withJSONObject: body) }

    static func body(_ root: [String: Any], _ more: [String: Any] = [:]) -> [String: Any] {
        ["version": 1, "workspace_id": String(repeating: "a", count: 64), "generated_at": "2026-12-26T16:00:00Z", "id": "one", "title": "One",
         "maker": "Mika", "revision": "r1", "faces": ["small": ["root": root], "medium": ["root": root]]].merging(more) { $1 }
    }

    static func problem(_ body: [String: Any]) -> HeinzelCardProblem? {
        do { _ = try HeinzelCardReading.card(data(body), now: now); return nil } catch { return error as? HeinzelCardProblem }
    }

    static func freshStore() -> HeinzelCardStore {
        let root = FileManager.default.temporaryDirectory.appending(path: "cards-" + UUID().uuidString, directoryHint: .isDirectory)
        return HeinzelCardStore(root: root, scope: scope)!
    }

    @MainActor static func main() async throws {
        try samples(URL(filePath: CommandLine.arguments[1]))
        limits()
        addresses()
        colours()
        try keeping()
        try await updating()
        try links()
        try plans()
        await presses()
        #if os(macOS)
        await macPresses()
        #endif
        print("PASS: cards are read, kept, linked, pressed and planned")
    }

    /// hz writes the samples with its own code, so what it sends and what the app takes cannot drift apart.
    static func samples(_ folder: URL) throws {
        func read(_ name: String) throws -> (data: Data, now: Date) {
            let data = try Data(contentsOf: folder.appending(path: name + ".json"))
            let body = try JSONSerialization.jsonObject(with: data) as! [String: Any]
            return (data, HeinzelCardReading.date(body["generated_at"] as! String)!)
        }
        for file in try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
        where file.pathExtension == "json" && file.lastPathComponent != "cards.json" {
            let sample = try read(file.deletingPathExtension().lastPathComponent)
            let card = try HeinzelCardReading.card(sample.data, now: sample.now)
            precondition(card.faces[.small] != nil && card.faces[.medium] != nil, file.lastPathComponent)
        }
        let cards = try read("cards"), list = try HeinzelCardReading.list(cards.data, now: cards.now)
        precondition(list.cards.count > 5 && list.cards.first?.sizes.contains(.small) == true)
        let unknown = try read("unknown"), later = try read("later")
        let newer = try HeinzelCardReading.card(unknown.data, now: unknown.now), day = try HeinzelCardReading.card(later.data, now: later.now)
        precondition(newer.faces.values.contains { $0.root.needsUpdate } && !day.later.isEmpty)
    }

    static func limits() {
        let text: [String: Any] = ["is": "text", "words": "a"]
        precondition(problem(body(text)) == nil)
        precondition(problem(body(["is": "column", "parts": Array(repeating: text, count: 99)])) == nil)
        precondition(problem(body(["is": "column", "parts": Array(repeating: text, count: 100)])) == .tooMuch("parts"))
        func nested(_ depth: Int) -> [String: Any] { depth == 1 ? text : ["is": "row", "parts": [nested(depth - 1)]] }
        precondition(problem(body(nested(5))) == nil && problem(body(nested(6))) == .tooMuch("depth"))
        let list: [String: Any] = ["is": "list", "rows": [text]], grid: [String: Any] = ["is": "grid", "columns": 2, "parts": [["is": "row", "parts": [list]]]]
        precondition(problem(body(grid)) == .tooMuch("nested") && problem(body(["is": "link", "to": "chat", "parts": [["is": "row", "parts": [["is": "button", "key": "a", "parts": [text]]]]]])) == .damaged("tap")
                     && problem(body(["is": "column", "parts": [list, list]])) == nil)
        precondition(problem(body(["is": "text", "words": String(repeating: "a", count: 201)])) == .tooMuch("words"))
        for words in ["a\u{202E}b", "a\nb", "a\u{0}"] { precondition(problem(body(["is": "text", "words": words])) == .damaged("words"), words) }
        precondition(problem(body(["is": "number", "value": true])) == .damaged("value"), "a flag is no number")
        precondition(problem(body(["is": "clock", "at": "2126-01-01T00:00:00Z", "shows": "timer"])) == .damaged("at"))
        precondition(problem(body(["is": "clock", "at": "2026-12-27T00:00:00", "shows": "timer"])) == .damaged("at"), "a time says where")
        precondition(problem(body(["is": "progress", "from": "2026-12-27T00:00:00Z", "until": "2026-12-26T00:00:00Z"])) == .damaged("until"))
        precondition(problem(body(["is": "gauge", "value": 1, "low": 5, "high": 5])) == .damaged("low"))
        precondition(problem(body(["is": "text", "words": "a", "color": "url(x)"])) == .damaged("color"))
        precondition(problem(body(["is": "text", "words": "a", "private": "yes"])) == .damaged("private"), "unclear is refused, never shown")
        let points = Array(repeating: ["a", 1] as [Any], count: 101)
        precondition(problem(body(["is": "chart", "form": "line", "series": [["points": points], ["points": points]]])) == .tooMuch("points"))
        precondition(problem(body(text, ["workspace_id": "a"])) == .damaged("workspace_id") && problem(body(text, ["version": "1"])) == .damaged("version"))
        precondition(problem(body(text, ["later": Array(repeating: ["at": "2026-12-26T17:00:00Z", "faces": ["small": ["root": text]]], count: 25)])) == .tooMuch("later"))
        precondition((try? HeinzelCardReading.card(Data(count: HeinzelCardReading.maxBytes + 1), now: now)) == nil)
        // A newer hz: what cannot be read is left out, and private stays private.
        let newer = try! HeinzelCardReading.card(data(body(["is": "text", "words": "secret", "role": "giant", "private": true], ["version": 2])), now: now)
        precondition(newer.faces[.small]!.root.kind == .unknown(nil) && newer.hasPrivate)
        // An icon that is not in the list never reaches the system.
        let icon = try! HeinzelCardReading.card(data(body(["is": "icon", "name": "no.such.icon"])), now: now)
        precondition(icon.faces[.small]!.root.kind == .icon(name: nil, role: .body))
    }

    static func addresses() {
        for good in ["https://example.org/a?b=c#d", "https://sub.example-shop.co.uk"] { precondition(HeinzelCardTarget.address(good) != nil, good) }
        for bad in ["http://example.org", "https://user@example.org", "https://user:pw@example.org", "https://example.org:8443", "https://127.0.0.1",
                    "https://[::1]/", "https://2130706433", "https://localhost", "javascript:alert(1)", "https://example.org.", "heinzel://app/workspace",
                    "https://0x7f.1", "https:///a", "file:///etc", ""] {
            precondition(HeinzelCardTarget.address(bad) == nil, bad)
        }
    }

    static func colours() {
        let grey = HeinzelCardRGB(hex: "#808080")!
        precondition(abs(HeinzelCardRGB.white.contrast(to: .black) - 21) < 0.01)
        for red in stride(from: 0.0, through: 1, by: 0.25) {
            for green in stride(from: 0.0, through: 1, by: 0.25) {
                for blue in stride(from: 0.0, through: 1, by: 0.25) {
                    let ground = HeinzelCardRGB(red, green, blue)
                    precondition(grey.readable(on: [ground], ratio: 4.5).contrast(to: ground) >= 4.5, "\(ground)")
                    precondition(ground.readable(on: [ground], ratio: 4.5).contrast(to: ground) >= 4.5, "\(ground) on itself")
                }
            }
        }
        for dark in [false, true] {
            let ground = HeinzelCardColour.role(.ground).rgb(dark: dark)
            for role in [HeinzelCardColour.Role.ink, .quiet, .accent, .good, .warn, .bad] {
                precondition(HeinzelCardColour.role(role).rgb(dark: dark).contrast(to: ground) >= 4.5, "\(role) \(dark)")
            }
        }
        let blend = HeinzelCardGround.blend(from: .pair(light: .black, dark: .black), to: .pair(light: .white, dark: .white), angle: 0).colours(dark: false)
        let words = grey.readable(on: blend, ratio: 4.5)
        precondition(blend.allSatisfy { words.contrast(to: $0) >= 4.5 }, "words are readable on both ends of a blend")
    }

    static func keeping() throws {
        let store = freshStore()
        defer { HeinzelCardStore.wipe(root: store.folder.deletingLastPathComponent()) }
        let secret: [String: Any] = ["is": "column", "parts": [["is": "text", "words": "Public"], ["is": "number", "value": 4711, "say": "4711 euros", "private": true]]]
        try store.keep(data(body(secret)), for: .card("one"), tag: "t", seen: now)
        precondition(store.card(for: .card("one"), now: now)?.whole == true)
        let open = try String(contentsOf: store.folder.appending(path: "open-one.json"), encoding: .utf8)
        let kept = try JSONDecoder().decode(HeinzelCardStore.Kept.self, from: Data(open.utf8))
        precondition(!String(decoding: kept.body, as: UTF8.self).contains("4711"), "a locked device can read no private value")
        // The whole one cannot be read while locked: the open one stands in.
        try FileManager.default.removeItem(at: store.folder.appending(path: "card-one.json"))
        let locked = store.card(for: .card("one"), now: now)!
        precondition(!locked.whole && locked.card.faces[.small]!.root.parts.last?.kind == .hidden)
        // Where something is hidden, no colour tells what it would have said.
        func colours(_ face: [String: Any], hiding: Bool = true) -> [Bool] {
            let sent = data(body([:], ["faces": ["small": face]])), whole = try! HeinzelCardReading.card(sent, now: now)
            let stored = try! HeinzelCardReading.card(HeinzelCardReading.withoutPrivate(sent), now: now)
            let drawn = HeinzelCardPage.face(in: whole.faces, look: HeinzelCardLook(size: .small, hidesPrivate: hiding))
            return [stored.faces[.small], drawn].map { $0?.ground != nil || $0?.tint != nil || $0?.root.all.contains { $0.style.ground != nil } == true }
        }
        let calm: [String: Any] = ["is": "text", "words": "a"], low: [String: Any] = ["is": "number", "value": 90, "private": true, "ground": "bad"]
        precondition(colours(["root": calm, "ground": "bad", "tint": "bad"]) == [true, true])
        precondition(colours(["root": calm, "ground": "bad", "tint": "bad", "private": true]) == [false, false])
        precondition(colours(["root": ["is": "row", "parts": [calm, low]], "ground": "bad", "tint": "bad"]) == [false, false])
        precondition(colours(["root": ["is": "row", "parts": [calm, low]], "ground": "bad"], hiding: false) == [false, true])
        try telling()
        try languages()
        // A day without hz ends the private parts, not the card.
        try store.keep(data(body(secret)), for: .card("one"), tag: "t", seen: now)
        precondition(store.card(for: .card("one"), now: now.addingTimeInterval(86_401))?.whole == false)
        // Damage and another card never replace the good one.
        precondition((try? store.keep(data(body(["is": "text"])), for: .card("one"), tag: nil, seen: now)) == nil)
        precondition((try? store.keep(data(body(secret, ["id": "two"])), for: .card("one"), tag: nil, seen: now)) == nil)
        precondition(store.card(for: .card("one"), now: now)?.card.id == "one" && store.card(for: .card("two"), now: now) == nil)
        // The list takes cards away that are no longer on this device; another workspace's folder goes whole.
        let other = HeinzelCardStore(root: store.folder.deletingLastPathComponent(), scope: String(repeating: "c", count: 64))!
        try other.keep(data(body(secret)), for: .card("one"), tag: nil, seen: now)
        store.wipeOthers()
        precondition(other.card(for: .card("one"), now: now) == nil && store.card(for: .card("one"), now: now) != nil)
        try store.keep(list: data(["version": 1, "workspace_id": String(repeating: "a", count: 64), "generated_at": "2026-12-26T16:00:00Z", "cards": [Any]()]), seen: now)
        precondition(store.card(for: .card("one"), now: now) == nil)
        // A locked device can read the first file only: it holds no title of a private card.
        let listed: [String: Any] = ["id": "two", "title": "Doctor", "maker": "Mika", "revision": "r", "private": true, "faces": ["small"], "chosen": true]
        try store.keep(list: data(["version": 1, "workspace_id": String(repeating: "a", count: 64), "generated_at": "2026-12-26T16:00:00Z", "cards": [listed]]), seen: now)
        precondition(store.list()?.cards.first?.name == "Doctor")
        try FileManager.default.removeItem(at: store.folder.appending(path: "titles.json"))
        precondition(store.list()?.cards.first?.name == "Private widget")
        let picked = store.list()!, offered = HeinzelCardEntity.card(picked.cards[0], scope: String(repeating: "a", count: 64))
        precondition(offered.name == "Private widget" && offered.detail.hasPrefix("from Mika") && HeinzelCardEntity.place(1, picked).detail == "Now: Private widget")
        let named = try HeinzelCardReading.card(HeinzelCardReading.withoutPrivate(data(body(secret, ["private": true, "title": "Doctor"]))), now: now)
        precondition(named.title.isEmpty && named.name(hidden: false) == "Private widget")
        precondition(HeinzelCardStore(root: store.folder, scope: "../x") == nil && store.card(for: .card("../list"), now: now) == nil)
        precondition((try? store.keep(picture: Data("<svg/>".utf8), id: "p", secret: false)) == nil, "only PNG and JPEG")
    }

    /// What a locked device can read, and what is drawn where private is hidden, tells nothing of it by another way.
    static func telling() throws {
        func text(_ words: String, _ more: [String: Any] = [:]) -> [String: Any] { ["is": "text", "words": words].merging(more) { $1 } }
        func column(_ parts: [[String: Any]]) -> [String: Any] { ["is": "column", "parts": parts] }
        func stored(_ root: [String: Any], _ more: [String: Any] = [:]) throws -> (text: String, card: HeinzelCard, whole: HeinzelCard) {
            let sent = data(body(root, more)), bare = try HeinzelCardReading.withoutPrivate(sent)
            return (String(decoding: bare, as: UTF8.self), try HeinzelCardReading.card(bare, now: now), try HeinzelCardReading.card(sent, now: now))
        }
        func drawn(_ card: HeinzelCard) -> HeinzelCardNode? { HeinzelCardPage.face(in: card.faces, look: HeinzelCardLook(size: .small, hidesPrivate: true))?.root }
        // A button beside a hidden part leads to its words, also from another face.
        let pay: [String: Any] = ["is": "button", "key": "pay", "parts": [text("Paid")], "expect": ["sum": "1 of 4711, Letter of the court"]]
        let court = try stored(column([text("0 of 4711, Letter of the court", ["private": true, "key": "sum"]), pay]))
        precondition(!court.text.contains("4711") && !court.text.contains("Letter") && court.card.button("pay")?.expect == [:])
        precondition(drawn(court.whole)?.button("pay")?.expect == [:] && court.whole.button("pay")?.expect.isEmpty == false)
        let apart = try stored(pay, ["later": [["at": "2026-12-26T18:00:00Z", "faces": ["small": ["root": text("4711", ["private": true])]]]]])
        precondition(!apart.text.contains("4711") && apart.card.button("pay") != nil)
        let open = try stored(pay)
        precondition(open.text.contains("4711") && !open.whole.hasPrivate, "nothing is private: the button keeps what it says")
        // An empty private list looks like a full one, in the drawing and in the stored copy.
        let count = text("0", ["private": true]), rows: [String: Any] = ["is": "list", "rows": [text("From Anna"), text("From Ben")].map { $0.merging(["private": true]) { $1 } }, "more": 7]
        for filled in [column([text("Mails"), count, rows]), column([text("Mails"), count, ["is": "space"], ["is": "rule"], count]),
                       column([text("Mails"), column([count, count])])] {
            let empty = try stored(column([text("Mails"), count])), full = try stored(filled)
            precondition(drawn(empty.whole) == drawn(full.whole), "\(drawn(full.whole)!.parts)")
            precondition(empty.card.faces[.small]!.root == full.card.faces[.small]!.root, "\(full.card.faces[.small]!.root.parts)")
            precondition(drawn(full.whole)?.parts.map(\.kind) == [.text(words: "Mails", role: .body, lines: 1, mono: false), .hidden], "\(drawn(full.whole)!.parts)")
        }
        let mixed = try stored(["is": "list", "rows": [text("Public"), text("4711", ["private": true])], "more": 88345])
        precondition(!mixed.text.contains("88345") && drawn(mixed.whole)?.parts.count == 2)
        // Private in what this app does not understand counts as well.
        let calm = text("a")
        let unknown: [String: Any] = ["is": "orbit", "else": "Update", "moons": [["words": "4711", "private": true]]]
        for (root, more) in [(unknown, ["version": 2]), (calm, ["version": 2, "faces": ["small": ["root": calm], "watch": ["root": text("4711", ["private": true])]]]),
                             (calm, ["version": 2, "faces": ["small": ["root": calm, "ground": "bad", "private": true]]])] as [([String: Any], [String: Any])] {
            let one = try stored(root, more)
            precondition(one.whole.hasPrivate && !one.text.contains("4711"), one.text)
        }
        // A moment at which nothing open changes would tell when something private does.
        func moment(_ hour: Int, _ root: [String: Any]) -> [String: Any] { ["at": "2026-12-26T\(hour):00:00Z", "faces": ["small": ["root": root]]] }
        func visit(_ who: String, _ open: String = "Next") -> [String: Any] { column([text(open), text(who, ["private": true])]) }
        let visits = try stored(visit("Anna"), ["later": [moment(20, visit("Cem", "Done")), moment(18, visit("Ben")), moment(21, visit("Dora", "Done")), moment(22, visit("Eva"))]])
        precondition(visits.card.later.map(\.at) == [20, 22].map { Self.hour($0) } && visits.whole.later.count == 4, "\(visits.card.later.map(\.at))")
        precondition(!visits.text.contains("T18:00") && !visits.text.contains("T21:00") && visits.whole.withoutPrivate().later == visits.card.later)
        let always = try stored(calm, ["later": [moment(18, calm)]])
        precondition(always.card.later.count == 1, "nothing is private: it stays as hz sent it")
        let plain = try stored(calm, ["faces": ["small": ["root": calm, "private": false]]])
        precondition(!plain.whole.hasPrivate)
    }

    static func hour(_ hour: Int) -> Date { HeinzelCardReading.date("2026-12-26T\(hour):00:00Z")! }

    /// The app's few words on a card are in the card's language; one that names none, or one the app doesn't speak, is English.
    static func languages() throws {
        func card(_ language: Any?) -> HeinzelCard { try! HeinzelCardReading.card(data(body(["is": "text", "words": "a"], language.map { ["language": $0] } ?? [:])), now: now) }
        for (sent, read) in [(nil, .en), ("en", .en), ("de", .de), ("fr", .en), (7, .en), (["de"], .en)] as [(Any?, HeinzelCardLanguage)] {
            precondition(card(sent).language == read, "\(String(describing: sent))")
        }
        let german = card("de"), says = german.language
        precondition(HeinzelCardPage.from(german).hasPrefix("von ") && HeinzelCardPage.from(card(nil)).hasPrefix("from "))
        precondition(german.withoutPrivate().language == .de && german.expecting([:]).language == .de)
        precondition(says("and %@ more", "3") == "und 3 mehr" && says("%@ of %@", "%@", "5") == "% @ von 5" && says("Not in the list") == "Not in the list")
        precondition(HeinzelCardFooter.age(from: now.addingTimeInterval(-300), to: now, locale: says.locale) == "\u{76}or 5 Min.")
        for (region, written) in [("en_US", "1,5"), ("en_GB", "1,5"), ("en_DE", "1,5"), ("de_DE", "1,5"), ("en_CH", "1.5")] {
            let locale = says.locale(for: Locale(identifier: region))
            precondition(HeinzelCardNumber.written(1.5, digits: nil, locale: locale) == written, "\(region): \(locale.identifier)")
        }
        for (english, german) in HeinzelCardLanguage.german {
            precondition(english.components(separatedBy: "%@").count == german.components(separatedBy: "%@").count, english)
        }
    }

    static func updating() async throws {
        let store = freshStore()
        defer { HeinzelCardStore.wipe(root: store.folder.deletingLastPathComponent()) }
        let update = HeinzelCardUpdate(store: store, workspaceID: String(repeating: "a", count: 64))
        let tag = "W/\"" + String(repeating: "0", count: 64) + "\"", card = data(body(["is": "text", "words": "a"]))
        func ask(_ answer: HeinzelCardAnswer, at: Date = now, tag expected: String? = nil) async -> HeinzelCardUpdate.Outcome {
            await update.card(.card("one"), now: at, ask: { sent in precondition(sent == expected, "\(sent ?? "none")"); return answer }, picture: { _ in .unreachable })
        }
        guard case .current = await ask(.fresh(card, tag: tag)) else { preconditionFailure() }
        guard case .current = await ask(.unchanged, at: now.addingTimeInterval(900), tag: tag) else { preconditionFailure() }
        precondition(store.card(for: .card("one"), now: now)?.kept.seen == now.addingTimeInterval(900), "unchanged is news too")
        for (bad, why) in [(data(body(["is": "text"])), .unfit), (data(body(["is": "text", "words": "b"], ["workspace_id": String(repeating: "d", count: 64)])), .unreachable)] as [(Data, HeinzelCardUpdate.Outcome)] {
            let outcome = await ask(.fresh(bad, tag: tag), tag: tag)
            precondition(outcome == why && store.card(for: .card("one"), now: now)?.kept.body == card, "the last good card stays")
        }
        let offline = await ask(.unreachable, tag: tag), old = await ask(.notYet, tag: tag)
        precondition(offline == .unreachable && old == .notYet && store.card(for: .card("one"), now: now) != nil)
        let gone = await ask(HeinzelCardAnswer(status: 404, body: Data(#"{"error":"gone"}"#.utf8), tag: nil), tag: tag)
        precondition(gone == .gone && store.card(for: .card("one"), now: now) == nil)
        precondition(HeinzelCardAnswer(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8), tag: nil) == .notYet)
        precondition(HeinzelCardAnswer(status: 404, body: Data(#"{"error":"empty"}"#.utf8), tag: nil) == .empty)
        precondition(HeinzelCardAnswer(status: 401, body: Data(), tag: nil) == .refused && HeinzelCardAnswer(status: 302, body: Data(), tag: nil) == .unreachable)
    }

    static func links() throws {
        let store = freshStore()
        defer { HeinzelCardStore.wipe(root: store.folder.deletingLastPathComponent()) }
        let session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", address = URL(string: "https://example.org/a")!
        let link: [String: Any] = ["is": "link", "to": "https://example.org/a", "parts": [["is": "text", "words": "a"]]]
        try store.keep(data(body(link, ["chat": session])), for: .card("one"), tag: nil, seen: .now)
        let find: (String) -> HeinzelCardStore? = { $0 == scope ? store : nil }
        let tapped = HeinzelCardRoute.url(scope: scope, card: "one", target: .address(address))!
        precondition(!tapped.absoluteString.contains("example"), "the link names no address")
        precondition(HeinzelCardRoute.destination(tapped, store: find) == .address(address))
        precondition(HeinzelCardRoute.destination(HeinzelCardRoute.url(scope: scope, card: "one", target: .chat)!, store: find) == .route(.chat(workspace: scope, id: session)))
        let elsewhere = HeinzelCardRoute.url(scope: scope, card: "one", target: .address(URL(string: "https://example.com")!))!
        precondition(HeinzelCardRoute.destination(elsewhere, store: find) == .route(.chat(workspace: scope, id: session)), "an address the card does not have opens its chat")
        precondition(HeinzelCardRoute.destination(HeinzelCardRoute.url(scope: scope, card: "two", target: nil)!, store: find) == .route(.workspace))
        for bad in ["heinzel://app/card/\(scope)/one/https", "heinzel://app/card/\(scope)/one/chat?x=1", "https://app/card/\(scope)/one/chat", "heinzel://app/card/x/one/chat"] {
            precondition(HeinzelCardRoute.destination(URL(string: bad)!, store: find) == nil, bad)
        }
    }

    static func plans() throws {
        let text: [String: Any] = ["is": "text", "words": "a", "private": true]
        let card = try HeinzelCardReading.card(data(body(text, [
            "fresh_until": "2026-12-26T17:00:00Z", "look_again": 60,
            "later": [["at": "2026-12-26T18:00:00Z", "faces": ["small": ["root": ["is": "text", "words": "b"]]]]]])), now: now)
        let plan = HeinzelCardPlan(card: card, seen: now, pressed: nil, asked: true, mayRefresh: true, now: now)
        precondition(plan.again >= now.addingTimeInterval(HeinzelCardPlan.soonest), "never sooner than a quarter of an hour")
        precondition(plan.entries.count <= HeinzelCardPlan.most && plan.entries.first?.at == now)
        precondition(zip(plan.entries, plan.entries.dropFirst()).allSatisfy { $0.at < $1.at })
        func shown(_ at: Date) -> (card: HeinzelCard, faces: [HeinzelCardSize: HeinzelCardFace], note: HeinzelCardNote?) {
            guard case .card(let card, let faces, _, let note)? = plan.entries.last(where: { $0.at <= at })?.shown else { preconditionFailure() }
            return (card, faces, note)
        }
        precondition(plan.entries.contains { $0.at == now.addingTimeInterval(24 * 3600) })
        precondition(shown(now).note == nil && shown(now.addingTimeInterval(3400)).note == .old, "old once it is no longer fresh")
        precondition(shown(now.addingTimeInterval(7200)).faces[.small]?.root.kind == .text(words: "b", role: .body, lines: 1, mono: false))
        precondition(shown(now.addingTimeInterval(23 * 3600)).card.faces[.small]?.root.style.isPrivate == true)
        precondition(shown(now.addingTimeInterval(24 * 3600)).card.faces[.small]?.root.kind == .hidden, "private ends after a day")
        let closed = HeinzelCardPlan(card: card, seen: now.addingTimeInterval(-7200), pressed: nil, asked: false, mayRefresh: false, now: now.addingTimeInterval(4000))
        guard case .card(_, _, _, .open?)? = closed.entries.first?.shown else { preconditionFailure() }
        // Three days before hz wants the app opened the widget says so, first while it is fresh, then with its age.
        func notes(openBy: TimeInterval?, mayRefresh: Bool = true) -> (soon: Date?, open: Date?, old: Date?) {
            let plan = HeinzelCardPlan(card: card, seen: now, pressed: nil, asked: true, mayRefresh: mayRefresh, openBy: openBy.map(now.addingTimeInterval), now: now)
            func first(_ wanted: HeinzelCardNote) -> Date? { plan.entries.first { if case .card(_, _, _, let note) = $0.shown { return note == wanted } else { return false } }?.at }
            return (first(.soon), first(.open), first(.old))
        }
        let far = notes(openBy: 14 * 86_400), near = notes(openBy: 3 * 86_400 + 1800), past = notes(openBy: 86_400), silent = notes(openBy: nil)
        precondition(far.soon == nil && far.open == nil && far.old != nil && silent.soon == nil && silent.open == nil)
        precondition(near.soon == now.addingTimeInterval(1800) && near.open != nil && near.old == nil)
        precondition(past.soon == now && past.open == notes(openBy: nil, mayRefresh: false).open)
    }

    @MainActor static func presses() async {
        let store = freshStore()
        defer { HeinzelCardStore.wipe(root: store.folder.deletingLastPathComponent()) }
        func glasses(_ count: Int, _ revision: String) -> Data {
            data(body(["is": "column", "parts": [["is": "number", "value": count, "key": "glasses"], ["is": "button", "key": "plus", "parts": [Any](), "expect": ["glasses": count + 1]]]],
                      ["revision": revision]))
        }
        func value(at: Date = .now) -> HeinzelCardNode.Kind? {
            guard let kept = store.card(for: .card("one")) else { return nil }
            let plan = HeinzelCardPlan(card: kept.card, seen: kept.kept.seen, pressed: store.pressed("one", now: at), asked: true, mayRefresh: true, now: at)
            guard case .card(let card, _, _, let note)? = plan.entries.first?.shown else { return nil }
            lastNote = note
            return card.faces[.small]?.root.parts.first?.kind
        }
        func number(_ value: Double) -> HeinzelCardNode.Kind { .number(value: value, unit: "", change: nil, role: .title, digits: nil) }
        var sent: [HeinzelCardPress] = [], during: HeinzelCardNode.Kind?, reloads = 0
        func press(_ answer: HeinzelCardAnswer?) async {
            HeinzelCardPressing.send = { press, _ in
                sent.append(press)
                during = value()
                return answer
            }
            await HeinzelCardPressing.perform(scope: scope, card: "one", revision: "r1", key: "plus", store: store, reload: { reloads += 1 })
        }
        try! store.keep(glasses(5, "r1"), for: .card("one"), tag: nil, seen: .now)
        await press(.fresh(glasses(6, "r2"), tag: nil))
        precondition(during == number(6) && value() == number(6) && lastNote == nil && reloads == 2, "at once, and then as hz says")
        await press(.fresh(glasses(9, "r3"), tag: nil))
        precondition(during == number(7) && value() == number(9), "hz's answer is right")
        for answer in [nil, .unreachable, .changed, .refused, .notYet] as [HeinzelCardAnswer?] {
            await press(answer)
            precondition(value() == number(9) && lastNote == .notCounted, "a press that did not arrive is said to be none")
        }
        await press(.fresh(data(body(["is": "text", "words": "x"], ["workspace_id": String(repeating: "d", count: 64)])), tag: nil))
        precondition(value() == number(9) && lastNote == .notCounted, "another workspace's answer is not taken")
        precondition(value(at: .now.addingTimeInterval(700)) == number(9) && lastNote == nil, "and is not told for ever")
        precondition(Set(sent.map(\.press)).count == sent.count, "each press has an id of its own")
        let before = sent.count
        await HeinzelCardPressing.perform(scope: scope, card: "one", revision: "r1", key: "no-such", store: store, reload: {})
        precondition(sent.count == before, "only a button the card has is sent")
        await press(.gone)
        precondition(store.card(for: .card("one")) == nil)
    }

    @MainActor static var lastNote: HeinzelCardNote?

    #if os(macOS)
    static func macPresses() async {
        let root = FileManager.default.temporaryDirectory.appending(path: "presses-" + UUID().uuidString, directoryHint: .isDirectory)
        defer { try? FileManager.default.removeItem(at: root) }
        let press = HeinzelCardPress(card: "one", revision: "r1", key: "plus")
        let answered = await HeinzelCardMacPress.ask(press, scope: scope, root: root, patience: 3) {
            let waiting = HeinzelCardMacPress.waiting(root: root)
            precondition(waiting.map(\.press) == [press] && HeinzelCardMacPress.waiting(root: root).isEmpty, "each press is taken once")
            HeinzelCardMacPress.answer(press, .init(status: 404, body: Data(#"{"error":"gone"}"#.utf8), tag: nil), root: root)
        }
        precondition(answered == .gone)
        let alone = await HeinzelCardMacPress.ask(press, scope: scope, root: root, patience: 0.3) {}
        precondition(alone == nil && (try? FileManager.default.contentsOfDirectory(atPath: root.path)) == [], "without the app nothing stays that could count later")
    }
    #endif
}
