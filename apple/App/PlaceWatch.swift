import CoreLocation
import CryptoKit
import Foundation
#if os(macOS)
import AppKit
import IOKit.ps

/// Nobody watches for the app on a Mac: it runs on behind the others and measures by itself (`NamedPlaces.tick`).
@MainActor final class CircleWatchByLooking: CircleWatch {
    let most = Int.max, widest = Double.infinity
    var onSide: (String, Bool, Date) -> Void = { _, _, _ in }
    var onGivenUp: (String) -> Void = { _ in }
    func watch(_ circles: [WatchedCircle], moves: Bool, closed: Bool) {}
}
#else
import UIKit

/// The system watches the lines. It keeps them also after the app has ended, starts it again when one is crossed, and
/// says when that was. It stops watching a line while nobody listens for it, so `NamedPlaces` opens at every start.
@MainActor final class SystemCircleWatch: NSObject, CircleWatch, CLLocationManagerDelegate {
    /// What the system takes from one app. It isn't in the SDK, only in Apple's guide.
    let most = 20
    var widest: Double { manager.maximumRegionMonitoringDistance }
    var onSide: (String, Bool, Date) -> Void = { _, _, _ in }
    var onGivenUp: (String) -> Void = { _ in }
    /// The person went on, by the system's own measure: other lines may be the nearest now.
    var onMove: (PlaceFix) -> Void = { _ in }

    private let manager = CLLocationManager()
    private var wanted: [WatchedCircle] = []
    private var monitor: CLMonitor?
    private var opening = false
    private var setting: Task<Void, Never>?
    private var listening: Task<Void, Never>?
    private var session: CLServiceSession?
    private var moving = false

    override init() {
        super.init()
        manager.delegate = self
    }

    func watch(_ circles: [WatchedCircle], moves: Bool, closed: Bool) {
        // Without it the system tells nothing while the app is closed. Taken only once “Always” is allowed: else it asks.
        if closed, !circles.isEmpty { session = session ?? CLServiceSession(authorization: .always) }
        else {
            session?.invalidate()
            session = nil
        }
        if (moves && closed) != moving {
            moving = moves && closed
            if moving { manager.startMonitoringSignificantLocationChanges() }
            else { manager.stopMonitoringSignificantLocationChanges() }
        }
        guard circles != wanted || monitor == nil else { return }
        wanted = circles
        let before = setting
        setting = Task {
            await before?.value
            await set()
        }
    }

    private func set() async {
        if monitor == nil {
            let made = await CLMonitor("places")
            monitor = made
            listening = Task { [weak self] in await self?.listen(to: made) }
        }
        guard let monitor else { return }
        let now = Dictionary(uniqueKeysWithValues: wanted.map { ($0.key, $0) })
        for key in await monitor.identifiers {
            let record = await monitor.record(for: key)
            let known = record?.condition as? CLMonitor.CircularGeographicCondition
            // One the system gave up may stay so for good; added again it is tried again.
            guard let circle = now[key], let known, record?.lastEvent.state != .unmonitored, known.center.latitude == circle.latitude,
                  known.center.longitude == circle.longitude, known.radius == circle.radius else {
                await monitor.remove(key)
                continue
            }
        }
        let there = await Set(monitor.identifiers)
        for circle in wanted where !there.contains(circle.key) {
            let condition = CLMonitor.CircularGeographicCondition(
                center: CLLocationCoordinate2D(latitude: circle.latitude, longitude: circle.longitude), radius: circle.radius)
            await monitor.add(condition, identifier: circle.key)
        }
        // For a line added again right after it was taken away the event may never come; the record has it.
        try? await Task.sleep(for: .seconds(1))
        for key in await monitor.identifiers {
            if let event = await monitor.record(for: key)?.lastEvent { heard(event) }
        }
    }

    private func heard(_ event: CLMonitor.Event) {
        switch event.state {
        case .satisfied: onSide(event.identifier, true, event.date)
        case .unsatisfied: onSide(event.identifier, false, event.date)
        case .unmonitored: onGivenUp(event.identifier)
        default: break
        }
    }

    private func listen(to monitor: CLMonitor) async {
        do {
            for try await event in await monitor.events { heard(event) }
        } catch {}
        self.monitor = nil
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let newest = locations.last else { return }
        let fix = PlaceFix(latitude: newest.coordinate.latitude, longitude: newest.coordinate.longitude,
                           accuracy: newest.horizontalAccuracy, at: newest.timestamp)
        MainActor.assumeIsolated { onMove(fix) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: any Error) {}
}
#endif

extension NamedPlaces {
    #if os(macOS)
    static let shared = NamedPlaces(whereIAm: .shared, circles: CircleWatchByLooking(), file: .own)
    #else
    static let shared: NamedPlaces = {
        let circles = SystemCircleWatch()
        let places = NamedPlaces(whereIAm: .shared, circles: circles, file: .own)
        circles.onMove = { [weak places] in places?.look($0) }
        return places
    }()
    #endif

