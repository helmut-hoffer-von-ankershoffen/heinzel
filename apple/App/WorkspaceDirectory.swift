import CoreFoundation
import CoreGraphics
import Foundation
import Network
import Security
import WebKit
#if os(iOS)
import UIKit
#endif

enum WorkspaceFooterGeometry {
    /// Until the web slot is accepted, the native switcher and safe area sit outside the web view.
    static func webBottomInset(safeArea: CGFloat, hasSlot: Bool) -> CGFloat {
        hasSlot ? safeArea : 0
    }

    static func deliveryIsCurrent(revision: Int, currentRevision: Int,
                                  requested: (CGFloat, CGFloat, Int), current: (CGFloat, CGFloat, Int)) -> Bool {
        revision == currentRevision && requested == current
    }

    /// Only a report for the current document and layout may replace or clear ownership.
    static func receive(_ values: [String: Any], viewport: CGSize, width: CGFloat, bottom: CGFloat,
                        revision: Int, generation: Int, report: (CGRect?) -> Void) -> Bool {
        func matches(_ key: String, _ expected: Int) -> Bool {
            guard let value = values[key] as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else { return false }
            return value.doubleValue == Double(expected)
        }
        guard matches("revision", revision), matches("generation", generation) else { return false }
        let accepted = (values as? [String: NSNumber]).flatMap { slot($0, viewport: viewport, width: width, bottom: bottom) }
        report(accepted)
        return accepted != nil
    }

    /// The page can only reserve the current viewport's bottom-left footer slot.
    static func slot(_ values: [String: NSNumber], viewport: CGSize, width expectedWidth: CGFloat, bottom: CGFloat) -> CGRect? {
        let keys = ["x", "y", "width", "height", "viewportWidth", "viewportHeight"]
        guard keys.allSatisfy({ values[$0].map { CFGetTypeID($0) != CFBooleanGetTypeID() } == true }),
              let x = values["x"]?.doubleValue, let y = values["y"]?.doubleValue,
              let width = values["width"]?.doubleValue, let height = values["height"]?.doubleValue,
              let viewportWidth = values["viewportWidth"]?.doubleValue,
              let viewportHeight = values["viewportHeight"]?.doubleValue,
              [x, y, width, height, viewportWidth, viewportHeight, expectedWidth, bottom].allSatisfy(\.isFinite),
              abs(viewportWidth - Double(viewport.width)) <= 2, abs(viewportHeight - Double(viewport.height)) <= 2,
              x >= 0, x <= 80, width >= 44, width <= 180, abs(width - Double(expectedWidth)) <= 2,
              height >= 44, height <= 52, x + width <= viewportWidth,
              y >= 0, abs(y + height + Double(bottom) - viewportHeight) <= 3 else { return nil }
        return CGRect(origin: CGPoint(x: x, y: y), size: CGSize(width: width, height: height))
    }
}

struct AppBuildObservation: Codable, Equatable {
    struct Build: Codable, Equatable {
        let version: String
        let number: String
        let revision: String?

        init?(version: String?, number: String?, revision: String?) {
            guard let version, !version.isEmpty, let number, !number.isEmpty else { return nil }
            self.version = version
            self.number = number
            self.revision = revision.flatMap { $0.range(of: #"^[a-f0-9]{7,64}$"#, options: .regularExpression) == nil ? nil : $0 }
        }
    }

    let build: Build
    let observedSince: Date

    static func recording(_ build: Build, previous: Self?, now: Date) -> Self {
        if let previous, previous.build == build, previous.observedSince <= now { return previous }
        return Self(build: build, observedSince: now)
    }

    /// The `appBuild` member of the page's `heinzelDesktop` bridge, so the web version pane can show this app's
    /// version, build and when this device first ran that build (its install or update); empty without a build.
    static func bridgeMember(_ build: Build?, observation: Self?) -> String {
        guard let build else { return "" }
        let since = observation.flatMap { $0.build == build ? ISO8601DateFormatter().string(from: $0.observedSince) : nil }
        let value: [String: Any] = ["version": build.version, "build": build.number, "observedSince": since ?? NSNull()]
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .withoutEscapingSlashes])
        else { return "" }
        return "appBuild: Object.freeze(\(String(decoding: data, as: UTF8.self))),"
    }
}

/// The workspace computer's facts as its server reported them; a fact it could not read is nil.
struct WorkspaceMachine: Codable, Equatable {
    var osName, osVersion, osBuild, architecture, installDirectory: String?
    var cpuCores: Int?
    var memoryTotal, memoryAvailable, diskTotal, diskFree: Int64?
    var load: Double?

    var operatingSystem: String? {
        guard let osName else { return nil }
        return [osName, osVersion].compactMap { $0 }.joined(separator: " ") + (osBuild.map { " (" + $0 + ")" } ?? "")
    }

    var processor: String? {
        let parts = [architecture, cpuCores.map { "\($0) cores" }].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    var memory: String? { Self.free(memoryAvailable, of: memoryTotal) }
    var disk: String? { Self.free(diskFree, of: diskTotal) }
    var loadText: String? { load.map { String(format: "%.1f", $0) } }

    /// Decimal gigabytes: one decimal below 10, none above.
    static func gigabytes(_ bytes: Int64) -> String {
        let value = Double(bytes) / 1e9
        return String(format: value < 9.95 ? "%.1f" : "%.0f", value)
    }

    private static func free(_ left: Int64?, of total: Int64?) -> String? {
        guard let left, let total else { return nil }
        return gigabytes(left) + " GB free of " + gigabytes(total) + " GB"
    }

    static func fromPayload(_ value: Any?) -> Self? {
        guard let data = value as? [String: Any] else { return nil }
        func text(_ key: String, limit: Int = 64) -> String? {
            guard let value = data[key] as? String, !value.isEmpty, value.count <= limit,
                  value.rangeOfCharacter(from: .controlCharacters) == nil else { return nil }
            return value
        }
        func number(_ key: String) -> NSNumber? {
            guard let value = data[key] as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID(),
                  value.doubleValue.isFinite, value.doubleValue >= 0, value.doubleValue < 1e18 else { return nil }
            return value
        }
        return Self(osName: text("os_name"), osVersion: text("os_version"), osBuild: text("os_build"),
                    architecture: text("architecture"), installDirectory: text("install_dir", limit: 512),
                    cpuCores: number("cpu_cores")?.intValue, memoryTotal: number("memory_total")?.int64Value,
                    memoryAvailable: number("memory_available")?.int64Value, diskTotal: number("disk_total")?.int64Value,
                    diskFree: number("disk_free")?.int64Value, load: number("load_1m")?.doubleValue)
    }
}

struct WorkspaceVersionObservation: Codable, Equatable {
    let version: String
    let observedAt: Date
    var installedVersion: String? = nil
    var installedUpdatedAt: Date? = nil
    var daemonLastVersion: String? = nil
    var daemonLastObservedAt: Date? = nil
    var daemonObservationStale: Bool? = nil
    var backendObservedAt: Date?
    var backendIP: String?
    var webObservedSince: Date?
    var webRunningSince: Date?
    var daemonRunningVersion: String?
    var daemonRunningSince: Date?
    var daemonRegisteredAt: Date?
    var daemonLoaded: Bool?
    var daemonOwned: Bool?
    var daemonStatusObservedAt: Date?
    var installedSource: String?
    var installedChannel: String?
    var machine: WorkspaceMachine?

    /// The receipt kind the backend reported, in words; an unknown kind stays unknown.
    var installSourceLabel: String? {
        switch installedSource {
        case "pypi": "PyPI"
        case "release", "edge": "GitHub release"  // "edge": an hz up to 0.9.99 on another Mac
        case "url": "Wheel URL"
        case "git": "Git"
        case "local": "Local checkout"
        default: nil
        }
    }

    var channelLabel: String? {
        WorkspaceReleaseText.channel(installedChannel)
    }

