// Standalone: compile with App/NativePrompt.swift, App/NativeChatAnswer.swift and the collaborator stubs below.
// No network: every request goes to the injected transport.
import Foundation

struct WidgetHeinzel {
    var state = "active"
    let id: String
    let name: String
    var widgetHeinzel: Self { self }
}
struct ActivityWidgetData {
    let workspaceScope: String
    let generation: String? = "fixture"
    let roster: [WidgetHeinzel] = []
    static func search(scope: String, generation: String, query: String, offset: Int) -> [WidgetHeinzel] { [] }
    static func find(scope: String, generation: String, id: String) -> WidgetHeinzel? { nil }
}
enum NativeRoute {
    static func isSessionID(_ id: String) -> Bool { !id.isEmpty }
}
@MainActor final class Navigation {
    func sendPrompt(_ request: NativePromptRequest, onDelivered: (@MainActor () -> Void)?) async -> NativePromptOutcome {
        preconditionFailure("Not used")
    }
}

final class Recorder: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: [URLRequest] = []
    var requests: [URLRequest] { lock.withLock { stored } }
    func add(_ request: URLRequest) { lock.withLock { stored.append(request) } }
}

@main struct NativeChatAnswerTests {
    static let origin = URL(string: "http://127.0.0.1:8123/heinzel?chat=x#token=old")!
    static let token = String(repeating: "t", count: 40)

    static func client(_ status: Int, _ body: Any?, recorder: Recorder, fail: Bool = false) -> NativeChatAnswer {
        let data = body.flatMap { try? JSONSerialization.data(withJSONObject: $0) } ?? Data()
        return NativeChatAnswer { request in
            recorder.add(request)
            if fail { throw URLError(.networkConnectionLost) }
            return (data, HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!)
        }
    }

    static func main() async {
        let recorder = Recorder()
        let reply: [String: Any] = ["session_id": "s1", "request_id": "r1", "message": ["role": "assistant"]]
        let outcome1 = await client(200, reply, recorder: recorder)
            .answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome1 == .accepted)
        let sent = recorder.requests[0]
        precondition(sent.httpMethod == "POST")
        precondition(sent.url?.absoluteString == "http://127.0.0.1:8123/api/heinzel/answer-chat",
                     "Only the origin is kept: no page path, query or fragment")
        precondition(sent.value(forHTTPHeaderField: "Authorization") == "Bearer \(token)")
        precondition(sent.value(forHTTPHeaderField: "Content-Type") == "application/json")
        precondition(!sent.httpShouldHandleCookies)
        precondition(sent.timeoutInterval == NativeChatAnswer.timeout && NativeChatAnswer.timeout >= 300)
        let body = try! JSONSerialization.jsonObject(with: sent.httpBody!) as! [String: String]
        precondition(body == ["session_id": "s1", "request_id": "r1"])
        print("PASS answer-request-shape-and-accepted")

        let outcome2 = await client(401, nil, recorder: recorder).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome2 == .signIn)
        let outcome3 = await client(403, nil, recorder: recorder).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome3 == .signIn)
        let outcome4 = await client(500, nil, recorder: recorder).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome4 == .unconfirmed)
        let other: [String: Any] = ["session_id": "s1", "request_id": "other", "message": ["role": "assistant"]]
        let outcome5 = await client(200, other, recorder: recorder).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome5 == .unconfirmed,
                     "An answer for another request never confirms this one")
        let user: [String: Any] = ["session_id": "s1", "request_id": "r1", "message": ["role": "user"]]
        let outcome6 = await client(200, user, recorder: recorder).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome6 == .unconfirmed)
        let outcome7 = await client(200, nil, recorder: recorder, fail: true).answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
        precondition(outcome7 == .unconfirmed,
                     "A lost connection is unconfirmed, never a failure to send")
        print("PASS sign-in-unconfirmed-mismatch-lost")

        // The wait is over before the answer: hz says how it stands.
        func waited(_ status: String, running: Bool, request: String = "r1") async -> (NativePromptOutcome, [URLRequest]) {
            let asked = Recorder()
            let slow = NativeChatAnswer { sent in
                asked.add(sent)
                guard sent.url?.path == "/api/heinzel/chat-turn-state" else { throw URLError(.timedOut) }
                let state: [String: Any] = ["session_id": "s1", "request_id": request, "status": status, "running": running]
                let answer = HTTPURLResponse(url: sent.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (try JSONSerialization.data(withJSONObject: state), answer)
            }
            let outcome = await slow.answer(origin: origin, token: token, sessionID: "s1", requestID: "r1")
            return (outcome, asked.requests)
        }
        let (stillWorking, looks) = await waited("unresolved", running: true)
        precondition(stillWorking == .working && looks.count == 2)
        precondition(looks[1].httpMethod == "GET" && looks[1].url?.absoluteString ==
                     "http://127.0.0.1:8123/api/heinzel/chat-turn-state?session_id=s1&request_id=r1")
        precondition(looks[1].value(forHTTPHeaderField: "Authorization") == "Bearer \(token)")
        let done = await waited("completed", running: false).0
        precondition(done == .accepted, "The answer came just as the wait ended")
        let left = await waited("unresolved", running: false).0
        precondition(left == .unconfirmed)
        let foreign = await waited("unresolved", running: true, request: "other").0
        precondition(foreign == .unconfirmed, "Another request's state says nothing about this one")
        print("PASS still-working-after-the-wait")
    }
}
