import AppKit
import SwiftUI
import WebKit

@MainActor @Observable private final class SwitchFixture {
    var current: WorkspacePage?
    var pending: WorkspacePage?
    @ObservationIgnored var tabs: [Int: WKWebView] = [:]
    @ObservationIgnored var watched: WorkspaceProblem?
    @ObservationIgnored var committed: Set<Int> = []
    @ObservationIgnored var loaded: Set<Int> = []
    @ObservationIgnored var failed: Set<Int> = []
    let store = WKWebsiteDataStore.nonPersistent()

    init(_ initial: WorkspacePage?) { current = initial }
}

@MainActor private struct FixtureTab: NSViewRepresentable {
    let page: WorkspacePage
    let fixture: SwitchFixture

    final class Loading: NSObject, WKNavigationDelegate {
        let fixture: SwitchFixture
        let id: Int
        let origin: URL
        init(_ fixture: SwitchFixture, id: Int, origin: URL) {
            self.fixture = fixture; self.id = id; self.origin = origin
        }
        private func permits(_ url: URL?) -> Bool {
            guard let url else { return false }
            return url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port &&
                url.user == nil && url.password == nil
        }
        func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            permits(action.request.url) ? .allow : .cancel
        }
        func webView(_: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
            permits(response.response.url) ? .allow : .cancel
        }
        func webView(_ view: WKWebView, didCommit navigation: WKNavigation!) { fixture.committed.insert(id) }
        func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) { fixture.loaded.insert(id) }
        func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            fixture.failed.insert(id)
        }
    }

    func makeCoordinator() -> Loading { Loading(fixture, id: page.id, origin: page.endpoint.origin) }
    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = fixture.store
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = context.coordinator
        precondition(fixture.tabs[page.id] == nil, "A loaded tab was recreated")
        fixture.tabs[page.id] = view
        view.load(URLRequest(url: page.endpoint.origin))
        return view
    }
    func updateNSView(_ view: WKWebView, context: Context) {}
}

@MainActor private struct FixtureStack: View {
    let fixture: SwitchFixture
    var body: some View {
        WorkspaceSwitchPages(current: fixture.current, pending: fixture.pending, obscured: false) { page, _ in
            FixtureTab(page: page, fixture: fixture)
        }
    }
}

@MainActor private final class ScriptOnlyNavigation: NSObject, WKNavigationDelegate {
    func webView(_: WKWebView, decidePolicyFor _: WKNavigationAction) async -> WKNavigationActionPolicy {
        .cancel
    }
}

@main struct WorkspaceSwitchPagesTests {
    @MainActor static func wait(_ predicate: () -> Bool) async throws {
        let deadline = ContinuousClock.now + .seconds(8)
        while !predicate() {
            guard ContinuousClock.now < deadline else { throw URLError(.timedOut) }
            try await Task.sleep(for: .milliseconds(10))
        }
    }

