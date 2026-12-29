import CoreLocation
import CryptoKit
import Foundation

/// A place the person named at a workspace, as hz sends it: an id, never the name, and a point of two decimals.
struct NamedPlace: Codable, Equatable, Sendable {
    let id: String
    /// New each time the person says that they are there.
    let point: String
    let latitude: Double, longitude: Double
    /// When they said it. Absent for a town by its name: this device is not there.
    var asked: Date?
}

/// A line around a place at which a rule needs to hear of a crossing.
struct PlaceCircle: Codable, Equatable, Sendable {
    let id: String, place: String
    let radius: Double
    /// No rule needs it: only looked at when the place is measured anyway, never watched by the system.
    var look: Bool?
}

/// What hz answers (design of ADR 0264, contract). The lists are whole: what is missing is forgotten.
struct PlacesAnswer: Codable, Equatable, Sendable {
    let revision: Int
    let watch: Bool
    let taken: [String]
    let places: [NamedPlace]
    let circles: [PlaceCircle]

    /// Nil for anything else than an answer of this kind.
    init?(_ data: Data) {
        guard data.count <= 256 * 1024 else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let said = try decoder.singleValueContainer().decode(String.self)
            // hz writes parts of a second too.
            return try Date(said.replacing(/\.\d+/, with: ""), strategy: .iso8601)
        }
        guard let answer = try? decoder.decode(Self.self, from: data), answer.isSound else { return nil }
        self = answer
    }

    static let most = 1_000
    /// Half around the world: a rule may name any distance.
    static let widest: Double = 20_100_000

    private var isSound: Bool {
        func short(_ id: String) -> Bool { (1...40).contains(id.count) }
        return places.count <= Self.most && circles.count <= Self.most
            && places.allSatisfy { short($0.id) && short($0.point) && abs($0.latitude) <= 90 && abs($0.longitude) <= 180 }
            && circles.allSatisfy { short($0.id) && short($0.place) && (100...Self.widest).contains($0.radius) }
            && Set(places.map(\.id)).count == places.count && Set(circles.map(\.id)).count == circles.count
    }
}

/// That the person came over a line. It stays here until hz says that it has it.
struct PlaceCrossing: Codable, Equatable, Sendable {
    let id: String, circle: String, point: String
    let inside: Bool
    let at: Date
    /// Found only when the app looked again, so it was at this time at the latest.
    let late: Bool
}

/// What this device keeps of one workspace.
struct KeptPlaces: Codable, Equatable, Sendable {
    /// Exact where this device was there when the person said so; the point hz has, else.
    struct Centre: Codable, Equatable, Sendable {
        let latitude: Double, longitude: Double, exact: Bool
        /// How much wider a line has to be for a rough one. A town's name brings its width along.
        let more: Double
        /// Since when hz doesn't name it any more: Undo brings it back for a day.
        var gone: Date?
    }
    struct Side: Codable, Equatable, Sendable {
        let point: String, radius: Double
        let inside: Bool
        let at: Date
        /// Nobody watched this line for a while.
        var unwatched = false
    }

    /// As `WhereIAm` calls it.
    let workspace: String
    var revision = 0
    var watch = false
    var places: [NamedPlace] = []
    var circles: [PlaceCircle] = []
    /// By a place's `point`, so another distance keeps it and another “here” does not.
    var centres: [String: Centre] = [:]
    var sides: [String: Side] = [:]
    var crossings: [PlaceCrossing] = []
    /// The lines that fitted in when the app last chose.
    var chosen: Set<String> = []
    /// More lines than one request can speak of.
    var over: [String] = []

    static let mostCrossings = 200
    /// With so many, ids and ten crossings a request stays under the 16 KiB of a device action.
    static let mostCircles = 40
    static let undo: TimeInterval = 24 * 3600

    func place(of circle: PlaceCircle) -> NamedPlace? { places.first { $0.id == circle.place } }

