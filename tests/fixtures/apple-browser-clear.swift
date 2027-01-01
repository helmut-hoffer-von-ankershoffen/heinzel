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
        // The Python test gives every run its own guest store, never the app's.
        IntegratedBrowser.storeID = UUID(uuidString: ProcessInfo.processInfo.environment["GUEST_STORE"]!)!
        if arguments.count == 2 {
            try await restart(arguments[1])
            return
        }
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

    /// Two synthetic pages exercise the real WebKit opener and close callbacks without an account.
    @MainActor
    static func popup(in browser: IntegratedBrowser, guest: WKWebView, opener: String,
                      workspace: WKWebView, endpoint: Endpoint, initialURL: String) async throws {
        func send(_ action: String, tab: String = "") async -> [String: Any] {
            await browser.handle(["action": action, "tab": tab], in: workspace, excluding: endpoint)
        }
        NSApplication.shared.setActivationPolicy(.prohibited)
        let window = NSWindow(contentRect: CGRect(x: -4000, y: -4000, width: 800, height: 600),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = workspace
        defer { window.contentView = nil }
        _ = await send("select-tab", tab: opener)
        _ = await browser.handle(["action": "layout", "bounds": ["x": CGFloat(0), "y": CGFloat(0),
                                  "width": CGFloat(600), "height": CGFloat(400)]],
                                 in: workspace, excluding: endpoint)
        let start = URL(string: "https://start.example/")!
        guest.loadSimulatedRequest(URLRequest(url: start), responseHTML: "<title>Start</title>")
        for _ in 0..<200 where guest.title != "Start" || guest.isLoading {
            try await Task.sleep(for: .milliseconds(25))
        }
        precondition(guest.title == "Start" && !guest.isHidden, "the personal tab must be visible")
        let previous = Set(workspace.subviews.map(ObjectIdentifier.init))
        _ = try await guest.evaluateJavaScript("""
            window.addEventListener("message", e => {
                if (e.source === window.child && e.origin === "https://provider.example" && e.data === "finished")
                    document.title = "Returned";
            });
            addEventListener("click", () => {
                window.child = window.open("\(initialURL)", "signin");
                document.title = window.child ? "Opened" : "Blocked";
            });
            """)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = NSEvent.mouseEvent(with: type, location: guest.convert(NSPoint(x: 30, y: 30), to: nil),
                modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                context: nil, eventNumber: 1, clickCount: 1, pressure: 1)!
            if type == .leftMouseDown { guest.mouseDown(with: event) } else { guest.mouseUp(with: event) }
        }
        for _ in 0..<120 where guest.title == "Start" { try await Task.sleep(for: .milliseconds(25)) }
        precondition(guest.title != "Start", "click failed")
        precondition(guest.title == "Opened", "window.open should give the site a real child window")
        let active = await send("state")
        precondition((active["tabs"] as? [[String: Any]])?.count == 4 && guest.isHidden)
        // The reserved .example host can already have failed DNS and hidden the error page.
        // Identify the newly attached view independently of that race.
        let added = workspace.subviews.compactMap { $0 as? WKWebView }.filter { !previous.contains(ObjectIdentifier($0)) }
        precondition(added.count == 1 && (active["selected"] as? String) != opener)
        let child = added[0]
        if initialURL.isEmpty { precondition(!child.isHidden) }
        precondition(child.configuration.websiteDataStore === guest.configuration.websiteDataStore)
        precondition(child.configuration.defaultWebpagePreferences.isLockdownModeEnabled)
        precondition(child.configuration.userContentController === guest.configuration.userContentController)
        child.loadSimulatedRequest(URLRequest(url: URL(string: "https://provider.example/done")!), responseHTML: """
            <script>window.opener.postMessage("finished", "https://start.example"); window.close()</script>
            """)
        for _ in 0..<200 where guest.title != "Returned" || guest.isHidden {
            try await Task.sleep(for: .milliseconds(25))
        }
        let returned = await send("state")
        precondition(guest.title == "Returned" && !guest.isHidden && child.superview == nil,
                     "the callback should reach the original tab and the child should close")
        precondition(returned["selected"] as? String == opener && (returned["tabs"] as? [[String: Any]])?.count == 3)
    }

    @MainActor
    static func authenticatedNavigation(
        workspaceURL: String, target: String, wrongWorkspaceURL: String, blockedURL: String
    ) async throws {
        let endpoint = Endpoint(workspaceURL, loopback: true)!
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let workspace = WKWebView(frame: CGRect(x: 0, y: 0, width: 800, height: 600), configuration: configuration)
        let load = LoadWorkspace()
        workspace.navigationDelegate = load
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
        precondition(guest.configuration.websiteDataStore.identifier == IntegratedBrowser.storeID)
        precondition(guest.configuration.websiteDataStore !== WKWebsiteDataStore.default())
        precondition(guest.configuration.websiteDataStore !== workspace.configuration.websiteDataStore)
        precondition(guest.configuration.preferences.isElementFullscreenEnabled)

        // The app never restarts itself for an update over text a person left in a page (bead bc8p1).
        // A page that is slow to answer counts as in use, so a busy Mac gets time: the test is about what the page says.
        func inUse() async -> Bool? { await IntegratedBrowser.inUse(for: endpoint, typing: 0, limit: .seconds(30)) }
        for _ in 0..<200 where guest.isLoading { try await Task.sleep(for: .milliseconds(25)) }
        let untouched = await inUse()
        precondition(untouched == false, "an open page nobody uses held the app's own restart")
        var typed: Bool? = false
        for _ in 0..<100 where typed != true {
            // Again after a navigation that replaced the document meanwhile.
            _ = try? await guest.evaluateJavaScript("""
                if (!document.querySelector('textarea')) document.body.append(document.createElement('textarea'));
                document.querySelector('textarea').value = 'half a sentence'; void 0;
                """)
            typed = await inUse()
            if typed != true { try await Task.sleep(for: .milliseconds(25)) }
        }
        precondition(typed == true, "text left in a page did not hold the app's own restart")
        // Mail and chat sites write in an editable element, and some in a frame, whose text can't be read from here.
        func shows(_ html: String, focused: String? = nil) async throws -> Bool? {
            _ = try await guest.callAsyncJavaScript("""
                document.querySelectorAll('textarea, [data-probe]').forEach(old => old.remove());
                const box = document.createElement('div');
                box.dataset.probe = '';
                box.innerHTML = html;
                document.body.append(box);
                if (focused) box.querySelector(focused).focus();
                """, arguments: ["html": html, "focused": focused ?? ""], in: nil, contentWorld: .defaultClient)
            return await inUse()
        }
        for (html, focused, used) in [
            ("<div contenteditable>half an email</div>", nil, true), ("<div contenteditable> <br></div>", nil, false),
            ("<div contenteditable=false>a text to read</div>", nil, false),
            ("<div contenteditable style='display: none'>a template</div>", nil, false),
            ("<iframe srcdoc='<textarea>'></iframe>", nil, false), ("<iframe srcdoc='<textarea>'></iframe>", "iframe", true),
            ("<button>Send</button>", "button", false),
        ] as [(String, String?, Bool)] {
            let held = try await shows(html, focused: focused)
            precondition(held == used, "\(html), focused \(focused ?? "nothing"): \(String(describing: held))")
        }
        _ = try await shows("")
        // A remote workspace never learns any of it, neither from the question nor from the list of tabs.
        for remote in ["https://workspace.example.com", "https://127.0.0.1"] {
            let refused = await IntegratedBrowser.inUse(for: Endpoint(remote)!, typing: 0)
            precondition(refused == nil, "a remote workspace was told whether this Mac is in use")
        }
        let listed = await browser.handle(["action": "tabs"], in: workspace, excluding: endpoint)
        precondition(listed["inUse"] == nil && (listed["tabs"] as? [[String: Any]])?.count == 3)
        // A page stuck in a script counts as in use within the limit, and leaves the list of tabs answering at once.
        _ = try? await guest.evaluateJavaScript("document.querySelector('textarea')?.remove(); void 0;")
        guest.evaluateJavaScript("const end = Date.now() + 3000; while (Date.now() < end); void 0;", completionHandler: nil)
        let clock = ContinuousClock()
        let asked = clock.now
        let stuck = await IntegratedBrowser.inUse(for: endpoint, typing: 0, limit: .milliseconds(200))
        let still = await IntegratedBrowser.inUse(for: endpoint, typing: 0, limit: .seconds(10))
        _ = await browser.handle(["action": "tabs"], in: workspace, excluding: endpoint)
        precondition(stuck == true && still == true && clock.now - asked < .seconds(2), "a stuck page blocked the answer")
        var freed = await inUse()
        for _ in 0..<200 where freed != false {
            try await Task.sleep(for: .milliseconds(50))
            freed = await inUse()
        }
        precondition(freed == false, "a page that answers again still counted as in use")

        for initialURL in ["", "https://provider.example/start"] {
            try await popup(in: browser, guest: guest, opener: linkedTabs[0]["id"] as! String,
                            workspace: workspace, endpoint: endpoint, initialURL: initialURL)
        }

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
        // A page that cannot open keeps its address for "Open in default browser".
        _ = await browser.handle(["action": "new-tab"], in: workspace, excluding: endpoint)
        _ = await browser.handle(["action": "layout", "bounds": ["x": CGFloat(0), "y": CGFloat(0),
                                                                "width": CGFloat(100), "height": CGFloat(100)]],
                                 in: workspace, excluding: endpoint)
        let unreachable = "https://no-such-host.example.com/page"
        var failed = await navigate(unreachable, excluding: endpoint)
        for _ in 0..<200 where failed["status"] as? String != "unavailable" {
            try await Task.sleep(for: .milliseconds(25))
            failed = await browser.handle(["action": "state"], in: workspace, excluding: endpoint)
        }
        precondition(failed["status"] as? String == "unavailable", "\(failed)")
        precondition(failed["url"] as? String == unreachable, "the failed address was lost: \(failed)")
        precondition((failed["tabs"] as! [[String: Any]]).last?["url"] as? String == unreachable)
        precondition(browser.externalTarget()?.url.absoluteString == unreachable, "no way out of a failed page")
        let again = await browser.handle(["action": "reload"], in: workspace, excluding: endpoint)
        precondition(again["url"] as? String == unreachable, "Reload left the failed address: \(again)")
        let refused = await navigate(blockedURL, excluding: endpoint)
        precondition(refused["url"] == nil && browser.externalTarget() == nil, "a refused address was offered: \(refused)")
        browser.reset()
    }

    static let signIn = "hz-fixture-sign-in"

    /// WebKit's network process writes the cookie file seconds after the call returns, and ending the probe does
    /// not flush it, so a step ends only once the file on disk says what the next process must find.
    @MainActor
    static func waitForCookieFile(holdsSignIn: Bool) async throws {
        let store = URL.libraryDirectory.appending(path: "WebKit/\(ProcessInfo.processInfo.processName)")
            .appending(path: "WebsiteDataStore/\(IntegratedBrowser.storeID.uuidString.lowercased())")
        let file = store.appending(path: "Cookies/Cookies.binarycookies")
        let deadline = ContinuousClock.now + .seconds(40)  // on a busy Mac 10 s were too short; the test ends the step at 50
        while ((try? Data(contentsOf: file))?.range(of: Data(signIn.utf8)) != nil) != holdsSignIn {
            precondition(ContinuousClock.now < deadline,
                         "WebKit did not write the cookie file (sign-in expected: \(holdsSignIn)): \(file.path)")
            try await Task.sleep(for: .milliseconds(50))
        }
    }

    /// Run as separate processes on one store: a sign-in outlives the app, and Clear ends it even before the
    /// restarted app opened any page.
    @MainActor
    static func restart(_ step: String) async throws {
        // Removing a store needs it unopened, so only the other steps open it.
        if step == "remove" {
            _ = WKWebsiteDataStore.nonPersistent()  // WebKit crashes on a remove before it is initialized.
            return try await WKWebsiteDataStore.remove(forIdentifier: IntegratedBrowser.storeID)
        }
        let store = IntegratedBrowser.guestStore()
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        switch step {
        case "sign-in":
            await store.httpCookieStore.setCookie(HTTPCookie(properties: [
                .domain: "example.com", .path: "/", .name: signIn, .value: "1", .secure: "TRUE",
                .expires: Date().addingTimeInterval(3600),
            ])!)
            try await waitForCookieFile(holdsSignIn: true)
        case "clear-after-restart":
            let kept = await store.httpCookieStore.allCookies()
            precondition(kept.contains { $0.name == signIn }, "the sign-in did not survive a restart")
            let endpoint = Endpoint("https://workspace.example.com")!
            let workspaceConfiguration = WKWebViewConfiguration()
            workspaceConfiguration.websiteDataStore = .nonPersistent()
            let workspace = WKWebView(frame: .zero, configuration: workspaceConfiguration)
            let rejectNavigation = RejectWorkspaceNavigation()
            workspace.navigationDelegate = rejectNavigation
            let state = await IntegratedBrowser().handle(["action": "clear"], in: workspace, excluding: endpoint)
            precondition(state["notice"] == nil, "Clear reported a failure: \(state)")
            try await waitForCookieFile(holdsSignIn: false)
        case "signed-out":
            let left = await store.httpCookieStore.allCookies()
            let records = await store.dataRecords(ofTypes: types)
            precondition(left.isEmpty && records.isEmpty, "Clear did not end the sign-in for the next run")
        default: fatalError("unknown step \(step)")
        }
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
