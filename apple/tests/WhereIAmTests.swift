// When the app asks the system where it is, and what a workspace hears: with a made-up place, never a real one, so no
// question of the system can appear.
import Foundation

@MainActor final class MadeUpPlace: PlaceSource {
    var permission: PlacePermission = .notAsked
    var may: PlaceMay = .always
    var always = 0
    var onPermission: () -> Void = {}
    var onMove: (PlaceFix) -> Void = { _ in }
    var next: PlaceFix?
    var says: PlacePermission = .given
    var questions = 0, fixes = 0, watching = false

    func ask() {
        questions += 1
        permission = says
        onPermission()
    }
    func askAlways() { always += 1 }
    func fix() async throws -> PlaceFix {
        fixes += 1
        guard let next else { throw URLError(.notConnectedToInternet) }
        return next
    }
    func watch(_ on: Bool) { watching = on }
}

/// One device, a clock of the test, and what the person answers when the app asks whose workspace it is.
@MainActor final class Desk {
    var now = Date(timeIntervalSince1970: 1_800_000_000)
    let source = MadeUpPlace()
    let mine: WhereIAm
    var whose: PlaceConsent? = .mine
    var asked: [String] = []
    var front = true
    var news = 0
    /// What this Mac's hz says to the app that asks whether it may measure; nil when it is not reached.
    var wanted: Bool? = true

    init(offered: Bool = true) {
        let suite = "where-i-am-\(UUID().uuidString)"
        let kept = UserDefaults(suiteName: suite)!
        kept.removePersistentDomain(forName: suite)
        mine = WhereIAm(source: source, kept: kept)
        mine.isOffered = offered
        mine.question = { [unowned self] name in asked.append(name); return whose }
        mine.inFront = { [unowned self] in front }
        mine.onNew = { [unowned self] in news += 1 }
        mine.clock = { [unowned self] in now }
        source.next = at(38.72231, -9.13934)
    }

    func at(_ latitude: Double, _ longitude: Double) -> PlaceFix {
        PlaceFix(latitude: latitude, longitude: longitude, accuracy: 3_000, at: now)
    }
    func own(ask: Bool) async -> [String: Any]? {
        await mine.answer(ask: ask, workspace: "http://127.0.0.1:1", name: "Desk", isOwn: true, isHere: true)
    }
    func other(ask: Bool) async -> [String: Any]? {
        await mine.answer(ask: ask, workspace: "https://other.example", name: "Other", isOwn: false, isHere: false)
    }
}

@main struct WhereIAmTests {
    static func check(_ holds: Bool, _ what: String, line: Int = #line) {
        guard !holds else { return }
        FileHandle.standardError.write(Data("line \(line): \(what)\n".utf8))
        exit(1)
    }
    static func word(_ said: [String: Any]?) -> String? { said?["word"] as? String }

    @MainActor static func main() async {
        await nothingWithoutAPress()
        await aNoIsANo()
        await aLinkIsAskedAboutOnce()
        await theNewestOnly()
        await onlyTheInstalledApp()
        theNamesDiffer()
        await thisMacsOwnHz()
        await hzDoesNotWantIt()
    }

    @MainActor static func nothingWithoutAPress() async {
        let desk = Desk()
        check(await desk.own(ask: false) == nil, "nothing was asked, nothing is told")
        check(await desk.mine.here() == nil, "nor is this Mac's hz told")
        check(desk.source.questions == 0 && desk.source.fixes == 0, "the system was not asked")
        desk.front = false
        check(await desk.own(ask: true) == nil && desk.source.questions == 0, "no question while the app is behind others")
        desk.front = true
        let said = await desk.own(ask: true)
        check(word(said) == "given" && desk.source.questions == 1, "a press asks once")
        check(desk.asked.isEmpty, "one's own workspace is not asked about")
        let place = said?["place"] as? [String: Any]
        check(place?["latitude"] as? Double == 38.72 && place?["longitude"] as? Double == -9.14, "two decimals")
        check(Set(place?.keys.map { $0 } ?? []) == ["latitude", "longitude", "accuracy", "at"], "no name of a town")
        check(JSONSerialization.isValidJSONObject(said ?? [:]), "it can go to a page")
        check(word(await desk.own(ask: false)) == "given" && desk.source.questions == 1, "later without a press")
    }

    @MainActor static func aNoIsANo() async {
        let desk = Desk()
        desk.source.says = .denied
        check(word(await desk.own(ask: true)) == "denied", "the no is told")
        check(word(await desk.own(ask: true)) == "denied" && desk.source.questions == 1, "and never asked again")
        check(desk.source.fixes == 0 && !desk.source.watching, "nothing is measured")
        desk.source.permission = .given
        desk.source.onPermission()
        check(word(await desk.own(ask: false)) == "given" && desk.news == 1, "allowed in the settings, it is told")
        desk.source.permission = .denied
        desk.source.onPermission()
        check(word(await desk.own(ask: false)) == "denied" && !desk.source.watching, "taken back, it stops")
    }