    /// One line for the background service, from the last report only; never "running" without that evidence.
    var backgroundServiceStatus: String {
        if daemonObservationStale == true { return "Last tick overdue" }
        if daemonLoaded == true && daemonObservationStale == false { return "Active" }
        if daemonLoaded == true { return "Loaded" }
        if daemonLastVersion != nil { return "Seen, status unknown" }
        return "Unknown"
    }

    var differentInstalledVersion: String? {
        guard let installed = installedVersion?.trimmingCharacters(in: .whitespacesAndNewlines),
              !installed.isEmpty, installed.lowercased() != "unknown", installed != version else { return nil }
        return installed
    }

    /// Both timestamps came from the answering backend in one authenticated response.
    var uptimeAtObservation: TimeInterval? {
        guard let backendObservedAt, let webRunningSince, webRunningSince <= backendObservedAt else { return nil }
        return backendObservedAt.timeIntervalSince(webRunningSince)
    }

    static func fromPayload(_ data: [String: Any], now: Date) -> Self? {
        func text(_ value: Any?) -> String? {
            guard let value = value as? String, !value.isEmpty, value.count <= 64,
                  value.rangeOfCharacter(from: .controlCharacters) == nil else { return nil }
            return value
        }
        func timestamp(_ value: Any?) -> Date? {
            guard let value = value as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID(),
                  (1...253_402_300_799_999).contains(value.doubleValue) else { return nil }
            return Date(timeIntervalSince1970: value.doubleValue / 1000)
        }
        func flag(_ key: String) -> Bool? {
            guard let number = data[key] as? NSNumber, CFGetTypeID(number) == CFBooleanGetTypeID() else { return nil }
            return number.boolValue
        }
        guard let version = text(data["version"]) else { return nil }
        var observation = Self(version: version, observedAt: now)
        let reported = timestamp(data["backendObservedAt"])
        func date(_ value: Any?) -> Date? {
            guard let date = timestamp(value), date <= (reported ?? now) else { return nil }
            return date
        }
        observation.backendObservedAt = reported
        if let ip = text(data["backendIP"]), !ip.contains("%"),
           let bytes = IPv4Address(ip)?.rawValue ?? IPv6Address(ip)?.rawValue,
           bytes.contains(where: { $0 != 0 }) {
            observation.backendIP = ip
        }
        observation.webObservedSince = date(data["webObservedSince"])
        observation.webRunningSince = date(data["webRunningSince"])
        observation.installedVersion = text(data["installedVersion"])
        observation.installedUpdatedAt = observation.installedVersion == nil ? nil : date(data["installedUpdatedAt"])
        observation.installedSource = text(data["installedSource"])
        observation.installedChannel = text(data["installedChannel"])
        observation.daemonLastVersion = text(data["daemonLastVersion"])
        observation.daemonLastObservedAt = date(data["daemonLastObservedAt"])
        observation.daemonObservationStale = flag("daemonObservationStale")
        observation.daemonRunningVersion = text(data["daemonRunningVersion"])
        observation.daemonRunningSince = date(data["daemonRunningSince"])
        observation.daemonRegisteredAt = date(data["daemonRegisteredAt"])
        observation.daemonLoaded = flag("daemonLoaded")
        observation.daemonOwned = flag("daemonOwned")
        // The backend obtains daemon status after it timestamps the start of this request.
        observation.daemonStatusObservedAt = timestamp(data["daemonStatusObservedAt"])
        observation.machine = WorkspaceMachine.fromPayload(data["machine"])
        return observation
    }

    static func lastLocal(in observations: [String: Self]) -> Self? {
        observations.compactMap { address, observation in
            guard let url = URL(string: address), url.scheme == "http", url.host == "127.0.0.1" else { return nil }
            return observation
        }.max { $0.observedAt < $1.observedAt }
    }

    static func record(_ observation: Self, origin: String, selectedOrigin: String,
                       requestRevision: Int, currentRevision: Int, into values: inout [String: Self]) -> Bool {
        guard origin == selectedOrigin, requestRevision == currentRevision else { return false }
        var cached = observation
        // The socket address describes this request, and the directory only needs historical versions.
        cached.backendIP = nil
        values[origin] = cached
        return true
    }
}

extension WorkspaceVersionObservation {
    /// Record a version read live from a listed workspace as its newest sighting. A repeat of the same version
    /// within a minute is not written again, so periodic reads do not rewrite storage each time.
    static func seen(_ version: String, origin: String, at now: Date, into values: inout [String: Self]) -> Bool {
        seen(WorkspacePublicVersion(version: version), origin: origin, at: now, into: &values)
    }

    /// The same for the whole public answer: the channel and installed release are kept with the sighting, so an
    /// unreachable row later says "v0.9.99rc7 · Dev · last seen …".
    static func seen(_ release: WorkspacePublicVersion, origin: String, at now: Date,
                     into values: inout [String: Self]) -> Bool {
        if let previous = values[origin], previous.release == release, now.timeIntervalSince(previous.observedAt) < 60,
           previous.observedAt <= now { return false }
        var sighting = Self(version: release.version, observedAt: now)
        sighting.installedVersion = release.installed
        sighting.installedChannel = release.channel
        values[origin] = sighting
        return true
    }

    /// What this observation says about the release, in the shape of the public answer.
    var release: WorkspacePublicVersion {
        WorkspacePublicVersion(version: version, installed: installedVersion, channel: installedChannel)
    }
}

/// One bounded metadata lookup at a time; failed or superseded requests never relabel cached observations.
@MainActor
final class WorkspaceVersionRefresh {
    private(set) var lastRevision = 0
    private var generation = 0
    private var task: Task<Void, Never>?

    func cancel() {
        generation &+= 1
        task?.cancel()
        task = nil
    }

    @discardableResult
    func request(revision: Int? = nil,
                 read: @escaping @MainActor () async -> WorkspaceVersionObservation?,
                 isCurrent: @escaping @MainActor () -> Bool,
                 report: @escaping @MainActor (WorkspaceVersionObservation) -> Void) -> Task<Void, Never>? {
        if let revision {
            guard revision != lastRevision else { return nil }
            lastRevision = revision
        }
        cancel()
        let requestedGeneration = generation
        let pending = Task { [weak self] in
            guard !Task.isCancelled, isCurrent() else { return }
            let observation = await read()
            guard !Task.isCancelled, self?.generation == requestedGeneration, isCurrent(),
                  let observation else { return }
            report(observation)
        }
        task = pending
        return pending
    }
}

struct RecentWorkspace: Codable, Identifiable {
    let address: String
    var hostName: String?
    var lastUsed: Date
    var source: Source?

    enum Source: String, Codable {
        case pasted, iCloud
    }

    var id: String { address }

    var isUserAdded: Bool { source == .pasted }

    /// Where this row comes from, for its details: iCloud, a link added by hand, or the workspace this device last
    /// opened (kept from earlier use of the app, without the iCloud mark).
    var sourceLabel: String {
        switch source {
        case .iCloud: "iCloud"
        case .pasted: "Added manually"
        case nil: "Last opened on this device"
        }
    }

    var name: String { Self.displayName(for: address, hostName: hostName) }

    /// Distinct HTTPS origins can share both their display name and their resolved address.
    /// `taken` is the name of this Mac's own row: a listed namesake shows its address.
    static func disambiguatingAddresses(for rows: [Self], probes: [URL: WorkspaceHostProbe],
                                        taken: String? = nil) -> [String: String] {
        var labels: [String: String] = [:]
        for (name, group) in Dictionary(grouping: rows, by: { $0.name.lowercased() })
        where group.count > 1 || name == taken?.lowercased() {
            let origins = group.compactMap { Endpoint($0.address) }
            let addresses = origins.map { $0.displayAddress(observedIP: probes[$0.origin]?.address) }
            let useHostNames = Set(addresses).count != addresses.count
            for (endpoint, address) in zip(origins, addresses) {
                labels[endpoint.origin.absoluteString] = useHostNames ? endpoint.displayAddress() : address
            }
        }
        return labels
    }

