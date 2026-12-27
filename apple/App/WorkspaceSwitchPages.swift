import SwiftUI
import WebKit

struct WorkspacePage: Identifiable {
    let endpoint: Endpoint
    let id: Int
    /// The Heinzel whose chat the page begins with; without one it begins at its start.
    var chat: String?
}

/// A destination keeps its WebKit tab when it becomes the current workspace.
struct WorkspaceSwitchPages<PageContent: View>: View {
    let current: WorkspacePage?
    let pending: WorkspacePage?
    let obscured: Bool
    @ViewBuilder var content: (WorkspacePage, Bool) -> PageContent

    var body: some View {
        ZStack {
            ForEach([current, pending].compactMap { $0 }) { page in
                let hidden = obscured || page.id != current?.id
                content(page, hidden)
                    .opacity(hidden ? 0 : 1)
                    .allowsHitTesting(!hidden)
                    .accessibilityHidden(hidden)
            }
        }
    }
}

/// Both the retained and staged pages can exist at once. Recovery probes the retained page only.
@MainActor final class WorkspacePageSessions {
    private let views = NSMapTable<NSNumber, WKWebView>.strongToWeakObjects()

    func register(_ view: WKWebView, page: Int) { views.setObject(view, forKey: NSNumber(value: page)) }
    func view(for page: Int) -> WKWebView? { views.object(forKey: NSNumber(value: page)) }
}

/// Poll only the active document. The owner invalidates the run on pause, foreground changes or a new selection.
@MainActor enum WorkspaceRemoteMonitor {
    enum Event {
        case healthy
        case lost(WorkspaceRemoteRecovery)
    }

    static func run(recovery: WorkspaceRemoteRecovery?, network: Bool?, isCurrent: () -> Bool,
                    probe: () async -> WorkspaceProblem?, report: (Event) -> Void,
                    jitter: () -> Double = { Double.random(in: 0.9...1.1) },
                    wait: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }) async {
        var recovery = recovery
        var missed = 0
        while isCurrent() && !Task.isCancelled {
            if let recovery, recovery.paused || !recovery.issue.canReconnectAutomatically || network == false { return }
            let issue = await probe()
            guard isCurrent(), !Task.isCancelled else { return }
            let delay: Duration
            if let issue {
                missed += 1
                if missed == 1 && issue.canReconnectAutomatically && recovery == nil {
                    delay = .seconds(2)
                } else {
                    var lost = recovery ?? WorkspaceRemoteRecovery(issue: issue)
                    lost.issue = issue
                    let seconds = lost.nextDelay(jitter: jitter())
                    recovery = lost
                    report(.lost(lost))
                    guard network != false, issue.canReconnectAutomatically else { return }
                    delay = .seconds(seconds)
                }
            } else {
                missed = 0
                recovery = nil
                report(.healthy)
                delay = .seconds(12)
            }
            guard isCurrent(), !Task.isCancelled else { return }
            do { try await wait(delay) } catch { return }
        }
    }
}

@MainActor enum WorkspaceWebSession {
    /// Navigation can finish after the user goes back, chooses a third workspace, or the document reloads.
    static func verify(in view: WKWebView, for endpoint: Endpoint, isCurrent: () -> Bool,
                       completed: (WorkspaceProblem?) -> Void) async {
        let issue = await issue(in: view, for: endpoint, arriving: true)
        if isCurrent() { completed(issue) }
    }

    /// Only a verified recovery emits this signal. The page may refresh failed read queries without navigating.
    static func reportRestored(in view: WKWebView, for endpoint: Endpoint) {
        guard view.url.map(endpoint.owns) == true else { return }
        view.callAsyncJavaScript("""
            if (location.origin === new URL(origin).origin) window.dispatchEvent(new Event('hz:workspace-restored'));
            """, arguments: ["origin": endpoint.origin.absoluteString], in: nil, in: .page, completionHandler: nil)
    }

    /// Whether something is written in the page that nobody sent or saved yet; nil when the page does not answer any more.
    static func unsentText(in view: WKWebView) async -> Bool? {
        await answer(of: """
            const fields = document.querySelectorAll("textarea, input:not([type]), input[type=text], [contenteditable]");
            return [...fields].some(field => !field.disabled && !field.readOnly &&
                Boolean((field.isContentEditable ? field.textContent : field.value)?.trim()));
            """, in: view, world: .defaultClient) as? Bool
    }

