// When a person comes over a line around a place they named, and what hz hears of it: made-up places in Lisbon and
// Porto, a made-up system and a made-up hz.
import Foundation

@MainActor final class MadeUpSystem: PlaceSource {
    var may: PlaceMay = .always
    var permission: PlacePermission { may == .notAsked ? .notAsked : may == .no ? .denied : .given }
    var onPermission: () -> Void = {}
    var onMove: (PlaceFix) -> Void = { _ in }
    var next: PlaceFix?
    var always = 0, fixes = 0

    func ask() { may = .open; onPermission() }
    func askAlways() { always += 1 }
    func fix() async throws -> PlaceFix {
        fixes += 1
        guard let next else { throw URLError(.notConnectedToInternet) }
        onMove(next)
        return next
    }
    func watch(_ on: Bool) {}
}

@MainActor final class MadeUpWatch: CircleWatch {
    var most = 20
    var widest: Double = 50_000
    var onSide: (String, Bool, Date) -> Void = { _, _, _ in }
    var onGivenUp: (String) -> Void = { _ in }
    var circles: [WatchedCircle] = []
    var moves = false, closed = false
    func watch(_ circles: [WatchedCircle], moves: Bool, closed: Bool) {
        (self.circles, self.moves, self.closed) = (circles, moves, closed)
    }
}

/// hz's side: what it names, and all it heard.
@MainActor final class MadeUpHz {
    var code: Int? = 200
    var revision = 1, watch = true, takes = true
    var places: [[String: Any]] = [], circles: [[String: Any]] = []
    var heard: [[String: Any]] = [], words = ""
    var told: [[String: Any]] = []

    /// Every body goes into this file, a line each: the tests of the real hz read them (`apple_where_i_am_test.py`).
    static let bodies = ProcessInfo.processInfo.environment["HEINZEL_BODIES"]
    static func keep(_ body: Data) {
        guard let bodies else { return }
        if !FileManager.default.fileExists(atPath: bodies) { FileManager.default.createFile(atPath: bodies, contents: nil) }
        let file = FileHandle(forWritingAtPath: bodies)!
        file.seekToEndOfFile()
        file.write(body + Data("\n".utf8))
        try! file.close()
    }

    func answer(_ body: Data) -> NamedPlaces.Reply {
        guard let code else { return .unreachable }
        let said = try! JSONSerialization.jsonObject(with: body) as! [String: Any]
        heard.append(said)
        words += String(data: body, encoding: .utf8)!
        Self.keep(body)
        let crossings = said["crossings"] as! [[String: Any]]
        guard code == 200 else { return .answered(code, Data()) }
        if takes {
            let known = Set(told.map { $0["id"] as! String })
            told += crossings.filter { !known.contains($0["id"] as! String) }
        }
        let answer: [String: Any] = [
            "v": 1, "later": ["a newer hz may say more"], "revision": revision, "watch": watch,
            "taken": takes ? crossings.map { $0["id"]! } : [], "places": places, "circles": watch ? circles : [],
        ]
        return .answered(200, try! JSONSerialization.data(withJSONObject: answer))
    }
}

@MainActor final class Phone {
    static let lisbon = (38.72231, -9.13934), porto = (41.14961, -8.61099)
    static let scope = "https://one.example"
    /// What an app has begun ends after a test does.
    static var all: [Phone] = []
    var now = Date(timeIntervalSince1970: 1_800_000_000)
    var front = true
    let system = MadeUpSystem(), watch = MadeUpWatch()
    let defaults: UserDefaults
    let whereIAm: WhereIAm
    let file: PlacesFile
    var places: NamedPlaces
    var hz: [String: MadeUpHz] = [scope: MadeUpHz()]
    var one: MadeUpHz { hz[Self.scope]! }

    init() {
        let suite = "named-places-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)!
        whereIAm = WhereIAm(source: system, kept: defaults)
        file = PlacesFile(url: FileManager.default.temporaryDirectory.appending(path: suite + "/places.json"))
        places = NamedPlaces(whereIAm: whereIAm, circles: watch, file: file)
        whereIAm.isOffered = true
        whereIAm.clock = { [unowned self] in now }
        whereIAm.inFront = { [unowned self] in front }
        stand(Self.lisbon)
        connect()
        Self.all.append(self)
    }

    func connect() {
        places.send = { [unowned self] scope, body in hz[scope]?.answer(body) ?? .unreachable }
        places.clock = { [unowned self] in now }
        places.inFront = { [unowned self] in front }
        places.awake = { 100_000 }
    }