    static func displayName(for address: String, hostName: String? = nil) -> String {
        let host = hostName ?? URL(string: address)?.host() ?? address
        if host.hasSuffix(".ts.net") || host.hasSuffix(".local") {
            let firstLabel = host.split(separator: ".").first ?? Substring(host)
            return firstLabel.split(separator: "-").map { word in
                word.lowercased() == "macbook" ? "MacBook" : String(word).localizedCapitalized
            }.joined(separator: " ")
        }
        return host
    }
}

/// A failed synchronizable Keychain read leaves the last readable names available for recovery.
struct WorkspaceCloudDirectory {
    enum Access { case checking, unavailable, empty, available }
    private(set) var access: Access = .checking
    private(set) var workspaces: [RecentWorkspace] = []

    init(_ read: [RecentWorkspace]?) { update(read) }
    init() {}

    mutating func update(_ read: [RecentWorkspace]?) {
        guard let read else { access = .unavailable; return }
        workspaces = read
        access = read.isEmpty ? .empty : .available
    }

    mutating func observedSignIn(_ workspace: RecentWorkspace) {
        workspaces.removeAll { $0.address == workspace.address }
        workspaces.append(workspace)
        // Reading one credential doesn't establish that the full directory is readable.
        if access == .empty { access = .available }
    }
}

/// Whether this Mac build may use iCloud Keychain at all. A Mac app reads and writes synced sign-ins only when it was
/// signed with a provisioning profile that grants its Keychain group; the build records that as `HeinzelCloudSignIn`.
enum CloudSignInCapability {
    static let infoKey = "HeinzelCloudSignIn"

    enum Summary: Equatable { case checking, notInBuild, unavailable, empty, available }

    static func enabled(_ info: [String: Any]?) -> Bool { info?[infoKey] as? String == "YES" }

    /// An unentitled Mac app sees an empty Keychain, which must not read as "no sign-ins were shared".
    static func summary(buildEnabled: Bool, access: WorkspaceCloudDirectory.Access) -> Summary {
        guard buildEnabled else { return .notInBuild }
        switch access {
        case .checking: return .checking
        case .unavailable: return .unavailable
        case .empty: return .empty
        case .available: return .available
        }
    }

    static func detail(_ summary: Summary) -> String {
        switch summary {
        case .checking: "Checking iCloud Keychain"
        case .notInBuild: "Off: this app build is not signed for iCloud Keychain."
        case .unavailable: "iCloud Keychain could not be read"
        case .empty: "Keychain is readable. No synced sign-ins on this device."
        case .available: "Synced workspace sign-ins are readable"
        }
    }
}

/// The "Sync Sign-in with iCloud" switch. A missing value means on; only an explicit stored false stays off.
enum CloudSyncPreference {
    static let key = "syncWorkspaceSignIn"

    static func isEnabled(_ defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: key) as? Bool ?? true
    }

    static func set(_ enabled: Bool, in defaults: UserDefaults = .standard) {
        defaults.set(enabled, forKey: key)
    }
}

/// What the publishing Mac does with the iCloud item it already wrote.
enum CloudSignInPlan {
    enum Action: Equatable { case keep, mint }

    /// The iCloud item carries a named device token (`hzd_`), never the per-process session token; it is renewed
    /// after `rotateAfter` and whenever the host refused it.
    static let rotateAfter: TimeInterval = 14 * 24 * 3600
    static let deviceName = "iCloud sign-in"

    static func decide(existingToken: String?, publishedAt: Date?, hostRefusedIt: Bool, now: Date = .now) -> Action {
        guard let existingToken, existingToken.hasPrefix("hzd_"), let publishedAt, !hostRefusedIt else { return .mint }
        return now.timeIntervalSince(publishedAt) >= rotateAfter ? .mint : .keep
    }
}

/// Whether iCloud sync adds or removes the app's own login item, so a publishing Mac comes back after a restart.
enum CloudLoginItemPlan {
    enum Status: Equatable { case notRegistered, enabled, requiresApproval, unknown }
    enum Action: Equatable { case none, register, remember, unregister }

    /// `settled`: sync or the owner already decided about the login item once, so a missing or unapproved item is the
    /// owner's choice and stays. `addedBySync`: only such an item is removed when sync is switched off.
    static let settledKey = "cloudLoginItemSettled"
    static let addedBySyncKey = "cloudLoginItemAddedBySync"

    static func decide(syncEnabled: Bool, published: Bool, status: Status,
                       settled: Bool, addedBySync: Bool) -> Action {
        guard syncEnabled else { return addedBySync && status == .enabled ? .unregister : .none }
        guard published, !settled else { return .none }
        switch status {
        case .notRegistered: return .register
        case .enabled, .requiresApproval: return .remember
        case .unknown: return .none
        }
    }
}

private struct SyncedWorkspace: Codable {
    let workspace: RecentWorkspace
    let token: String
}

/// Widget enrollment belongs to one connected row and one selection of that workspace.
struct WorkspaceWidgetsNotice {
    struct Scope: Equatable {
        let origin: String
        let revision: Int
    }

    let active: Scope
    let pending: Scope?
    let backendUnsupported: Bool

    func forRow(_ row: WorkspaceDirectoryEntry) -> WorkspaceWidgetRowNotice? {
        guard row.state == .connected, row.id == active.origin else { return nil }
        if backendUnsupported { return .update }
        if row.workspace.source == .iCloud, pending == active { return .retry }
        return nil
    }
}

/// When a listed workspace was removed on this device: an older sign-in from iCloud no longer counts here.
enum WorkspaceForgotten {
    static let key = "forgottenWorkspaces"

    static func dates(_ stored: Data) -> [String: Date] {
        (try? JSONDecoder().decode([String: Date].self, from: stored)) ?? [:]
    }

    static func dates(_ defaults: UserDefaults) -> [String: Date] { dates(defaults.data(forKey: key) ?? Data()) }
}

/// The workspace somebody signed out of or removed, until another one is opened: the list then says why it is there.
struct WorkspaceLeft: Codable, Equatable {
    enum Reason: String, Codable { case signedOut, removed }
    static let key = "workspaceLeft"

    let address: String
    let name: String
    let reason: Reason

    var note: String {
        switch reason {
        case .signedOut: "You signed out of \(name)."
        case .removed: "You removed \(name) from this list."
        }
    }

    /// Its host refused what this device signed in with: removed there, or the sign-in ran out.
    static func refused(_ name: String) -> String { "\(name) signed this device out. Open it again with a new sign-in link." }
}

/// What the iPhone and iPad app opens as it starts: the workspace a notification names, else the one used last. The list
/// only when there is no such one: nothing known yet, several and none used, or the last one left by the person.
enum WorkspaceStart {
    /// `known`: every address; `rows`: one for each machine, as the list shows them.
    static func opens(asked: String?, last: String, left: WorkspaceLeft?, known: [String], rows: [String]) -> String? {
        if let asked, known.contains(asked) { return asked }
        if known.contains(last) { return last }
        return left == nil && rows.count == 1 ? rows[0] : nil
    }
}

enum WorkspaceKeychain {
    private static let service = "team.heinzel.apple.workspace-sign-in.v1"

