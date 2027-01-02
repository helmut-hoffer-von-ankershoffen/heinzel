import Network
import WebKit

@MainActor
private final class GuestLookupReply {
    private var continuation: CheckedContinuation<Bool, Never>?
    var timeout: Task<Void, Never>?

    init(_ continuation: CheckedContinuation<Bool, Never>) { self.continuation = continuation }
    func finish(_ result: Bool) {
        guard let continuation else { return }
        self.continuation = nil
        timeout?.cancel()
        timeout = nil
        continuation.resume(returning: result)
    }
}

/// A stalled resolver cannot delay a handoff or accumulate more outstanding lookups.
@MainActor
final class BoundedGuestDNS {
    private(set) var busy = false

    func resolve(_ host: String, timeout: Duration = .seconds(1),
                 lookup: @escaping @Sendable (String) -> Bool) async -> Bool {
        guard !busy else { return false }
        busy = true
        return await withCheckedContinuation { continuation in
            let reply = GuestLookupReply(continuation)
            reply.timeout = Task {
                do { try await Task.sleep(for: timeout) } catch { return }
                reply.finish(false)
            }
            Task {
                let result = await Task.detached { lookup(host) }.value
                busy = false
                reply.finish(result)
            }
        }
    }
}

/// Serializes a guest wipe and blocks new openings until its data store is finished.
@MainActor
final class GuestDataClear<Store> {
    private(set) var clearing = false
    private var retained: Store?

    func run(detach: () -> Store?, erase: @MainActor (Store) async -> Bool) async -> Bool {
        guard !clearing else { return false }
        clearing = true
        defer { clearing = false }
        if let detached = detach() { retained = detached }
        guard let retained else { return true }
        let success = await erase(retained)
        if success { self.retained = nil }
        return success
    }
}

@MainActor
private final class GuestBlank: NSObject, WKNavigationDelegate {
    private var pending: CheckedContinuation<Bool, Never>?
    private var timeout: Task<Void, Never>?
    private var navigation: WKNavigation?

    func run(_ view: WKWebView) async -> Bool {
        view.navigationDelegate = self
        view.uiDelegate = nil
        defer { view.navigationDelegate = nil }
        return await withCheckedContinuation { continuation in
            pending = continuation
            navigation = view.loadHTMLString("", baseURL: nil)
            guard navigation != nil else { finish(false); return }
            timeout = Task { [weak self] in
                do { try await Task.sleep(for: .seconds(3)) } catch { return }
                self?.finish(false)
            }
        }
    }

    private func finish(_ result: Bool) {
        guard let pending else { return }
        self.pending = nil
        timeout?.cancel()
        timeout = nil
        pending.resume(returning: result)
    }

    func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard pending != nil, action.targetFrame?.isMainFrame == true,
              action.request.url?.absoluteString == "about:blank" else { return .cancel }
        return .allow
    }

    func webView(_: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard pending != nil, response.isForMainFrame,
              response.response.url?.absoluteString == "about:blank" else { return .cancel }
        return .allow
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if navigation === self.navigation { finish(true) }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if navigation === self.navigation { finish(false) }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if navigation === self.navigation { finish(false) }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { finish(false) }
}

/// The agent a tab belongs to, as hz names it on the bridge: a Heinzel in a chat, or an outside agent.
struct BrowserAgent: Equatable, Sendable {
    let id: String
    let name: String
    let kind: String
}

/// Why an agent's browser call was not done: a code of the bridge and a sentence for the agent.
struct BrowserAgentError: Error, Equatable {
    let code: String
    let message: String
}

#if os(macOS)
/// Paint and hit-test the same region so the workspace controls receive clicks through the guest.
@MainActor
final class BrowserGuestView: WKWebView {
    private var cutout: CGRect?
    private var maskedBounds: CGRect?
    /// A press or a key of the person in this page. Agents send none of either, so every one of them is the person's.
    var personActs: (() -> Void)?

    override func mouseDown(with event: NSEvent) { personActs?(); super.mouseDown(with: event) }
    override func rightMouseDown(with event: NSEvent) { personActs?(); super.rightMouseDown(with: event) }
    override func otherMouseDown(with event: NSEvent) { personActs?(); super.otherMouseDown(with: event) }
    override func keyDown(with event: NSEvent) { personActs?(); super.keyDown(with: event) }
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if window?.firstResponder === self { personActs?() }
        return super.performKeyEquivalent(with: event)
    }

    func excludePlayer(_ rect: CGRect?) {
        guard rect != cutout || maskedBounds != bounds else { return }
        cutout = rect
        maskedBounds = bounds
        guard let rect, !rect.isEmpty else { layer?.mask = nil; return }
        wantsLayer = true
        let path = CGMutablePath()
        path.addRect(bounds)
        path.addRect(rect.intersection(bounds))
        let mask = CAShapeLayer()
        mask.frame = bounds
        mask.path = path
        mask.fillRule = .evenOdd
        layer?.mask = mask
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        if let cutout, cutout.contains(convert(point, from: superview)) { return nil }
        return super.hitTest(point)
    }
}
#else
private typealias BrowserGuestView = WKWebView
#endif

/// Owns the Browser panel's own WebKit session: kept across restarts, never the workspace's (ADR 0140).
@MainActor
final class IntegratedBrowser: NSObject, WKNavigationDelegate, WKUIDelegate {
    struct ExternalTarget: Equatable {
        let url: URL
        let revision: Int
    }
    fileprivate final class Tab {
        let id: String
        /// A site-created child can close itself. Its opener may have gone away in the meantime.
        var openerID: String?
        var popupLimit = false
        /// Set on a tab an agent opened (ADR 0162). It drives this one and never the person's.
        var agent: BrowserAgent?
        /// The person took the agent's tab over: its calls are refused until Hand back.
        var paused = false
        var idle: Task<Void, Never>?
        /// Counts the page's documents, so that what an agent read of one never names a part of the next.
        var documents = 0
        var view: WKWebView?
        var urlObservation: NSKeyValueObservation?
        var loadingObservation: NSKeyValueObservation?
        var fullscreenObservation: NSKeyValueObservation?
        var viewIdentity: UUID?
        var historyAttempt: Int?
        var navigationIdentity = NavigationIdentity<WKNavigation>()
        var status = "empty"
        /// The public address of a page that could not open here, for "Open in default browser".
        var failedURL: URL?
        /// The page's own icon as a small PNG `data:` address, read once the page loaded.
        var favicon: String?

        init(agent: BrowserAgent? = nil) {
            self.agent = agent
            id = agent == nil ? UUID().uuidString : String(format: "t-%08x", UInt32.random(in: .min ... .max))
        }
    }

