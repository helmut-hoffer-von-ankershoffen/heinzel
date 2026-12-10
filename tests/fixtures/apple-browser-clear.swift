import Foundation
import WebKit

@MainActor
final class RejectWorkspaceNavigation: NSObject, WKNavigationDelegate {
    func webView(_ _: WKWebView, decidePolicyFor _: WKNavigationAction) async -> WKNavigationActionPolicy {
        .cancel
    }

    func webView(_ _: WKWebView, decidePolicyFor _: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        .cancel
    }
}

@MainActor
final class LoadWorkspace: NSObject, WKNavigationDelegate {
    private var loaded: CheckedContinuation<Void, Never>?
    private var expected: URL?

    func run(in view: WKWebView, url: URL) async {
        expected = url
        view.navigationDelegate = self
        await withCheckedContinuation { continuation in
            loaded = continuation
            view.load(URLRequest(url: url))
        }
    }

    func webView(_ _: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        allowsFixture(action.request.url) ? .allow : .cancel
    }

    func webView(_ _: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        allowsFixture(response.response.url) ? .allow : .cancel
    }

    private func allowsFixture(_ url: URL?) -> Bool {
        guard let url, let expected else { return false }
        return url.scheme == "http" && url.host == "127.0.0.1" && url.port == expected.port
            && (url.path.isEmpty || url.path == "/") && url.query == nil
    }

    func webView(_ _: WKWebView, didFinish _: WKNavigation!) {
        loaded?.resume()
        loaded = nil
    }
}

@main
struct BrowserClearProbe {
    @MainActor static func main() async throws {
        let arguments = CommandLine.arguments
        if arguments.count == 5 {
            try await authenticatedNavigation(
                workspaceURL: arguments[1], target: arguments[2],
                wrongWorkspaceURL: arguments[3], blockedURL: arguments[4]
            )
            return
        }
        let endpoint = Endpoint("https://workspace.example.com")!
        // The Mac pane presents the matching desktop Chrome, with no WebKit Safari or app token (2ydlu).
        let agent = BrowserIdentity.guestUserAgent ?? ""
        precondition(agent == "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/"
                     + "\(BrowserIdentity.chromeMajor).0.0.0 Safari/537.36", agent)
        precondition(!agent.contains("Heinzel") && !agent.contains("Version/") && !agent.contains("Electron"))
        func target(_ value: String, revision: Int = 1, ready: Bool = true) -> IntegratedBrowser.ExternalTarget? {
            IntegratedBrowser.externalTarget(url: URL(string: value), revision: revision, ready: ready, endpoint: endpoint)
        }
        let current = target("https://example.com/page")!
        precondition(target("https://example.com/page") == current)
        precondition(target("https://example.com/page", revision: 2) != current)
        precondition(target("https://example.com/other") != current)
        precondition(target("https://example.com/page", ready: false) == nil)
        for value in ["https://workspace.example.com/a", "https://localhost/a", "https://10.0.0.1/a",
                      "http://example.com/a", "https://user:pass@example.com/a", "https://example.com:8443/a"] {
            precondition(target(value) == nil)
        }
        let otherPort = Endpoint("https://workspace.example.com:8443")!
        precondition(!IntegratedBrowser.permits(URL(string: "https://workspace.example.com/")!, excluding: otherPort))
        // A click that asks for a new window (target=_blank, window.open) loads in the pane instead of vanishing.
        func window(_ value: String?) -> URL? {
            IntegratedBrowser.newWindowDestination(value.flatMap { URL(string: $0) }, excluding: endpoint)
        }
        precondition(window("https://hardfelt.substack.com/p/post") == URL(string: "https://hardfelt.substack.com/p/post"))
        for value in [nil, "about:blank", "https://workspace.example.com/a", "http://example.com/", "javascript:alert(1)",
                      "file:///etc/passwd", "https://localhost/a", "https://example.com:8443/a"] {
            precondition(window(value) == nil, "\(value ?? "nil") must not open")
        }
        precondition(IntegratedBrowser.newWindowDestination(URL(string: "https://example.com/"), excluding: nil) == nil)
        // It opens a new tab (the page being read stays) until the pane's eight tabs are used.
        precondition(IntegratedBrowser.opensNewTab(tabCount: 1) && IntegratedBrowser.opensNewTab(tabCount: 7))
        precondition(!IntegratedBrowser.opensNewTab(tabCount: 8))
        await tabCommands(endpoint)
        let dns = BoundedGuestDNS()
        let unblock = DispatchSemaphore(value: 0)
        let delayed = await dns.resolve("example.com", timeout: .milliseconds(30)) { _ in
            unblock.wait()
            return true
        }
        precondition(!delayed && dns.busy)
        let concurrent = await dns.resolve("example.com") { _ in fatalError("lookup overlapped") }
        precondition(!concurrent)
        unblock.signal()
        for _ in 0..<100 where dns.busy { try? await Task.sleep(for: .milliseconds(2)) }
        precondition(!dns.busy)
        let fresh = await dns.resolve("example.com") { _ in true }
        precondition(fresh)
        let clear = GuestDataClear<String>()
        var guest = "guest"
        let workspace = "workspace-token"
        var started = false
        var resume: CheckedContinuation<Bool, Never>?
        let first = Task { @MainActor in
            await clear.run {
                let previous = guest
                guest = "detached"
                return previous
            } erase: { store in
                precondition(store == "guest" && guest == "detached")
                return await withCheckedContinuation { resume = $0; started = true }
            }
        }
        while !started { await Task.yield() }
        precondition(clear.clearing)
        let duplicate = await clear.run { "wrong" } erase: { _ in fatalError("concurrent wipe") }
        precondition(!duplicate && guest == "detached" && workspace == "workspace-token")
        resume?.resume(returning: false)
        let failed = await first.value
        precondition(!failed && !clear.clearing)
        let retried = await clear.run { nil } erase: { $0 == "guest" }
        precondition(retried && !clear.clearing && workspace == "workspace-token")
        let empty = await clear.run { nil } erase: { _ in fatalError("empty store") }
        precondition(empty && !clear.clearing)
    }