    private static func query(address: String? = nil) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrSynchronizable as String: true
        ]
        #if os(macOS)
        query[kSecUseDataProtectionKeychain as String] = true
        #endif
        if let address { query[kSecAttrAccount as String] = address }
        return query
    }

    /// Whether a sign-in for `address` is there; nil while the Keychain can't say, as before the first unlock.
    static func has(address: String) -> Bool? {
        switch SecItemCopyMatching(query(address: address) as CFDictionary, nil) {
        case errSecSuccess: true
        case errSecItemNotFound: false
        default: nil
        }
    }

    private static func entry(address: String) -> SyncedWorkspace? {
        var query = query(address: address)
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return nil }
        return try? JSONDecoder().decode(SyncedWorkspace.self, from: data)
    }

    // nil means Keychain could not answer. Only an authoritative empty result clears the directory.
    static func workspaces() -> [RecentWorkspace]? {
        var query = query()
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitAll
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return [] }
        guard status == errSecSuccess, let data = result as? [Data] else { return nil }
        let workspaces = data.compactMap { try? JSONDecoder().decode(SyncedWorkspace.self, from: $0).workspace }
        return workspaces.count == data.count ? workspaces : nil
    }

    static func signIn(address: String, newerThan forgotten: Date?) -> (link: String, workspace: RecentWorkspace)? {
        guard let entry = entry(address: address), entry.workspace.lastUsed > (forgotten ?? .distantPast),
              let url = URL(string: address),
              var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        components.fragment = "token=\(entry.token)"
        guard let value = components.url.flatMap({ Endpoint($0.absoluteString)?.url.absoluteString }) else { return nil }
        return (value, entry.workspace)
    }

    /// The token and publication time of the item this Mac wrote for `address`, if any.
    static func published(address: String) -> (token: String, publishedAt: Date)? {
        entry(address: address).map { ($0.token, $0.workspace.lastUsed) }
    }

    static func publish(workspace: RecentWorkspace, token: String) -> Bool {
        let query = query(address: workspace.address)
        if let previous = entry(address: workspace.address), previous.token == token { return true }
        guard let data = try? JSONEncoder().encode(SyncedWorkspace(workspace: workspace, token: token)) else { return false }
        // AfterFirstUnlock: a headless Mac that rebooted and was never unlocked at the screen still publishes.
        let update: [String: Any] = [kSecValueData as String: data,
                                     kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock]
        switch SecItemUpdate(query as CFDictionary, update as CFDictionary) {
        case errSecSuccess: return true
        case errSecItemNotFound:
            var item = query
            item[kSecValueData as String] = data
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
        default: return false
        }
    }

    @discardableResult
    static func remove(address: String) -> Bool {
        let result = SecItemDelete(query(address: address) as CFDictionary)
        return result == errSecSuccess || result == errSecItemNotFound
    }
}

/// One stable order for the directory: by display name, case- and locale-aware, then by address.
/// Reachability never reorders rows, so the list does not jump while probes arrive.
enum WorkspaceDirectoryOrder {
    static func sorted(_ rows: [RecentWorkspace]) -> [RecentWorkspace] {
        rows.sorted { lhs, rhs in
            switch lhs.name.localizedStandardCompare(rhs.name) {
            case .orderedAscending: true
            case .orderedDescending: false
            case .orderedSame: lhs.address < rhs.address
            }
        }
    }
}

/// Which listed addresses are this Mac, so that the list shows each machine once. Never decided by name: two Macs may
/// share one.
struct ThisMacIdentity: Equatable {
    static let ownOriginKey = "ownWorkspaceOrigin"

    /// The origin this Mac published to iCloud; empty while sync is off.
    var publishedOrigin = ""
    /// The private address this Mac's own backend last reported, whether or not it is published.
    var ownOrigin = ""
    /// Listed origins whose probe reached an address of this Mac, such as its own link pasted while sharing was off.
    var reachedHere: Set<String> = []

    func contains(_ address: String) -> Bool {
        guard !address.isEmpty else { return false }
        return isOwn(address) || reachedHere.contains(address)
    }

    /// Whether this is an address this Mac says is its own. `reachedHere` is only what a probe saw: good enough to list
    /// a machine once, never to grant a page anything.
    func isOwn(_ address: String) -> Bool {
        !address.isEmpty && (address == publishedOrigin || address == ownOrigin)
    }

    /// The rows listed beside this Mac's own: every other machine, in directory order.
    func others(_ rows: [RecentWorkspace]) -> [RecentWorkspace] {
        WorkspaceDirectoryOrder.sorted(rows.filter { !contains($0.address) })
    }

    /// One probe's evidence. A reply without a remote address (a proxy, a failure) keeps the earlier answer.
    mutating func observe(_ origin: String, remoteAddress: String?, local: Set<String>) {
        guard let remoteAddress else { return }
        if local.contains(Self.normalized(remoteAddress)) {
            reachedHere.insert(origin)
        } else {
            reachedHere.remove(origin)
        }
    }

    static func normalized(_ address: String) -> String {
        String(address.prefix { $0 != "%" }).lowercased()
    }

    /// This Mac's interface addresses. Loopback and link-local are left out: a tunnel on loopback can lead anywhere.
    static func interfaceAddresses() -> Set<String> {
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return [] }
        defer { freeifaddrs(first) }
        var addresses: Set<String> = []
        for entry in sequence(first: first, next: { $0?.pointee.ifa_next }) {
            guard let interface = entry?.pointee, let address = interface.ifa_addr,
                  interface.ifa_flags & UInt32(IFF_LOOPBACK) == 0,
                  [AF_INET, AF_INET6].contains(Int32(address.pointee.sa_family)) else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            guard getnameinfo(address, socklen_t(address.pointee.sa_len), &host, socklen_t(host.count),
                              nil, 0, NI_NUMERICHOST) == 0 else { continue }
            let value = normalized(String(decoding: host.prefix { $0 != 0 }.map(UInt8.init(bitPattern:)), as: UTF8.self))
            if !value.hasPrefix("fe80:") && !value.hasPrefix("169.254.") { addresses.insert(value) }
        }
        return addresses
    }
}

/// What a path update asks of the directory. The system reports the path again and again without a change, so only a
/// change probes again, and only a lost network drops what was seen: rows keep their words while probes are in flight.
struct WorkspaceNetworkPath {
    private var seen: (available: Bool?, interfaces: [String])?

    mutating func observe(available: Bool?, interfaces: [String]) -> (probeAgain: Bool, forgetResults: Bool) {
        let previous = seen
        seen = (available, interfaces)
        guard let previous else { return (true, available == false) }
        let changed = previous.available != available || previous.interfaces != interfaces
        return (changed, previous.available != available && available == false)
    }
}

/// One listed row as drawn, identified by its address, so a refresh updates it in place.
struct WorkspaceDirectoryEntry: Identifiable, Equatable {
    let workspace: RecentWorkspace
    let state: WorkspaceRowState
    let version: String?
    /// Set for a recorded version, nil for a live read.
    let versionNote: String?
    let address: String?
    /// The update channel and the installed release, from the same read as `version`.
    var channel: String? = nil
    var installed: String? = nil
    var id: String { workspace.address }

    static func == (a: Self, b: Self) -> Bool {
        a.id == b.id && a.workspace.name == b.workspace.name && a.state == b.state && a.version == b.version
            && a.versionNote == b.versionNote && a.address == b.address && a.channel == b.channel
            && a.installed == b.installed
    }

    /// The words beside the name, exactly as the row draws them.
    var versionText: String {
        WorkspaceReleaseText.label(version: version, channel: channel, installed: installed, note: versionNote)
    }

    /// `session` answers for the workspace you are in or connecting to; every other row follows the live probes.
    /// Rows of one machine are merged first (WorkspaceDirectoryMerge); the shown row carries the newest recorded
    /// sighting of any of them.
    static func list(_ rows: [RecentWorkspace], ledger: WorkspaceReachabilityLedger, network: Bool?,
                     recorded: [String: WorkspaceVersionObservation], taken: String? = nil, now: Date,
                     deviceOnTailnet: Bool? = nil, pinned: Set<String> = [],
                     needsSignIn: (RecentWorkspace, URL) -> Bool,
                     session: (URL) -> WorkspaceRowState?) -> [Self] {
        let probes = ledger.freshResults(now: now)
        let merged = WorkspaceDirectoryMerge.merge(rows, ledger: ledger, now: now, recorded: recorded, pinned: pinned)
        let rows = merged.rows
        let addresses = RecentWorkspace.disambiguatingAddresses(for: rows, probes: probes, taken: taken)
        return rows.compactMap { item in
            guard let origin = Endpoint(item.address)?.origin else { return nil }
            let live = ledger.liveRelease(origin, now: now)
            let seen = (merged.members[item.address] ?? [item.address]).compactMap { recorded[$0] }
                .max { $0.observedAt < $1.observedAt }
            let shown = live ?? seen?.release
            return Self(workspace: item,
                        state: session(origin) ?? WorkspaceRowStatus.state(
                            network: network, fresh: ledger.fresh(origin, now: now),
                            needsSignIn: needsSignIn(item, origin), host: origin.host(),
                            deviceOnTailnet: deviceOnTailnet),
                        version: shown?.version,
                        versionNote: live == nil ? seen.map { WorkspaceVersionLabel.note($0, now: now) } : nil,
                        address: addresses[item.address], channel: shown?.channel, installed: shown?.installed)
        }
    }
}