    /// Takes hz's lists over; whatever belongs to a place, a point or a line that is gone goes too.
    mutating func take(_ answer: PlacesAnswer, at time: Date) {
        (revision, watch, places) = (answer.revision, answer.watch, answer.places)
        circles = Array(answer.circles.prefix(Self.mostCircles))
        over = answer.circles.dropFirst(Self.mostCircles).filter { $0.look != true }.map(\.id)
        let points = Set(places.map(\.point))
        for (point, centre) in centres { centres[point]?.gone = points.contains(point) ? nil : centre.gone ?? time }
        centres = centres.filter { $0.value.gone.map { time.timeIntervalSince($0) < Self.undo } ?? true }
        let now = Dictionary(uniqueKeysWithValues: circles.map { ($0.id, ($0.radius, place(of: $0)?.point)) })
        // While another device tells, the lines are not sent and the sides are of no use later.
        sides = sides.filter { id, side in now[id].map { $0.0 == side.radius && $0.1 == side.point } ?? false }
        crossings.removeAll { crossing in answer.taken.contains(crossing.id) || now[crossing.circle]?.1 != crossing.point }
    }

    /// The person stands on this side of a line now; whether that is a crossing. The first side known is none.
    mutating func stands(_ inside: Bool, of circle: PlaceCircle, at: Date, late: Bool) -> Bool {
        guard let point = place(of: circle)?.point else { return false }
        let before = sides[circle.id]
        if let before, before.inside == inside || at <= before.at {
            if before.inside == inside { sides[circle.id]?.unwatched = false }
            return false
        }
        sides[circle.id] = Side(point: point, radius: circle.radius, inside: inside, at: at)
        guard let before else { return false }
        crossings.append(PlaceCrossing(id: UUID().uuidString.lowercased(), circle: circle.id, point: point,
                                       inside: inside, at: at, late: late || before.unwatched))
        crossings.removeFirst(max(0, crossings.count - Self.mostCrossings))
        return true
    }
}

/// The file with it: on this device alone, in no backup, and readable once the device was unlocked after its start.
struct PlacesFile {
    let url: URL

    static var own: Self {
        Self(url: URL.applicationSupportDirectory.appending(path: "Heinzel/Places/places.json"))
    }

    /// What was kept, nothing when there is no file or a damaged one; throws while the device lets nobody read it.
    func read() throws -> [String: KeptPlaces] {
        guard FileManager.default.fileExists(atPath: url.path) else { return [:] }
        let data = try Data(contentsOf: url)
        return (try? JSONDecoder().decode([String: KeptPlaces].self, from: data)) ?? [:]
    }

    func write(_ kept: [String: KeptPlaces]) {
        let files = FileManager.default
        guard !kept.isEmpty else { try? files.removeItem(at: url); return }
        var folder = url.deletingLastPathComponent()
        try? files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? folder.setResourceValues(values)
        guard let data = try? JSONEncoder().encode(kept) else { return }
        #if os(iOS)
        try? data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        #else
        try? data.write(to: url, options: .atomic)
        try? files.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        #endif
    }
}

/// A line as this device looks at it: around the middle it keeps itself.
struct WatchedCircle: Equatable, Sendable {
    let key: String
    let latitude: Double, longitude: Double, radius: Double

    /// How far a place is from the line; less than nothing inside.
    func beyond(_ fix: PlaceFix) -> Double {
        CLLocation(latitude: latitude, longitude: longitude)
            .distance(from: CLLocation(latitude: fix.latitude, longitude: fix.longitude)) - radius
    }
}

/// Whoever watches lines while the app sleeps: the system on an iPhone, nobody on a Mac, a made-up one in the tests.
@MainActor protocol CircleWatch: AnyObject {
    /// How many lines at once, and how wide.
    var most: Int { get }
    var widest: Double { get }
    var onSide: (_ key: String, _ inside: Bool, _ at: Date) -> Void { get set }
    /// This line is not watched, though it was asked for: this device can't, or what the person allows is not enough.
    var onGivenUp: (_ key: String) -> Void { get set }
    /// Exactly these from now on. `moves`: there are more than fit, so tell of moves too. `closed`: also while the app is closed.
    func watch(_ circles: [WatchedCircle], moves: Bool, closed: Bool)
}

