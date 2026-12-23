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
    /// Also accept the invitation; hz takes it only for a choice that says so.
    var accept: Bool? = nil
    /// With choose: the start the person was asked about, so that no other meeting is set aside.
    var about: Int? = nil
    /// Join the other meeting at the same time, the object's `also`.
    var other: Bool? = nil

    /// With extend: what its price announced, so that hz does nothing else without a preview.
    var until: Int? = nil
    var key: String? = nil

    /// Decline an invitation: the person saw that the organiser gets it.
    var confirmed: Bool? = nil
    /// The times of the invitation the person saw: hz answers nothing that moved since.
    var start: Int? = nil
    var end: Int? = nil

    /// An answer to an invitation, or later for a whole card.
    static func invitation(_ id: String, _ act: AttentionAct, of seen: AttentionInvitation? = nil) -> Self {
        var action = Self(id: id, rev: 0, act: act, minutes: nil, draft: nil)
        (action.start, action.end) = (seen?.start, seen?.end)
        if act == .decline { action.confirmed = true }
        return action
    }

    private init(id: String, rev: Int, act: AttentionAct, minutes: Int?, draft: String?) {
        (self.id, self.rev, self.act, self.minutes, self.draft) = (id, rev, act, minutes, draft)
    }

    private init(_ object: AttentionObject, _ act: AttentionAct, on: Bool? = nil, minutes: Int? = nil,
                 draft: String? = nil, accept: Bool? = nil, other: Bool? = nil) {
        self.draft = draft
        self.accept = accept
        self.other = other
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
    static func joinOther(_ object: AttentionObject) -> Self { Self(object, .join, other: true) }
    /// The act of a choice, exactly as hz offered it, with the minutes of a late or extend.
    static func choice(_ object: AttentionObject, _ choice: AttentionChoice, minutes: Int? = nil) -> Self? {
        guard let act = choice.known, act != .directions, act != .approve else { return nil }
        if act == .extend { return extend(object, minutes: minutes ?? object.longer[0]) }
        let first = act == .late ? minuteChoices[0] : nil
        return Self(object, act, minutes: first.map { minutes ?? $0 }, accept: choice.accept ? true : nil)
    }
    /// An act on one of several meetings at one time, named by its own id.
    static func option(_ option: AttentionOverlap.Option, _ act: AttentionAct, draft: AttentionDraft? = nil,
                       about: Int? = nil) -> Self {
        var action = Self(id: option.id, rev: option.rev, act: act, minutes: act == .late ? option.late : nil, draft: draft?.id)
        if act == .choose { action.about = about }
        return action
    }
    static func onMyWay(_ object: AttentionObject) -> Self { Self(object, .onmyway) }
    static func extend(_ object: AttentionObject, minutes: Int) -> Self {
        var action = Self(object, .extend, minutes: minutes)
        if let price = object.prices?.first(where: { $0.minutes == minutes }), let key = price.key, !key.isEmpty {
            (action.until, action.key) = (price.until, key)
        }
        return action
    }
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
    /// An approved draft was not carried out: the body says why and holds the draft to approve now, the same one or,
    /// when it would say or do something else than was shown, a new one.
    case notSent(AttentionResponse)
    /// No calendar can be read at all: nothing was sent, in hz's words, and what is on screen stays to try again.
    case unread(String)
    /// No such object, or device actions are off.
    case unknown
    case refused(Int)
    /// Not known whether hz got it: read again before offering the act again.
    case unconfirmed
    /// The request never reached hz (transport error): nothing was sent.
    case unreachable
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
        guard DeviceActionSigner.permits(origin: origin) else { return nil }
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

    /// The act as the signed route and the web session's `attention-web-act` take it.
    static func body(_ action: AttentionAction) throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        return try encoder.encode(action)
    }

    func actRequest(_ action: AttentionAction, signer: DeviceActionSigner, now: Date = .now) throws -> URLRequest {
        let body = try Self.body(action)
        var request = request(Self.actPath)
        // Approving waits for the mail or calendar service.
        if [.approve, .accept, .tentative].contains(action.act) || action.accept == true || action.confirmed == true { request.timeoutInterval = 30 }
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

    /// `limit`: seconds to wait at most, where a tap waits for it.
    func read(token: String, workspaceID: String, limit: TimeInterval? = nil) async -> AttentionReadOutcome {
        var request = readRequest(token: token, workspaceID: workspaceID)
        if let limit { request.timeoutInterval = limit }
        guard let (status, data) = await send(request)
        else { return .unavailable }
        switch status {
        case 200: return AttentionResponse.decode(data).map(AttentionReadOutcome.received) ?? .unavailable
        case 401, 403: return .rejected
        case 404: return .off
        default: return .unavailable
        }
    }

    func act(_ action: AttentionAction, signer: DeviceActionSigner, now: Date = .now) async -> AttentionActOutcome {
        guard let request = try? actRequest(action, signer: signer, now: now) else { return .unconfirmed }
        guard let (status, data) = await send(request) else { return .unreachable }
        return Self.outcome(action.act, status: status, data: data)
    }

    /// What an answer of the signed route means; `attention-web-act` answers with the same status and body.
    static func outcome(_ act: AttentionAct, status: Int, data: Data) -> AttentionActOutcome {
        switch status {
        case 200: return AttentionResponse.decode(data).map(AttentionActOutcome.done) ?? .unconfirmed
        case 409: return AttentionResponse.decode(data).map(AttentionActOutcome.stale) ?? .unconfirmed
        // An approved message or an answer to an invitation the mail or calendar service refused.
        case 502:
            return AttentionResponse.decode(data).map(AttentionActOutcome.notSent) ?? .unconfirmed
        case 404: return .unknown
        case 503:
            return AttentionResponse.decode(data)?.error.map(AttentionActOutcome.unread) ?? .refused(status)
        default: return .refused(status)
        }
    }

    static let session: Perform = DeviceActionSigner.session
}