/// Live reachability per workspace. A result counts only while it is younger than `freshness`; an iCloud record,
/// a saved workspace or an old success never reads as Online.
struct WorkspaceReachabilityLedger {
    static let freshness: TimeInterval = 30
    static let interval: TimeInterval = 15
    /// How long a result stays shown while the probe that replaces it is still in flight.
    static let heldWhileProbing: TimeInterval = 60

    struct Entry {
        let probe: WorkspaceHostProbe
        let at: Date
    }

    private(set) var entries: [URL: Entry] = [:]
    private(set) var probing: Set<URL> = []
    private(set) var liveVersions: [URL: (release: WorkspacePublicVersion, at: Date)] = [:]

    mutating func begin(_ origins: [URL]) { probing.formUnion(origins) }

    mutating func record(_ probe: WorkspaceHostProbe, for origin: URL, at now: Date) {
        probing.remove(origin)
        entries[origin] = Entry(probe: probe, at: now)
        if probe.reachability != .online || probe.issue != nil { liveVersions.removeValue(forKey: origin) }
    }

    mutating func recordVersion(_ version: String, for origin: URL, at now: Date) {
        recordVersion(WorkspacePublicVersion(version: version), for: origin, at: now)
    }

    mutating func recordVersion(_ release: WorkspacePublicVersion, for origin: URL, at now: Date) {
        liveVersions[origin] = (release, now)
    }

    mutating func forget(_ origin: URL) {
        entries.removeValue(forKey: origin)
        probing.remove(origin)
        liveVersions.removeValue(forKey: origin)
    }

    mutating func reset() {
        entries.removeAll()
        probing.removeAll()
    }

    func fresh(_ origin: URL, now: Date) -> WorkspaceHostProbe? {
        guard let entry = entries[origin], entry.at <= now.addingTimeInterval(1),
              now.timeIntervalSince(entry.at) <= (probing.contains(origin) ? Self.heldWhileProbing : Self.freshness)
        else { return nil }
        return entry.probe
    }

    func freshResults(now: Date) -> [URL: WorkspaceHostProbe] {
        entries.keys.reduce(into: [:]) { results, origin in results[origin] = fresh(origin, now: now) }
    }

    func isReachable(_ origin: URL, now: Date) -> Bool {
        guard let probe = fresh(origin, now: now) else { return false }
        return probe.reachability == .online && probe.issue == nil
    }

    /// A version read live from the backend while it is reachable; `nil` means only a recorded one may be shown.
    func liveVersion(_ origin: URL, now: Date) -> String? { liveRelease(origin, now: now)?.version }

    /// The whole live answer: version, installed release and channel.
    func liveRelease(_ origin: URL, now: Date) -> WorkspacePublicVersion? {
        guard isReachable(origin, now: now), let live = liveVersions[origin],
              live.at <= now, now < live.at + Self.versionLifetime else { return nil }
        return live.release
    }

    /// How often a listed, reachable workspace is asked for its version while the list stays visible.
    static let versionInterval: TimeInterval = 30
    /// Allow for a 10 s server cache and a 5 s request within a minute of freshness.
    static let versionLifetime: TimeInterval = 45

    /// A slow pass over other hosts must not extend an old version's lifetime on screen.
    func nextVersionExpiry(after now: Date) -> Date? {
        liveVersions.values.map { $0.at + Self.versionLifetime }.filter { $0 > now }.min()
    }

    /// `force` is set when the list appears or is pulled to refresh: every reachable row reads its version again.
    func needsVersionRead(_ origin: URL, now: Date, force: Bool = false) -> Bool {
        guard !force, let live = liveVersions[origin] else { return true }
        return now < live.at || now.timeIntervalSince(live.at) >= Self.versionInterval
    }

    /// One pass over the listed workspaces: probe each and, in the same task, read the release of every one that
    /// answers online and is in `needsRead`, so the read follows its own probe and never waits for the slowest host.
    ///
    /// Reading only after the whole pass let a slow or asleep Mac (5 s per timeout, three at a time) age a fast
    /// Mac's 30-second probe out before its read; that Mac stayed Online with only an hour-old "last seen" version.
    @MainActor
    static func checkAll(_ origins: [URL], width: Int = 3, now: @escaping () -> Date = Date.init,
                         needsRead: Set<URL>,
                         prober: @escaping @Sendable (URL) async -> WorkspaceHostProbe,
                         reader: @escaping @Sendable (URL) async -> WorkspacePublicVersion?,
                         isCurrent: () -> Bool,
                         record: (URL, WorkspaceHostProbe, WorkspacePublicVersion?, Date) -> Void) async {
        await probeAll(origins, width: width, now: now, prober: { origin -> (WorkspaceHostProbe, WorkspacePublicVersion?) in
            let probe = await prober(origin)
            guard probe.reachability == .online, probe.issue == nil, needsRead.contains(origin) else { return (probe, nil) }
            return (probe, await reader(origin))
        }, isCurrent: isCurrent) { origin, answer, at in record(origin, answer.0, answer.1, at) }
    }

    /// Probe every listed workspace, at most `width` at a time, through `prober`.
    @MainActor
    static func probeAll<Answer: Sendable>(_ origins: [URL], width: Int = 3, now: @escaping () -> Date = Date.init,
                                           prober: @escaping @Sendable (URL) async -> Answer,
                                           isCurrent: () -> Bool,
                                           record: (URL, Answer, Date) -> Void) async {
        var pending = origins.makeIterator()
        await withTaskGroup(of: (URL, Answer).self) { group in
            func enqueue(_ origin: URL) {
                group.addTask { (origin, await prober(origin)) }
            }
            for _ in 0..<max(1, width) { if let origin = pending.next() { enqueue(origin) } }
            for await (origin, result) in group {
                guard !Task.isCancelled, isCurrent() else { group.cancelAll(); return }
                record(origin, result, now())
                if let origin = pending.next() { enqueue(origin) }
            }
        }
    }
}

/// The state of a directory row: the session of the workspace you are in, or live reachability and the one problem
/// to act on. A host that answered never reads as "Not reachable".
enum WorkspaceRowStatus {
    /// `host` and `deviceOnTailnet` turn a failed probe into its reason: this device off Tailscale, the host asleep,
    /// Heinzel not running there; without them it stays "Not reachable".
    static func state(network: Bool?, fresh: WorkspaceHostProbe?, needsSignIn: Bool,
                      host: String? = nil, deviceOnTailnet: Bool? = nil) -> WorkspaceRowState {
        if network == false { return .noNetwork }
        guard let fresh else { return .checking }
        if fresh.reachability == .online && fresh.issue == nil { return needsSignIn ? .onlineSignIn : .online }
        let state = fresh.issue.map(problem) ?? .notReachable
        guard state == .notReachable || (state == .serviceUnavailable && fresh.failure == .badGateway) else { return state }
        return WorkspaceUnreachableReason.classify(host: host, failure: fresh.failure,
                                                   deviceOnTailnet: deviceOnTailnet).rowState
    }

    static func text(network: Bool?, fresh: WorkspaceHostProbe?, needsSignIn: Bool) -> String {
        state(network: network, fresh: fresh, needsSignIn: needsSignIn).text
    }

