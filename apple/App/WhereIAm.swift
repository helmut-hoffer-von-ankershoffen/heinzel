import CoreLocation
import CryptoKit
import Foundation
#if os(macOS)
import AppKit
import Network
#else
import UIKit
#endif

/// What the system allows this app.
enum PlacePermission { case notAsked, given, denied }

/// The same, as a workspace needs it to say what its person has to press (`NamedPlaces`). On a Mac a yes is `always`:
/// its app runs on behind the others.
enum PlaceMay: String { case always, open, no, notPrecise = "not-precise", notAsked = "not-asked" }

/// A place as the system measured it.
struct PlaceFix: Equatable, Sendable {
    let latitude: Double, longitude: Double, accuracy: Double
    let at: Date

    /// Two decimals, about a kilometre: nothing closer leaves this device.
    var rounded: Self {
        Self(latitude: (latitude * 100).rounded() / 100, longitude: (longitude * 100).rounded() / 100,
             accuracy: max(accuracy, 1_000), at: at)
    }

    func metres(to other: Self) -> Double {
        CLLocation(latitude: latitude, longitude: longitude)
            .distance(from: CLLocation(latitude: other.latitude, longitude: other.longitude))
    }

    /// `Fix` in Core. A list of towns there names it; nobody else is asked.
    var said: [String: Any] {
        ["latitude": latitude, "longitude": longitude, "accuracy": min(max(accuracy, 0), 1e6), "at": at.ISO8601Format()]
    }
}

/// Where a place comes from: the system in the app, a made-up one in the tests.
@MainActor protocol PlaceSource: AnyObject {
    var permission: PlacePermission { get }
    var may: PlaceMay { get }
    /// The person answered the system, or changed it in its settings.
    var onPermission: () -> Void { get set }
    /// The device moved, as the system notices without measuring for it.
    var onMove: (PlaceFix) -> Void { get set }
    /// The system's own question; it shows once, and never after a no.
    func ask()
    /// The system's second question, on iPhone and iPad: also while the app is closed.
    func askAlways()
    func fix() async throws -> PlaceFix
    func watch(_ on: Bool)
}

/// What the person said of a workspace that may hear where they are. This Mac's own and those of their iCloud are
/// theirs; for one from a link the app asks once, before the system does.
enum PlaceConsent: String { case mine, guest, never }

/// Tells a workspace where this device is, with the person's yes (ADR 0251). The page asks through the app, and the app
/// decides: the page belongs to the workspace. A question of the system or of the app comes only after a press; without
/// one the answer is what is allowed already, or nothing. The newest place stays in the running app alone.
@MainActor final class WhereIAm {
    /// So far apart that the town or its weather may be another.
    static let clearMove: Double = 5_000
    /// So long a measurement is told again without a new one.
    static let fresh: TimeInterval = 10 * 60

    static let shared = WhereIAm(source: SystemPlaceSource(), kept: .standard)

    /// On a Mac only the installed app asks the system, never one a developer or a test built.
    var isOffered: Bool = {
        #if os(macOS)
        false
        #else
        true
        #endif
    }()
    static func whose(_ name: String) -> String { "Is \(name) your own workspace?" }
    static let whoseMore = "It would then know the town you are in, for the weather and the time. Whoever uses that workspace can see your town. If it is yours, it also learns when you come to a place you named there, or leave it."
    static let choices: [(title: String, consent: PlaceConsent)] = [
        ("Yes, it is mine", .mine), ("No, but it may know my town", .guest), ("Don't tell it", .never),
    ]

    private let source: any PlaceSource
    private let kept: UserDefaults
    /// The app's question for a workspace from a link, by its name; nil when it was put away without an answer.
    var question: (String) async -> PlaceConsent? = { _ in nil }
    /// The system's question may only come up while the person has this app in front.
    var inFront: () -> Bool = { true }
    /// The place may be another one now: whoever told it asks again.
    var onNew: () -> Void = {}
    /// The page of this Mac's own hz changed a switch, or the person pressed there.
    var onSwitch: () -> Void = {}
    /// The system measured a place or allows another thing now, for the places the person named (`NamedPlaces`).
    var onFix: (PlaceFix) -> Void = { _ in }
    var onChange: () -> Void = {}
    var clock: () -> Date = { .now }

    /// As exact as it was measured; what a workspace hears is rounded.
    private(set) var last: PlaceFix?
    private var waiting: [CheckedContinuation<Void, Never>] = []
    /// Another workspace than this Mac's own hears of moves, whatever is switched off here.
    private var toldElsewhere = false

    init(source: any PlaceSource, kept: UserDefaults) {
        (self.source, self.kept) = (source, kept)
        source.onPermission = { [weak self] in self?.permissionChanged() }
        source.onMove = { [weak self] fix in
            guard let self else { return }
            onFix(fix)
            guard let last, last.metres(to: fix) >= Self.clearMove else { return }
            again()
        }
    }

