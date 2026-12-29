import CryptoKit
import Foundation
import Synchronization
import WebKit
#if os(macOS)
import CFNetwork
#elseif canImport(UIKit)
import UIKit
#endif

/// The release version this app shows and reports. Apple's CFBundleShortVersionString takes only X.Y.Z, so a release
/// candidate X.Y.ZrcN is archived as X.Y.Z with a higher build number and carries its full version in the Info.plist key
/// `HeinzelReleaseVersion` (`HEINZEL_RELEASE_VERSION` at archive time). Without it (a local build): the marketing version.
enum ReleaseVersion {
    static let key = "HeinzelReleaseVersion"

    static func shown(release: String?, marketing: String?) -> String? {
        // Unset ("" or the unexpanded "$(...)"), malformed, or of another X.Y.Z: the marketing version.
        guard let release, release.wholeMatch(of: /[0-9]+\.[0-9]+\.[0-9]+(rc[1-9][0-9]*|\.dev[0-9]+)?/) != nil else { return marketing }
        guard let marketing else { return release }
        return release == marketing || release.hasPrefix(marketing + "rc") || release.hasPrefix(marketing + ".dev") ? release : marketing
    }

    static func of(_ bundle: Bundle) -> String? {
        shown(release: bundle.object(forInfoDictionaryKey: key) as? String,
              marketing: bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String)
    }
}

enum ClientIdentity {
    private final class Backend: @unchecked Sendable {
        private let lock = NSLock()
        private var version: String?
        func get() -> String? { lock.lock(); defer { lock.unlock() }; return version }
        func set(_ value: String?) { lock.lock(); defer { lock.unlock() }; version = value }
    }
    private static let backend = Backend()

    /// The version of the hz this app started or attached to, read from its lifecycle; nil until it answered.
    static var backendVersion: String? {
        get { backend.get() }
        set { backend.set(newValue) }
    }

    /// Which native app sends the header: the Mac app keeps its original `flavor=native` text; the iOS app says
    /// `flavor=ios` and names iPhone or iPad, so the workspace lists it with its platform.
    enum Kind: Equatable { case mac, iPhone, iPad }

    static func header(appVersion: String?, backendVersion: String?, machine: String?, kind: Kind = .mac) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: ".-_+"))
        func field(_ value: String?) -> String {
            guard let value, !value.isEmpty else { return "unknown" }
            return String(String.UnicodeScalarView(value.unicodeScalars.prefix(64))).addingPercentEncoding(withAllowedCharacters: allowed) ?? "unknown"
        }
        let fields = "app=\(field(appVersion));backend=\(field(backendVersion));machine=\(field(machine))"
        switch kind {
        case .mac: return "flavor=native;" + fields
        case .iPhone: return "flavor=ios;" + fields + ";platform=iphone"
        case .iPad: return "flavor=ios;" + fields + ";platform=ipad"
        }
    }

    /// This app's header for its workspace requests, on every platform: one place, shared by all request paths.
    @MainActor static func current() -> String {
        let version = ReleaseVersion.of(.main)
        #if os(macOS)
        return header(appVersion: version, backendVersion: backendVersion, machine: ProcessInfo.processInfo.hostName)
        #elseif canImport(UIKit)
        let device = UIDevice.current
        return header(appVersion: version, backendVersion: backendVersion, machine: device.name,
                      kind: device.userInterfaceIdiom == .pad ? .iPad : .iPhone)
        #else
        return ""
        #endif
    }
}

struct Endpoint: Equatable {
    let url: URL
    let origin: URL
    let token: String?

    init?(_ input: String, loopback: Bool = false) {
        guard input.utf8.count <= 4096,
              let parts = URLComponents(string: input.trimmingCharacters(in: .whitespacesAndNewlines)),
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil,
              parts.percentEncodedPath.isEmpty || parts.percentEncodedPath == "/",
              parts.port.map({ (1...65535).contains($0) }) ?? true,
              let url = parts.url else { return nil }

        if loopback {
            guard parts.scheme == "http", host == "127.0.0.1", parts.port != nil else { return nil }
        } else {
            guard parts.scheme == "https" else { return nil }
        }

        if let fragment = parts.percentEncodedFragment {
            guard fragment.wholeMatch(of: /token=[A-Za-z0-9_-]{32,}/) != nil else { return nil }
            token = String(fragment.dropFirst(6))
        } else {
            guard !loopback else { return nil }
            token = nil
        }
        var origin = parts
        origin.fragment = nil
        if origin.scheme == "https", origin.port == 443 { origin.port = nil }
        origin.host = host
        origin.path = ""
        self.origin = origin.url!
        self.url = url
    }

