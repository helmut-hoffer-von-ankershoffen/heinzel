import Foundation

/// One act on the countdown object, at the revision this device saw.
struct AttentionAction: Encodable, Equatable, Sendable {
    /// The minutes `extend` and `late` accept.
    static let minuteChoices = [1, 2, 5, 10]

    let id: String
    let rev: Int
    let act: AttentionAct
    var on: Bool? = nil
    var minutes: Int? = nil
    var draft: String? = nil

    private init(_ object: AttentionObject, _ act: AttentionAct, on: Bool? = nil, minutes: Int? = nil,
                 draft: String? = nil) {
        self.draft = draft
        id = object.id
        rev = object.rev
        self.act = act
        self.on = on
        self.minutes = minutes
    }

    static func mute(_ object: AttentionObject, on: Bool) -> Self { Self(object, .mute, on: on) }
    static func skip(_ object: AttentionObject, on: Bool) -> Self { Self(object, .skip, on: on) }
    static func goNext(_ object: AttentionObject) -> Self { Self(object, .gonext) }
    static func ended(_ object: AttentionObject) -> Self { Self(object, .ended) }
    static func join(_ object: AttentionObject) -> Self { Self(object, .join) }
    static func decline(_ object: AttentionObject) -> Self { Self(object, .decline) }
    static func extend(_ object: AttentionObject, minutes: Int) -> Self { Self(object, .extend, minutes: minutes) }
    static func late(_ object: AttentionObject, minutes: Int) -> Self { Self(object, .late, minutes: minutes) }
    /// Send exactly the draft hz showed, at the revision it was made for.
    static func approve(_ object: AttentionObject, _ draft: AttentionDraft) -> Self {
        Self(object, .approve, draft: draft.id)
    }
}

enum AttentionReadOutcome: Equatable, Sendable {
    case received(AttentionResponse)
    case rejected
    /// The feature is off or this hz has no countdown.
    case off
    /// Offline or unreadable: keep what is shown, the clock still counts.
    case unavailable
}

enum AttentionActOutcome: Equatable, Sendable {
    case done(AttentionResponse)
    /// The revision was old: the body is the current object, nothing happened.
    case stale(AttentionResponse)
    /// An approved draft was not carried out: the body says why and keeps the draft.
    case notSent(AttentionResponse)
    /// No such object, or device actions are off.
    case unknown
    case refused(Int)
    /// Not known whether hz got it: read again before offering the act again.
    case unconfirmed
}

/// Reads the countdown with the widget credential and writes signed device actions.
struct AttentionClient: Sendable {
    typealias Perform = @Sendable (URLRequest) async throws -> (Data, URLResponse)
    static let readPath = "/api/_web/attention"
    static let actPath = DeviceActionSigner.prefix + "attention"
    static let maxBody = 65_536

    let origin: URL
    let perform: Perform

    /// `origin` is https, or http on this machine only; anything else is refused.
    init?(origin: URL, perform: @escaping Perform = AttentionClient.session) {
        guard let parts = URLComponents(url: origin, resolvingAgainstBaseURL: false), let host = parts.host,
              !host.isEmpty, parts.user == nil, parts.password == nil, ["", "/"].contains(parts.path),
              parts.query == nil, parts.fragment == nil,
              parts.scheme == "https" || (parts.scheme == "http" && ["127.0.0.1", "localhost", "::1", "[::1]"].contains(host))
        else { return nil }
        self.origin = origin
        self.perform = perform
    }

    /// Seconds until the next read.
    static func pollInterval(_ object: AttentionObject?) -> TimeInterval { object == nil ? 60 : 15 }

    private func request(_ path: String) -> URLRequest {
        var parts = URLComponents(url: origin, resolvingAgainstBaseURL: false)!
        parts.path = path
        var request = URLRequest(url: parts.url!, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 8)
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        return request
    }

    func readRequest(token: String, workspaceID: String) -> URLRequest {
        var request = request(Self.readPath)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(workspaceID, forHTTPHeaderField: "X-Hz-Workspace-Id")
        return request
    }

    func actRequest(_ action: AttentionAction, signer: DeviceActionSigner, now: Date = .now) throws -> URLRequest {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        let body = try encoder.encode(action)
        var request = request(Self.actPath)
        // Approving waits for the mail or calendar service.
        if action.act == .approve { request.timeoutInterval = 30 }
        request.httpMethod = "POST"
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        for (name, value) in try signer.headers(path: Self.actPath, body: body, now: now) {
            request.setValue(value, forHTTPHeaderField: name)
        }
        return request
    }

    private func send(_ request: URLRequest) async -> (Int, Data)? {
        guard let (data, response) = try? await perform(request), let http = response as? HTTPURLResponse,
              data.count <= Self.maxBody else { return nil }
        return (http.statusCode, data)
    }

    func read(token: String, workspaceID: String) async -> AttentionReadOutcome {
        guard let (status, data) = await send(readRequest(token: token, workspaceID: workspaceID))
        else { return .unavailable }
        switch status {
        case 200: return AttentionResponse.decode(data).map(AttentionReadOutcome.received) ?? .unavailable
        case 401, 403: return .rejected
        case 404: return .off
        default: return .unavailable
        }
    }

    func act(_ action: AttentionAction, signer: DeviceActionSigner, now: Date = .now) async -> AttentionActOutcome {
        guard let request = try? actRequest(action, signer: signer, now: now),
              let (status, data) = await send(request) else { return .unconfirmed }
        switch status {
        case 200: return AttentionResponse.decode(data).map(AttentionActOutcome.done) ?? .unconfirmed
        case 409: return AttentionResponse.decode(data).map(AttentionActOutcome.stale) ?? .unconfirmed
        case 502 where action.act == .approve:
            return AttentionResponse.decode(data).map(AttentionActOutcome.notSent) ?? .unconfirmed
        case 404: return .unknown
        default: return .refused(status)
        }
    }

    /// An ephemeral session that follows no redirect, so a credential only ever reaches the workspace origin.
    static let session: Perform = { request in
        let session = URLSession(configuration: .ephemeral, delegate: NoRedirects(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        return try await session.data(for: request)
    }

    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }
}