    /// The person's own tabs; those of agents have their own limits (`openForAgent`) and never take the person's room.
    private static let maxTabs = 8
    /// Names the guest's persistent website data store inside this app's container. It is one store for every
    /// window and workspace; only "Clear browsing data" ends its sign-ins. Tests replace it with a random one.
    /// With none the store is kept in memory only.
    static var storeID: UUID! = UUID(uuidString: "6F0C3B52-9D0A-4C7E-9A57-2B8E4D1F7A10")!
    /// The open panes share that store, so a wipe covers all of them and its proxy must stay a live one.
    private static let panes = NSHashTable<IntegratedBrowser>.weakObjects()
    private static let guestClear = GuestDataClear<([WKWebView], WKWebsiteDataStore)>()
    private static var clearFailed = false
    private static var sharedStore: WKWebsiteDataStore?
    /// The one store object of `storeID`: tabs, the cookie hand-off, clear and the proxy all use this instance, so a
    /// write is seen by the open tabs (bead qb6uo). A new `storeID` (tests) makes a new one.
    static func guestStore() -> WKWebsiteDataStore {
        if let store = sharedStore, store.identifier == storeID { return store }
        let store = storeID.map { WKWebsiteDataStore(forIdentifier: $0) } ?? .nonPersistent()
        sharedStore = store
        return store
    }
    private var tabs: [Tab] = []
    private var personTabs: Int { tabs.count { $0.agent == nil } }
    /// Agents the person stopped: their calls are refused until hz says the person allowed them again.
    fileprivate static var stoppedAgents = Set<String>()
    private var selected: Tab?
    private var surface: WKWebView? { selected?.view }
    private var configuration: WKWebViewConfiguration?
    private var frame: CGRect?
    private var playerCutout: CGRect?
    private var network: BrowserNetwork?
    private var proxy: ProxyConfiguration?
    private var opening = false
    /// The proxy and the rules of this pane being made, for whichever of its tabs asked first.
    private var preparing: Task<WKWebViewConfiguration, Error>?
    private var generation = 0
    private var pageRevision = 0
    private var endpoint: Endpoint?
    private weak var workspace: WKWebView?
    private var emptyStatus = "empty"
    private var status: String { selected?.status ?? emptyStatus }

    #if BROWSER_AGENT_TEST_FIXTURE
    // Compiled only by the isolated WebKit probe. The app always uses the broker it started.
    var fixtureProxy: ProxyConfiguration?
    var fixtureMakeBroker: (String?) throws -> BrowserNetwork = BrowserNetwork.init
    private(set) var fixtureLoadEvents: [String] = []
    #endif

    private func recordLoad(_ stage: @autoclosure () -> String, error: Error? = nil) {
        #if BROWSER_AGENT_TEST_FIXTURE
        guard fixtureLoadEvents.count < 16 else { return }
        // Only fixed stage names, HTTP status, and framework domain/code. Never error descriptions or userInfo.
        let failure = error.map { $0 as NSError }
        fixtureLoadEvents.append(stage() + (failure.map { " \($0.domain) \($0.code)" } ?? ""))
        #endif
    }

    override init() {
        super.init()
        Self.panes.add(self)
    }