    @MainActor
    static func authenticatedNavigation(
        workspaceURL: String, target: String, wrongWorkspaceURL: String, blockedURL: String
    ) async throws {
        let endpoint = Endpoint(workspaceURL, loopback: true)!
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let workspace = WKWebView(frame: .zero, configuration: configuration)
        let load = LoadWorkspace()
        await load.run(in: workspace, url: endpoint.origin)

        let browser = IntegratedBrowser()
        func navigate(_ target: String, excluding endpoint: Endpoint) async -> [String: Any] {
            await browser.handle(["action": "navigate", "url": target], in: workspace, excluding: endpoint)
        }
        func guestViews() -> [WKWebView] { workspace.subviews.compactMap { $0 as? WKWebView } }

        let missing = await navigate(target, excluding: endpoint)
        precondition(missing["status"] as? String == "unavailable" && guestViews().isEmpty)
        _ = try await workspace.evaluateJavaScript("sessionStorage.setItem('hz.token', 'wrong')")
        let rejected = await navigate(target, excluding: endpoint)
        precondition(rejected["status"] as? String == "unavailable" && guestViews().isEmpty)
        _ = try await workspace.evaluateJavaScript("sessionStorage.setItem('hz.token', 'fallback')")
        let fallback = await navigate(target, excluding: endpoint)
        precondition(fallback["status"] as? String == "unavailable" && guestViews().isEmpty)
        _ = try await workspace.evaluateJavaScript("sessionStorage.setItem('hz.token', 'fixture')")
        let wrongOrigin = Endpoint(wrongWorkspaceURL)!
        let obsolete = await navigate(target, excluding: wrongOrigin)
        precondition(obsolete["status"] as? String == "unavailable" && guestViews().isEmpty)

        let blocked = await navigate(blockedURL, excluding: endpoint)
        precondition(blocked["status"] as? String == "unavailable" && guestViews().isEmpty)
        _ = await navigate(target, excluding: endpoint)
        precondition(guestViews().count == 1, "The authenticated flagless workspace should start a guest")
        let guest = guestViews()[0]
        // A new tab that comes with an address (a bookmark, a link) opens that page, not an empty tab (bead 279a7).
        let linked = await browser.handle(["action": "new-tab", "url": target], in: workspace, excluding: endpoint)
        let linkedTabs = linked["tabs"] as! [[String: Any]]
        precondition(linkedTabs.count == 2 && linked["selected"] as? String == linkedTabs[1]["id"] as? String,
                     "new-tab with an address selects a second tab: \(linked)")
        precondition(linked["status"] as? String != "empty" && linked["status"] as? String != "unavailable",
                     "new-tab with an address starts loading it: \(linked)")
        let plain = await browser.handle(["action": "new-tab"], in: workspace, excluding: endpoint)
        precondition((plain["tabs"] as! [[String: Any]]).count == 3 && plain["status"] as? String == "empty")
        precondition(!guest.configuration.websiteDataStore.isPersistent)
        precondition(guest.configuration.websiteDataStore !== workspace.configuration.websiteDataStore)
        precondition(guest.configuration.preferences.isElementFullscreenEnabled)

        // Real WebKit erasure (4izw): Clear removes the guest's records and keeps the workspace's session.
        let guestStore = guest.configuration.websiteDataStore
        let workspaceStore = workspace.configuration.websiteDataStore
        func cookie(_ name: String) -> HTTPCookie {
            HTTPCookie(properties: [.domain: "example.com", .path: "/", .name: name, .value: "1",
                                    .expires: Date().addingTimeInterval(3600)])!
        }
        await guestStore.httpCookieStore.setCookie(cookie("guest"))
        await workspaceStore.httpCookieStore.setCookie(cookie("workspace"))
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        let stored = await guestStore.dataRecords(ofTypes: types)
        precondition(!stored.isEmpty, "the guest cookie was not stored")
        let cleared = await browser.handle(["action": "clear"], in: workspace, excluding: endpoint)
        precondition(cleared["notice"] == nil, "Clear reported a failure: \(cleared)")
        let remaining = await guestStore.dataRecords(ofTypes: types)
        precondition(remaining.isEmpty, "guest records survived Clear")
        precondition(guestViews().isEmpty)
        let kept = await workspaceStore.httpCookieStore.allCookies()
        precondition(kept.contains { $0.name == "workspace" }, "Clear removed the workspace's cookie")
        let token = try await workspace.evaluateJavaScript("sessionStorage.getItem('hz.token')") as? String
        precondition(token == "fixture", "Clear removed the workspace's credential")
        browser.reset()
    }