    static func problem(_ issue: WorkspaceProblem) -> WorkspaceRowState {
        switch issue {
        case .offline: .noNetwork
        case .unavailable, .slow, .interrupted: .notReachable
        case .serviceUnavailable: .serviceUnavailable
        case .signIn: .onlineSignIn
        case .denied: .accessDenied
        case .wrongAddress: .checkAddress
        case .insecure: .certificateProblem
        }
    }

    /// The selected workspace. A blocked session (sign-in, access denied, wrong address, certificate) is shown like
    /// any other row: no checkmark, no tint, no disconnect.
    static func selected(recovery: WorkspaceRemoteRecovery?, loadFailure: WorkspaceProblem?, confirmed: Bool,
                         network: Bool?) -> WorkspaceRowState {
        if let blocked = recovery?.issue ?? loadFailure, blocked.blocksSession { return problem(blocked) }
        if let recovery {
            if recovery.paused { return .paused }
            return network == false ? .waitingForNetwork : .reconnecting
        }
        if confirmed { return .connected }
        if loadFailure?.canReconnectAutomatically == true { return network == false ? .waitingForNetwork : .reconnecting }
        return .connecting
    }
}

/// Removing a workspace from the directory. An iCloud entry leaves every device: its synchronizable Keychain item is
/// deleted, and its device token is revoked when the host can be reached. A failed delete keeps the row.
enum WorkspaceRemoval {
    enum Outcome: Equatable {
        case removed(revoke: String?)
        case keychainFailed
    }

    static func message(name: String, iCloud: Bool) -> String {
        iCloud ? "Remove " + name + " from all your devices? It comes back if that Mac is still sharing its sign-in."
            : "Remove " + name + " from this device?"
    }

    static let keychainFailure = "Couldn’t remove the workspace from iCloud Keychain. It stays in the list; try again."

    /// The device token is always revoked, fire and forget: an unreachable host simply does not answer.
    static func removeSynced(address: String, token: (String) -> String?, delete: (String) -> Bool) -> Outcome {
        let issued = token(address)
        guard delete(address) else { return .keychainFailed }
        return .removed(revoke: issued?.hasPrefix("hzd_") == true ? issued : nil)
    }

    /// A Mac that shares its own sign-in would only rotate the token and the row would return: there the iCloud
    /// sync switch is the way, not Remove.
    static func removable(address: String, publishedOrigin: String?, syncOn: Bool) -> Bool {
        !(syncOn && publishedOrigin == address)
    }
}

/// The pause button of the workspace you are in. Resuming a recovery whose workspace was never confirmed (its first
/// load failed) has no verified page to watch, so it loads the workspace again instead.
enum WorkspaceRecoveryToggle {
    enum Step: Equatable { case none, startPaused, pause, resume, reload }

    static func step(recovery: WorkspaceRemoteRecovery?, loadFailure: WorkspaceProblem?, confirmed: Bool) -> Step {
        guard let recovery else { return loadFailure?.canReconnectAutomatically == true ? .startPaused : .none }
        guard recovery.issue.canReconnectAutomatically else { return .none }
        if !recovery.paused { return .pause }
        return confirmed ? .resume : .reload
    }
}

/// The open workspace cannot be reached: what becomes of its page.
enum WorkspaceLoss {
    /// Out of reach, the page stays with its last data and with whatever is being written in it. Only a host that
    /// refuses this device, or is another one, takes its page away.
    static func keepsPage(_ recovery: WorkspaceRemoteRecovery?) -> Bool {
        recovery.map { !$0.issue.blocksSession && $0.issue != .interrupted } ?? false
    }

    /// Whether the list takes the page's place now: once, when the host first says no.
    static func showsList(_ lost: WorkspaceRemoteRecovery, after before: WorkspaceRemoteRecovery?) -> Bool {
        !keepsPage(lost) && (before == nil || keepsPage(before))
    }

    /// The line under a page that was kept: how old it is, and whether it comes back by itself.
    static func notice(_ recovery: WorkspaceRemoteRecovery?, lastAnswer: Date?, now: Date,
                       clock: (Date, Bool) -> String = { at, today in
                           at.formatted(date: today ? .omitted : .abbreviated, time: .shortened)
                       }) -> String? {
        guard let recovery, keepsPage(recovery) else { return nil }
        let age = lastAnswer.map { " · as of " + clock($0, Calendar.current.isDate($0, inSameDayAs: now)) } ?? ""
        return "Offline" + age + (recovery.paused ? " · paused" : " · reconnecting…")
    }

    enum Return: Equatable { case ask, reload }

    /// The host answers again, or the person wants to try. The kept page is asked; it is loaded again only when it is
    /// dead (`unsentText` nil), or when asking did not help for a while and nothing written would be lost.
    static func comeBack(asked: Bool, unsentText: Bool?) -> Return {
        guard let unsentText else { return .reload }
        return asked && !unsentText ? .reload : .ask
    }
}

/// The version beside a workspace name. Only a live read is shown plainly; a recorded one says when it was seen.
enum WorkspaceVersionLabel {
    static func text(live: String?, recorded: WorkspaceVersionObservation?) -> String {
        text(live: live, recorded: recorded, now: .now)
    }

    static func text(live: String?, recorded: WorkspaceVersionObservation?, now: Date) -> String {
        if let live { return "v" + live }
        guard let recorded else { return "Version unknown" }
        return WorkspaceReleaseText.label(version: recorded.version, channel: recorded.installedChannel,
                                          installed: recorded.installedVersion, note: note(recorded, now: now))
    }

    /// The suffix of a recorded version, shown after it: how long ago this device last saw that version.
    static func note(_ recorded: WorkspaceVersionObservation) -> String { note(recorded, now: .now) }

    static func note(_ recorded: WorkspaceVersionObservation, now: Date) -> String {
        "last seen " + ago(recorded.observedAt, now: now)
    }

    static func accessibility(live: String?, recorded: WorkspaceVersionObservation?, now: Date = .now) -> String {
        if let live { return "Server version " + live }
        guard let recorded else { return "Server version unknown" }
        return "Server version " + recorded.version + ", " + note(recorded, now: now)
    }

    /// "3 days ago", "2 hours ago"; a moment in the future (a changed clock) reads as "just now".
    private static func ago(_ date: Date, now: Date) -> String {
        guard now.timeIntervalSince(date) >= 60 else { return "just now" }
        let formatter = RelativeDateTimeFormatter()
        formatter.unitsStyle = .full
        formatter.dateTimeStyle = .numeric
        return formatter.localizedString(for: date, relativeTo: now)
    }
}

/// When the live probe sees the recovering workspace reachable again, start it over once: drop the stale recovery,
/// reload the page, and let the monitor confirm it. A reachable host that still fails is retried at most every minute.
struct WorkspaceRecoveryRestart {
    static let retryAfter: TimeInterval = 60
    private var wasReachable: Bool?
    private var lastRestart: Date?

    mutating func observe(reachable: Bool, recovering: Bool, now: Date) -> Bool {
        defer { wasReachable = reachable }
        guard recovering, reachable else { return false }
        if wasReachable != true || lastRestart.map({ now.timeIntervalSince($0) >= Self.retryAfter }) ?? true {
            lastRestart = now
            return true
        }
        return false
    }

    mutating func reset() {
        wasReachable = nil
        lastRestart = nil
    }
}

/// Which WebKit data records belong to a removed workspace. WebKit groups data by registrable domain, so a record
/// shared with another known workspace (two Macs on one tailnet) is kept rather than signing that one out.
enum WorkspaceSiteData {
    static func recordsToRemove(host: String, keeping others: [String], records: [String]) -> Set<String> {
        func covers(_ name: String, _ host: String) -> Bool {
            let name = name.lowercased(), host = host.lowercased()
            return host == name || host.hasSuffix("." + name)
        }
        let kept = others.filter { $0.lowercased() != host.lowercased() }
        return Set(records.filter { name in covers(name, host) && !kept.contains { covers(name, $0) } })
    }
}