/// Tells each workspace that is the person's own when they come over a line around a place they named (ADR 0264). hz
/// names the places and the lines its rules need, both by ids. The exact middle stays in this device; hz hears which
/// side the person is on, since when, and the place with two decimals.
///
/// On an iPhone or iPad the system watches the lines, also while the app is closed once the person allowed “Always”.
/// A Mac measures every five minutes. Both take a crossing out of their own measuring only when two agree and neither
/// is less exact than its distance to the line.
@MainActor final class NamedPlaces {
    enum Reply: Sendable { case answered(Int, Data), unreachable }

    /// So long after “I'm here” its middle may still be measured.
    static let here: TimeInterval = 10 * 60
    /// How exact the middle has to be.
    static let exact: Double = 200
    /// What two decimals and a rough middle may be off, in metres.
    static let rough: Double = 800
    static let mostAtOnce = 10
    /// Longer than this between two looks, and a crossing is only known to be before the second.
    static let gap: TimeInterval = 7 * 60
    static let pause: TimeInterval = 15

    /// Hands a body to a workspace; how is up to the app.
    var send: (_ scope: String, _ body: Data) async -> Reply = { _, _ in .unreachable }
    /// Whether the app is in front, so that a crossing is seen though “Always” was not allowed.
    var inFront: () -> Bool = { true }
    /// So long a place that was measured is good enough while nothing says that the person moved.
    var rhythm: () -> TimeInterval = { 4 * 60 }
    /// Something is on its way to a workspace: the system lets the app finish it.
    var busy: (Bool) -> Void = { _ in }
    /// On a Mac: whether it has a battery, and when somebody touched it last while it was unlocked.
    var desk: () -> (portable: Bool, touched: Date?)? = { nil }
    var clock: () -> Date = { .now }
    /// The device started so long ago; a line may have been crossed while it was off.
    var awake: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }

    private let whereIAm: WhereIAm
    private let circles: any CircleWatch
    private let file: PlacesFile
    /// Nil until the device lets the app read it.
    private(set) var kept: [String: KeptPlaces]?
    private var turning: [String: (inside: Bool, at: Date, late: Bool)] = [:]
    private var watched: [WatchedCircle] = []
    private var left: Set<String> = []
    private var givenUp: Set<String> = []
    private var lastLook: Date?
    private var around: PlaceFix?
    private var frontSince: Date?
    private var asked: [String: Date] = [:]
    private var restsUntil: [String: Date] = [:]
    private var running: Task<Void, Never>?
    private var due: Set<String> = []
    /// The turns of this app (`start`).
    var beat: Task<Void, Never>?

    init(whereIAm: WhereIAm, circles: any CircleWatch, file: PlacesFile) {
        (self.whereIAm, self.circles, self.file) = (whereIAm, circles, file)
        circles.onSide = { [weak self] in self?.side($0, inside: $1, at: $2) }
        circles.onGivenUp = { [weak self] in self?.gaveUp($0) }
        whereIAm.onFix = { [weak self] in self?.look($0) }
        whereIAm.onChange = { [weak self] in self?.changed() }
        open()
    }

    /// Reads what was kept and watches again: at every start, also one by the system because of a crossing.
    func open() {
        guard kept == nil, let found = try? file.read() else { return }
        kept = found
        if !found.isEmpty { arm() }
    }

    /// A page of this workspace may know where the person is. Another person's workspace never gets here.
    func opened(scope: String, workspace: String) {
        open()
        guard whereIAm.isMine(workspace), kept != nil else { return }
        if kept?[scope] == nil { kept?[scope] = KeptPlaces(workspace: workspace) }
        restsUntil[scope] = nil
        file.write(kept ?? [:])
        sync(now: true)
    }

    /// The person signed out there, or took the workspace away.
    func forget(scope: String) {
        open()
        guard kept?.removeValue(forKey: scope) != nil else { return }
        file.write(kept ?? [:])
        arm()
    }

    /// The person allows another thing now, or the device woke somewhere.
    private func changed() {
        guard kept?.isEmpty == false else { return }
        arm()
        Task { await tick(now: true) }
    }

    /// The app came to the front, or left it.
    func front(_ on: Bool) {
        frontSince = on ? clock() : nil
    }

    // MARK: Which side

    private static func key(_ scope: String, _ circle: String) -> String {
        SHA256.hash(data: Data(scope.utf8)).prefix(6).map { String(format: "%02x", $0) }.joined() + "." + circle
    }

    /// `all`: also the lines no rule needs.
    private func watchable(_ scope: String, _ kept: KeptPlaces, all: Bool = true) -> [WatchedCircle] {
        guard kept.watch else { return [] }
        return kept.circles.compactMap { circle in
            guard all || circle.look != true, let place = kept.place(of: circle), let centre = kept.centres[place.point] else { return nil }
            return WatchedCircle(key: Self.key(scope, circle.id), latitude: centre.latitude, longitude: centre.longitude,
                                 radius: circle.radius + centre.more)
        }
    }

    /// Has the lines watched that are nearest to the person, as many as the system takes.
    private func arm(from here: PlaceFix? = nil) {
        guard let kept else { return }
        let may = whereIAm.may
        let all = may == .always || may == .open ? kept.flatMap { watchable($0.key, $0.value, all: false) } : []
        var fit = all.filter { $0.radius <= circles.widest }
        around = here ?? whereIAm.last ?? around
        if let around { fit.sort { abs($0.beyond(around)) < abs($1.beyond(around)) } }
        else {
            // Just started, and not known where: those of before.
            let before = Set(kept.flatMap { scope, each in each.chosen.map { Self.key(scope, $0) } })
            fit = fit.filter { before.contains($0.key) } + fit.filter { !before.contains($0.key) }
        }
        watched = Array(fit.prefix(circles.most))
        let now = Set(watched.map(\.key))
        left = Set(all.map(\.key)).subtracting(now)
        givenUp.formIntersection(now)
        for (scope, each) in kept {
            self.kept?[scope]?.chosen = Set(each.circles.map(\.id).filter { now.contains(Self.key(scope, $0)) })
            for (id, side) in each.sides where !side.unwatched && !now.contains(Self.key(scope, id)) {
                self.kept?[scope]?.sides[id]?.unwatched = true
            }
        }
        circles.watch(watched, moves: fit.count > circles.most, closed: may == .always)
        if self.kept != kept { file.write(self.kept ?? [:]) }
    }

    /// The system says on which side of a line the person is.
    private func side(_ key: String, inside: Bool, at: Date) {
        turning[key] = nil
        givenUp.remove(key)
        stand(key, inside: inside, at: at, late: comesLate)
    }

    /// The system does not watch this line: hz hears so, and what is found there later was by then at the latest.
    private func gaveUp(_ key: String) {
        guard watched.contains(where: { $0.key == key }), givenUp.insert(key).inserted, let kept else { return }
        for (scope, each) in kept {
            for id in each.sides.keys where Self.key(scope, id) == key { self.kept?[scope]?.sides[id]?.unwatched = true }
        }
        file.write(self.kept ?? [:])
        sync(now: true)
    }

    /// Without “Always” nobody looked while the app was away, and nobody did while the device was off.
    private var comesLate: Bool {
        if awake() < 10 * 60 { return true }
        guard whereIAm.may != .always else { return false }
        return frontSince.map { clock().timeIntervalSince($0) < 60 } ?? true
    }

    private func stand(_ key: String, inside: Bool, at: Date, late: Bool) {
        guard let kept else { return }
        for (scope, each) in kept {
            guard let circle = each.circles.first(where: { Self.key(scope, $0.id) == key }) else { continue }
            let crossed = self.kept?[scope]?.stands(inside, of: circle, at: at, late: late) == true
            guard self.kept?[scope] != each else { return }
            file.write(self.kept ?? [:])
            sync(now: crossed)
            return
        }
    }

    /// A place was measured: is the person on another side of a line than before?
    func look(_ fix: PlaceFix) {
        guard fix.accuracy >= 0, lastLook.map({ fix.at > $0 }) ?? true, kept != nil else { return }
        let late = lastLook.map { fix.at.timeIntervalSince($0) > Self.gap } ?? true
        lastLook = fix.at
        if !left.isEmpty { arm(from: fix) }
        look(fix, late: late)
    }

    /// `late` is nil for a place that was looked at before: it only says where the person stands to a new line.
    private func look(_ fix: PlaceFix, late: Bool?) {
        guard let kept else { return }
        let looked = kept.map { ($0.key, $0.value, watchable($0.key, $0.value)) }
        turning = turning.filter { turn in looked.contains { $0.2.contains { $0.key == turn.key } } }
        for (scope, each, circles) in looked {
            for circle in circles {
                let beyond = circle.beyond(fix), inside = beyond < 0
                // A place that is less exact than its distance to the line says nothing.
                guard abs(beyond) > fix.accuracy else { continue }
                let before = each.circles.first { Self.key(scope, $0.id) == circle.key }.flatMap { each.sides[$0.id] }
                guard let before else { stand(circle.key, inside: inside, at: fix.at, late: false); continue }
                guard let late else { continue }
                guard before.inside != inside else {
                    turning[circle.key] = nil
                    if before.unwatched { stand(circle.key, inside: inside, at: fix.at, late: false) }
                    continue
                }
                if let first = turning[circle.key], first.inside == inside {
                    turning[circle.key] = nil
                    stand(circle.key, inside: inside, at: first.at, late: first.late)
                } else {
                    turning[circle.key] = (inside, fix.at, late)
                }
            }
        }
    }

    // MARK: When

    /// Once a minute while the app may run, and at each occasion to look: measures when it is time to, and asks hz.
    func tick(now: Bool = false) async {
        open()
        let scopes = kept?.values.map(\.workspace) ?? []
        for workspace in scopes where !whereIAm.isMine(workspace) {
            for (scope, each) in kept ?? [:] where each.workspace == workspace { forget(scope: scope) }
        }
        guard kept?.isEmpty == false else { return }
        if kept?.contains(where: { !watchable($0.key, $0.value).isEmpty }) == true {
            // A second look soon where one says that the person came over a line.
            let age = now ? 20 : turning.isEmpty ? rhythm() : 20
            if let fix = await whereIAm.measured(within: age) { look(fix) }
        }
        sync(now: now)
        await running?.value
    }

    /// Asks each workspace what it needs and tells what is new. `now`: something happened; else not more often than
    /// every few seconds, and on a Mac behind other apps every five minutes.
    func sync(now: Bool = false) {
        guard kept?.isEmpty == false else { return }
        let time = clock(), rhythm = inFront() ? Self.pause : 5 * 60 - 1
        for scope in (kept ?? [:]).keys where now || time.timeIntervalSince(asked[scope] ?? .distantPast) >= rhythm {
            due.insert(scope)
        }
        guard !due.isEmpty, running == nil else { return }
        busy(true)
        running = Task {
            while let scope = due.popFirst() { await ask(scope) }
            running = nil
            busy(false)
        }
    }

    private func ask(_ scope: String) async {
        for round in 0..<24 {
            guard let each = kept?[scope], whereIAm.isMine(each.workspace),
                  restsUntil[scope].map({ clock() >= $0 }) ?? true else { return }
            asked[scope] = clock()
            guard let body = body(scope, each), case .answered(let code, let data) = await send(scope, body) else { return }
            guard kept?[scope] != nil else { return }  // signed out meanwhile
            if code == 404 {
                // An older hz, or the switch is off there: nothing is watched for it. The middles stay.
                restsUntil[scope] = clock().addingTimeInterval(15 * 60)
                guard kept?[scope]?.watch == true else { return }
                kept?[scope]?.watch = false
                return arm()
            }
            guard code == 200, let answer = PlacesAnswer(data) else { return }
            guard await take(answer, scope: scope, told: each, news: round < 3) else { return }
        }
    }

    /// Whether hz has to hear something at once: a middle, a line that has a side now (`news`), or more crossings.
    private func take(_ answer: PlacesAnswer, scope: String, told: KeptPlaces, news: Bool) async -> Bool {
        kept?[scope]?.take(answer, at: clock())
        for place in answer.places {
            let known = kept?[scope]?.centres[place.point]
            guard known == nil || known?.exact == false && isNew(place) else { continue }
            let centre = await middle(of: place)
            guard kept?[scope]?.places.contains(place) == true else { continue }
            kept?[scope]?.centres[place.point] = centre
        }
        guard let now = kept?[scope] else { return false }
        if now != told {
            file.write(kept ?? [:])
            if now.watch != told.watch || now.places != told.places || now.circles != told.circles
                || now.centres != told.centres {
                arm()
                if now.circles != told.circles || now.centres != told.centres, !watchable(scope, now).isEmpty,
                   let fix = await whereIAm.measured(within: 60) { look(fix, late: nil) }
            }
        }
        if now.places.contains(where: { isNew($0) }) { _ = whereIAm.askAlways() }
        guard let last = kept?[scope] else { return false }
        let moreWaits = last.crossings.count < told.crossings.count && !last.crossings.isEmpty
        return moreWaits || news && (last.revision != told.revision || last.centres != told.centres || last.sides != told.sides)
    }

    private func isNew(_ place: NamedPlace) -> Bool {
        place.asked.map { abs(clock().timeIntervalSince($0)) <= Self.here } ?? false
    }

    /// The middle of a place: where this device is when the person just said so and it stands there too, else the point
    /// hz has.
    private func middle(of place: NamedPlace) async -> KeptPlaces.Centre {
        let hzs = PlaceFix(latitude: place.latitude, longitude: place.longitude, accuracy: Self.rough, at: clock())
        let rough = KeptPlaces.Centre(latitude: place.latitude, longitude: place.longitude, exact: false,
                                       more: place.asked == nil ? 0 : Self.rough)
        guard isNew(place), let asked = place.asked,
              let fix = await whereIAm.measured(within: max(120, clock().timeIntervalSince(asked) + 120)),
              fix.accuracy >= 0, fix.accuracy <= Self.exact else { return rough }
        // Measured in that very moment, hz's point may come from a less exact measuring; later the person may have gone on.
        let atOnce = abs(fix.at.timeIntervalSince(asked)) <= 180
        guard fix.metres(to: hzs) <= (atOnce ? 2_000 : Self.rough + fix.accuracy) else { return rough }
        return KeptPlaces.Centre(latitude: fix.latitude, longitude: fix.longitude, exact: true, more: 0)
    }

    // MARK: What hz hears

    private struct Body: Encodable {
        struct Fix: Encodable { let latitude: Double, longitude: Double, accuracy: Double, at: Date }
        struct Place: Encodable { let id: String, point: String, centre: String }
        struct Circle: Encodable { let id: String, point: String, inside: Bool?, at: Date? }

        let v = 1
        let own: String, screen: String, zone: String, may: String
        let know: Int
        let portable: Bool?, touched: Date?
        let fix: Fix?
        let places: [Place]
        let circles: [Circle]
        let cannot: [String]
        let crossings: [PlaceCrossing]
    }

    private func body(_ scope: String, _ each: KeptPlaces) -> Data? {
        let desk = desk()
        let fix = whereIAm.last.flatMap { last -> Body.Fix? in
            guard clock().timeIntervalSince(last.at) < WhereIAm.fresh, last.accuracy >= 0 else { return nil }
            let far = last.rounded
            return .init(latitude: far.latitude, longitude: far.longitude, accuracy: far.accuracy, at: far.at)
        }
        let said = Body(
            own: whereIAm.id(for: each.workspace), screen: WhereIAm.screen, zone: TimeZone.current.identifier,
            may: whereIAm.may.rawValue, know: each.revision, portable: desk?.portable, touched: desk?.touched, fix: fix,
            places: each.places.prefix(KeptPlaces.mostCircles).map {
                .init(id: $0.id, point: $0.point, centre: each.centres[$0.point]?.exact == true ? "exact" : "rough")
            },
            // With more crossings to come, where the person stands now would overtake them.
            circles: each.crossings.count > Self.mostAtOnce ? [] : each.circles.compactMap { circle in
                guard let place = each.place(of: circle) else { return nil }
                let side = each.sides[circle.id]
                return .init(id: circle.id, point: place.point, inside: side?.inside, at: side?.at)
            },
            cannot: each.circles.map(\.id).filter { left.union(givenUp).contains(Self.key(scope, $0)) } + each.over,
            crossings: Array(each.crossings.prefix(Self.mostAtOnce)))
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = .sortedKeys
        return try? encoder.encode(said)
    }
}