    /// The way to a workspace this device is paired with: signed with its action key (ADR 0181), which works while the
    /// phone is locked and needs no page.
    static func signed(_ scope: String, _ body: Data) async -> Reply {
        await signed(PushNotifications.shared.client(scope), body)
    }

    static func signed(_ client: DeviceActionClient?, _ body: Data) async -> Reply {
        guard let client, let request = try? client.request("place", body: body, timeout: 8),
              let (data, response) = try? await client.perform(request), let http = response as? HTTPURLResponse
        else { return .unreachable }
        return .answered(http.statusCode, data)
    }

    #if os(macOS)
    /// `own`: the way to this Mac's own hz, whose page has no pairing and so no key.
    func start(own: @escaping (Data) async -> Reply) {
        guard beat == nil else { return }
        send = { scope, body in scope == "local" ? await own(body) : await Self.signed(scope, body) }
        inFront = { NSApp.isActive }
        desk = { Self.thisMac }
        rhythm = { Self.onBattery ? 14.5 * 60 : 4.5 * 60 }
        beat = Task { [weak self] in
            while !Task.isCancelled {
                await self?.tick()
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
            }
        }
    }

    /// Whether somebody sits here: when it was touched last, unknown while it is locked.
    private static var thisMac: (portable: Bool, touched: Date?) {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        let locked = session == nil || session?["CGSSessionScreenIsLocked"] as? Bool == true
        let still = [CGEventType.keyDown, .leftMouseDown, .rightMouseDown, .mouseMoved, .scrollWheel]
            .map { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) }.min() ?? .infinity
        return (sources.contains { $0[kIOPSTypeKey] as? String == kIOPSInternalBatteryType },
                locked || !still.isFinite ? nil : Date.now.addingTimeInterval(-still))
    }

    private static var onBattery: Bool {
        IOPSGetProvidingPowerSourceType(IOPSCopyPowerSourcesInfo()?.takeRetainedValue())?.takeUnretainedValue()
            as String? == kIOPMBatteryPowerKey
    }

    private static var sources: [[String: Any]] {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let list = IOPSCopyPowerSourcesList(info)?.takeRetainedValue() as? [CFTypeRef] else { return [] }
        return list.compactMap { IOPSGetPowerSourceDescription(info, $0)?.takeUnretainedValue() as? [String: Any] }
    }
    #else
    /// At every start of the app, also one by the system because a line was crossed.
    func start() {
        guard beat == nil else { return }
        beat = Task {}
        send = { scope, body in await Self.signed(scope, body) }
        inFront = { UIApplication.shared.applicationState == .active }
        #if DEBUG
        demo()
        #endif
        var task = UIBackgroundTaskIdentifier.invalid
        busy = { on in
            if on { task = UIApplication.shared.beginBackgroundTask() }
            else { UIApplication.shared.endBackgroundTask(task) }
        }
        let center = NotificationCenter.default
        center.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.shown(true) }
        }
        center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.shown(false) }
        }
        // Before the first unlock after a start of the phone nothing kept can be read.
        center.addObserver(forName: UIApplication.protectedDataDidBecomeAvailableNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.open() }
        }
        open()
    }

    private func shown(_ on: Bool) {
        front(on)
        beat?.cancel()
        guard on else { return }
        beat = Task { [weak self] in
            var first = true
            while !Task.isCancelled {
                await self?.tick(now: first)
                first = false
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
            }
        }
    }

    /// A silent push of hz: the places or the lines may be others now.
    func pushed() async { await tick(now: true) }

    #if DEBUG
    /// `-HeinzelDemoPlaces http://127.0.0.1:PORT`: the app speaks with a stand-in for hz there, in a simulator with a
    /// made-up place (apple/README.md). Kept, for the system starts an app without its arguments.
    private func demo() {
        let kept = UserDefaults.standard, name = "HeinzelDemoPlaces"
        if let address = kept.volatileDomain(forName: UserDefaults.argumentDomain)[name] as? String {
            kept.set(address, forKey: name)
        }
        guard let origin = kept.string(forKey: name).flatMap(URL.init(string:)) else { return }
        let key = (kept.data(forKey: name + "Key").flatMap { try? Curve25519.Signing.PrivateKey(rawRepresentation: $0) }) ?? .init()
        kept.set(key.rawRepresentation, forKey: name + "Key")
        let client = DeviceActionClient(origin: origin, signer: .init(device: "demo", signing: key))
        send = { _, body in await Self.signed(client, body) }
        Task {
            _ = await WhereIAm.shared.answer(ask: true, workspace: name, name: name, isOwn: true, isHere: false)
            opened(scope: name, workspace: name)
        }
    }
    #endif
    #endif
}