    /// What a page of `workspace` hears; nil while nothing was asked yet. `ask`: the person has just pressed for it.
    /// `isHere`: it is the page of this Mac's own hz.
    func answer(ask: Bool, workspace: String, name: String, isOwn: Bool, isHere: Bool) async -> [String: Any]? {
        guard isOffered else { return ask ? ["word": "unknown"] : nil }
        guard let consent = await consent(ask: ask, workspace: workspace, name: name, isOwn: isOwn) else { return nil }
        guard consent != .never else { return ["word": "off"] }
        if source.permission == .notAsked {
            guard ask, inFront() else { return nil }
            await askTheSystem()
        }
        if !isHere { toldElsewhere = true }
        guard var said = await here() else { return nil }
        if consent == .guest { said["guest"] = true }
        return said
    }

    /// Where this device is now, once a workspace has the person's yes; nil before.
    func here() async -> [String: Any]? {
        guard mayMeasure else { return nil }
        switch source.permission {
        case .notAsked: return nil
        case .denied:
            last = nil
            source.watch(false)
            return ["word": "denied"]
        case .given:
            source.watch(true)
            guard let fix = await measured(within: Self.fresh) else { return ["word": "unknown"] }
            return ["word": "given", "place": fix.rounded.said]
        }
    }

    /// Where this device is, not older than so many seconds and as exact as the system says; it stays on this device.
    func measured(within age: TimeInterval) async -> PlaceFix? {
        guard mayMeasure, source.permission == .given else { return nil }
        if let last, clock().timeIntervalSince(last.at) < age { return last }
        guard let fix = try? await source.fix() else { return nil }
        last = fix
        return fix
    }

    var may: PlaceMay { mayMeasure ? source.may : .notAsked }

    /// Whether the person said that this workspace is their own.
    func isMine(_ workspace: String) -> Bool { kept.string(forKey: Self.key(workspace)) == PlaceConsent.mine.rawValue }

    /// The system's question whether it may tell also while the app is closed. It shows once; false when it did before.
    func askAlways() -> Bool {
        guard may == .open, inFront(), !kept.bool(forKey: Self.askedAlways) else { return false }
        kept.set(true, forKey: Self.askedAlways)
        source.askAlways()
        return true
    }

    /// Whether anybody may ask the system at all: the person said yes to some workspace.
    var mayMeasure: Bool { isOffered && hasSomeYes }

    /// This Mac's own hz doesn't want it any more: the last place goes, and the system stops looking for moves.
    func rest() {
        guard !toldElsewhere else { return }
        last = nil
        source.watch(false)
    }

    /// The device woke, the network is another one, or it moved: the last place may be wrong now.
    func again() {
        last = nil
        guard hasSomeYes else { return }
        onNew()
        onChange()
    }

    private func consent(ask: Bool, workspace: String, name: String, isOwn: Bool) async -> PlaceConsent? {
        let key = Self.key(workspace)
        let before = kept.string(forKey: key).flatMap(PlaceConsent.init)
        // One the person took out of their iCloud, or never had there, is asked about like any other.
        if let before, before != .never || !ask { return before }
        guard ask else { return nil }
        guard let said = isOwn ? .mine : await question(name) else { return before }
        kept.set(said.rawValue, forKey: key)
        if said != .never { kept.set(true, forKey: Self.someYes) }
        return said
    }

    private var hasSomeYes: Bool { kept.bool(forKey: Self.someYes) }

    private func askTheSystem() async {
        await withCheckedContinuation { continuation in
            waiting.append(continuation)
            if waiting.count == 1 { source.ask() }
        }
    }

    private func permissionChanged() {
        guard source.permission != .notAsked else { return }  // the system says so once at the start, too
        let all = waiting
        waiting = []
        for each in all { each.resume() }
        if all.isEmpty { again() }
    }

    private static let someYes = "place.yes"
    private static let askedAlways = "place.always"
    private static func key(_ workspace: String) -> String { "place.consent.\(workspace)" }

    /// This device's name at one workspace: random, and another at each, so two of them can't compare it.
    func id(for workspace: String) -> String {
        let own = kept.string(forKey: "place.device") ?? {
            let made = UUID().uuidString
            kept.set(made, forKey: "place.device")
            return made
        }()
        return SHA256.hash(data: Data("\(own)\n\(workspace)".utf8)).prefix(16).map { String(format: "%02x", $0) }.joined()
    }