    func handle(_ request: [String: Any], in workspace: WKWebView, excluding endpoint: Endpoint) async -> [String: Any] {
        self.endpoint = endpoint
        self.workspace = workspace
        switch request["action"] as? String {
        case "new-tab":
            guard !Self.guestClear.clearing, !Self.clearFailed, personTabs < Self.maxTabs else { break }
            addTab()
            // A link or bookmark opens a tab on its page (the web app sends the address with the command, as the
            // desktop app's browser takes it); the new tab is the selected one, so this is a navigation of it.
            if let address = request["url"] as? String {
                return await handle(["action": "navigate", "url": address], in: workspace, excluding: endpoint)
            }
        case "select-tab":
            guard let id = request["tab"] as? String, let tab = tabs.first(where: { $0.id == id }) else { break }
            select(tab)
        case "close-tab":
            guard let id = request["tab"] as? String, let index = tabs.firstIndex(where: { $0.id == id }) else { break }
            remove(tabs[index])
        case "take-over", "hand-back":
            guard let tab = tabs.first(where: { $0.id == request["tab"] as? String }), tab.agent != nil else { break }
            if request["action"] as? String == "take-over" { takeOver(tab); break }
            tab.paused = false
            pageRevision &+= 1
            #if os(macOS)
            closeWhenIdle(tab)
            #endif
        case "stop-agent":
            guard let agent = tabs.first(where: { $0.id == request["tab"] as? String })?.agent else { break }
            Self.stoppedAgents.insert(agent.id)
            for pane in Self.panes.allObjects {
                for tab in pane.tabs where tab.agent?.id == agent.id { pane.remove(tab) }
            }
        #if os(macOS)
        case "agents":
            if endpoint.isThisMac, let on = request["on"] as? Bool { Self.letAgents(on) }
        #endif
        case "navigate":
            guard !opening, !Self.guestClear.clearing, !Self.clearFailed else { break }
            takeOver(selected)
            guard let value = request["url"] as? String, value.utf8.count <= 4096,
                  let url = URL(string: value), permits(url) else {
                surface?.stopLoading()
                markUnavailable()
                return state
            }
            let revision = generation
            opening = true
            await load(url, in: selected ?? addTab(), of: workspace, endpoint: endpoint)
            if revision == generation { opening = false }
        case "layout":
            guard let bounds = request["bounds"] as? [String: CGFloat],
                  let x = bounds["x"], let y = bounds["y"], let width = bounds["width"], let height = bounds["height"],
                  width > 0, height > 0 else { hide(); break }
            let frame = Self.surfaceFrame(
                CGRect(x: x, y: y, width: width, height: height), in: workspace
            )
            guard !frame.isEmpty, [frame.minX, frame.minY, frame.width, frame.height].allSatisfy(\.isFinite),
                  workspace.bounds.contains(frame) else { hide(); break }
            playerCutout = nil
            if let requested = request["playerCutout"] {
                guard let box = requested as? [String: CGFloat], let x = box["x"], let y = box["y"],
                      let width = box["width"], let height = box["height"],
                      [x, y, width, height].allSatisfy(\.isFinite), width > 0, height > 0 else { hide(); break }
                let overlap = Self.surfaceFrame(CGRect(x: x, y: y, width: width, height: height), in: workspace).intersection(frame)
                guard !overlap.isNull, !overlap.isEmpty else { hide(); break }
                playerCutout = overlap
            }
            self.frame = frame
            updateVisibility()
        case "hide": hide()
        case "close": reset()
        case "clear":
            let workspaceStore = workspace.configuration.websiteDataStore
            let cleared = await Self.guestClear.run {
                // Stop every guest and revoke its proxy before touching the store.
                let used = Self.panes.allObjects.filter { $0 !== self && ($0.configuration != nil || $0.opening || $0.preparing != nil) }
                let guests = ([self] + used).flatMap { $0.tabs.compactMap(\.view) }
                for pane in [self] + used { pane.reset() }
                // A retry finishes the wipe that failed. Otherwise the store is wiped even when no page was opened
                // since the app started: it holds the sign-ins of earlier runs.
                return Self.clearFailed ? nil : (guests, Self.guestStore())
            } erase: { pair in
                await Self.eraseGuests(pair, excluding: workspaceStore)
            }
            Self.clearFailed = !cleared
        case "back", "forward":
            guard let tab = selected else { break }
            takeOver(tab)
            move(tab, back: request["action"] as? String == "back")
        case "reload":
            takeOver(selected)
            // A failed page shows its own address, so Reload tries that address, not the page before it.
            if let tab = selected, tab.status == "unavailable", let url = tab.failedURL {
                return await handle(["action": "navigate", "url": url.absoluteString], in: workspace, excluding: endpoint)
            }
            pageRevision &+= 1
            if let selected { reload(selected) }
        default: break
        }

        return state
    }

    /// Load `url` in a tab, which gets its view here if it has none. False: it has none, and says so in its state.
    @discardableResult
    private func load(_ url: URL, in tab: Tab, of workspace: WKWebView, endpoint: Endpoint) async -> Bool {
        pageRevision &+= 1
        tab.status = "loading"
        tab.historyAttempt = nil
        let attempt = tab.navigationIdentity.begin(target: url)
        let revision = generation
        do {
            let view = try await browser(in: workspace, endpoint: endpoint, revision: revision, tab: tab)
            guard revision == generation, tabs.contains(where: { $0 === tab }) else { return false }
            let navigation = view.load(URLRequest(url: url))
            recordLoad(navigation == nil ? "navigation nil" : "navigation issued")
            tab.navigationIdentity.attach(navigation, to: attempt)
            if navigation == nil {
                tab.navigationIdentity.cancel(attempt)
                markUnavailable(tab, at: url)
            }
            return true
        } catch {
            recordLoad("preparation failed", error: error)
            if revision == generation {
                tab.navigationIdentity.cancel(attempt)
                markUnavailable(tab, at: url)
                updateVisibility()
            }
            return false
        }
    }

    private func move(_ tab: Tab, back: Bool) {
        guard let view = tab.view, back ? view.canGoBack : view.canGoForward else { return }
        pageRevision &+= 1
        let list = view.backForwardList
        let attempt = tab.navigationIdentity.begin(target: (back ? list.backItem : list.forwardItem)?.url)
        tab.historyAttempt = attempt
        tab.status = "loading"
        tab.navigationIdentity.attach(back ? view.goBack() : view.goForward(), to: attempt)
    }

    private func reload(_ tab: Tab) {
        guard let view = tab.view else { return }
        tab.status = "loading"
        tab.historyAttempt = nil
        let attempt = tab.navigationIdentity.begin(target: view.url)
        // `reload()` can return before WKWebView calls didStart; expose progress in this IPC reply.
        // Keep the returned navigation identity so a delayed callback from the replaced page cannot win.
        guard let navigation = view.reload() else {
            tab.navigationIdentity.cancel(attempt)
            return markUnavailable(tab, at: view.url)
        }
        tab.navigationIdentity.attach(navigation, to: attempt)
    }

    /// The person steers an agent's tab or uses its page: it is theirs until they hand it back, however long that takes.
    private func takeOver(_ tab: Tab?) {
        guard let tab, tab.agent != nil, !tab.paused else { return }
        tab.paused = true
        tab.idle?.cancel()
        pageRevision &+= 1
    }

    private func remove(_ tab: Tab) {
        guard let index = tabs.firstIndex(where: { $0 === tab }) else { return }
        tabs.remove(at: index)
        tab.idle?.cancel()
        detach(tab)
        pageRevision &+= 1
        for remaining in tabs { remaining.popupLimit = false }
        if selected === tab {
            let opener = tabs.first { $0.id == tab.openerID }
            select(opener ?? (tabs.isEmpty ? nil : tabs[min(index, tabs.count - 1)]))
        }
    }

    static func surfaceFrame(_ css: CGRect, in workspace: WKWebView) -> CGRect {
        #if os(macOS)
        let zoom = workspace.pageZoom
        let frame = css.applying(CGAffineTransform(scaleX: zoom, y: zoom))
        let top = workspace.isFlipped ? frame.minY : workspace.bounds.height - frame.maxY
        return CGRect(x: frame.minX, y: top, width: frame.width, height: frame.height)
        #else
        return css
        #endif
    }

