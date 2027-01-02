import AppKit
import Foundation
import WebKit

/// The Mac app's browser for agents without the app: its bridge socket, its command engine and its real panes, with a
/// store kept in memory only and a website of the test behind a proxy of the test.
///
/// `probe ORIGIN SESSION_TOKEN PROXY_PORT` prints the token of its attach, then answers one JSON line for
/// each it reads: a command of the browser panel, or, with `probe`, what the test does in the person's place.

// Only here: the certificate of the test's own website, which no authority signed.
extension IntegratedBrowser {
    @objc(webView:didReceiveAuthenticationChallenge:completionHandler:)
    func trustFixture(
        _: WKWebView, _ challenge: URLAuthenticationChallenge,
        _ answer: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard challenge.protectionSpace.host.hasSuffix(".fixture.example"), let trust = challenge.protectionSpace.serverTrust else {
            return answer(.performDefaultHandling, nil)
        }
        answer(.useCredential, URLCredential(trust: trust))
    }
}

@MainActor
private final class Loaded: NSObject, WKNavigationDelegate {
    var done: CheckedContinuation<Void, Error>?
    func webView(_: WKWebView, didFinish _: WKNavigation!) { done?.resume(); done = nil }
    func webView(_: WKWebView, didFailProvisionalNavigation _: WKNavigation!, withError error: Error) {
        done?.resume(throwing: error); done = nil
    }
    func webView(_: WKWebView, didFail _: WKNavigation!, withError error: Error) {
        done?.resume(throwing: error); done = nil
    }
}

@main
@MainActor
struct BrowserAgentProbe {
    static func main() async throws {
        let arguments = CommandLine.arguments
        NSApplication.shared.setActivationPolicy(.prohibited)
        IntegratedBrowser.storeID = nil
        IntegratedBrowser.keepAgentsOff = { _ in }  // no preference of anybody's is written
        guard !IntegratedBrowser.guestStore().isPersistent else { fatalError("the test would keep a store") }
        let endpoint = Endpoint("\(arguments[1])/#token=\(arguments[2])", loopback: true)!
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 900, height: 700), styleMask: [.borderless],
                              backing: .buffered, defer: false)
        let workspace = WKWebView(frame: CGRect(x: 0, y: 0, width: 900, height: 700), configuration: configuration)
        window.contentView = workspace
        let loaded = Loaded()
        workspace.navigationDelegate = loaded
        try await withCheckedThrowingContinuation { continuation in
            loaded.done = continuation
            workspace.load(URLRequest(url: endpoint.origin))
        }
        guard try await workspace.evaluateJavaScript("document.title") as? String == "Workspace" else {
            FileHandle.standardError.write(Data("Fixture workspace did not load.\n".utf8))
            return
        }
        _ = try await workspace.evaluateJavaScript("sessionStorage.setItem('hz.token', '\(arguments[2])')")

        var browser: IntegratedBrowser? = IntegratedBrowser()
        var fixture = ProxyConfiguration(httpCONNECTProxy: .hostPort(host: "127.0.0.1", port: .init(arguments[3])!))
        fixture.allowFailover = false
        browser?.fixtureProxy = fixture
        // Every ordinary first navigation must work even when constructing the unrelated broker would fail.
        browser?.fixtureMakeBroker = { _ in throw URLError(.cannotConnectToHost) }
        let taker = BrowserAgentTaker(load: .seconds(8))
        let socket = ChromeCookieSocket(place: "tabs", taker: { taker })
        print(socket.offer())
        fflush(stdout)
        let lines = AsyncStream<String> { stream in
            Thread { while let line = readLine() { stream.yield(line) }; stream.finish() }.start()
        }
        for await line in lines {
            guard let request = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] else { continue }
            var answer: [String: Any] = [:]
            switch request["probe"] as? String {
            case nil: answer = await browser?.handle(request, in: workspace, excluding: endpoint) ?? [:]
            case "load-events":
                answer = ["events": browser?.fixtureLoadEvents ?? []]
            case "invalid-session":
                _ = try await workspace.evaluateJavaScript("sessionStorage.setItem('hz.token', 'invalid')")
            case "closed-broker":
                browser?.fixtureProxy = nil
                browser?.fixtureMakeBroker = { host in
                    let broker = try BrowserNetwork(deniedHost: host)
                    broker.close()
                    return broker
                }
            case "connect":
                socket.connect(origin: endpoint.origin)
                for _ in 0..<200 where !socket.isOpen { try await Task.sleep(for: .milliseconds(25)) }
                answer = ["open": socket.isOpen]
            case "sign-in":
                // What an import leaves in the browser's store.
                await IntegratedBrowser.guestStore().httpCookieStore.setCookie(HTTPCookie(properties: [
                    .domain: "mail.fixture.example", .path: "/", .name: "session", .value: "wren", .secure: "TRUE",
                    .init("HttpOnly"): "TRUE",
                ])!)
            case "page":
                // In the page's own world, as its scripts run and as a person's typing ends up.
                let result = try? await view(request, in: workspace)?.evaluateJavaScript(request["script"] as! String)
                answer = ["result": result ?? NSNull()]
            case "press", "key":
                guard let page = view(request, in: workspace) else { break }
                window.makeFirstResponder(page)
                if request["probe"] as? String == "press" {
                    let at = page.convert(CGPoint(x: 300, y: 300), to: nil)
                    // A window that is never shown passes no mouse event on: this is what it does with one.
                    workspace.hitTest(workspace.convert(at, from: nil))?.mouseDown(with: NSEvent.mouseEvent(
                        with: .leftMouseDown, location: at, modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber,
                        context: nil, eventNumber: 1, clickCount: 1, pressure: 1)!)
                } else {
                    window.sendEvent(NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
                                                      windowNumber: window.windowNumber, context: nil, characters: "a",
                                                      charactersIgnoringModifiers: "a", isARepeat: false, keyCode: 0)!)
                }
            case "no-window":  // the app's window took its pane with it
                browser = nil
            case "idle": IntegratedBrowser.agentIdle = .milliseconds(100)
            case "patience": BrowserAgentPage.patience = .milliseconds(500)
            case "pace": answer = pace()
            default: fatalError("unknown request \(line)")
            }
            print(String(decoding: try JSONSerialization.data(withJSONObject: answer), as: UTF8.self))
            fflush(stdout)
        }
    }

    /// The page at an address: the panel names tabs, and their views stand in the order the tabs were opened.
    static func view(_ request: [String: Any], in workspace: WKWebView) -> WKWebView? {
        workspace.subviews.compactMap { $0 as? WKWebView }.last { $0.url?.absoluteString == request["url"] as? String }
    }

    /// The desktop app's limits, on a clock of the test: 240 calls and 20 navigations in a minute.
    static func pace() -> [String: Any] {
        func refusal(_ pace: inout BrowserAgentPace, _ command: String, _ now: Double) -> String? {
            do { try pace.count(command, now: now); return nil } catch { return "\(error.code): \(error.message)" }
        }
        var calls = BrowserAgentPace(), opened = BrowserAgentPace()
        let first = (0..<240).compactMap { _ in refusal(&calls, "text", 100) }
        let pages = (0..<20).compactMap { _ in refusal(&opened, "open", 100) }
        return [
            "fine": first.isEmpty && pages.isEmpty,
            "call": refusal(&calls, "text", 130.5) ?? "", "navigation": refusal(&opened, "navigate", 130.5) ?? "",
            "reading": refusal(&opened, "text", 130.5) ?? "none", "later": refusal(&calls, "text", 160) ?? "none",
        ]
    }
}