    @MainActor static func verifyRemoteMonitor() async {
        var script: [WorkspaceProblem?] = [.unavailable, nil, .serviceUnavailable, .unavailable, .unavailable, nil]
        var labels: [String] = []
        var delays: [Duration] = []
        var active = true
        await WorkspaceRemoteMonitor.run(recovery: nil, network: true, isCurrent: { active },
            probe: { script.removeFirst() }, report: { event in
                switch event {
                case .healthy: labels.append("healthy")
                case .lost(let lost): labels.append(lost.label(network: true))
                }
            }, jitter: { 1 }, wait: { delay in
                delays.append(delay)
                active = !script.isEmpty
            })
        precondition(labels == ["healthy", "Reconnecting…", "Reconnecting…", "healthy"])
        precondition(delays == [.seconds(2), .seconds(12), .seconds(2), .zero, .seconds(5), .seconds(12)])
        for (problem, expected) in [(WorkspaceProblem.signIn, "Online · Sign in"), (.denied, "Access denied")] {
            await WorkspaceRemoteMonitor.run(recovery: nil, network: true, isCurrent: { true },
                probe: { problem }, report: { event in
                    guard case .lost(let state) = event else { preconditionFailure("Authentication failure treated as healthy") }
                    precondition(state.label(network: true) == expected)
                }, wait: { _ in preconditionFailure("A rejected credential scheduled another attempt") })
        }
        var state = WorkspaceRemoteRecovery(issue: .unavailable)
        precondition(state.label(network: false) == "Waiting for network")
        for value in [0, 5, 10, 20, 40, 40] { precondition(state.nextDelay(jitter: 1) == Double(value)) }
        state.togglePause()
        precondition(state.label(network: true) == "Paused")
        for path in [true, false, true] {
            await WorkspaceRemoteMonitor.run(recovery: state, network: path, isCurrent: { true },
                probe: { preconditionFailure("Paused monitor issued a request") }, report: { _ in preconditionFailure() })
        }
        state.togglePause()
        await WorkspaceRemoteMonitor.run(recovery: state, network: false, isCurrent: { true },
            probe: { preconditionFailure("Missing path issued a request") }, report: { _ in preconditionFailure() })
        active = true
        await WorkspaceRemoteMonitor.run(recovery: state, network: true, isCurrent: { active },
            probe: { active = false; return nil }, report: { _ in preconditionFailure("Stale completion accepted") })
    }

    @MainActor static func verifySupersededLifecycle(in view: WKWebView, for endpoint: Endpoint) async throws {
        for status in [401, 403, 404, 410, 503, 200, 0] {
            _ = try await view.callAsyncJavaScript("""
                window.originalFetch = window.fetch;
                sessionStorage.setItem('hz.token', 'previous');
                window.probes = 0;
                window.fetch = async (_, options) => {
                    window.probes++;
                    if (options.headers.Authorization === 'Bearer previous') {
                        sessionStorage.setItem('hz.token', 'current');
                        if (!status) throw new TypeError('Fixture offline');
                        return new Response('invalid', {status});
                    }
                    return Response.json({instance: 'current-instance', version: '0.9.58'});
                };
                """, arguments: ["status": status], in: nil, contentWorld: .defaultClient)
            let issue = await WorkspaceWebSession.issue(in: view, for: endpoint)
            let count = try await view.callAsyncJavaScript("""
                window.fetch = window.originalFetch;
                return window.probes;
                """, arguments: [:], in: nil, contentWorld: .defaultClient) as? Int
            precondition(issue == nil && count == 2, "A superseded lifecycle reply changed the active workspace")
        }
    }

    /// What the app asks another computer's page before it restarts itself: one word, and whether it signs in again.
    @MainActor static func verifyAppUse(in view: WKWebView, for endpoint: Endpoint) async throws {
        func use(_ answer: String) async throws -> String? {
            _ = try await view.evaluateJavaScript("window.answer = \(answer); void 0")
            return await WorkspaceWebSession.use(of: view, for: endpoint)
        }
        let old = await WorkspaceWebSession.use(of: view, for: endpoint)
        precondition(old == nil, "A page of an older hz said \(old ?? "")")
        _ = try await view.evaluateJavaScript("""
            window.heard = [];
            addEventListener('hz:app-use', event => {
                window.heard.push(JSON.stringify(event.detail));
                window.answer?.(event.detail);
            });
            void 0;
            """)
        for word in ["free", "typing", "anything"] {
            let said = try await use("question => { question.use = '\(word)' }")
            precondition(said == word, "\(word): \(said ?? "nil")")
        }
        for silent in ["null", "() => { throw new Error('no') }", "question => { question.use = {free: true} }",
                       "question => setTimeout(() => { question.use = 'free' }, 50)"] {
            let said = try await use(silent)
            precondition(said == nil, "\(silent): \(said ?? "nil")")
        }
        let heard = try await view.evaluateJavaScript("[...new Set(window.heard)].join()") as? String
        precondition(heard == "{}", "The page was told more than the question: \(heard ?? "nil")")
        let elsewhere = await WorkspaceWebSession.use(of: view, for: Endpoint("https://wren.example")!)
        precondition(elsewhere == nil, "Another page than the workspace's answered")

        // The session of the tab ends with the app; only the device key signs in again.
        for (key, stays) in [("null", false), ("'a-removed-device'", false), ("'fixture-value'", true)] {
            _ = try await view.evaluateJavaScript("""
                sessionStorage.setItem('hz.token', 'fixture-value');
                localStorage.removeItem('hz.device');
                if (\(key)) localStorage.setItem('hz.device', \(key));
                void 0;
                """)
            let comesBack = await WorkspaceWebSession.staysSignedIn(in: view, for: endpoint)
            precondition(comesBack == stays, "device key \(key)")
        }

        // A page that hangs in a script gives no answer, and the app does not wait for one.
        let began = ContinuousClock.now
        let hung = try await use("() => { const until = Date.now() + 4000; while (Date.now() < until); }")
        precondition(hung == nil && ContinuousClock.now - began < .seconds(3.5), "A page that hangs was waited for")
        print("PASS: another computer's page says what is in use, and learns nothing")
    }