    /// What goes along with what the app itself sends (`web/src/place/device.ts`). `touched`: the person has just
    /// pressed there.
    func headers(for workspace: String, touched: Bool = true) -> [String: String] {
        ["X-Heinzel-Device": id(for: workspace), "X-Heinzel-Clock": TimeZone.current.identifier,
         "X-Heinzel-Screen": Self.screen].merging(touched ? ["X-Heinzel-Touched": "1"] : [:]) { $1 }
    }

    /// As the page names it (`web/src/api/screen.ts`).
    static var screen: String {
        #if os(macOS)
        "mac-app"
        #else
        UIDevice.current.userInterfaceIdiom == .phone ? "iphone-app" : "ipad-app"
        #endif
    }
}

/// The system's own answer, to a hundred metres: the middle of a place the person names must be no farther off.
@MainActor final class SystemPlaceSource: NSObject, PlaceSource, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var waiting: [CheckedContinuation<PlaceFix, any Error>] = []
    private var watching = false
    var onPermission: () -> Void = {}
    var onMove: (PlaceFix) -> Void = { _ in }

    override init() {
        super.init()
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        manager.delegate = self
    }

    var permission: PlacePermission {
        switch manager.authorizationStatus {
        case .notDetermined: .notAsked
        case .denied, .restricted: .denied
        default: .given
        }
    }

    var may: PlaceMay {
        switch manager.authorizationStatus {
        case .notDetermined: return .notAsked
        case .denied, .restricted: return .no
        case let status:
            guard manager.accuracyAuthorization == .fullAccuracy else { return .notPrecise }
            return status == .authorizedAlways ? .always : .open
        }
    }

    func ask() { manager.requestWhenInUseAuthorization() }

    func askAlways() {
        #if os(iOS)
        manager.requestAlwaysAuthorization()
        #endif
    }

    func fix() async throws -> PlaceFix {
        try await withCheckedThrowingContinuation { continuation in
            waiting.append(continuation)
            if waiting.count == 1 { manager.requestLocation() }
        }
    }

    /// Only on a Mac, whose app runs on behind the others. On an iPhone it would wake the app in the background; there
    /// the page asks again when it comes to the front.
    func watch(_ on: Bool) {
        #if os(macOS)
        guard on != watching else { return }
        watching = on
        if on { manager.startMonitoringSignificantLocationChanges() } else { manager.stopMonitoringSignificantLocationChanges() }
        #endif
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        MainActor.assumeIsolated { onPermission() }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let newest = locations.last else { return }
        let fix = PlaceFix(latitude: newest.coordinate.latitude, longitude: newest.coordinate.longitude,
                           accuracy: newest.horizontalAccuracy, at: newest.timestamp)
        MainActor.assumeIsolated {
            answer(.success(fix))
            onMove(fix)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: any Error) {
        MainActor.assumeIsolated { answer(.failure(error)) }
    }

    private func answer(_ result: Result<PlaceFix, any Error>) {
        let all = waiting
        waiting = []
        for each in all { each.resume(with: result) }
    }
}

#if os(macOS)
/// Tells this Mac's own hz where the Mac is, whichever workspace is in the window: that is where the workspace runs.
@MainActor final class WorkspacePlace {
    /// Hands hz a word or the place; whether hz wants to know it, nil when it was not reached.
    var tell: @MainActor (Data) async -> Bool? = { _ in nil }
    /// How the app asks hz whether it may measure (`_web/_place.py`).
    static let question = Data(#"{"word":"unknown"}"#.utf8)
    private let where_: WhereIAm
    private let path = NWPathMonitor()
    private var way: String?
    private var turn: Task<Void, Never>?

    init(_ whereIAm: WhereIAm) { where_ = whereIAm }

    /// hz keeps the switch, so it is asked each time first: off or forgotten there, nothing is measured or told.
    func say() async {
        guard where_.mayMeasure, let wanted = await tell(Self.question) else { return }
        guard wanted else { return where_.rest() }
        guard let said = await where_.here(), let body = try? JSONSerialization.data(withJSONObject: said) else { return }
        _ = await tell(body)
    }

    /// Twice an hour, for a place is told without its time only for so long, and when the way to the network changes.
    func start(every interval: Duration = .seconds(30 * 60)) {
        guard turn == nil else { return }
        turn = Task { [weak self] in
            while !Task.isCancelled {
                await self?.say()
                do { try await Task.sleep(for: interval) } catch { return }
            }
        }
        path.pathUpdateHandler = { [weak self] path in
            let way = path.status == .satisfied
                ? path.availableInterfaces.map(\.name).joined(separator: ",") + "|" + path.gateways.map { "\($0)" }.joined()
                : nil
            Task { @MainActor in self?.network(way) }
        }
        path.start(queue: .main)
    }

    /// Another router or another way to it may mean another town; the first one is the app's start.
    func network(_ now: String?) {
        guard let now, now != way else { return }
        defer { way = now }
        if way != nil { where_.again() }
    }
}
#endif