    /// What a script returns within `limit`; nil when it fails or the page does not answer any more.
    private static func answer(of script: String, arguments: [String: Any] = [:], in view: WKWebView,
                               world: WKContentWorld, limit: Duration = .seconds(2)) async -> Any? {
        final class Once { var answered = false }
        let once = Once()
        return await withCheckedContinuation { continuation in
            func answer(_ value: Any?) {
                guard !once.answered else { return }
                once.answered = true
                nonisolated(unsafe) let value = value
                continuation.resume(returning: value)
            }
            view.callAsyncJavaScript(script, arguments: arguments, in: nil, in: world) { answer(try? $0.get()) }
            Task {
                try? await Task.sleep(for: limit)
                answer(nil)
            }
        }
    }

    #if os(macOS)
    /// The page's one word for what of it is in use (`answerAppUse` in the web app); nil from a page that does not say.
    /// It hears the question alone: nothing about this Mac, its hz or the app's version, and it can start nothing.
    static func use(of view: WKWebView, for endpoint: Endpoint) async -> String? {
        guard view.url.map(endpoint.owns) == true else { return nil }
        return await answer(of: """
            if (location.origin !== new URL(origin).origin) return null;
            const question = {};
            window.dispatchEvent(new CustomEvent('hz:app-use', {detail: question}));
            return typeof question.use === 'string' ? question.use : null;
            """, arguments: ["origin": endpoint.origin.absoluteString], in: view, world: .page) as? String
    }

    /// Whether the page would sign in by itself after a restart of the app: with the device key it keeps. The session
    /// of its tab alone ends with the app.
    static func staysSignedIn(in view: WKWebView, for endpoint: Endpoint) async -> Bool {
        guard view.url.map(endpoint.owns) == true else { return false }
        return await answer(of: """
            const key = location.origin === new URL(origin).origin && localStorage.getItem('hz.device');
            if (!key) return false;
            const response = await fetch(new URL('/api/lifecycle', location.origin), {
                headers: {Authorization: 'Bearer ' + key}, mode: 'same-origin',
                credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(5000)
            });
            return response.status === 200;
            """, arguments: ["origin": endpoint.origin.absoluteString], in: view, world: .defaultClient,
            limit: .seconds(6)) as? Bool == true
    }
    #endif

    /// Replace the session this tab holds, in place: a reload would drop what the person typed. The next request of the
    /// page uses it, and the `storage` event makes the page read again what the old session was refused.
    static func renew(in view: WKWebView, for endpoint: Endpoint, token: String) async throws {
        guard view.url.map(endpoint.owns) == true else { throw ConnectionError.unverifiedWorkspace }
        let renewed = try await view.callAsyncJavaScript("""
            if (location.origin !== new URL(origin).origin) return false;
            sessionStorage.setItem('hz.token', token);
            window.dispatchEvent(new Event('storage'));
            return sessionStorage.getItem('hz.token') === token;
            """, arguments: ["origin": endpoint.origin.absoluteString, "token": token],
            in: nil, contentWorld: .defaultClient) as? Bool
        guard renewed == true else { throw ConnectionError.unverifiedWorkspace }
    }