    @MainActor static func aLinkIsAskedAboutOnce() async {
        let desk = Desk()
        desk.whose = nil
        check(await desk.other(ask: true) == nil && desk.source.questions == 0, "put away: the system is not asked")
        desk.whose = .never
        check(word(await desk.other(ask: true)) == "off" && desk.source.questions == 0, "don't tell it")
        check(word(await desk.other(ask: false)) == "off" && desk.asked.count == 2, "no question without a press")
        desk.whose = .guest
        let said = await desk.other(ask: true)
        check(said?["guest"] as? Bool == true && word(said) == "given", "it may know the town, of a guest")
        _ = await desk.other(ask: true)
        check(desk.asked == ["Other", "Other", "Other"], "a yes is asked for once")
        check(await desk.own(ask: false) == nil, "a yes to one is none to another")
        desk.whose = .mine
        let second = Desk()
        check(await second.other(ask: true)?["guest"] == nil, "one's own is no guest's")
    }

    @MainActor static func theNewestOnly() async {
        let desk = Desk()
        _ = await desk.own(ask: true)
        _ = await desk.own(ask: false)
        check(desk.source.fixes == 1, "a fresh place is not measured again")
        desk.source.onMove(desk.at(38.73, -9.14))
        check(desk.news == 0, "a kilometre is no news")
        desk.source.onMove(desk.at(41.15, -8.61))
        desk.source.next = desk.at(41.15, -8.61)
        let said = await desk.own(ask: false)?["place"] as? [String: Any]
        check(desk.news == 1 && said?["latitude"] as? Double == 41.15, "another town is told")
        desk.now += WhereIAm.fresh
        desk.source.next = nil
        check(word(await desk.own(ask: false)) == "unknown", "an old place is not told as the one of now")
    }

    @MainActor static func onlyTheInstalledApp() async {
        let desk = Desk(offered: false)
        check(word(await desk.own(ask: true)) == "unknown" && desk.source.questions == 0, "a built app never asks")
        check(await desk.mine.here() == nil, "nor tells")
    }

    @MainActor static func theNamesDiffer() {
        let desk = Desk()
        let one = desk.mine.id(for: "https://one.example")
        check(one == desk.mine.id(for: "https://one.example") && one.count == 32, "the same each time")
        check(one != desk.mine.id(for: "https://two.example"), "another at another workspace")
        check(desk.mine.headers(for: "https://one.example")["X-Heinzel-Device"] == one, "the app sends the page's name")
        check(desk.mine.headers(for: "https://one.example")["X-Heinzel-Screen"] == "mac-app", "and what kind of device it is")
    }

    @MainActor static func thisMacsOwnHz() async {
        let desk = Desk()
        let own = WorkspacePlace(desk.mine)
        var told: [Data] = []
        own.tell = { if $0 != WorkspacePlace.question { told.append($0) }; return true }
        await own.say()
        check(told.isEmpty, "without a yes hz hears nothing")
        _ = await desk.own(ask: true)
        await own.say()
        let said = try? JSONSerialization.jsonObject(with: told.first ?? Data()) as? [String: Any]
        check(told.count == 1 && word(said) == "given", "hz hears where the Mac is")
        own.network("en0|a")
        check(desk.news == 0, "the first network is no change")
        own.network(nil)
        own.network("en0|a")
        check(desk.news == 0, "the same one again is none")
        own.network("en0|b")
        check(desk.news == 1, "another router may be another town")
    }

    /// “Know where I am” is off at this Mac's hz, or the workspace's place was forgotten there.
    @MainActor static func hzDoesNotWantIt() async {
        let desk = Desk()
        let own = WorkspacePlace(desk.mine)
        var told: [Data] = []
        own.tell = { told.append($0); return desk.wanted }
        _ = await desk.own(ask: true)
        await own.say()
        check(told.count == 2 && told[0] == WorkspacePlace.question && desk.source.watching, "asked first, then told")
        desk.wanted = false
        desk.now += WhereIAm.fresh
        let measured = desk.source.fixes
        await own.say()
        await own.say()
        check(told.count == 4 && told.suffix(2).allSatisfy { $0 == WorkspacePlace.question }, "off: hz hears no place")
        check(desk.source.fixes == measured, "and nothing is measured")
        check(!desk.source.watching, "nor does the system look for moves")
        desk.wanted = nil
        await own.say()
        check(told.count == 5 && desk.source.fixes == measured, "an hz that is not reached gets no place either")
        desk.wanted = true
        await own.say()
        check(told.count == 7 && desk.source.fixes == measured + 1 && desk.source.watching, "on again, it is told again")
        _ = await desk.other(ask: true)
        desk.wanted = false
        await own.say()
        check(desk.source.watching, "another workspace with a yes still hears of a move")
    }
}