    private static func eraseGuests(_ pair: ([WKWebView], WKWebsiteDataStore),
                                    excluding workspaceStore: WKWebsiteDataStore) async -> Bool {
        let (guests, store) = pair
        // Only the guest's own store is ever cleared, never the workspace's session or the app's default store.
        guard store.identifier == storeID, store !== workspaceStore else { return false }
        let blanks = guests.map { guest in Task { await GuestBlank().run(guest) } }
        var blanked = true
        for blank in blanks {
            let finished = await blank.value
            blanked = blanked && finished
        }
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        await store.removeData(ofTypes: types, modifiedSince: .distantPast)
        let remaining = await store.dataRecords(ofTypes: types)
        return blanked && remaining.isEmpty
    }

    private var state: [String: Any] {
        var result: [String: Any] = [
            "status": status, "revision": pageRevision,
            "canGoBack": surface?.canGoBack == true, "canGoForward": surface?.canGoForward == true,
        ]
        result["tabs"] = tabs.map { tab in
            var entry = [
                "id": tab.id, "owner": tab.agent.map { "agent:\($0.id)" } ?? "person", "selected": tab === selected, "status": tab.status,
                "url": address(of: tab)?.absoluteString ?? "",
                "title": tab.status == "unavailable" ? "" : String((tab.view?.title ?? "").prefix(200)),
            ] as [String: Any]
            if tab.status != "unavailable", let favicon = tab.favicon { entry["favicon"] = favicon }
            if let agent = tab.agent {
                entry["agent"] = ["name": agent.name, "kind": agent.kind]
                entry["paused"] = tab.paused
            }
            return entry
        }
        if let selected { result["selected"] = selected.id }
        if let selected, let url = address(of: selected) { result["url"] = url.absoluteString }
        if let browser = DefaultBrowser.current() { result["externalBrowser"] = browser }
        if selected?.popupLimit == true { result["notice"] = "popup-limit" }
        if Self.clearFailed { result["notice"] = "clear-failed" }
        #if os(iOS)
        if safariTarget() != nil { result["canOpenSafari"] = true }
        #endif
        #if os(macOS)
        if endpoint?.isThisMac == true { result["agents"] = !Self.agentsOff }
        #endif
        return result
    }

    func reset() {
        generation += 1
        pageRevision &+= 1
        opening = false
        preparing = nil
        for tab in tabs { tab.idle?.cancel(); detach(tab) }
        tabs.removeAll()
        selected = nil
        frame = nil
        network?.close()
        network = nil
        configuration = nil
        if proxy != nil {
            proxy = nil
            // Another window's guests must not be left on this pane's closed proxy. With none left the closed one
            // stays: a request without a new pane fails instead of going out directly.
            if let other = Self.panes.allObjects.compactMap(\.proxy).first { Self.guestStore().proxyConfigurations = [other] }
        }
        emptyStatus = "empty"
    }

    #if os(macOS)
    /// Pages asked whether they are in use that never answered: one stuck in a script is not asked again.
    private static let unanswered = NSHashTable<WKWebView>.weakObjects()

    /// `inUse` for a workspace's page: only this Mac's own workspace, which updates the app, may know; nil, with nothing
    /// looked at, for any other.
    static func inUse(for endpoint: Endpoint, typing window: TimeInterval = 120,
                      limit: Duration = .seconds(2)) async -> Bool? {
        guard endpoint.isThisMac else { return nil }
        return await inUse(typing: window, limit: limit)
    }