/// One origin's own web storage. Shared WebKit records stay when a sibling workspace is listed, so the removed
/// workspace's tokens are cleared from inside an empty page of its exact origin; nothing is requested from it.
@MainActor enum WorkspaceOriginStorage {
    static func clear(_ origin: URL, in store: WKWebsiteDataStore = .default()) async {
        let view = await page(origin, in: store)
        // The tokens go first; caches, workers and databases are best effort where WebKit offers them.
        _ = try? await view.callAsyncJavaScript("""
            localStorage.clear(); sessionStorage.clear();
            try { for (const key of await caches.keys()) await caches.delete(key); } catch {}
            try { for (const worker of await navigator.serviceWorker.getRegistrations()) await worker.unregister(); } catch {}
            try { for (const db of await indexedDB.databases()) indexedDB.deleteDatabase(db.name); } catch {}
            """, contentWorld: .defaultClient)
    }

    /// An empty local document at `origin`, ready for scripts.
    static func page(_ origin: URL, in store: WKWebsiteDataStore) async -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = store
        let view = WKWebView(frame: .zero, configuration: configuration)
        let loading = Loading(origin: origin)
        view.navigationDelegate = loading
        await withCheckedContinuation { done in
            loading.done = done
            view.loadSimulatedRequest(URLRequest(url: origin), responseHTML: "<!doctype html>")
        }
        return view
    }

    /// The page holds this workspace's storage, so it never goes anywhere else.
    static func allows(_ url: URL?, within origin: URL) -> Bool {
        guard let url else { return false }
        return url.scheme?.lowercased() == origin.scheme?.lowercased()
            && url.host?.lowercased() == origin.host?.lowercased() && url.port == origin.port
    }

    private final class Loading: NSObject, WKNavigationDelegate {
        private let origin: URL
        var done: CheckedContinuation<Void, Never>?

        init(origin: URL) { self.origin = origin }

        func webView(_ webView: WKWebView,
                     decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
            WorkspaceOriginStorage.allows(navigationAction.request.url, within: origin) ? .allow : .cancel
        }

        private func finish() {
            done?.resume()
            done = nil
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { finish() }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { finish() }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                     withError error: Error) { finish() }
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { finish() }
    }
}

/// One workspace of the machine gallery. The page gets `page`: an id, a name and two flags, never an address or a token.
struct MachineWorkspace: Equatable {
    let id: String
    let name: String
    let local: Bool
    let current: Bool
    let origin: URL
    /// This Mac's own launch sign-in, which needs no stored token.
    var session: Endpoint?

    var page: [String: Any] { ["id": id, "name": name, "local": local, "current": current] }
}

/// The footer pane and Today card of the computer's readings, over every workspace this app knows: the directory of
/// iCloud and added workspaces, read with the sign-in this app already holds for each.
enum MachineGallery {
    static let item = "resource:machine"
    static let limit = 65_536

    /// This Mac first, then the others by name. Only the owner's own pages may list them: this Mac's workspace, or one
    /// that signed in through iCloud. A workspace added by a link may be someone else's, so its page gets nothing.
    static func workspaces(shown: Endpoint, recent: [RecentWorkspace], thisMac: ThisMacIdentity, thisMacName: String?,
                           localSession: Endpoint?) -> [MachineWorkspace] {
        let address = shown.origin.absoluteString
        let onThisMac = shown.origin.scheme == "http" || thisMac.isOwn(address)
        guard onThisMac || recent.contains(where: { $0.address == address && $0.source == .iCloud }) else { return [] }
        var rows: [MachineWorkspace] = []
        let published = recent.first { thisMac.isOwn($0.address) }.flatMap { Endpoint($0.address) }
        if let own = localSession ?? published, let name = thisMacName {
            rows.append(MachineWorkspace(id: "this-mac", name: name, local: true, current: onThisMac,
                                         origin: own.origin, session: localSession))
        }
        for row in thisMac.others(recent) {
            guard let target = Endpoint(row.address), target.origin != localSession?.origin else { continue }
            rows.append(MachineWorkspace(id: "w" + String(row.address.hashValue.magnitude, radix: 36), name: row.name,
                                         local: false, current: row.address == address, origin: target.origin))
        }
        return rows
    }

    /// The listed workspace at `address`, to go there; nil when it is the one shown or not among those a page may use.
    static func other(_ address: String, among rows: [MachineWorkspace], thisMac: ThisMacIdentity) -> MachineWorkspace? {
        rows.first { !$0.current && ($0.origin.absoluteString == address || ($0.local && thisMac.isOwn(address))) }
    }

    /// The sign-in this app holds for a workspace: this Mac's launch sign-in, the iCloud item, else the device token
    /// its own page stored when the person signed in.
    @MainActor static func signIn(_ workspace: MachineWorkspace, store: WKWebsiteDataStore = .default(),
                                  synced: (String) -> String? = { WorkspaceKeychain.published(address: $0)?.token })
        async -> Endpoint? {
        if let session = workspace.session { return session }
        var token = synced(workspace.origin.absoluteString)
        if token == nil {
            let view = await WorkspaceOriginStorage.page(workspace.origin, in: store)
            token = (try? await view.callAsyncJavaScript("return localStorage.getItem('hz.device')",
                                                         contentWorld: .defaultClient)) as? String
        }
        return token.flatMap { Endpoint(workspace.origin.absoluteString + "/#token=" + $0) }
    }

    /// The workspace's own answer, or the plain reason there is none. `kind` is `status` or `widgets`.
    static func read(_ endpoint: Endpoint?, kind: String) async -> [String: Any] {
        guard let endpoint else { return ["state": "signin"] }
        guard let (data, status) = try? await endpoint.readContribution(kind, item: item, limit: limit) else {
            return ["state": "unreachable"]
        }
        if status == 401 || status == 403 { return ["state": "signin"] }
        if (500...599).contains(status) { return ["state": "unreachable"] }
        let field = kind == "status" ? "item" : "widget"
        guard status == 200,
              let entries = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]],
              let entry = entries.first(where: { $0["id"] as? String == item }),
              let value = entry[field] as? [String: Any] else { return ["state": "unsupported"] }
        return ["state": "ok", "entry": [field: drawn(value, kind: kind)]]
    }

    /// Only what the page draws: another workspace's effects, actions, links and anything else stay here.
    static func drawn(_ value: [String: Any], kind: String) -> [String: Any] {
        func pick(_ object: Any?, _ names: [String]) -> [String: Any] {
            (object as? [String: Any] ?? [:]).filter { names.contains($0.key) && $0.value is String }
        }
        func list(_ object: Any?, _ names: [String], most: Int) -> [[String: Any]] {
            (object as? [Any] ?? []).prefix(most).map { pick($0, names) }
        }
        if kind == "status" { return ["detail": list(value["detail"], ["text", "tone"], most: 12)] }
        var card = pick(value, ["kind", "label", "value", "caption", "detail", "tone"])
        card["rows"] = list(value["rows"], ["label", "value", "detail", "tone"], most: 6)
        return card
    }
}

/// Whether this device itself is on a Tailscale network, from its own interface addresses: Tailscale gives every
/// device an address in fd7a:115c:a1e0::/48 and one in 100.64.0.0/10 on a tunnel interface. A carrier's 100.64/10
/// address on a cellular interface does not count.
enum WorkspaceTailnet {
    static func isTailnetHost(_ host: String?) -> Bool { WorkspaceUnreachableReason.isTailnetHost(host) }