    @MainActor
    static func tabCommands(_ endpoint: Endpoint) async {
        let browser = IntegratedBrowser()
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let workspace = WKWebView(frame: .zero, configuration: configuration)
        let rejectNavigation = RejectWorkspaceNavigation()
        workspace.navigationDelegate = rejectNavigation
        let store = workspace.configuration.websiteDataStore
        let workspaceSubviews = workspace.subviews.map(ObjectIdentifier.init)
        func command(_ action: String, _ tab: String? = nil) async -> [String: Any] {
            var request: [String: Any] = ["action": action]
            if let tab { request["tab"] = tab }
            return await browser.handle(request, in: workspace, excluding: endpoint)
        }
        func ids(_ state: [String: Any]) -> [String] {
            let tabs = state["tabs"] as! [[String: Any]]
            return tabs.map { $0["id"] as! String }
        }
        let empty = await command("tabs")
        precondition(ids(empty).isEmpty)
        let first = await command("new-tab")
        let firstID = ids(first)[0]
        let second = await command("new-tab")
        let secondID = ids(second)[1]
        precondition(firstID != secondID && second["selected"] as? String == secondID)
        let missing = await command("select-tab", "unknown")
        precondition(missing["selected"] as? String == secondID)
        let selected = await command("select-tab", firstID)
        precondition(selected["selected"] as? String == firstID)
        let closed = await command("close-tab", firstID)
        precondition(ids(closed) == [secondID] && closed["selected"] as? String == secondID)
        for _ in 0..<8 { _ = await command("new-tab") }
        let bounded = await command("tabs")
        precondition(ids(bounded).count == 8)
        let cleared = await command("clear")
        precondition(ids(cleared).isEmpty && cleared["selected"] == nil && cleared["notice"] == nil)
        precondition(workspace.navigationDelegate === rejectNavigation)
        precondition(workspace.configuration.websiteDataStore === store && workspace.subviews.map(ObjectIdentifier.init) == workspaceSubviews)
    }
}