    /// Where a page of this workspace begins: at its start, or in the chat of one of its Heinzels.
    func start(chat: String?) -> URL {
        guard let chat, chat.wholeMatch(of: /hz-[0-9A-HJKMNP-TV-Z]{26}/) != nil,
              var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url }
        parts.path = "/heinzel"
        parts.queryItems = [URLQueryItem(name: "chat", value: chat)]
        return parts.url ?? url
    }

    /// The service this app attached to on this Mac: only `loopback` admits http, and only for 127.0.0.1.
    var isThisMac: Bool { origin.scheme == "http" && origin.host == "127.0.0.1" }
    /// By what `WhereIAm` knows this workspace: this Mac's own hz stays the same one when its port changes.
    var placeName: String { isThisMac ? Self.thisMac : origin.absoluteString }
    static let thisMac = "this-mac"

    func displayAddress(observedIP: String? = nil) -> String {
        let host = observedIP ?? origin.host(percentEncoded: false) ?? origin.absoluteString
        let formatted = host.contains(":") && !host.hasPrefix("[") ? "[" + host + "]" : host
        return origin.port.map { formatted + ":" + String($0) } ?? formatted
    }

    /// Add and Sign In require a private URL. Address-only links retain their separate open flow.
    static func signInInputIssue(_ value: String, expectedOrigin: URL?) -> String? {
        let input = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !input.isEmpty else { return nil }
        guard let target = Endpoint(input) else { return "Invalid link. Paste the full private HTTPS sign-in URL from the host." }
        if let expectedOrigin, !target.owns(expectedOrigin) { return "This sign-in URL is for another workspace." }
        return target.token == nil ? "Ask the host for a private sign-in URL that includes access." : nil
    }

    /// Shared links identify a workspace. Authentication remains a separate in-app step.
    static func sharedWorkspace(_ url: URL) -> Endpoint? {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.user == nil, parts.password == nil, parts.port == nil else { return nil }
        let query: [URLQueryItem]?
        switch (parts.scheme, parts.host, parts.percentEncodedPath) {
        case ("heinzel", "connect", "") where parts.fragment == nil:
            query = parts.queryItems
        case ("https", "heinzel.team", "/open/") where parts.query == nil:
            guard let fragment = parts.percentEncodedFragment, !fragment.contains("?"),
                  let payload = URLComponents(string: "https://heinzel.team/?" + fragment) else { return nil }
            query = payload.queryItems
        default:
            return nil
        }
        guard let query, query.count == 1, query[0].name == "server",
              let value = query[0].value, let endpoint = Endpoint(value),
              endpoint.token == nil else { return nil }
        return endpoint
    }

    static var sharesHTTPSLinks: Bool {
        Bundle.main.object(forInfoDictionaryKey: "HeinzelHTTPSLinks") as? String == "YES"
    }

    var shareURL: URL? {
        guard origin.scheme == "https" else { return nil }
        var payload = URLComponents()
        payload.queryItems = [URLQueryItem(name: "server", value: origin.absoluteString)]
        var parts = URLComponents()
        if Self.sharesHTTPSLinks {
            parts.scheme = "https"
            parts.host = "heinzel.team"
            parts.path = "/open/"
            parts.percentEncodedFragment = payload.percentEncodedQuery
        } else {
            parts.scheme = "heinzel"
            parts.host = "connect"
            parts.percentEncodedQuery = payload.percentEncodedQuery
        }
        return parts.url
    }

    func owns(_ url: URL) -> Bool {
        guard url.user == nil, url.password == nil,
              url.scheme == origin.scheme,
              url.host?.lowercased() == origin.host?.lowercased() else { return false }
        let defaultPort = origin.scheme == "https" ? 443 : 80
        return (url.port ?? defaultPort) == (origin.port ?? defaultPort)
    }

    func permitsNavigation(to url: URL, inMainFrame: Bool) -> Bool {
        if owns(url) { return true }
        guard !inMainFrame else { return false }
        if url.absoluteString == "about:blank" { return true }
        // The host CSP still decides when a soundscape may use either YouTube player origin.
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.scheme == "https", parts.user == nil, parts.password == nil, parts.fragment == nil,
              parts.port == nil || parts.port == 443,
              let host = parts.host?.lowercased(), host == "www.youtube-nocookie.com" || host == "www.youtube.com"
        else { return false }
        return parts.percentEncodedPath.wholeMatch(of: /\/embed\/[A-Za-z0-9_-]{11}/) != nil
    }

    /// What the workspace's own page may ask a person for: the microphone, or the camera for a photo in a chat. Never both
    /// at once, and nothing for a page inside it.
    func permitsCapture(_ type: WKMediaCaptureType, by url: URL?, inMainFrame: Bool) -> Bool {
        inMainFrame && url.map(owns) == true && (type == .microphone || type == .camera)
    }

    /// The `camera` member of the page's `heinzelDesktop` bridge. Only an app that says to the system what it uses the
    /// camera for has it: without that sentence, taking a photo ends the app on iPhone and iPad.
    static func cameraMember(_ info: [String: Any]?) -> String {
        (info?["NSCameraUsageDescription"] as? String)?.isEmpty == false ? "camera: true," : ""
    }

    static func probeSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        configuration.timeoutIntervalForResource = 5
        return URLSession(configuration: configuration, delegate: RefuseRedirects(), delegateQueue: nil)
    }

    /// The route that answers the running and installed release and the channel without a sign-in.
    static let publicVersionRoute = "api/workspace-version/public"

    /// The release the workspace runs now, read without a credential, so a listed row that is not signed in shows it.
    static func readPublicVersion(at origin: URL, using session: URLSession) async -> WorkspacePublicVersion? {
        var request = URLRequest(url: origin.appending(path: publicVersionRoute),
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        guard let reply = try? await session.data(for: request, delegate: RefuseRedirects()),
              (reply.1 as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return publicRelease(from: reply.0)
    }

    static func publicVersion(from data: Data) -> String? { publicRelease(from: data)?.version }

    /// The answer of the public route. An older Mac answers only `version`; installed and channel then stay unknown.
    static func publicRelease(from data: Data) -> WorkspacePublicVersion? {
        struct Answer: Decodable {
            let version: String
            let installed: String?
            let channel: String?
        }
        func text(_ value: String?) -> String? {
            guard let value = value?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty,
                  value.count <= 64, value.rangeOfCharacter(from: .controlCharacters) == nil else { return nil }
            return value
        }
        guard let answer = try? JSONDecoder().decode(Answer.self, from: data), let version = text(answer.version)
        else { return nil }
        return WorkspacePublicVersion(version: version, installed: text(answer.installed),
                                      channel: text(answer.channel).flatMap {
                                          // An hz up to 0.9.99 on another Mac still says Dev's earlier name.
                                          $0 == "edge" ? "dev" : ["stable", "beta", "dev", "main"].contains($0) ? $0 : nil
                                      })
    }

    static func connectionIssue(at origin: URL, using existingSession: URLSession? = nil) async -> WorkspaceProblem? {
        await probeHost(at: origin, using: existingSession).issue
    }

    static func probeHost(at origin: URL, using existingSession: URLSession? = nil) async -> WorkspaceHostProbe {
        let session = existingSession ?? probeSession()
        defer { if existingSession == nil { session.finishTasksAndInvalidate() } }
        let request = URLRequest(
            url: origin.appending(path: "manifest.webmanifest"),
            cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 4
        )
        do {
            let route = RefuseRedirects()
            let (data, response) = try await session.data(for: request, delegate: route)
            let path = route.connectionAddresses.withLock { $0 }
            guard let response = response as? HTTPURLResponse else { return WorkspaceHostProbe(.unknown, .unavailable) }
            switch response.statusCode {
            case 200..<300: break
            case 403: return WorkspaceHostProbe(.online, .denied, address: path.backend, clientAddress: path.client)
            case 404, 410: return WorkspaceHostProbe(.unknown, .wrongAddress, address: path.backend, clientAddress: path.client)
            default:
                var probe = WorkspaceHostProbe(.online, .serviceUnavailable, address: path.backend, clientAddress: path.client)
                probe.failure = WorkspaceProbeFailure(status: response.statusCode)
                return probe
            }
            guard response.mimeType == "application/manifest+json",
                  let manifest = try? JSONDecoder().decode(WorkspaceManifest.self, from: data),
                  manifest.name == "Heinzelmännchen", manifest.short_name == "hz" else { return WorkspaceHostProbe(.unknown, .wrongAddress, address: path.backend, clientAddress: path.client) }
            return WorkspaceHostProbe(.online, nil, address: path.backend, clientAddress: path.client)
        } catch {
            return WorkspaceHostProbe(error: error)
        }
    }

    private struct WorkspaceManifest: Decodable {
        let name: String
        let short_name: String
    }

    func verify() async throws {
        if token != nil { _ = try await readLifecycle() }
    }

    func readLifecycle() async throws -> Lifecycle {
        let (body, status) = try await readAuthenticatedAPI("api/lifecycle")
        // Only a rejected credential should start sign-in recovery or renew an iCloud token.
        if status == 401 { throw ConnectionError.authentication }
        if status == 403 { throw ConnectionError.accessDenied }
        guard status == 200,
              let lifecycle = try? JSONDecoder().decode(Lifecycle.self, from: body),
              !lifecycle.instance.isEmpty, !lifecycle.version.isEmpty else {
            throw ConnectionError.unverifiedWorkspace
        }
        return lifecycle
    }

    #if os(macOS)
    enum SharedSignIn {
        case ready(Endpoint)
        case off
        case notReady
    }

    func sharedSignIn() async throws -> SharedSignIn {
        guard origin.scheme == "http", let token else { return .notReady }
        let (body, status) = try await readAuthenticatedAPI("api/tailscale/status")
        let sharing = try? JSONDecoder().decode(Sharing.self, from: body)
        switch CloudSharingPlan.decide(httpStatus: status, state: sharing?.state,
                                       desiredEnabled: sharing?.desired_enabled) {
        case .remove: return .off
        case .keep: return .notReady
        case .publish: break
        }
        guard let address = sharing?.origin,
              let target = Endpoint(address), target.token == nil, target.origin.scheme == "https",
              target.origin.host()?.hasSuffix(".ts.net") == true,
              let remote = Endpoint(target.origin.absoluteString + "/#token=" + token) else { return .notReady }
        // Serve can point at a different hz process on this Mac. Check the private
        // HTTPS endpoint accepts this exact sign-in before publishing it.
        async let localIdentity = readLifecycle()
        async let remoteIdentity = remote.readLifecycle()
        let (local, shared) = try await (localIdentity, remoteIdentity)
        guard local.instance == shared.instance else { throw ConnectionError.authentication }
        return .ready(target)
    }

    /// The private address this Mac's own backend reports, folded into what was remembered (read only).
    func ownSharingOrigin(previous: String) async -> String {
        guard origin.scheme == "http", token != nil,
              let (body, status) = try? await readAuthenticatedAPI("api/tailscale/status") else { return previous }
        let sharing = try? JSONDecoder().decode(Sharing.self, from: body)
        return CloudSharingPlan.ownOrigin(previous: previous, httpStatus: status, state: sharing?.state,
                                         desiredEnabled: sharing?.desired_enabled, origin: sharing?.origin)
    }

    /// Ask this Mac's host for a named device token with the session token (`POST /api/_web/device`, ADR 0046).
    /// The token survives restarts of the host; the host stores only its SHA-256.
    func mintDeviceToken(name: String) async throws -> String {
        let body = try JSONSerialization.data(withJSONObject: ["name": name])
        let (data, status) = try await readAuthenticatedAPI("api/_web/device", method: "POST", body: body)
        guard status == 200, let paired = try? JSONDecoder().decode(Paired.self, from: data),
              paired.token.hasPrefix("hzd_") else { throw ConnectionError.authentication }
        return paired.token
    }

    private struct Paired: Decodable {
        let token: String
    }

    private struct Sharing: Decodable {
        let state: String
        let origin: String?
        let desired_enabled: Bool?
    }
    #endif

    /// A device token forgets itself (`DELETE /api/_web/device`); best effort. `whole` removes the device with all it
    /// has, when sync is switched off or an iCloud workspace removed; without it only an old key goes after a renewal.
    func revokeDeviceToken(whole: Bool) async {
        _ = try? await readAuthenticatedAPI("api/_web/device", method: "DELETE",
                                            query: whole ? [URLQueryItem(name: "whole", value: "true")] : [])
    }

    /// One contribution of this workspace (`GET /api/system/ui/status` or `widgets`), for the machine gallery.
    /// Another workspace's answer: no more than `limit` bytes are taken, and six seconds are all it gets.
    func readContribution(_ kind: String, item: String, limit: Int) async throws -> (Data, Int) {
        try await readAuthenticatedAPI("api/system/ui/\(kind)", query: [URLQueryItem(name: "item", value: item)],
                                       limit: limit)
    }

    #if os(macOS)
    /// The desktop app beside this hz, as `GET /api/update-status` names it.
    struct AppStatus: Decodable {
        let version: String?
        let variant: String?
        let behind: Bool
        /// Nil from an hz that leaves the restart to a page.
        let mayRestart: Bool?

        enum CodingKeys: String, CodingKey { case version, variant, behind, mayRestart = "may_restart" }
    }

    /// Whether the app here is older than its hz; only this Mac's own hz is asked. `word` tells its log what holds the app.
    func readAppStatus(saying word: String?) async throws -> AppStatus? {
        guard isThisMac else { throw ConnectionError.unverifiedWorkspace }
        struct Answer: Decodable { let desktop: AppStatus? }
        let (body, status) = try await readAuthenticatedAPI(
            "api/update-status", query: word.map { [URLQueryItem(name: "app", value: $0)] } ?? [], timeout: 15)
        if status == 401 { throw ConnectionError.authentication }
        guard status == 200 else { throw ConnectionError.unverifiedWorkspace }
        return try JSONDecoder().decode(Answer.self, from: body).desktop
    }

    /// Hands this Mac's own hz where the Mac is, and nobody else's. `secret`: what the app gave its last attach; only
    /// a proof made from it is sent (`proof_of` in Core). `device`: the headers that name this app as its page does, for
    /// the person's switch there counts here too. Whether hz wants to know it.
    func tellPlace(_ body: Data, secret: String, device: [String: String]) async throws -> Bool {
        struct Answer: Decodable { let know: Bool }
        let (answer, status) = try await provenPlace("api/_web/place", body, secret: secret, device: device)
        guard status == 200 else { throw ConnectionError.unverifiedWorkspace }
        return try JSONDecoder().decode(Answer.self, from: answer).know
    }

    /// The same for the places the person named (`NamedPlaces`): hz's answer and its status.
    func tellNamedPlaces(_ body: Data, secret: String, device: [String: String]) async throws -> (Data, Int) {
        try await provenPlace("api/_web/place/named", body, secret: secret, device: device)
    }

    private func provenPlace(_ route: String, _ body: Data, secret: String, device: [String: String]) async throws -> (Data, Int) {
        guard isThisMac else { throw ConnectionError.unverifiedWorkspace }
        let proof = HMAC<SHA256>.authenticationCode(for: Data("heinzel-place-v1\n".utf8) + body, using: .init(data: Data(secret.utf8)))
        var headers = device
        headers["X-Heinzel-Proof"] = proof.map { String(format: "%02x", $0) }.joined()
        let (answer, status) = try await readAuthenticatedAPI(route, method: "POST", body: body, headers: headers)
        if status == 401 { throw ConnectionError.authentication }
        return (answer, status)
    }

    /// Asks this Mac's hz to replace the app and open it again behind what is in front; hz refuses while it is busy.
    func restartApp() async throws {
        guard isThisMac else { throw ConnectionError.unverifiedWorkspace }
        let (_, status) = try await readAuthenticatedAPI(
            "api/update-status/desktop", method: "POST",
            query: [URLQueryItem(name: "automatic", value: "true"), URLQueryItem(name: "background", value: "true")],
            timeout: 15)
        if status == 401 { throw ConnectionError.authentication }
        guard status == 202 else { throw ConnectionError.accessDenied }
    }
    #endif

    private func readAuthenticatedAPI(_ route: String, method: String = "GET", body: Data? = nil,
                                      query: [URLQueryItem] = [], limit: Int? = nil,
                                      timeout: TimeInterval = 6, headers: [String: String] = [:]) async throws -> (Data, Int) {
        guard let token else { throw ConnectionError.authentication }
        let configuration = URLSessionConfiguration.ephemeral
        #if os(macOS)
        if origin.scheme == "http" {
            // The launch token belongs only to the owned loopback listener.
            configuration.connectionProxyDictionary = [
                kCFNetworkProxiesHTTPEnable as String: 0,
                kCFNetworkProxiesHTTPSEnable as String: 0,
                kCFNetworkProxiesSOCKSEnable as String: 0,
                kCFNetworkProxiesProxyAutoConfigEnable as String: 0,
                kCFNetworkProxiesProxyAutoDiscoveryEnable as String: 0,
            ]
        }
        #endif
        // The request's own timeout only limits silence; a bounded read also ends on the clock.
        if limit != nil { configuration.timeoutIntervalForResource = 6 }
        let session = URLSession(configuration: configuration, delegate: RefuseRedirects(), delegateQueue: nil)
        // A bounded read may give up halfway, so nothing is left running behind it.
        defer { limit == nil ? session.finishTasksAndInvalidate() : session.invalidateAndCancel() }
        let target = origin.appending(path: route)
        var request = URLRequest(
            url: query.isEmpty ? target : target.appending(queryItems: query), cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: timeout
        )
        request.httpMethod = method
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        for (name, value) in headers { request.setValue(value, forHTTPHeaderField: name) }
        let (body, response) = try await Self.receive(request, session: session, limit: limit)
        guard let response = response as? HTTPURLResponse else { throw ConnectionError.unverifiedWorkspace }
        return (body, response.statusCode)
    }

    /// The whole answer, or with a `limit` only an answer that fits it: a longer one is dropped while it arrives.
    private static func receive(_ request: URLRequest, session: URLSession, limit: Int?) async throws -> (Data, URLResponse) {
        guard let limit else { return try await session.data(for: request) }
        let (bytes, response) = try await session.bytes(for: request)
        guard response.expectedContentLength <= Int64(limit) else { throw ConnectionError.unverifiedWorkspace }
        var body = Data()
        for try await byte in bytes {
            guard body.count < limit else { throw ConnectionError.unverifiedWorkspace }
            body.append(byte)
        }
        return (body, response)
    }

    struct Lifecycle: Decodable {
        let instance: String
        let version: String
        let restartable: Bool?
    }
}

/// What a listed workspace answers without a sign-in: the release it runs (pre-release suffix included), the one
/// installed when the Mac knows it, and the update channel (`stable`, `beta`, `dev` or `main`).
struct WorkspacePublicVersion: Codable, Equatable, Sendable {
    let version: String
    var installed: String? = nil
    var channel: String? = nil
}

struct WorkspaceHostProbe {
    enum Reachability: String { case online = "Online", offline = "Offline", unknown = "Unknown" }
    let reachability: Reachability
    let issue: WorkspaceProblem?
    let address: String?
    let clientAddress: String?
    /// How the probe failed, for the row's reason; nil when it answered normally or failed in an unknown way.
    var failure: WorkspaceProbeFailure?

    init(_ reachability: Reachability, _ issue: WorkspaceProblem?, address: String? = nil, clientAddress: String? = nil) {
        self.reachability = reachability
        self.clientAddress = clientAddress
        self.address = address
        self.issue = issue
    }

    init(error: Error) {
        address = nil
        clientAddress = nil
        let code = (error as? URLError)?.code
        switch code {
        case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed, .timedOut, .networkConnectionLost:
            reachability = .offline
        default:
            reachability = .unknown
        }
        issue = WorkspaceProblem(navigationError: error)
        failure = WorkspaceProbeFailure(error: error)
    }

    /// Results are discarded when the network is lost. A response on this path is stronger
    /// evidence for its origin than the system's general internet route.
    static func routeAvailable(networkAvailable: Bool?, probe: Self?) -> Bool? {
        probe?.reachability == .online ? true : networkAvailable
    }

    static func canAttemptConnection(networkAvailable: Bool?, probe: Self?) -> Bool {
        routeAvailable(networkAvailable: networkAvailable, probe: probe) != false
            && remoteReachability(networkAvailable: networkAvailable, probe: probe) != .offline
    }

    static func remoteReachability(networkAvailable: Bool?, probe: Self?) -> Reachability {
        routeAvailable(networkAvailable: networkAvailable, probe: probe) == true ? probe?.reachability ?? .unknown : .unknown
    }
}

struct WorkspaceRemoteRecovery {
    var issue: WorkspaceProblem
    private(set) var paused = false
    private var interval = 0

    init(issue: WorkspaceProblem) { self.issue = issue }

    mutating func togglePause() {
        paused.toggle()
        interval = 0
    }

    mutating func nextDelay(jitter: Double) -> Double {
        defer { interval = min(interval + 1, 4) }
        return min(40, [0.0, 5, 10, 20, 40][interval] * jitter)
    }

    /// The same words as the directory row (WorkspaceRowState).
    func label(network: Bool?) -> String {
        switch issue {
        case .signIn: return "Online · Sign in"
        case .denied: return "Access denied"
        case .wrongAddress: return "Check address"
        case .insecure: return "Certificate problem"
        default:
            if paused { return "Paused" }
            return network == false ? "Waiting for network" : "Reconnecting…"
        }
    }
}

enum WorkspaceProblem {
    case offline, unavailable, serviceUnavailable, slow, signIn, denied, wrongAddress, insecure, interrupted

    var revokesAccess: Bool { self == .signIn || self == .denied }

    /// The host answered but this session cannot continue without the user: it is no longer the workspace you are in.
    var blocksSession: Bool { self == .signIn || self == .denied || self == .wrongAddress || self == .insecure }

    init(navigationError: Error) {
        switch (navigationError as? URLError)?.code {
        case .notConnectedToInternet: self = .offline
        case .serverCertificateHasBadDate, .serverCertificateUntrusted, .serverCertificateHasUnknownRoot,
             .serverCertificateNotYetValid, .secureConnectionFailed: self = .insecure
        case .userAuthenticationRequired: self = .signIn
        case .timedOut: self = .slow
        default: self = .unavailable
        }
    }

    init?(response status: Int) {
        switch status {
        case 401: self = .signIn
        case 403: self = .denied
        case 404, 410: self = .wrongAddress
        case 500..<600: self = .serviceUnavailable
        case 400..<500: self = .unavailable
        default: return nil
        }
    }

    var title: String {
        switch self {
        case .offline: "You’re offline"
        case .unavailable: "Workspace out of reach"
        case .serviceUnavailable: "Workspace service unavailable"
        case .slow: "Still trying to connect"
        case .signIn: "Sign-in required"
        case .denied: "This workspace denied access"
        case .wrongAddress: "No Heinzel workspace at this address"
        case .insecure: "Secure connection unavailable"
        case .interrupted: "The workspace closed unexpectedly"
        }
    }

    var detail: String {
        switch self {
        case .offline: "Connect to Wi-Fi or mobile data. Heinzel will try again when your network returns."
        case .unavailable: "Check that the workspace host is running. Heinzel will try again."
        case .serviceUnavailable: "The host answered. Try the workspace again shortly."
        case .slow: "Heinzel is waiting for the workspace to answer. You can try again now or choose another workspace."
        case .signIn: "Ask the host for a fresh private sign-in link, then paste it into Heinzel."
        case .denied: "Check that you have access to the host’s private network, or ask the host for help."
        case .wrongAddress: "Ask the host to share the workspace address again."
        case .insecure: "Ask the host to check the workspace’s HTTPS certificate."
        case .interrupted: "Open the workspace again to continue."
        }
    }

    /// `detail`, with Tailscale advice for an unreachable host on a tailnet.
    func detail(at origin: URL) -> String {
        self == .unavailable && origin.host()?.hasSuffix(".ts.net") == true
            ? "Check Tailscale and make sure the host computer is awake. Heinzel will try again."
            : detail
    }

    /// What a failed connection check says: the title, followed by the advice when the address calls for its own.
    func failureText(at origin: URL) -> String {
        let advice = detail(at: origin)
        return advice == detail ? title : title + ". " + advice
    }

    /// `detail(at:)`, or the reason the probe found when it knows one: this device off Tailscale, the host asleep,
    /// Heinzel not running there.
    func detail(at origin: URL, probe: WorkspaceHostProbe?, deviceOnTailnet: Bool?,
                device: String) -> String {
        reasonAdvice(at: origin, probe: probe, deviceOnTailnet: deviceOnTailnet, device: device) ?? detail(at: origin)
    }

    func failureText(at origin: URL, probe: WorkspaceHostProbe?, deviceOnTailnet: Bool?,
                     device: String) -> String {
        guard let advice = reasonAdvice(at: origin, probe: probe, deviceOnTailnet: deviceOnTailnet, device: device)
        else { return failureText(at: origin) }
        return title + ". " + advice
    }

    private func reasonAdvice(at origin: URL, probe: WorkspaceHostProbe?, deviceOnTailnet: Bool?,
                              device: String) -> String? {
        guard canReconnectAutomatically, self != .offline else { return nil }
        if self == .serviceUnavailable && probe?.failure != .badGateway { return nil }
        return WorkspaceUnreachableReason.classify(host: origin.host(), failure: probe?.failure,
                                                   deviceOnTailnet: deviceOnTailnet).advice(device: device)
    }

    var icon: String {
        switch self {
        case .offline: "wifi.slash"
        case .unavailable, .serviceUnavailable, .interrupted: "exclamationmark.circle"
        case .slow: "clock"
        case .signIn: "person.crop.circle.badge.exclamationmark"
        case .denied, .insecure: "lock"
        case .wrongAddress: "link"
        }
    }

    var canReconnectAutomatically: Bool {
        self == .offline || self == .unavailable || self == .serviceUnavailable || self == .slow
    }

    var shouldEnterLink: Bool { self == .signIn || self == .wrongAddress }
}

final class RefuseRedirects: NSObject, URLSessionTaskDelegate {
    let connectionAddresses = Mutex<(client: String?, backend: String?)>((nil, nil))

    func urlSession(_ session: URLSession, task: URLSessionTask, didFinishCollecting metrics: URLSessionTaskMetrics) {
        guard let hop = metrics.transactionMetrics.last else { return }
        connectionAddresses.withLock { $0 = (hop.localAddress, hop.isProxyConnection ? nil : hop.remoteAddress) }
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

enum ConnectionError: LocalizedError {
    case authentication, accessDenied, unverifiedWorkspace, missingCLI, startup, stopped

    /// The workspace answered and said no.
    var refuses: Bool { self == .authentication || self == .accessDenied }

    var errorDescription: String? {
        switch self {
        case .authentication: "Heinzel did not accept the sign-in link. Copy a fresh link from the host and try again."
        case .accessDenied: WorkspaceProblem.denied.detail
        case .unverifiedWorkspace: "The workspace could not confirm its status. Try connecting again."
        case .missingCLI: "Install Heinzel with uvx heinzel@latest, or connect to an existing server."
        case .startup: "The local Heinzel service could not start. Run hz ui status in Terminal: it names the cause and the command that fixes it."
        case .stopped: "The local Heinzel service stopped. Start it again to return to the workspace."
        }
    }
}


enum ExternalLink {
    static func destination(_ input: String) -> URL? {
        guard input.utf8.count <= 8192, !hasControls(input),
              let parts = URLComponents(string: input), let url = parts.url,
              parts.user == nil, parts.password == nil else { return nil }

        if parts.scheme == "mailto" {
            guard input.utf8.count <= 2000, parts.host == nil, parts.fragment == nil,
                  validAddresses(parts.path) else { return nil }
            var seen = Set<String>()
            for item in parts.queryItems ?? [] {
                let key = item.name.lowercased()
                guard ["subject", "body", "cc", "bcc"].contains(key), seen.insert(key).inserted,
                      let value = item.value, !hasControls(value) else { return nil }
                if ["cc", "bcc"].contains(key), !validAddresses(value) { return nil }
            }
            return url
        }

        guard parts.scheme == "http" || parts.scheme == "https",
              let host = url.host(),
              BrowserAddress.host(host + ":443") != nil || BrowserAddress.publicEndpoint(host) != nil else { return nil }
        return url
    }

    private static func hasControls(_ value: String) -> Bool {
        value.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
    }

    private static func validAddresses(_ value: String) -> Bool {
        value.split(separator: ",", omittingEmptySubsequences: false).allSatisfy {
            $0.wholeMatch(of: /[A-Za-z0-9.!#$%&'*+\/=?^_`{|}~-]+@[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*\.[A-Za-z0-9]+/) != nil
        } && !value.isEmpty
    }
}

/// A workspace may hand one public URL to the system after recent trusted input.
struct ExternalLinkHandoff {
    private var activatedAt: ContinuousClock.Instant?
    private var openedAt: ContinuousClock.Instant?

    mutating func activate(at time: ContinuousClock.Instant = .now) { activatedAt = time }

    mutating func clearActivation() { activatedAt = nil }

    mutating func consumeActivation(at time: ContinuousClock.Instant = .now) -> Bool {
        let activation = activatedAt
        clearActivation()
        return activation.map { $0.duration(to: time) <= .seconds(1) } ?? false
    }

    mutating func take(
        _ value: String, from endpoint: Endpoint, needsActivation: Bool, at time: ContinuousClock.Instant = .now
    ) -> URL? {
        guard let target = ExternalLink.destination(value), !endpoint.owns(target) else { return nil }
        let activated = consumeActivation(at: time)
        if needsActivation, !activated { return nil }
        if let openedAt, openedAt.duration(to: time) < .seconds(2) { return nil }
        openedAt = time
        return target
    }
}

/// What one answer of `api/tailscale/status` means for the iCloud item this Mac published.
enum CloudSharingPlan {
    enum Action: Equatable { case publish, keep, remove }

    /// Only sharing the owner switched off (`off` and no longer requested) removes the item. A requested but missing
    /// mapping, a signed-out or silent Tailscale, an error reply or an unknown state is temporary: keep it.
    static func decide(httpStatus: Int, state: String?, desiredEnabled: Bool?) -> Action {
        guard httpStatus == 200 else { return .keep }
        if state == "ready" { return .publish }
        return state == "off" && desiredEnabled == false ? .remove : .keep
    }

    /// The private address this Mac answers on, published or not. Only a definite answer changes what is remembered.
    static func ownOrigin(previous: String, httpStatus: Int, state: String?, desiredEnabled: Bool?,
                          origin: String?) -> String {
        switch decide(httpStatus: httpStatus, state: state, desiredEnabled: desiredEnabled) {
        case .remove: return ""
        case .keep: return previous
        case .publish:
            guard let origin, let target = Endpoint(origin), target.token == nil,
                  target.origin.scheme == "https" else { return previous }
            return target.origin.absoluteString
        }
    }
}

/// How a probe failed, read from the error alone. Which of these means what depends on whether this device is on the
/// tailnet at all, so the row's words come from `WorkspaceUnreachableReason`.
enum WorkspaceProbeFailure: Equatable {
    /// The name did not resolve. Tailscale's MagicDNS answers for every device of the tailnet, asleep or not.
    case nameNotFound
    /// The name resolved but nothing answered in time: the host is asleep, offline or off the tailnet.
    case noAnswer
    /// The host answered and refused the connection: nothing listens there.
    case refused
    /// A proxy in front of the workspace (Tailscale Serve) answered that its backend is down.
    case badGateway

    init?(error: Error) {
        guard let error = error as? URLError else { return nil }
        switch error.code {
        case .cannotFindHost, .dnsLookupFailed: self = .nameNotFound
        case .timedOut, .networkConnectionLost: self = .noAnswer
        case .cannotConnectToHost: self = Self.isRefusal(error as NSError) ? .refused : .noAnswer
        default: return nil
        }
    }

    init?(status: Int) {
        guard status == 502 || status == 504 else { return nil }
        self = .badGateway
    }

    /// ECONNREFUSED, as CFNetwork reports it in the error or the error beneath it.
    static func isRefusal(_ error: NSError) -> Bool {
        if error.domain == NSPOSIXErrorDomain && error.code == Int(ECONNREFUSED) { return true }
        if error.userInfo["_kCFStreamErrorDomainKey"] as? Int == 1,
           error.userInfo["_kCFStreamErrorCodeKey"] as? Int == Int(ECONNREFUSED) { return true }
        return (error.userInfo[NSUnderlyingErrorKey] as? NSError).map(isRefusal) ?? false
    }
}

/// Why a listed workspace cannot be reached, as far as this device can tell.
enum WorkspaceUnreachableReason: Equatable, CaseIterable {
    /// This device has no tailnet route: every tailnet workspace is out of reach until Tailscale is on here.
    case deviceOffTailnet
    /// This device is on a tailnet, but the workspace's name did not resolve: renamed, removed, another tailnet, or a
    /// passing DNS failure. One lookup cannot tell these apart, so the words stay soft.
    case hostNotOnTailnet
    /// The host did not answer: asleep or offline.
    case hostAsleep
    /// The host answered, but Heinzel does not run there.
    case heinzelNotRunning
    /// Anything else.
    case unknown

    static func isTailnetHost(_ host: String?) -> Bool {
        host?.lowercased().hasSuffix(".ts.net") == true
    }

    static func classify(host: String?, failure: WorkspaceProbeFailure?, deviceOnTailnet: Bool?) -> Self {
        let tailnet = isTailnetHost(host)
        if tailnet && deviceOnTailnet == false { return .deviceOffTailnet }
        switch failure {
        case .nameNotFound: return tailnet ? (deviceOnTailnet == true ? .hostNotOnTailnet : .deviceOffTailnet) : .unknown
        case .noAnswer: return .hostAsleep
        case .refused, .badGateway: return .heinzelNotRunning
        case nil: return .unknown
        }
    }

    /// The sentence for the banner and the connect sheet; nil leaves the problem's own advice.
    func advice(device: String) -> String? {
        switch self {
        case .deviceOffTailnet: "This " + device + " is not connected to Tailscale. Open the Tailscale app and sign in."
        case .hostNotOnTailnet: "Its name was not found on your tailnet. If it stays that way, check that the computer "
            + "is signed in to Tailscale with the same account. Heinzel will try again."
        case .hostAsleep: "The host computer is asleep or offline. Wake it; Heinzel will try again."
        case .heinzelNotRunning: "The host computer answers, but Heinzel is not running there. Start Heinzel on it."
        case .unknown: nil
        }
    }
}