    static func deviceConnected(_ interfaces: [(name: String, address: String)]) -> Bool {
        let addresses = interfaces.map { ($0.name, ThisMacIdentity.normalized($0.address)) }
        if addresses.contains(where: { $0.1.hasPrefix("fd7a:115c:a1e0:") }) { return true }
        // Without Tailscale's IPv6 address (on by default), a tunnel's 100.64/10 address counts, except 100.96/12,
        // which other VPNs (Cloudflare WARP) use: an IPv4-only tailnet address there reads as off, never the reverse.
        return addresses.contains { name, address in
            guard name.hasPrefix("utun"), let bytes = IPv4Address(address)?.rawValue, bytes.count == 4 else { return false }
            return bytes[0] == 100 && (bytes[1] & 0xC0) == 64 && (bytes[1] & 0xF0) != 96
        }
    }

    /// This device's interfaces with their numeric addresses, loopback left out.
    static func interfaces() -> [(name: String, address: String)] {
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return [] }
        defer { freeifaddrs(first) }
        var result: [(name: String, address: String)] = []
        for entry in sequence(first: first, next: { $0?.pointee.ifa_next }) {
            guard let interface = entry?.pointee, let address = interface.ifa_addr,
                  interface.ifa_flags & UInt32(IFF_LOOPBACK) == 0,
                  [AF_INET, AF_INET6].contains(Int32(address.pointee.sa_family)) else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            guard getnameinfo(address, socklen_t(address.pointee.sa_len), &host, socklen_t(host.count),
                              nil, 0, NI_NUMERICHOST) == 0 else { continue }
            result.append((String(cString: interface.ifa_name),
                           String(decoding: host.prefix { $0 != 0 }.map(UInt8.init(bitPattern:)), as: UTF8.self)))
        }
        return result
    }

    static func deviceConnected() -> Bool { deviceConnected(interfaces()) }

    /// "iPad", "iPhone" or "Mac": the word for this device in advice.
    @MainActor static var deviceWord: String {
        #if os(iOS)
        ProcessInfo.processInfo.isiOSAppOnMac ? "Mac"
            : (UIDevice.current.userInterfaceIdiom == .pad ? "iPad" : "iPhone")
        #else
        "Mac"
        #endif
    }
}

extension WorkspaceUnreachableReason {
    var rowState: WorkspaceRowState {
        switch self {
        case .deviceOffTailnet: .tailscaleOff
        case .hostNotOnTailnet: .notOnTailnet
        case .hostAsleep: .asleep
        case .heinzelNotRunning: .heinzelNotRunning
        case .unknown: .notReachable
        }
    }
}

/// One row per machine. The directory joins the iCloud items each Mac publishes and the addresses this device opened
/// or was given (its history and its last opened workspace), keyed by address. An older address of a Mac (another
/// port, another tailnet name) stays behind in that history as a second row without the iCloud mark. No record
/// carries a machine identity, so rows are one machine when they share a host name, or a name once case,
/// apostrophes, spaces and punctuation are ignored. A group stays apart when that could hide a live workspace: two
/// iCloud items (each Mac publishes one, and two Macs may share a name) or two rows that both answer (one host may
/// serve two workspaces). A reachable row wins, then an iCloud one, then the newest sighting.
enum WorkspaceDirectoryMerge {
    struct Result {
        var rows: [RecentWorkspace]
        /// For each shown row, the addresses it stands for, itself first.
        var members: [String: [String]]
    }

    static func nameKey(_ name: String) -> String {
        String(String.UnicodeScalarView(
            name.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
                .unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) }))
    }

    static func hostKey(_ row: RecentWorkspace) -> String {
        URL(string: row.address)?.host()?.lowercased() ?? row.address
    }

    /// The tailnet of a MagicDNS host ("tail0.ts.net" of "air.tail0.ts.net"); nil for any other host.
    static func tailnet(_ row: RecentWorkspace) -> String? {
        let host = hostKey(row)
        guard WorkspaceTailnet.isTailnetHost(host), let dot = host.firstIndex(of: ".") else { return nil }
        return String(host[host.index(after: dot)...])
    }

    /// Whether two rows name one machine. The host is the identity; a matching name counts only between two hosts of
    /// one tailnet, where MagicDNS gives each device its own host name, so a name can only repeat for one Mac's old
    /// and new address. Two Macs called "Mac mini" in different places stay two.
    static func sameMachine(_ a: RecentWorkspace, _ b: RecentWorkspace) -> Bool {
        if hostKey(a) == hostKey(b) { return true }
        guard let tailnet = tailnet(a), tailnet == self.tailnet(b) else { return false }
        return nameKey(a.name) == nameKey(b.name)
    }

    /// The rows of the directory as the list draws them: probes decide which rows answer, and the workspace you are in
    /// or connecting to (`pinned`) always keeps its own row.
    static func merge(_ rows: [RecentWorkspace], ledger: WorkspaceReachabilityLedger, now: Date,
                      recorded: [String: WorkspaceVersionObservation], pinned: Set<String> = []) -> Result {
        let reachable = Set(rows.filter { Endpoint($0.address).map { ledger.isReachable($0.origin, now: now) } ?? false }
            .map(\.address))
        return merge(rows, reachable: reachable, seen: recorded.mapValues(\.observedAt), pinned: pinned)
    }

    /// What removing the shown row `address` removes: every address it stands for, iCloud ones included, so no
    /// hidden twin comes back; a row that stands alone removes only itself.
    static func removal(of address: String, in result: Result) -> [String] {
        result.members[address] ?? [address]
    }

    /// `reachable`: rows whose fresh probe answered. `seen`: when this device last saw each row's version.
    /// `pinned`: rows never merged into another.
    static func merge(_ rows: [RecentWorkspace], reachable: Set<String>, seen: [String: Date] = [:],
                      pinned: Set<String> = []) -> Result {
        var parent = Array(rows.indices)
        func root(_ i: Int) -> Int {
            var i = i
            while parent[i] != i { parent[i] = parent[parent[i]]; i = parent[i] }
            return i
        }
        for i in rows.indices {
            for j in rows.indices where j > i && !pinned.contains(rows[i].address) && !pinned.contains(rows[j].address)
                && sameMachine(rows[i], rows[j]) {
                let (a, b) = (root(i), root(j))
                if a != b { parent[b] = a }
            }
        }
        var groups: [[RecentWorkspace]] = []
        for group in Dictionary(grouping: rows.indices, by: root).values.map({ $0.map { rows[$0] } }) {
            let ambiguous = group.filter { $0.source == .iCloud }.count > 1
                || group.filter { reachable.contains($0.address) }.count > 1
            groups += ambiguous ? group.map { [$0] } : [group]
        }

        func rank(_ row: RecentWorkspace) -> (Int, Int, Date, Date) {
            (reachable.contains(row.address) ? 1 : 0, row.source == .iCloud ? 1 : 0,
             seen[row.address] ?? .distantPast, row.lastUsed)
        }
        var shown: [RecentWorkspace] = []
        var members: [String: [String]] = [:]
        for group in groups {
            let ordered = group.sorted { a, b in
                let (ra, rb) = (rank(a), rank(b))
                return ra != rb ? ra > rb : a.address < b.address
            }
            shown.append(ordered[0])
            members[ordered[0].address] = ordered.map(\.address)
        }
        let order = Dictionary(uniqueKeysWithValues: rows.enumerated().map { ($1.address, $0) })
        shown.sort { (order[$0.address] ?? 0) < (order[$1.address] ?? 0) }
        return Result(rows: shown, members: members)
    }
}

/// The card above the list while this device has no tailnet route: one cause, one next step. Rows then wait for
/// Tailscale instead of each saying "Not reachable"; per-host reasons appear once Tailscale is up.
enum WorkspaceTailnetCard {
    /// The Tailscale app in the App Store; it shows Open when the app is installed.
    static let appStore = URL(string: "https://apps.apple.com/app/id1470499037")!

    static func shows(_ states: [WorkspaceRowState]) -> Bool { states.contains(.tailscaleOff) }

    static func title(device: String) -> String { "This " + device + " is not connected to Tailscale" }

    static let detail = "Your workspaces are on your private Tailscale network. Open or install Tailscale and sign in "
        + "with the same account as your Macs. Heinzel will try again."
}