    /// The app was ended and is started again.
    func restart() {
        places = NamedPlaces(whereIAm: whereIAm, circles: watch, file: file)
        connect()
    }

    func stand(_ at: (Double, Double), north metres: Double = 0, accuracy: Double = 50) {
        system.next = PlaceFix(latitude: at.0 + metres / 111_320, longitude: at.1, accuracy: accuracy, at: now)
    }

    func open(_ scope: String = Phone.scope, as consent: PlaceConsent = .mine) async {
        if hz[scope] == nil { hz[scope] = MadeUpHz() }
        whereIAm.question = { _ in consent }
        _ = await whereIAm.answer(ask: true, workspace: scope, name: "One", isOwn: false, isHere: false)
        places.opened(scope: scope, workspace: scope)
        await settle()
    }

    /// hz names a place, as if the person had just said that they are there.
    func name(_ id: String, _ at: (Double, Double), lines: [Double] = [1000], here: Bool = true, scope: String = Phone.scope) {
        let hz = hz[scope]!
        hz.places.removeAll { $0["id"] as! String == id }
        var place: [String: Any] = ["id": id, "point": UUID().uuidString.lowercased(),
                                    "latitude": (at.0 * 100).rounded() / 100, "longitude": (at.1 * 100).rounded() / 100]
        if here { place["asked"] = now.ISO8601Format().replacingOccurrences(of: "Z", with: ".123456Z") }
        hz.places.append(place)
        draw(id, lines, scope: scope)
    }

    func draw(_ id: String, _ lines: [Double], scope: String = Phone.scope) {
        let hz = hz[scope]!
        hz.circles.removeAll { $0["place"] as! String == id }
        hz.circles += lines.map { ["id": "\(id)-\(Int($0))", "place": id, "radius": $0] }
        hz.revision += 1
    }

    func pass(_ seconds: TimeInterval) { now += seconds; if let fix = system.next {
        system.next = PlaceFix(latitude: fix.latitude, longitude: fix.longitude, accuracy: fix.accuracy, at: now) } }
    func settle() async { for _ in 0..<50 { await Task.yield() }; await places.tick(now: true); for _ in 0..<50 { await Task.yield() } }

    func key(_ circle: String) -> String { watch.circles.first { $0.key.hasSuffix("." + circle) }?.key ?? "none" }
    func side(_ circle: String, _ inside: Bool) async { watch.onSide(key(circle), inside, now); await settle() }
}

@main struct NamedPlacesTests {
    static func check(_ holds: Bool, _ what: String, line: Int = #line) {
        guard !holds else { return }
        FileHandle.standardError.write(Data("line \(line): \(what)\n".utf8))
        exit(1)
    }
    @MainActor static func middle(_ hz: MadeUpHz, _ place: String) -> String? {
        (hz.heard.last?["places"] as? [[String: Any]])?.first { $0["id"] as? String == place }?["centre"] as? String
    }

    @MainActor static func main() async {
        if let answers = ProcessInfo.processInfo.environment["HEINZEL_ANSWERS"] { return theRealAnswers(answers) }
        await exactStaysHere()
        await roughWhereNotHere()
        await crossingsWait()
        await whatIsGoneIsGone()
        await tooMany()
        await twoWorkspacesAndAGuest()
        await refusals()
        await always()
        await late()
        await givenUp()
        await byLooking()
        await theFile()
    }

    /// What the real hz answered, a line each: every line is one the app takes, and nothing in it is lost.
    static func theRealAnswers(_ path: String) {
        for line in try! String(contentsOfFile: path, encoding: .utf8).split(separator: "\n") {
            let raw = try! JSONSerialization.jsonObject(with: Data(line.utf8)) as! [String: Any]
            guard let answer = PlacesAnswer(Data(line.utf8)) else { return check(false, "the app refuses \(line)") }
            let places = raw["places"] as! [[String: Any]], circles = raw["circles"] as! [[String: Any]]
            check(answer.places.map(\.id) == places.map { $0["id"] as! String }, "every place")
            check(answer.places.map { $0.asked == nil } == places.map { $0["asked"] == nil }, "and whether they are there")
            check(answer.circles.map(\.id) == circles.map { $0["id"] as! String }, "every line")
            check(answer.circles.map { $0.look == true } == circles.map { $0["look"] as? Bool == true }, "and what it is for")
            check(answer.taken == raw["taken"] as! [String] && answer.watch == raw["watch"] as? Bool, "and the rest")
        }
    }