    /// A bounded check of the credentials and document in this particular tab. Nothing loaded (a failed load, no URL, an
    /// empty document) is unreachable and keeps retrying; only a host that answered with something that is not a
    /// workspace (a foreign document, 404 or 410) is a wrong address.
    ///
    /// It changes one thing: a page asks with its session alone for as long as it has one. If the host refuses that
    /// session and takes the page's device key, the page lets go of the session, as it does itself after a refused
    /// read. Without this the check was content while every request of a hidden page was refused.
    static func issue(in view: WKWebView, for endpoint: Endpoint,
                      requireRenderedShell: Bool = true, arriving: Bool = false) async -> WorkspaceProblem? {
        guard let url = view.url, url.scheme == "http" || url.scheme == "https" else { return .unavailable }
        guard endpoint.owns(url) else { return .wrongAddress }
        let verdict = try? await view.callAsyncJavaScript("""
            if (!/^https?:$/.test(location.protocol)) return 'unavailable';
            if (location.origin !== new URL(origin).origin) return 'wrongAddress';
            const shell = () => document.querySelector('#root [data-testid="app-shell"]');
            // Asked when the page's first bytes are here, so its scripts may still be on their way: the shell has five
            // seconds from the moment everything has arrived. A document without the app's root has none.
            const arrived = () => !arriving || document.readyState === 'complete';
            const loaded = () => new Promise(resolve => {
                const look = () => {
                    if (!arrived()) return;
                    document.removeEventListener('readystatechange', look);
                    resolve();
                };
                document.addEventListener('readystatechange', look);
                look();
            });
            const rendered = () => new Promise(resolve => {
                let limit = null;
                const observer = new MutationObserver(look);
                const finish = () => {
                    observer.disconnect();
                    document.removeEventListener('readystatechange', look);
                    limit?.removeEventListener('abort', finish);
                    resolve(Boolean(shell()));
                };
                function look() {
                    if (shell()) return finish();
                    if (!arrived() && document.readyState === 'loading') return;
                    if (!document.getElementById('root')) return finish();
                    if (!arrived() || limit) return;
                    limit = AbortSignal.timeout(5000);
                    if (limit.aborted) finish();
                    else limit.addEventListener('abort', finish, {once: true});
                }
                observer.observe(document, {childList: true, subtree: true});
                document.addEventListener('readystatechange', look);
                look();
            });
            // The page's own start picture still covers the shell for a moment: wait for the page itself, not for long.
            const uncovered = async () => {
                const splash = document.getElementById('splash');
                const until = performance.now() + 2000;
                while (splash && !splash.hidden && !splash.hasAttribute('data-leaving') && performance.now() < until) {
                    await new Promise(resolve => setTimeout(resolve, 40));
                }
            };
            const credentials = () => [...new Set([new URLSearchParams(location.hash.slice(1)).get('token'),
                sessionStorage.getItem('hz.token'), localStorage.getItem('hz.device')].filter(Boolean))];
            // A page that is just starting may drop a stale device and pair anew: each is another credential to ask with.
            for (let attempt = 0; attempt < 4; attempt++) {
                const early = !arrived();
                const keys = credentials();
                const refused = [];
                let result = 'signIn';
                try {
                    for (const key of keys) {
                        const response = await fetch(new URL('/api/lifecycle', location.origin), {
                            headers: {Authorization: 'Bearer ' + key}, mode: 'same-origin',
                            credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(5000)
                        });
                        if (response.status === 401) { refused.push(key); continue; }
                        if (response.status === 200) {
                            const lifecycle = await response.json();
                            result = typeof lifecycle.instance === 'string' && lifecycle.instance.length > 0 &&
                                typeof lifecycle.version === 'string' && lifecycle.version.length > 0 ? 'ready' : 'unavailable';
                        } else if (response.status === 403) result = 'denied';
                        else if (response.status === 404 || response.status === 410) result = 'wrongAddress';
                        else if (response.status >= 500) result = 'serviceUnavailable';
                        else result = 'unavailable';
                        break;
                    }
                    if (result === 'ready' && requireRenderedShell) {
                        if (await rendered()) await uncovered();
                        else result = 'unavailable';
                    }
                } catch { result = 'unavailable'; }
                // Until the page has loaded only a good answer counts: it may be about to sign in.
                if (early && result !== 'ready') { await loaded(); continue; }
                const current = credentials();
                if (keys.length !== current.length || !keys.every((key, index) => key === current[index])) continue;
                if (result === 'ready' && refused.includes(sessionStorage.getItem('hz.token'))) {
                    sessionStorage.removeItem('hz.token');
                    window.dispatchEvent(new Event('storage'));
                }
                return result;
            }
            return 'unavailable';
            """, arguments: ["origin": endpoint.origin.absoluteString, "requireRenderedShell": requireRenderedShell,
                              "arriving": arriving],
            in: nil, contentWorld: .defaultClient) as? String
        switch verdict {
        case "ready": return nil
        case "signIn": return .signIn
        case "denied": return .denied
        case "serviceUnavailable": return .serviceUnavailable
        case "wrongAddress": return .wrongAddress
        default: return .unavailable
        }
    }
}
