import Foundation

/// hz's answer to a signed background action; `.unreachable` when none came back.
enum DeviceActionAnswer: Equatable, Sendable {
    case answered(code: Int, status: String?, text: String?)
    case unreachable
}

/// Sends signed background actions (ADR 0181) to one workspace.
struct DeviceActionClient: Sendable {
    typealias Perform = @Sendable (URLRequest) async throws -> (Data, URLResponse)

    let origin: URL
    let signer: DeviceActionSigner
    let perform: Perform

    init?(origin: URL, signer: DeviceActionSigner, perform: @escaping Perform = DeviceActionSigner.session) {
        guard DeviceActionSigner.permits(origin: origin) else { return nil }
        self.origin = origin
        self.signer = signer
        self.perform = perform
    }

    /// A signed POST of `body`'s exact bytes; each call has its own timestamp and nonce.
    func request(_ name: String, body: Data, timeout: TimeInterval) throws -> URLRequest {
        let path = DeviceActionSigner.prefix + name
        var parts = URLComponents(url: origin, resolvingAgainstBaseURL: false)!
        parts.path = path
        var request = URLRequest(url: parts.url!, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData,
                                 timeoutInterval: timeout)
        request.httpShouldHandleCookies = false
        request.httpMethod = "POST"
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        for (header, value) in try signer.headers(path: path, body: body) {
            request.setValue(value, forHTTPHeaderField: header)
        }
        return request
    }

    private struct Wire: Decodable {
        let status: String?
        let text: String?
    }

    func post(_ name: String, body: Data, timeout: TimeInterval) async -> DeviceActionAnswer {
        guard let request = try? request(name, body: body, timeout: timeout),
              let (data, response) = try? await perform(request),
              let http = response as? HTTPURLResponse else { return .unreachable }
        let wire = data.count <= 8192 ? try? JSONDecoder().decode(Wire.self, from: data) : nil
        return .answered(code: http.statusCode, status: wire?.status, text: wire?.text)
    }
}

enum NoticeReplyOutcome: Equatable, Sendable {
    /// hz said `sent`.
    case sent
    /// hz will not take this grant and text.
    case refused
    /// hz did not say it has it: the same id and text may be sent again.
    case unconfirmed
}

enum NoticeDecisionOutcome: Equatable, Sendable {
    /// hz said it did exactly what was asked; its words.
    case done(String)
    /// What to tell the person instead: never a success.
    case failed(String)
}

extension DeviceActionClient {
    /// hz's limit, counted in Unicode scalars as hz counts.
    static let maxReply = 4000

    /// Send a reply, again with the same id and text while hz may not have it, for at most `window` seconds.
    func reply(grant: String, text: String, id: String, window: TimeInterval = 20,
               pause: Duration = .seconds(3)) async -> NoticeReplyOutcome {
        guard !text.isEmpty, text.unicodeScalars.count <= Self.maxReply,
              let body = try? JSONSerialization.data(
                  withJSONObject: ["grant": grant, "text": text, "id": id], options: .sortedKeys) else { return .refused }
        let end = Date.now.addingTimeInterval(window)
        while true {
            let left = end.timeIntervalSinceNow
            switch await post("reply", body: body, timeout: max(1, min(8, left))) {
            case .answered(200, "sent"?, _): return .sent
            case .answered(let code, _, _) where code != 200 && code != 503: return .refused
            default: break
            }
            guard end.timeIntervalSinceNow > Double(pause.components.seconds), !Task.isCancelled,
                  (try? await Task.sleep(for: pause)) != nil else { return .unconfirmed }
        }
    }

    /// Decide once: the grant is spent by its first use, so nothing is sent twice.
    func decide(grant: String, digest: String, approve: Bool) async -> NoticeDecisionOutcome {
        let decision = approve ? "approve" : "reject"
        let done = approve ? "approved" : "rejected"
        let failed = "Not decided. Open Heinzel to review."
        guard let body = try? JSONSerialization.data(
            withJSONObject: ["grant": grant, "decision": decision, "digest": digest], options: .sortedKeys)
        else { return .failed(failed) }
        switch await post("decide", body: body, timeout: 25) {
        case .answered(200, done?, let text): return .done(String((text ?? done.capitalized).prefix(200)))
        case .answered(409, _, _): return .failed("This changed. Open Heinzel to review.")
        case .answered(200, _, _), .unreachable: return .failed("Not confirmed. Open Heinzel to check.")
        case .answered: return .failed(failed)
        }
    }
}