    @MainActor static func exactStaysHere() async {
        let phone = Phone()
        await phone.open()
        check(phone.watch.circles.isEmpty && phone.one.told.isEmpty, "no place, nothing to watch")
        let measured = phone.system.fixes
        phone.pass(3600)
        await phone.places.tick()
        check(phone.system.fixes == measured, "and nothing is measured")
        phone.stand(Phone.lisbon)
        phone.name("home", Phone.lisbon, lines: [1000, 900])
        await phone.settle()
        check(phone.watch.circles.count == 2 && phone.watch.closed, "both lines are watched, also while closed")
        let circle = phone.watch.circles.max { $0.radius < $1.radius }!
        check(circle.latitude == 38.72231 && circle.radius == 1000, "around the exact middle")
        check(middle(phone.one, "home") == "exact", "hz hears that it is exact")
        let said = phone.one.words
        check(said.contains(#""latitude":38.72,"longitude":-9.14}"#), "with two decimals")
        check(!said.contains("38.722") && !said.contains("9.139"), "but never the middle")
        let circles = phone.one.heard.last?["circles"] as? [[String: Any]]
        check(circles?.allSatisfy { $0["inside"] as? Bool == true } == true, "and on which side the person is")
        check(phone.one.told.isEmpty, "which is no crossing")
        // Another distance keeps the middle, though the person is elsewhere by then.
        phone.pass(3600)
        phone.stand(Phone.porto)
        phone.draw("home", [5000])
        await phone.settle()
        check(phone.watch.circles.map(\.radius) == [5000] && phone.watch.circles[0].latitude == 38.72231, "the middle stays")
        check(phone.one.told.isEmpty, "a new line has a first side, no crossing")
    }

    @MainActor static func roughWhereNotHere() async {
        let phone = Phone()
        await phone.open()
        phone.name("parents", Phone.porto)  // said on the Mac there; the phone is in Lisbon
        phone.name("town", Phone.lisbon, here: false)  // named by its town, while the phone happens to be there
        await phone.settle()
        check(middle(phone.one, "parents") == "rough" && middle(phone.one, "town") == "rough", "not exact")
        check(Set(phone.watch.circles.map(\.radius)) == [1800, 1000], "a rough middle makes the line wider, a town has its width")
        phone.name("work", Phone.lisbon)
        phone.pass(11 * 60)
        await phone.settle()
        check(middle(phone.one, "work") == "rough", "eleven minutes later the person may be elsewhere")
        phone.pass(300)
        phone.stand(Phone.lisbon, accuracy: 900)
        phone.name("gym", Phone.lisbon)
        await phone.settle()
        check(middle(phone.one, "gym") == "rough", "measured too roughly")
        phone.pass(60)
        phone.stand(Phone.lisbon)
        await phone.settle()
        check(middle(phone.one, "gym") == "exact", "a minute later it was better")
    }

    @MainActor static func crossingsWait() async {
        let phone = Phone()
        await phone.open()
        phone.name("home", Phone.lisbon)
        await phone.settle()
        phone.one.code = nil
        phone.front = false
        phone.pass(3600); phone.stand(Phone.porto); await phone.side("home-1000", false)
        phone.pass(3600); phone.stand(Phone.lisbon); await phone.side("home-1000", true)
        await phone.side("home-1000", true)
        check(phone.one.told.isEmpty, "without a net nothing is lost")
        phone.restart()
        check(phone.watch.circles.count == 1, "watched again at the start")
        phone.one.code = 503
        await phone.settle()
        phone.one.code = 200
        phone.one.takes = false
        await phone.settle()
        check((phone.one.heard.last?["crossings"] as? [Any])?.count == 2, "told again until hz has them")
        phone.one.takes = true
        await phone.settle()
        await phone.settle()
        check(phone.one.told.map { $0["inside"] as? Bool } == [false, true], "both, in order, once")
        check(phone.one.told.allSatisfy { $0["late"] as? Bool == false }, "at their own time")
        check(phone.one.told[0]["at"] as? String == phone.now.addingTimeInterval(-3600).ISO8601Format(), "which is the phone's")
        check((phone.one.heard.last?["crossings"] as? [Any])?.isEmpty == true, "then they are gone here")
        for index in 0..<30 { phone.one.code = nil; phone.pass(60); await phone.side("home-1000", index % 2 == 1) }
        phone.one.code = 200
        await phone.settle()
        check(phone.one.told.count == 32, "more than fit into one call")
        check(phone.one.heard.allSatisfy { ($0["crossings"] as! [Any]).count <= NamedPlaces.mostAtOnce }, "in several")
        check(phone.one.told.map { $0["inside"] as! Bool } == (0..<32).map { $0 % 2 == 1 }, "in order")
        let many = phone.one.heard.filter { ($0["crossings"] as! [Any]).count == NamedPlaces.mostAtOnce }
        check(many.count >= 3 && (many[0]["circles"] as! [Any]).isEmpty, "today's side doesn't overtake those that wait")
    }

    @MainActor static func whatIsGoneIsGone() async {
        let phone = Phone()
        await phone.open()
        phone.name("home", Phone.lisbon)
        await phone.settle()
        phone.one.code = nil
        phone.pass(60)
        await phone.side("home-1000", false)
        phone.one.takes = false
        phone.one.places = []; phone.one.circles = []; phone.one.revision += 1
        phone.one.code = 200
        await phone.settle()
        let kept = phone.places.kept?[Phone.scope]
        check(kept?.centres.values.allSatisfy { $0.gone != nil } == true && kept?.sides.isEmpty == true && kept?.crossings.isEmpty == true, "forgotten")
        check(phone.watch.circles.isEmpty, "and not watched")
        phone.pass(3600)
        phone.stand(Phone.porto)
        phone.one.places = [["id": "home", "point": kept!.centres.keys.first!, "latitude": 38.72, "longitude": -9.14]]
        phone.draw("home", [1000])
        await phone.settle()
        check(phone.watch.circles.first?.latitude == 38.72231, "Undo within a day: the exact middle is there again")
        phone.one.places = []; phone.one.circles = []; phone.one.revision += 1
        await phone.settle()
        phone.pass(25 * 3600)
        await phone.settle()
        check(phone.places.kept?[Phone.scope]?.centres.isEmpty == true, "a day later nothing is left of it")
        phone.stand(Phone.lisbon)
        phone.name("home", Phone.lisbon)
        await phone.settle()
        // Another device tells now: no line, but the middle stays for the day this one does again.
        phone.one.watch = false
        await phone.settle()
        check(phone.watch.circles.isEmpty && phone.places.kept?[Phone.scope]?.centres.values.first?.exact == true, "the middle stays")
        phone.pass(86_400)
        phone.one.watch = true
        await phone.settle()
        check(phone.watch.circles.first?.latitude == 38.72231, "and is there again")
        phone.places.forget(scope: Phone.scope)
        check(phone.watch.circles.isEmpty && !FileManager.default.fileExists(atPath: phone.file.url.path), "signed out: all is gone")
    }

    @MainActor static func tooMany() async {
        let phone = Phone()
        phone.watch.most = 3
        await phone.open()
        for index in 0..<5 { phone.name("p\(index)", (Phone.lisbon.0 + Double(index) / 10, Phone.lisbon.1), here: false) }
        phone.name("wide", Phone.lisbon, lines: [60_000], here: false)
        await phone.settle()
        let near = Set(phone.watch.circles.map { $0.key.split(separator: ".")[1] })
        check(near == ["p0-1000", "p1-1000", "p2-1000"] && phone.watch.moves, "the nearest ones")
        check(Set(phone.one.heard.last?["cannot"] as? [String] ?? []) == ["p3-1000", "p4-1000", "wide-60000"], "hz hears of the others")
        // Lines no rule needs are looked at and not watched; one half around the world is no nonsense.
        phone.name("only", Phone.lisbon, lines: [1000, 15_000_000], here: false)
        for index in phone.one.circles.indices where phone.one.circles[index]["id"] as? String == "only-1000" {
            phone.one.circles[index]["look"] = true
        }
        await phone.settle()
        let sides = phone.one.heard.last!["circles"] as! [[String: Any]]
        check(sides.filter { ($0["id"] as! String).hasPrefix("only") }.allSatisfy { $0["inside"] as? Bool == true }, "looked at")
        let cannot = phone.one.heard.last!["cannot"] as! [String]
        check(!cannot.contains("only-1000") && cannot.contains("only-15000000"), "and only a needed one is missed")
        check(!phone.watch.circles.contains { $0.key.hasSuffix(".only-1000") }, "not watched")
        phone.pass(3600)
        phone.stand((Phone.lisbon.0 + 0.4, Phone.lisbon.1))
        await phone.settle()
        check(phone.watch.circles.contains { $0.key.hasSuffix(".p4-1000") }, "others where the person goes")
        let chosen = Set(phone.watch.circles.map(\.key))
        phone.system.next = nil
        phone.whereIAm.again()
        phone.restart()
        check(Set(phone.watch.circles.map(\.key)) == chosen, "the same ones when the system starts the app")
    }

    @MainActor static func twoWorkspacesAndAGuest() async {
        let phone = Phone(), two = "https://two.example", other = "https://other.example"
        await phone.open()
        await phone.open(two)
        await phone.open(other, as: .guest)
        check(phone.hz[other]!.heard.isEmpty, "another person's workspace is never asked")
        phone.name("a", Phone.lisbon)
        phone.name("a", Phone.lisbon, lines: [2000], scope: two)
        await phone.settle()
        check(phone.watch.circles.count == 2 && Set(phone.watch.circles.map(\.key)).count == 2, "the same ids don't mix")
        phone.pass(60)
        await phone.side("a-2000", false)
        check(phone.one.told.isEmpty && phone.hz[two]!.told.count == 1, "each hears its own")
        check(phone.one.heard.last?["own"] as? String != phone.hz[two]!.heard.last?["own"] as? String, "by another name each")
        phone.defaults.set("never", forKey: "place.consent.\(two)")
        await phone.settle()
        check(phone.places.kept?[two] == nil && phone.watch.circles.count == 1, "a yes taken back ends it")
    }

    @MainActor static func refusals() async {
        let phone = Phone()
        await phone.open()
        phone.name("home", Phone.lisbon)
        await phone.settle()
        for code in [401, 403, 429, 500] {
            phone.one.code = code
            await phone.settle()
            check(phone.watch.circles.count == 1, "\(code): kept as it is")
        }
        phone.one.code = 404
        await phone.settle()
        check(phone.watch.circles.isEmpty, "an older hz, or switched off: nothing is watched")
        let asked = phone.one.heard.count
        phone.pass(60)
        await phone.settle()
        check(phone.one.heard.count == asked, "nor asked again at once")
        phone.places.opened(scope: Phone.scope, workspace: Phone.scope)
        await phone.settle()
        check(phone.one.heard.count > asked, "but as soon as the page says that its key may tell now (ADR 0181)")
        phone.one.code = 200
        phone.pass(3600)
        await phone.settle()
        check(phone.watch.circles.first?.latitude == 38.72231, "later it goes on, with the exact middle")
        let bad = #"{"revision":1,"watch":true,"taken":[],"places":[],"circles":[{"id":"x","place":"y","radius":5}]}"#
        check(PlacesAnswer(Data(bad.utf8)) == nil && PlacesAnswer(Data("[]".utf8)) == nil, "nonsense is no answer")
    }

    @MainActor static func always() async {
        let phone = Phone()
        phone.system.may = .notAsked
        await phone.open()
        check(phone.system.always == 0, "nothing is asked before a place is named")
        phone.front = false
        phone.name("home", Phone.lisbon)
        await phone.settle()
        check(phone.system.always == 0, "nor behind other apps")
        phone.front = true
        await phone.settle()
        check(phone.system.always == 1 && phone.watch.circles.count == 1 && !phone.watch.closed, "asked with the first place")
        phone.name("work", Phone.lisbon)
        await phone.settle()
        check(phone.system.always == 1 && !phone.whereIAm.askAlways(), "never twice")
        phone.system.may = .notPrecise
        phone.system.onPermission()
        await phone.settle()
        check(phone.watch.circles.isEmpty && phone.one.heard.last?["may"] as? String == "not-precise", "a rough place watches nothing")
        phone.system.may = .no
        phone.system.onPermission()
        await phone.settle()
        check(phone.one.heard.last?["may"] as? String == "no" && phone.one.heard.last?["fix"] == nil, "a no is told")
    }

    @MainActor static func late() async {
        let phone = Phone()
        phone.system.may = .open
        await phone.open()
        phone.places.front(true)
        phone.name("home", Phone.lisbon)
        await phone.settle()
        phone.pass(3600); phone.stand(Phone.porto)
        phone.places.front(true)
        await phone.side("home-1000", false)
        check(phone.one.told.last?["late"] as? Bool == true, "without Always: found when the app was opened again")
        phone.pass(3600); phone.stand(Phone.lisbon)
        await phone.side("home-1000", true)
        check(phone.one.told.last?["late"] as? Bool == false, "in front for long: at that moment")
        phone.system.may = .always
        phone.places.awake = { 60 }
        phone.pass(3600); phone.stand(Phone.porto)
        await phone.side("home-1000", false)
        check(phone.one.told.last?["late"] as? Bool == true, "the phone was off")
    }

    @MainActor static func givenUp() async {
        let phone = Phone()
        phone.system.may = .always
        await phone.open()
        phone.name("home", Phone.lisbon)
        await phone.settle()
        check((phone.one.heard.last?["cannot"] as? [String])?.isEmpty == true, "watched")
        phone.watch.onGivenUp(phone.key("home-1000"))
        await phone.settle()
        check(phone.one.heard.last?["cannot"] as? [String] == ["home-1000"], "hz hears that nobody watches this line")
        phone.watch.onGivenUp(phone.key("home-1000"))
        phone.pass(3600); phone.stand(Phone.porto)
        await phone.side("home-1000", false)
        check(phone.one.told.count == 1 && phone.one.told.last?["late"] as? Bool == true, "crossed while nobody watched")
        check((phone.one.heard.last?["cannot"] as? [String])?.isEmpty == true, "watched again")
        phone.pass(3600); phone.stand(Phone.lisbon)
        await phone.side("home-1000", true)
        check(phone.one.told.last?["late"] as? Bool == false, "and at that moment again")
    }

    /// As on a Mac, where nobody watches for the app.
    @MainActor static func byLooking() async {
        let mac = Phone()
        mac.watch.most = .max
        await mac.open()
        mac.places.desk = { (portable: true, touched: mac.now) }
        mac.name("home", Phone.lisbon)
        await mac.settle()
        check(mac.one.heard.last?["portable"] as? Bool == true && mac.one.heard.last?["touched"] != nil, "a Mac says who sits there")
        mac.pass(300); mac.stand(Phone.lisbon, north: 1_020)
        await mac.settle(); mac.pass(60); await mac.settle()
        check(mac.one.told.isEmpty, "less exact than its distance to the line: nothing")
        mac.pass(300); mac.stand(Phone.lisbon, north: 1_200)
        let left = mac.now
        await mac.settle()
        await mac.settle()
        check(mac.one.told.isEmpty, "one look is none")
        mac.pass(60)
        await mac.settle()
        check(mac.one.told.count == 1 && mac.one.told[0]["at"] as? String == left.ISO8601Format(), "two agree: at the first of them")
        check(mac.one.told[0]["late"] as? Bool == false, "looked at five minutes before")
        mac.pass(9 * 3600); mac.stand(Phone.lisbon)
        await mac.settle(); mac.pass(60); await mac.settle()
        check(mac.one.told.count == 2 && mac.one.told[1]["late"] as? Bool == true, "it slept over it: by then")
        mac.pass(300); mac.stand(Phone.porto, accuracy: 400_000)
        await mac.settle(); mac.pass(60); await mac.settle()
        check(mac.one.told.count == 2, "a very rough one says nothing")
    }

    @MainActor static func theFile() async {
        let phone = Phone()
        await phone.open()
        // The largest there is fits into one request of a device action.
        for index in 0..<100 {
            let id = "\(UUID().uuidString.lowercased().dropLast(3))\(100 + index)"
            phone.one.places.append(["id": id, "point": UUID().uuidString.lowercased(), "latitude": 38.72, "longitude": -9.14])
            phone.one.circles.append(["id": UUID().uuidString.lowercased(), "place": id, "radius": 1000.0])
        }
        phone.one.revision += 1
        await phone.settle()
        let named = phone.one.heard.last!["circles"] as! [Any], over = phone.one.heard.last!["cannot"] as! [Any]
        check(named.count == KeptPlaces.mostCircles && named.count + over.count == 100 + 20, "hz hears of those that don't fit")
        phone.one.takes = false
        phone.pass(60)
        for circle in phone.watch.circles.prefix(10) { phone.watch.onSide(circle.key, false, phone.now) }
        var largest = 0
        let send = phone.places.send
        phone.places.send = { largest = max(largest, $1.count); return await send($0, $1) }
        await phone.settle()
        check(largest > 10_000 && largest <= 16 * 1024, "\(largest) bytes")
        try! Data("{".utf8).write(to: phone.file.url)
        phone.restart()
        check(phone.places.kept?.isEmpty == true, "a damaged file is begun anew")
        try! FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: phone.file.url.path)
        phone.restart()
        check(phone.places.kept == nil, "one that can't be read yet is left alone")
        await phone.open()
        check(phone.places.kept == nil, "and not written over")
        try! FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: phone.file.url.path)
        phone.places.open()
        check(phone.places.kept != nil, "until the phone was unlocked")
    }
}