    @MainActor static func main() async throws {
        if CommandLine.arguments[1] == "remote-monitor" {
            await verifyRemoteMonitor()
            return
        }
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let emptyShell = CommandLine.arguments[1] == "empty-shell"
        let pages = CommandLine.arguments.dropFirst(2).enumerated().map { index, address in
            WorkspacePage(endpoint: Endpoint(address + "/#token=" + String(repeating: "x", count: 40), loopback: true)!, id: index)
        }
        let recover = CommandLine.arguments[1] == "recover-draft"
        let asleep = CommandLine.arguments[1] == "renew-asleep"
        let renew = CommandLine.arguments[1] == "renew-session" || asleep
        let rotate = CommandLine.arguments[1] == "rotated-lifecycle"
        let secondKey = CommandLine.arguments[1] == "second-key"
        let appUse = CommandLine.arguments[1] == "app-use"
        let signsInLate = CommandLine.arguments[1] == "signs-in-late"
        let firstBytes = CommandLine.arguments[1] == "first-bytes" || signsInLate
        precondition(pages.count == (recover || rotate || renew || secondKey || appUse || firstBytes ? 1 : 9))
        let firstOpen = CommandLine.arguments[1] == "first-open"
        let fixture = SwitchFixture(firstOpen ? nil : pages[0])
        let host = NSHostingView(rootView: FixtureStack(fixture: fixture))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: 320),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = host
        if firstBytes {
            // Signed in before: the page's root arrives only once the app has asked, and its last file never.
            // Not signed in: the page does that by itself while it arrives.
            try await wait { fixture.loaded.contains(0) }
            let view = fixture.tabs[0]!
            if !signsInLate { _ = try await view.evaluateJavaScript("localStorage.setItem('hz.device', 'fixture-value')") }
            fixture.committed = []
            fixture.loaded = []
            view.load(URLRequest(url: pages[0].endpoint.origin.appending(path: "slow")))
            try await wait { fixture.committed.contains(0) }
            precondition(!fixture.loaded.contains(0))
            if signsInLate {
                // Only now may the rest come, however busy the Mac is: the app has a moment to ask before it.
                let rest = pages[0].endpoint.origin.appending(path: "rest")
                Task { try await Task.sleep(for: .milliseconds(500)); _ = try await URLSession.shared.data(from: rest) }
            }
            let issue = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint, arriving: true)
            precondition(issue == nil, "A page still on its way: \(String(describing: issue))")
            if !signsInLate {
                precondition(!fixture.loaded.contains(0), "The answer waited for the whole page")
                // Then the line dies: the watch over the open page hears it, though the last file is still on its way.
                Task { fixture.watched = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint, requireRenderedShell: false) }
                try await wait { fixture.watched != nil }
                precondition(fixture.watched == .unavailable && !fixture.loaded.contains(0))
            }
            print("PASS: a page on its way is asked at once, and refused only when it has arrived")
            return
        }
        if rotate {
            try await wait { fixture.loaded.contains(0) }
            try await verifySupersededLifecycle(in: fixture.tabs[0]!, for: pages[0].endpoint)
            return
        }
        if renew {
            try await wait { fixture.loaded.contains(0) }
            let view = fixture.tabs[0]!
            _ = try await view.evaluateJavaScript("""
                sessionStorage.setItem('hz.token', 'the-session-before-the-restart');
                history.pushState(null, '', '/draft');
                document.querySelector('textarea').value = 'An unsent note';
                window.toldToReadAgain = 0;
                window.readAgain = 'nothing';
                addEventListener('storage', async () => {
                    window.toldToReadAgain++;
                    const answer = await fetch('/api/lifecycle', { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('hz.token') } });
                    window.readAgain = answer.status;
                });
                window.ran = [Date.now()];
                setInterval(() => window.ran.push(Date.now()), 100);
                void 0;
                """)
            // Nothing asks the page meanwhile, since every question wakes it: WebKit suspends a page nobody sees.
            if asleep { try await Task.sleep(for: .seconds(15)) }
            let refused = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint)
            precondition(refused == .signIn)
            try await WorkspaceWebSession.renew(in: view, for: pages[0].endpoint, token: "fixture-value")
            let accepted = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint)
            precondition(accepted == nil)
            let kept = try await view.evaluateJavaScript(
                "[location.pathname, document.querySelector('textarea').value, window.toldToReadAgain].join('|')") as? String
            precondition(kept == "/draft|An unsent note|1", "The page was reloaded or not told: \(kept ?? "nil")")
            try await Task.sleep(for: .seconds(2))
            let after = try await view.evaluateJavaScript(
                "[window.readAgain, Math.max(...window.ran.slice(1).map((at, index) => at - window.ran[index]))]") as? [Any]
            precondition(after?.first as? Int == 200, "The page did not read again with its new session: \(after ?? [])")
            let slept = (after?.last as? NSNumber)?.doubleValue ?? 0
            print("SLEPT \(Int(slept)) ms")
            return
        }
        if appUse {
            try await wait { fixture.loaded.contains(0) }
            try await verifyAppUse(in: fixture.tabs[0]!, for: pages[0].endpoint)
            return
        }
        if secondKey {
            try await wait { fixture.loaded.contains(0) }
            let view = fixture.tabs[0]!
            let state = "[sessionStorage.getItem('hz.token'), localStorage.getItem('hz.device'), window.told, document.querySelector('textarea').value].join('|')"
            _ = try await view.evaluateJavaScript("""
                sessionStorage.setItem('hz.token', 'the-session-before-the-restart');
                localStorage.setItem('hz.device', 'a-removed-device');
                document.querySelector('textarea').value = 'An unsent note';
                window.told = 0;
                addEventListener('storage', () => window.told++);
                void 0;
                """)
            let neither = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint)
            let untouched = try await view.evaluateJavaScript(state) as? String
            precondition(neither == .signIn && untouched == "the-session-before-the-restart|a-removed-device|0|An unsent note",
                         "With no key left to use the page keeps what it has: \(untouched ?? "nil")")
            _ = try await view.evaluateJavaScript("localStorage.setItem('hz.device', 'fixture-value')")
            for look in 1...2 {
                let issue = await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint)
                let now = try await view.evaluateJavaScript(state) as? String
                precondition(issue == nil && now == "|fixture-value|1|An unsent note",
                             "Look \(look): the page still asks with the refused session: \(now ?? "nil")")
            }
            print("PASS: a page whose session was refused goes on with its device key")
            return
        }
        if recover {
            try await wait { fixture.loaded.contains(0) }
            let view = fixture.tabs[0]!
            _ = try await view.evaluateJavaScript("""
                sessionStorage.setItem('hz.token', 'fixture-value');
                history.pushState(null, '', '/draft');
                document.querySelector('textarea').value = 'An unsent note';
                window.restoration = new Promise(resolve => addEventListener('hz:workspace-restored', () => resolve(true), { once: true }));
                void 0;
                """)
            var recovery: WorkspaceRemoteRecovery?
            var active = true
            var events: [String] = []
            await WorkspaceRemoteMonitor.run(recovery: nil, network: true, isCurrent: { active }, probe: {
                await WorkspaceWebSession.issue(in: view, for: pages[0].endpoint, requireRenderedShell: recovery != nil)
            }, report: { result in
                switch result {
                case .healthy:
                    events.append("healthy")
                    if recovery != nil {
                        WorkspaceWebSession.reportRestored(in: view, for: pages[0].endpoint)
                        active = false
                    }
                case .lost(let state):
                    recovery = state
                    events.append(state.label(network: true))
                }
            }, jitter: { 1 }, wait: { _ in })
            precondition(events == ["healthy", "Reconnecting…", "healthy"])
            let restored = try await view.callAsyncJavaScript("""
                return await Promise.race([window.restoration, new Promise(resolve => setTimeout(() => resolve(false), 2000))]);
                """, arguments: [:], in: nil, contentWorld: .page) as? Bool
            precondition(restored == true)
            let draft = try await view.evaluateJavaScript("location.pathname + ' ' + document.querySelector('textarea').value") as? String
            precondition(fixture.tabs[0] === view && draft == "/draft An unsent note")
            let written = await WorkspaceWebSession.unsentText(in: view)
            precondition(written == true, "the page has a text nobody sent")
            _ = try await view.evaluateJavaScript("document.querySelector('textarea').value = ' '")
            let blank = await WorkspaceWebSession.unsentText(in: view)
            precondition(blank == false, "nothing written")
            return
        }
        host.layoutSubtreeIfNeeded()
        if firstOpen {
            // HTTP can reach a live host which refuses access or whose service is unhealthy.
            for (index, expected) in [(0, nil), (3, WorkspaceProblem.serviceUnavailable), (7, .denied)] {
                let probe = await Endpoint.probeHost(at: pages[index].endpoint.origin)
                precondition(probe.reachability == .online && probe.issue == expected)
                precondition(probe.address == "127.0.0.1" && probe.clientAddress == "127.0.0.1")
                if expected == .serviceUnavailable { precondition(probe.issue?.title == "Workspace service unavailable") }
            }
            fixture.pending = pages[1]
            try await wait { fixture.loaded.contains(1) }
            let candidate = fixture.tabs[1]!
            let rejected = await WorkspaceWebSession.issue(in: candidate, for: pages[1].endpoint)
            precondition(rejected == .signIn && fixture.current == nil)
            fixture.pending = nil
            try await wait { !candidate.isDescendant(of: host) }
            fixture.pending = pages[6]
            try await wait { fixture.loaded.contains(6) }
            let signedIn = fixture.tabs[6]!
            _ = try await signedIn.evaluateJavaScript("sessionStorage.setItem('hz.token', 'fixture-value')")
            await WorkspaceWebSession.verify(in: signedIn, for: pages[6].endpoint) {
                fixture.pending?.id == pages[6].id
            } completed: { issue in
                precondition(issue == nil && fixture.current == nil)
                fixture.current = fixture.pending
                fixture.pending = nil
            }
            host.layoutSubtreeIfNeeded()
            try await wait { fixture.current?.id == 6 && signedIn.isDescendant(of: host) }
            precondition(fixture.tabs[6] === signedIn)
            print("PASS: first open rejects unsigned workspace and promotes the signed-in tab in place")
            return
        }
        try await wait { fixture.loaded.contains(0) }
        let original = fixture.tabs[0]!
        _ = try await original.evaluateJavaScript("document.querySelector('textarea').value = 'Keep draft';")

        // Nothing loaded is unreachable, never a wrong address: auto-retry must keep going.
        let blank = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        let blocked = ScriptOnlyNavigation()
        blank.navigationDelegate = blocked
        defer { withExtendedLifetime(blocked) {} }
        let nothing = await WorkspaceWebSession.issue(in: blank, for: pages[0].endpoint)
        precondition(nothing == .unavailable, "A tab with no document: \(String(describing: nothing))")
        for id in (emptyShell ? [5] : [1, 2, 3, 4, 7, 8, 6]) {
            if id == 6 {
                // Supersede a signed-in tab before its application shell is ready.
                let delayed = WorkspacePage(endpoint: pages[5].endpoint, id: pages.count)
                fixture.pending = delayed
                try await wait { fixture.loaded.contains(delayed.id) }
                let delayedView = fixture.tabs[delayed.id]!
                _ = try await delayedView.evaluateJavaScript("localStorage.setItem('hz.device', 'fixture-value');")
                var started = false
                var receivedObsoleteResult = false
                let verification = Task { @MainActor in
                    started = true
                    await WorkspaceWebSession.verify(in: delayedView, for: delayed.endpoint) {
                        fixture.pending?.id == delayed.id
                    } completed: { _ in receivedObsoleteResult = true }
                }
                try await wait { started }
                fixture.pending = pages[id]
                _ = try await delayedView.evaluateJavaScript("document.getElementById('root').innerHTML = '<main data-testid=app-shell></main>';")
                await verification.value
                precondition(!receivedObsoleteResult && fixture.current?.id == pages[0].id)
                let draft = try await original.evaluateJavaScript("document.querySelector('textarea').value")
                precondition(draft as? String == "Keep draft")
            }
            fixture.pending = pages[id]
            try await wait { fixture.loaded.contains(id) || fixture.failed.contains(id) }
            let candidate = fixture.tabs[id]!
            if id == 4 {
                precondition(fixture.failed.contains(id))
                // A host that never answered: unreachable, so recovery keeps retrying.
                let unreachable = await WorkspaceWebSession.issue(in: candidate, for: pages[id].endpoint)
                precondition(unreachable == .unavailable && unreachable?.canReconnectAutomatically == true,
                             "Failed load: \(String(describing: unreachable))")
            } else {
                if id != 1 {
                    _ = try await candidate.evaluateJavaScript("localStorage.setItem('hz.device', 'fixture-value');")
                }
                if id == 6 {
                    _ = try await candidate.evaluateJavaScript("sessionStorage.setItem('hz.token', 'expired-fixture');")
                }
                if emptyShell {
                    // Advance the render deadline when the real verifier starts observing the empty root.
                    // Hidden WebKit tabs can suspend wall-clock JS timers while the test window is offscreen.
                    _ = try await candidate.evaluateJavaScript("""
                        const deadline = new AbortController();
                        AbortSignal.timeout = () => deadline.signal;
                        const observe = MutationObserver.prototype.observe;
                        MutationObserver.prototype.observe = function(...args) {
                            observe.apply(this, args);
                            queueMicrotask(() => deadline.abort());
                        };
                        """, in: nil, in: .defaultClient)
                }
                let issue = await WorkspaceWebSession.issue(in: candidate, for: pages[id].endpoint)
                switch id {
                case 1, 2: precondition(issue == .signIn)
                case 3: precondition(issue == .serviceUnavailable && issue?.revokesAccess == false)
                case 5: precondition(issue == .unavailable && issue?.revokesAccess == false)
                case 7: precondition(issue == .denied && issue?.revokesAccess == true)
                case 8: precondition(issue == .wrongAddress, "404 lifecycle: \(String(describing: issue))")
                default: precondition(issue == nil)
                }
            }
            if id == 6 { fixture.current = pages[id] }
            fixture.pending = nil
            host.layoutSubtreeIfNeeded()
            let activeView = id == 6 ? candidate : original
            let removedView = id == 6 ? original : candidate
            try await wait { activeView.isDescendant(of: host) && !removedView.isDescendant(of: host) }
            if id != 6 {
                let draft = try await original.evaluateJavaScript("document.querySelector('textarea').value")
                precondition(draft as? String == "Keep draft")
            }
        }
        if !emptyShell { print("PASS: an unreachable host stays retryable; only a host that answered 404 is a wrong address") }
        print("PASS: missing or revoked sign-in, unavailable host, failed navigation, empty shell and a superseded destination retain the draft; the signed-in destination keeps its tab")
    }
}
