import Foundation

/// Waits for the reply to one accepted chat message from the app itself, not from the workspace page: reloading the
/// page (Open chat), closing the window or the menu bar panel never cuts the request off. The host finishes the turn
/// either way; this only reports it.
struct NativeChatAnswer: Sendable {
    typealias Perform = @Sendable (URLRequest) async throws -> (Data, URLResponse)
    static let timeout: TimeInterval = 300
    let perform: Perform

    init(perform: @escaping Perform = NativeChatAnswer.session) { self.perform = perform }

    static func request(origin: URL, token: String, sessionID: String, requestID: String) -> URLRequest? {
        guard var components = URLComponents(url: origin, resolvingAgainstBaseURL: false) else { return nil }
        components.path = "/api/heinzel/answer-chat"
        components.query = nil
        components.fragment = nil
        guard let url = components.url,
              let body = try? JSONSerialization.data(withJSONObject: ["session_id": sessionID, "request_id": requestID])
        else { return nil }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: timeout)
        request.httpMethod = "POST"
        request.httpShouldHandleCookies = false
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        return request
    }

    func answer(origin: URL, token: String, sessionID: String, requestID: String) async -> NativePromptOutcome {
        guard let request = Self.request(origin: origin, token: token, sessionID: sessionID, requestID: requestID)
        else { return .unconfirmed }
        do {
            let (data, response) = try await perform(request)
            guard let http = response as? HTTPURLResponse else { return .unconfirmed }
            if http.statusCode == 401 || http.statusCode == 403 { return .signIn }
            guard (200..<300).contains(http.statusCode),
                  let answer = try? JSONDecoder().decode(Answer.self, from: data),
                  answer.session_id == sessionID, answer.request_id == requestID,
                  answer.message.role == "assistant" else { return .unconfirmed }
            return .accepted
        } catch {
            return .unconfirmed
        }
    }

    private struct Answer: Decodable {
        struct Message: Decodable { let role: String }
        let session_id: String
        let request_id: String
        let message: Message
    }

    /// An ephemeral session that follows no redirect, so the credential only ever reaches the workspace origin.
    static let session: Perform = { request in
        try await URLSession(configuration: .ephemeral, delegate: NoRedirects(), delegateQueue: nil).data(for: request)
    }

    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }
}