    /// Whether a restart of the app would cut something short that the workspace's page cannot see: someone typing in
    /// the app, text left in one of its windows, or in any built-in browser a page that plays or holds edited fields.
    /// A page that does not answer within `limit` counts as in use.
    static func inUse(typing window: TimeInterval = 120, limit: Duration = .seconds(2)) async -> Bool {
        if NSApp?.isActive == true,
           CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: .keyDown) < window { return true }
        let texts = (NSApp?.windows ?? []).compactMap { $0.isVisible ? $0.firstResponder as? NSTextView : nil }
        if texts.contains(where: { $0.isEditable && !$0.string.isEmpty }) { return true }
        for view in panes.allObjects.flatMap({ $0.tabs.compactMap(\.view) }) where await inUse(view, limit: limit) {
            return true
        }
        return false
    }

    private static func inUse(_ view: WKWebView, limit: Duration) async -> Bool {
        guard !unanswered.contains(view) else { return true }
        return await withCheckedContinuation { continuation in
            let reply = GuestLookupReply(continuation)
            reply.timeout = Task {
                do { try await Task.sleep(for: limit) } catch { return }
                unanswered.add(view)
                reply.finish(true)
            }
            Task {
                let used = await holdsWork(view)
                unanswered.remove(view)
                reply.finish(used)
            }
        }
    }

    private static func holdsWork(_ view: WKWebView) async -> Bool {
        if await view.requestMediaPlaybackState() == .playing { return true }
        // Mail and chat sites write in a `contenteditable`. What stands in a frame can't be read from here, so one that
        // has the focus counts. A page that refuses the script (it is loading or gone) holds nothing a person typed.
        let edited = try? await view.callAsyncJavaScript("""
            const text = 'textarea, input:not([type]), input:is([type=text], [type=email], [type=url], [type=tel], [type=number], [type=password])';
            const shown = field => field.getClientRects().length > 0;
            return document.activeElement?.matches('iframe, frame, object, embed') === true ||
                [...document.querySelectorAll(text)].some(field => !field.readOnly && field.value !== '' &&
                    field.value !== field.defaultValue && shown(field)) ||
                [...document.querySelectorAll('[contenteditable]')].some(field => field.isContentEditable &&
                    field.textContent.trim() !== '' && shown(field));
            """, arguments: [:], in: nil, contentWorld: .defaultClient) as? Bool
        return edited == true
    }
    #endif

    @discardableResult
    private func addTab() -> Tab {
        let tab = Tab()
        tabs.append(tab)
        select(tab)
        return tab
    }

    private func select(_ tab: Tab?) {
        surface?.isHidden = true
        selected = tab
        pageRevision &+= 1
        emptyStatus = "empty"
        updateVisibility()
    }

    private func detach(_ tab: Tab) {
        guard let view = tab.view else { return }
        view.isHidden = true
        view.navigationDelegate = nil
        view.uiDelegate = nil
        view.stopLoading()
        view.removeFromSuperview()
        tab.urlObservation = nil
        tab.loadingObservation = nil
        tab.fullscreenObservation = nil
        tab.viewIdentity = nil
        tab.historyAttempt = nil
        tab.view = nil
    }

    private func hide() {
        frame = nil
        updateVisibility()
    }

    private func updateVisibility() {
        // WebKit temporarily owns the guest's window and geometry during element fullscreen.
        guard let surface, surface.fullscreenState == .notInFullscreen else { return }
        if let frame { surface.frame = frame }
        #if os(macOS)
        if let guest = surface as? BrowserGuestView {
            guest.excludePlayer(playerCutout.map { guest.convert($0, from: guest.superview) })
        }
        #endif
        surface.isHidden = frame == nil || status == "unavailable"
    }

    private func observedNavigationState(tabID: String, viewIdentity: UUID) {
        guard let tab = tabs.first(where: { $0.id == tabID }), tab.viewIdentity == viewIdentity,
              let view = tab.view else { return }
        if let attempt = tab.historyAttempt,
           tab.navigationIdentity.finishSameDocument(url: view.url, attempt: attempt, isLoading: view.isLoading) {
            tab.historyAttempt = nil
            tab.status = "ready"
        } else if tab.historyAttempt != nil, tab.historyAttempt != tab.navigationIdentity.generation {
            tab.historyAttempt = nil
        }
        if tab === selected { pageRevision &+= 1 }
    }

    /// WebKit may bypass even a non-failover proxy for loopback subresources.
    static func requestRules(excluding host: String?) async throws -> WKContentRuleList {
        // WebKit uses a restricted regular-expression grammar. Start denied and admit only
        // conventional HTTPS DNS authorities. The proxy then validates resolved addresses.
        var rules = [
            ["trigger": ["url-filter": ".*"], "action": ["type": "block"]],
            ["trigger": ["url-filter": #"^https://([a-z0-9-]+\.)+[a-z][a-z0-9-]*(:443)?/"#],
             "action": ["type": "ignore-previous-rules"]],
        ]
        for suffix in BrowserAddress.localSuffixes {
            let escaped = suffix.replacingOccurrences(of: ".", with: #"\."#)
            rules.append([
                "trigger": ["url-filter": "^https://([a-z0-9-]+\\.)*\(escaped)(:443)?/"],
                "action": ["type": "block"],
            ])
        }
        if let host, host.wholeMatch(of: /[a-zA-Z0-9.-]+/) != nil {
            let escaped = host.replacingOccurrences(of: ".", with: #"\."#)
            rules.append(["trigger": ["url-filter": "^https://\(escaped)(:443)?/"], "action": ["type": "block"]])
        }
        let data = try JSONEncoder().encode(rules)
        guard let store = WKContentRuleListStore.default() else { throw URLError(.cannotLoadFromNetwork) }
        let identifier = "heinzel-guest-" + UUID().uuidString
        let compiled = try await store.compileContentRuleList(
            forIdentifier: identifier, encodedContentRuleList: String(decoding: data, as: UTF8.self)
        )
        try? await store.removeContentRuleList(forIdentifier: identifier)
        guard let compiled else { throw URLError(.cannotLoadFromNetwork) }
        return compiled
    }

    private func browser(in workspace: WKWebView, endpoint: Endpoint, revision: Int, tab: Tab) async throws -> WKWebView {
        if let view = tab.view { return view }
        if configuration == nil {
            let making = preparing ?? Task { try await prepare(in: workspace, endpoint: endpoint, revision: revision) }
            preparing = making
            defer { if preparing == making { preparing = nil } }
            let made = try await making.value
            guard revision == generation else { throw URLError(.cancelled) }
            configuration = made
        }
        guard let configuration, tabs.contains(where: { $0 === tab }) else { throw URLError(.cancelled) }
        if let view = tab.view { return view }
        return install(tab, in: workspace, configuration: tab.agent == nil ? configuration : Self.awake(configuration))
    }

    private func install(_ tab: Tab, in workspace: WKWebView, configuration: WKWebViewConfiguration) -> WKWebView {
        let view = BrowserGuestView(frame: .zero, configuration: configuration)
        #if os(macOS)
        if tab.agent != nil {
            // Nobody looks at it yet, and a page without a size has no layout to read.
            view.frame = CGRect(origin: .zero, size: frame?.size ?? Self.agentSize)
            view.personActs = { [weak self, weak tab] in self?.takeOver(tab) }
        }
        #endif
        view.customUserAgent = BrowserIdentity.guestUserAgent
        view.navigationDelegate = self
        view.uiDelegate = self
        view.isHidden = true
        let viewIdentity = UUID()
        tab.viewIdentity = viewIdentity
        // Same-document history can update URL while loading, then only notify isLoading when it completes.
        tab.urlObservation = view.observe(\.url, options: [.new]) { [weak self, tabID = tab.id, viewIdentity] _, _ in
            Task { @MainActor [weak self] in
                self?.observedNavigationState(tabID: tabID, viewIdentity: viewIdentity)
            }
        }
        tab.loadingObservation = view.observe(\.isLoading, options: [.new]) { [weak self, tabID = tab.id, viewIdentity] _, _ in
            Task { @MainActor [weak self] in
                self?.observedNavigationState(tabID: tabID, viewIdentity: viewIdentity)
            }
        }
        tab.fullscreenObservation = view.observe(\.fullscreenState, options: [.new]) { [weak self, tabID = tab.id, viewIdentity] _, _ in
            Task { @MainActor [weak self] in
                guard let self, self.selected?.id == tabID, self.selected?.viewIdentity == viewIdentity else { return }
                self.updateVisibility()
            }
        }
        workspace.addSubview(view)
        tab.view = view
        updateVisibility()
        return view
    }

    private func prepare(in workspace: WKWebView, endpoint: Endpoint, revision: Int) async throws -> WKWebViewConfiguration {
        recordLoad("auth started")
        guard try await authenticated(in: workspace, for: endpoint) else {
            throw URLError(.userAuthenticationRequired)
        }
        guard revision == generation else { throw URLError(.cancelled) }
        let host = endpoint.origin.host()?.lowercased()
        let rules = try await Self.requestRules(excluding: host)
        recordLoad("rules compiled")
        guard revision == generation else { throw URLError(.cancelled) }
        func configure(_ proxy: ProxyConfiguration) -> WKWebViewConfiguration {
            self.proxy = proxy
            return Self.guestConfiguration(proxy: proxy, rules: rules)
        }
        #if BROWSER_AGENT_TEST_FIXTURE
        if let fixtureProxy {
            recordLoad("fixture proxy")
            return configure(fixtureProxy)
        }
        recordLoad("constructing broker")
        let broker = try fixtureMakeBroker(host)
        #else
        let broker = try BrowserNetwork(deniedHost: host)
        #endif
        network = broker
        do {
            recordLoad("starting broker")
            let proxy = try await broker.start()
            guard revision == generation else { throw URLError(.cancelled) }
            return configure(proxy)
        } catch {
            broker.close()
            if revision == generation { network = nil }
            throw error
        }
    }

    /// The same store, proxy, rules and lockdown for an agent's tab, but its page goes on while nobody looks at it:
    /// WebKit suspends a hidden page, and an agent would then read one that never finished.
    private static func awake(_ shared: WKWebViewConfiguration) -> WKWebViewConfiguration {
        guard let own = shared.copy() as? WKWebViewConfiguration else { return shared }
        let preferences = WKPreferences()
        preferences.isElementFullscreenEnabled = shared.preferences.isElementFullscreenEnabled
        preferences.inactiveSchedulingPolicy = .none
        own.preferences = preferences
        return own
    }

    private func authenticated(in workspace: WKWebView, for endpoint: Endpoint) async throws -> Bool {
        // Use the owning document's current session or pairing credential. The guest never receives it.
        let result = try await workspace.callAsyncJavaScript("""
            if (location.origin !== new URL(origin).origin) return "wrong origin";
            const token = sessionStorage.getItem("hz.token") ?? localStorage.getItem("hz.device");
            if (!token) return "missing credential";
            try {
                const response = await fetch(new URL("/api/system/config/show", origin), {
                    headers: { Authorization: "Bearer " + token },
                    cache: "no-store", redirect: "error", signal: AbortSignal.timeout(5000),
                });
                if (!response.ok) return "HTTP " + response.status;
                const report = await response.json();
                return Array.isArray(report?.settings) ? true : "invalid report";
            } catch (error) {
                return ["AbortError", "TimeoutError", "TypeError", "SyntaxError"].includes(error.name)
                    ? error.name : "request failed";
            }
            """, arguments: ["origin": endpoint.origin.absoluteString], contentWorld: .defaultClient)
        let accepted = result as? Bool == true
        recordLoad("auth " + (result as? String ?? (accepted ? "accepted" : "invalid result")))
        return accepted
    }

    static func guestConfiguration(proxy: ProxyConfiguration, rules: WKContentRuleList) -> WKWebViewConfiguration {
        let configuration = WKWebViewConfiguration()
        // WebRTC can open direct UDP sockets outside WebKit's HTTPS proxy.
        configuration.defaultWebpagePreferences.isLockdownModeEnabled = true
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.preferences.isElementFullscreenEnabled = true
        configuration.websiteDataStore = guestStore()
        configuration.websiteDataStore.proxyConfigurations = [proxy]
        configuration.userContentController.add(rules)
        #if os(iOS)
        configuration.allowsInlineMediaPlayback = true
        #endif
        return configuration
    }

    private func permits(_ url: URL) -> Bool {
        guard let endpoint else { return false }
        return Self.permits(url, excluding: endpoint)
    }

    static func permits(_ url: URL, excluding endpoint: Endpoint) -> Bool {
        guard url.scheme == "https", url.user == nil, url.password == nil,
              url.port == nil || url.port == 443, !endpoint.owns(url),
              let host = url.host(), host.lowercased() != endpoint.origin.host()?.lowercased(),
              BrowserAddress.host(host + ":443") != nil else { return false }
        return true
    }

    static func externalTarget(url: URL?, revision: Int, ready: Bool, endpoint: Endpoint) -> ExternalTarget? {
        guard ready, let url, permits(url, excluding: endpoint),
              ExternalLink.destination(url.absoluteString) == url else { return nil }
        return ExternalTarget(url: url, revision: revision)
    }

    func externalTarget() -> ExternalTarget? {
        guard let endpoint, let selected, !Self.guestClear.clearing, !Self.clearFailed else { return nil }
        // A failed page hides its guest; the pane itself must still be on screen.
        if selected.status == "unavailable" {
            return Self.externalTarget(url: selected.failedURL, revision: pageRevision,
                                       ready: frame != nil, endpoint: endpoint)
        }
        guard let surface else { return nil }
        return Self.externalTarget(url: surface.url, revision: pageRevision,
                                   ready: status == "ready" && !surface.isHidden && !surface.isLoading,
                                   endpoint: endpoint)
    }

    private func address(of tab: Tab) -> URL? {
        tab.status == "unavailable" ? tab.failedURL : tab.view?.url
    }

    func isCurrent(_ target: ExternalTarget) -> Bool { externalTarget() == target }

    func safariTarget() -> ExternalTarget? {
        #if os(iOS)
        guard let selected, selected.agent == nil else { return nil }
        return externalTarget()
        #else
        return nil
        #endif
    }

    private func tab(for view: WKWebView) -> Tab? {
        tabs.first { $0.view === view }
    }

    private func markUnavailable(_ tab: Tab? = nil, at url: URL? = nil) {
        if let target = tab ?? selected {
            target.status = "unavailable"
            target.failedURL = url.flatMap { permits($0) ? $0 : nil }
            target.view?.isHidden = true
            if target === selected { pageRevision &+= 1 }
        } else {
            emptyStatus = "unavailable"
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let tab = tab(for: webView) else { return .cancel }
        guard let frame = action.targetFrame else {
            return permitsPopup(from: tab, action: action) ? .allow : .cancel
        }
        guard action.request.url.map(permits) == true else {
            if frame.isMainFrame { markUnavailable(tab) }
            return .cancel
        }
        if frame.isMainFrame, let url = action.request.url {
            let pageInitiated = action.navigationType == .linkActivated || action.navigationType == .formSubmitted ||
                action.navigationType == .formResubmitted
            let newImplicitNavigation = !tab.navigationIdentity.expects(url) && !tab.navigationIdentity.inFlight
            if pageInitiated || newImplicitNavigation {
                tab.historyAttempt = nil
                let attempt = tab.navigationIdentity.begin(target: url)
                tab.navigationIdentity.attach(nil, to: attempt)
                if tab === selected {
                    pageRevision &+= 1
                    tab.status = "loading"
                }
            }
        }
        return .allow
    }

    /// Where a request for a new window (target=_blank, window.open) goes: the page's own address when the pane
    /// permits it, otherwise nowhere. Without an answer WebKit drops the click silently.
    static func newWindowDestination(_ url: URL?, excluding endpoint: Endpoint?) -> URL? {
        guard let url, let endpoint, permits(url, excluding: endpoint) else { return nil }
        return url
    }

    /// Never replace the opener at the tab limit. A sign-in needs it to receive the site's result.
    static func opensNewTab(tabCount: Int) -> Bool { tabCount < maxTabs }

    private func permitsPopup(from tab: Tab, action: WKNavigationAction) -> Bool {
        guard tab === selected, tab.agent == nil, tab.view?.isHidden == false,
              !Self.guestClear.clearing, !Self.clearFailed, let endpoint,
              let origin = tab.view?.url, permits(origin), action.targetFrame == nil else { return false }
        // A site may open an empty child during the click and assign its HTTPS destination later.
        // This is only an initial empty document, never a URL the address bar or proxy can load.
        let url = action.request.url
        return url?.absoluteString.isEmpty == true || Self.newWindowDestination(url, excluding: endpoint) != nil
    }

    /// Return WebKit's child synchronously so POST bodies, window.opener, postMessage and close work normally.
    func webView(
        _ webView: WKWebView, createWebViewWith child: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures _: WKWindowFeatures
    ) -> WKWebView? {
        guard let opener = tab(for: webView), permitsPopup(from: opener, action: action),
              let workspace, let configuration,
              child.websiteDataStore === configuration.websiteDataStore,
              child.userContentController === configuration.userContentController,
              child.defaultWebpagePreferences.isLockdownModeEnabled,
              !child.preferences.javaScriptCanOpenWindowsAutomatically else { return nil }
        guard Self.opensNewTab(tabCount: personTabs) else {
            opener.popupLimit = true
            pageRevision &+= 1
            return nil
        }
        let tab = addTab()
        tab.openerID = opener.id
        tab.status = "loading"
        return install(tab, in: workspace, configuration: child)
    }

    func webViewDidClose(_ webView: WKWebView) {
        guard let tab = tab(for: webView), tab.openerID != nil else { return }
        remove(tab)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard let tab = tab(for: webView) else { return .cancel }
        guard response.response.url.map(permits) == true, response.canShowMIMEType else {
            if response.isForMainFrame { markUnavailable(tab, at: response.response.url) }
            return .cancel
        }
        return .allow
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        guard let tab = tab(for: webView) else { return }
        // Ignore starts from a replaced navigation; the current action token also identifies nil WebKit callbacks.
        guard tab.navigationIdentity.start(navigation, url: webView.url) else { return }
        tab.popupLimit = false
        if tab === selected { pageRevision &+= 1 }
        tab.status = "loading"
        tab.favicon = nil
    }

    func webView(_ webView: WKWebView, didCommit _: WKNavigation!) { tab(for: webView)?.documents += 1 }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let tab = tab(for: webView),
              tab.navigationIdentity.finish(navigation, url: webView.url) else { return }
        tab.historyAttempt = nil
        if tab.status == "loading" { tab.status = "ready" }
        if tab === selected { pageRevision &+= 1 }
        readFavicon(tab, webView)
    }

    /// Reads the icon in an isolated world inside the guest, so it loads under the page's own proxy and rules. Drawing
    /// it on a canvas turns any image, SVG included, into a small PNG; a cross-origin one taints the canvas and is left.
    private static let faviconScript = """
    const named = [...document.querySelectorAll('link[rel~="icon" i]')].map((link) => link.href);
    for (const url of [...named, new URL("/favicon.ico", location.href).href].slice(0, 4)) {
        try {
            const image = new Image();
            image.src = url;
            await image.decode();
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 32;
            canvas.getContext("2d").drawImage(image, 0, 0, 32, 32);
            const data = canvas.toDataURL("image/png");
            if (data.length <= 8022) return data;
        } catch {}
    }
    return null;
    """

    private func readFavicon(_ tab: Tab, _ view: WKWebView) {
        let page = view.url
        view.callAsyncJavaScript(
            Self.faviconScript, arguments: [:], in: nil, in: .world(name: "heinzel-favicon")
        ) { [weak self, weak tab, weak view] result in
            // A later navigation or a replaced view owns the tab now.
            guard let self, let tab, let view, tab.view === view, view.url == page,
                  case let .success(value) = result, let data = value as? String,
                  data.hasPrefix("data:image/png;base64,") else { return }
            tab.favicon = data
            if tab === self.selected { self.pageRevision &+= 1 }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        recordLoad("provisional failure", error: error)
        navigationFailed(webView, navigation: navigation, error: error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        navigationFailed(webView, navigation: navigation, error: error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard let tab = tab(for: webView) else { return }
        markUnavailable(tab, at: webView.url)
        detach(tab)
        if tab === selected { pageRevision &+= 1 }
    }

    private func navigationFailed(_ view: WKWebView, navigation: WKNavigation!, error: Error) {
        // A failed load leaves the view on the previous page, so take the address that failed from the error.
        let failed = (error as NSError).userInfo[NSURLErrorFailingURLErrorKey] as? URL
        guard let tab = tab(for: view),
              tab.navigationIdentity.finish(navigation, url: view.url) else { return }
        tab.historyAttempt = nil
        if (error as NSError).code == NSURLErrorCancelled {
            tab.status = "ready"
            if tab === selected { pageRevision &+= 1 }
            return
        }
        markUnavailable(tab, at: failed ?? tab.navigationIdentity.expectedURL ?? view.url)
    }

    func webView(
        _ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
        initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType
    ) async -> WKPermissionDecision { .deny }
}

#if os(macOS)
/// What the commands of agents may do (`BrowserAgentTaker`, ADR 0162): open tabs of their own in this Mac's workspace,
/// and reach those. The person's tabs and another agent's are never handed out.
extension IntegratedBrowser {
    /// 4 tabs for one agent, and 8 for all of them beside the person's 8.
    static let agentTabs = 4, allAgentTabs = 8
    /// An agent's tab closes after this long without a call from its agent, never while the person has it.
    static var agentIdle: Duration = .seconds(30 * 60)
    fileprivate static let agentSize = CGSize(width: 1280, height: 800)

    /// One tab of one agent; it does nothing any more once the tab is gone.
    @MainActor
    struct AgentTab {
        private let pane: IntegratedBrowser
        private let tab: Tab

        fileprivate init(pane: IntegratedBrowser, tab: Tab) { (self.pane, self.tab) = (pane, tab) }

        var id: String { tab.id }
        var isOpen: Bool { pane.tabs.contains { $0 === tab } }
        var paused: Bool { tab.paused }
        var status: String { tab.status }
        var documents: Int { tab.documents }
        /// The page, or nil before the first address.
        var view: WKWebView? { tab.view }
        var url: String { pane.address(of: tab)?.absoluteString ?? "" }
        var title: String { tab.status == "unavailable" ? "" : String((tab.view?.title ?? "").prefix(200)) }
        var facts: [String: Any] {
            ["id": id, "url": url, "title": title, "status": status, "paused": paused]
        }

        /// A call of its agent, under the name hz gives it now.
        func touch(_ agent: BrowserAgent) {
            if tab.agent != agent { tab.agent = agent; pane.pageRevision &+= 1 }
            pane.closeWhenIdle(tab)
        }

        /// False: the browser could not make a page for it.
        func load(_ url: URL) async -> Bool {
            guard isOpen, let workspace = pane.workspace, let endpoint = pane.endpoint else { return false }
            return await pane.load(url, in: tab, of: workspace, endpoint: endpoint)
        }

        /// Back, forward or reload; one that leads nowhere changes nothing.
        func go(_ way: String) async {
            guard isOpen else { return }
            switch way {
            case "reload":
                if tab.status == "unavailable", let url = tab.failedURL { _ = await load(url) } else { pane.reload(tab) }
            default: pane.move(tab, back: way == "back")
            }
        }

        /// Until the page is loaded, `limit` at most; its state then says what became of it.
        func settle(_ limit: Duration) async {
            let end = ContinuousClock.now + limit
            while isOpen, tab.status == "loading", ContinuousClock.now < end { try? await Task.sleep(for: .milliseconds(50)) }
        }

        func close() { pane.remove(tab) }
    }

    private func closeWhenIdle(_ tab: Tab) {
        tab.idle?.cancel()
        tab.idle = Task { [weak self, weak tab] in
            do { try await Task.sleep(for: Self.agentIdle) } catch { return }
            if let tab, !tab.paused { self?.remove(tab) }
        }
    }

    /// The pane agents open tabs in: the one of this Mac's own workspace, a window's before one that shows none now.
    private static var paneForAgents: IntegratedBrowser? {
        let ours = panes.allObjects.filter { $0.workspace != nil && $0.endpoint?.isThisMac == true }
        return ours.first { $0.workspace?.window != nil } ?? ours.first
    }

    static func tabs(of agent: String) -> [AgentTab] {
        panes.allObjects.flatMap { pane in
            pane.tabs.filter { $0.agent?.id == agent }.map { AgentTab(pane: pane, tab: $0) }
        }
    }

    /// Settings > Browser: whether agents may use this browser at all. On until the person switches it off.
    private static let agentsOffKey = "browserAgentsOff"
    private static var agentsOff = UserDefaults.standard.bool(forKey: agentsOffKey)
    static var keepAgentsOff: (Bool) -> Void = { UserDefaults.standard.set($0, forKey: agentsOffKey) }

    private static func letAgents(_ on: Bool) {
        agentsOff = !on
        keepAgentsOff(!on)
        // On again lets everyone in again, also an agent the person had stopped by itself.
        guard !on else { return stoppedAgents.removeAll() }
        for pane in panes.allObjects {
            for tab in pane.tabs where tab.agent != nil { pane.remove(tab) }
        }
    }

    static func isStopped(_ agent: String) -> Bool { agentsOff || stoppedAgents.contains(agent) }
    static func allow(_ agent: String) { stoppedAgents.remove(agent) }

    /// Whether agents may open this address: the rule of every address the person types.
    static func permitsAgent(_ url: URL) throws(BrowserAgentError) -> Bool {
        guard let endpoint = paneForAgents?.endpoint else { throw BrowserAgentCommands.Refusal.window }
        return permits(url, excluding: endpoint)
    }

    /// A new tab beside the person's. It never takes their view: they select it to watch.
    static func openForAgent(_ agent: BrowserAgent) throws(BrowserAgentError) -> AgentTab {
        guard let pane = paneForAgents else { throw BrowserAgentCommands.Refusal.window }
        guard !guestClear.clearing, !clearFailed else {
            throw BrowserAgentError(code: "failed", message: "The browser could not open a tab.")
        }
        guard tabs(of: agent.id).count < agentTabs, pane.tabs.count - pane.personTabs < allAgentTabs else {
            throw BrowserAgentError(code: "limit", message: "Too many tabs: close one first.")
        }
        let tab = Tab(agent: agent)
        pane.tabs.append(tab)
        pane.pageRevision &+= 1
        let opened = AgentTab(pane: pane, tab: tab)
        opened.touch(agent)
        return opened
    }
}
#endif
