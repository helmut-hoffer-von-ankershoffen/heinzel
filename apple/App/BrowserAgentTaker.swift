#if os(macOS)
import Foundation
import WebKit

/// Runs the commands of agents on their own tabs of the app's browser (ADR 0162), one after the other for each agent.
///
/// It names tabs by agent and tab id only: `IntegratedBrowser` hands out nothing but tabs that agent opened, never the
/// person's and never the workspace. What a page says comes from `BrowserAgentPage`, whose scripts are fixed.
/// New after 0.9.98 (see `BrowserAgentCommands`).
@MainActor
final class BrowserAgentTaker: BridgeTaker {
    /// How long an opened page is waited for before its state is answered as it is.
    private let load: Duration
    private let now: () -> TimeInterval
    private var paces: [String: BrowserAgentPace] = [:]
    private var queues: [String: Task<Data?, Never>] = [:]
    private var running = 0
    private static let maxRunning = 64

    init(load: Duration = .seconds(15), now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }) {
        self.load = load
        self.now = now
    }

    func recover() async {}
    func undelivered(id _: String) async {}

    func answer(frame data: Data) async -> Data? {
        guard let frame = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let id = frame["id"] as? String, !id.isEmpty, id.utf16.count <= 64 else { return nil }
        guard Set(frame.keys) == ["agent", "args", "command", "id"], let command = frame["command"] as? String,
              frame["agent"] is [String: Any], frame["args"] is [String: Any] else {
            return Self.reply(id, .failure(BrowserAgentCommands.Refusal.command))
        }
        guard running < Self.maxRunning else { return Self.reply(id, .failure(BrowserAgentCommands.Refusal.busy)) }
        running += 1
        defer { running -= 1 }
        let key = (frame["agent"] as? [String: Any])?["id"] as? String ?? ""
        let before = queues[key]
        let turn = Task { () -> Data? in
            _ = await before?.value
            do throws(BrowserAgentError) {
                return Self.reply(id, .success(try await run(command, for: frame["agent"], with: frame["args"])))
            } catch {
                return Self.reply(id, .failure(error))
            }
        }
        queues[key] = turn
        let answer = await turn.value
        if queues[key] == turn { queues[key] = nil }
        return answer
    }

    private static func reply(_ id: String, _ outcome: Result<[String: Any], BrowserAgentError>) -> Data? {
        let frame: [String: Any] = switch outcome {
        case let .success(result): ["id": id, "ok": true, "result": result]
        case let .failure(error): ["id": id, "ok": false, "error": ["code": error.code, "message": error.message]]
        }
        return try? JSONSerialization.data(withJSONObject: frame)
    }

    private func run(_ command: String, for given: Any?, with raw: Any?) async throws(BrowserAgentError) -> [String: Any] {
        typealias Refusal = BrowserAgentCommands.Refusal
        let agent = try BrowserAgentCommands.agent(given)
        let args = try BrowserAgentCommands.checked(command, raw)
        if command == "allow" { IntegratedBrowser.allow(agent.id) }
        guard !IntegratedBrowser.isStopped(agent.id) else { throw Refusal.stopped }
        try paces[agent.id, default: BrowserAgentPace()].count(command, now: now())
        paces = paces.filter { $0.key == agent.id || !IntegratedBrowser.tabs(of: $0.key).isEmpty || queues[$0.key] != nil }
        switch command {
        case "allow": return [:]
        case "tabs": return ["tabs": IntegratedBrowser.tabs(of: agent.id).map(\.facts)]
        case "open": return try await open(args["url"] as? String, for: agent)
        default: break
        }
        guard let tab = IntegratedBrowser.tabs(of: agent.id).first(where: { $0.id == args["tab"] as? String }) else {
            throw Refusal.unknownTab
        }
        guard !tab.paused else { throw Refusal.paused }
        tab.touch(agent)
        if BrowserAgentCommands.input.contains(command) { throw Refusal.input }
        if command == "close" {
            tab.close()
            return [:]
        }
        let result = try await work(command, on: tab, with: args)
        // The person may have stopped the agent, closed the tab or taken it over while the call ran.
        if IntegratedBrowser.isStopped(agent.id) { throw Refusal.stopped }
        guard tab.isOpen else { throw Refusal.unknownTab }
        guard !tab.paused else { throw Refusal.paused }
        return result
    }

    private func address(_ value: String) throws(BrowserAgentError) -> URL {
        guard let url = URL(string: value), IntegratedBrowser.permitsAgent(url) else {
            throw BrowserAgentCommands.Refusal.address
        }
        return url
    }

    private func open(_ value: String?, for agent: BrowserAgent) async throws(BrowserAgentError) -> [String: Any] {
        var url: URL?
        if let value { url = try address(value) }
        let tab = try IntegratedBrowser.openForAgent(agent)
        guard let url else { return tab.facts }
        guard await tab.load(url) else {
            // An open that fails leaves no tab behind.
            tab.close()
            if IntegratedBrowser.isStopped(agent.id) { throw BrowserAgentCommands.Refusal.stopped }
            throw BrowserAgentError(code: "failed", message: "The browser could not open a tab.")
        }
        await tab.settle(load)
        if IntegratedBrowser.isStopped(agent.id) { throw BrowserAgentCommands.Refusal.stopped }
        guard tab.isOpen else { throw BrowserAgentCommands.Refusal.unknownTab }
        return tab.facts
    }

    private func work(
        _ command: String, on tab: IntegratedBrowser.AgentTab, with args: [String: Any]
    ) async throws(BrowserAgentError) -> [String: Any] {
        typealias Refusal = BrowserAgentCommands.Refusal
        if command == "navigate" {
            if let value = args["url"] as? String {
                let url = try address(value)
                guard await tab.load(url) else { throw Refusal.failed }
            } else if let way = args["to"] as? String {
                await tab.go(way)
            }
            await tab.settle(load)
            return tab.facts
        }
        guard tab.status != "unavailable" else { throw Refusal.unopened }
        guard let view = tab.view else { throw Refusal.blank }
        let page = BrowserAgentPage(view: view, document: tab.documents)
        let limit = BrowserAgentCommands.integer(args["max_chars"]) ?? 20_000
        let ref = (args["ref"] as? String).flatMap { Int($0.dropFirst("ref_".count)) }
        // Of the page that was read, not of one that came while it was.
        let from: [String: Any] = ["url": tab.url, "title": tab.title]
        switch command {
        case "read":
            let read = try await page.read(interactive: args["filter"] as? String == "interactive", root: ref, limit: limit)
            return from.merging(read) { $1 }
        case "text":
            return from.merging(try await page.text(limit: limit)) { $1 }
        case "screenshot":
            let picture = try await page.screenshot(scale: BrowserAgentCommands.fraction(args["scale"]) ?? 1)
            return ["url": tab.url, "width": picture.width, "height": picture.height, "data": picture.png.base64EncodedString()]
        case "scroll":
            let point = BrowserAgentCommands.integer(args["x"]).flatMap { x in
                BrowserAgentCommands.integer(args["y"]).map { y in (x: x, y: y) }
            }
            try await page.scroll(args["direction"] as? String ?? "down",
                                  steps: BrowserAgentCommands.integer(args["amount"]) ?? 3, ref: ref, at: point)
            return ["url": tab.url]
        default: throw Refusal.command
        }
    }
}
#endif
