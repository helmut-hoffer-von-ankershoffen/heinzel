import CoreFoundation
import SwiftUI
import WebKit
#if os(iOS)
import SafariServices
#endif
#if DEBUG
import OSLog
#endif

@MainActor
final class Navigation: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply {
    private enum ProvisionalLoad {
        case idle
        case loading(WKNavigation?)
    }

    private enum GuestHandoff: String {
        case external = "browser-external"
        #if os(iOS)
        case safari = "browser-safari"
        #endif

        @MainActor
        func target(in browser: IntegratedBrowser) -> IntegratedBrowser.ExternalTarget? {
            switch self {
            case .external: browser.externalTarget()
            #if os(iOS)
            case .safari: browser.safariTarget()
            #endif
            }
        }
    }

    private let endpoint: Endpoint
    // This context is fixed for the lifetime of the WKWebView. Never replace it
    // in response to a later callback from the same view.
    private let widgetActivation: ActivityCatalog.Activation?
    private let requiresVerification: () -> Bool
    private let isSelected: () -> Bool
    private let ready: () -> Void
    private let reportHostName: (String) -> Void
    private let reportBackendVersion: (WorkspaceVersionObservation) -> Void
    var reportWidgetBackendUnsupported: (Bool) -> Void
    private let versionRefresh = WorkspaceVersionRefresh()
    private var lookedUpHostName = false
    weak var workspace: WKWebView?
    #if os(iOS)
    private var backgroundObservation: NSKeyValueObservation?
    var pageEnd: NSKeyValueObservation?
    #endif
    private var widgetActivity: Task<Void, Never>?
    private var enrollmentTask: Task<Void, Never>?
    private var attemptedEnrollment = false
    private var deferredEnrollmentRevision: Int?
    private var enrolling = false
    private var widgetRefreshRevision = 0
    private var chatLink = ChatDeepLink()
    var answer = NativeChatAnswer()

    #if os(macOS)
    func pictureDestination(scope: String, chat: String) async -> PromptPictureTarget? {
        let revision = documentRevision
        guard let workspace, NativeRoute.isSessionID(chat), case .idle = provisionalLoad,
              hasCommittedWorkspace, isSelected(), !requiresVerification(), isWidgetWorkspaceCurrent(), widgetContextCurrent,
              workspace.url.map(endpoint.owns) == true, scope == ActivityWidgetData.currentScope(for: endpoint.origin)
        else { return nil }
        let target = try? await inspectWorkspace(in: workspace, arguments: ["sessionID": chat], body: """
            const response = await fetch('/api/heinzel/adding?' + new URLSearchParams({session_id: sessionID}), options);
            if (!response.ok) return null;
            const info = await response.json();
            return info.pictures === true && info.binds_goes_to === true &&
              typeof info.goes_to === 'string' && typeof info.destination_id === 'string'
                ? {name: info.goes_to, id: info.destination_id} : null;
            """) as? [String: String]
        guard revision == documentRevision, self.workspace === workspace, isSelected(), !requiresVerification(),
              isWidgetWorkspaceCurrent(), widgetContextCurrent,
              scope == ActivityWidgetData.currentScope(for: endpoint.origin),
              let target else { return nil }
        return PromptPictureTarget(target["name"], target["id"])
    }

    /// Upload only after Send, through the selected workspace's isolated page. A changed document loses authority.
    func addPromptScreenshot(_ png: Data, scope: String, chat: String, destination: PromptPictureTarget) async -> String? {
        let revision = documentRevision
        guard let workspace, NativeRoute.isSessionID(chat), !png.isEmpty, png.count <= 20 * 1024 * 1024 else { return nil }
        func current() -> Bool {
            guard case .idle = provisionalLoad else { return false }
            return self.workspace === workspace && revision == documentRevision && hasCommittedWorkspace &&
                isSelected() && !requiresVerification() &&
                scope == ActivityWidgetData.currentScope(for: endpoint.origin) && isWidgetWorkspaceCurrent() &&
                widgetContextCurrent && workspace.url.map(endpoint.owns) == true
        }
        guard current() else { return nil }
        let arguments = ["sessionID": chat, "content": png.base64EncodedString(),
                         "destination": destination.name, "destinationID": destination.id]
        let receipt = try? await inspectWorkspace(in: workspace, arguments: arguments, body: """
            const response = await fetch('/api/heinzel/file-add', {
                ...options, method: 'POST', signal: AbortSignal.timeout(30000),
                headers: { ...options.headers, 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: sessionID, name: 'Screenshot.png', content,
                    expected_goes_to: destination, expected_destination_id: destinationID })
            });
            if (!response.ok) return null;
            const file = await response.json();
            return file.kind === 'picture' && file.expected_goes_to === destination &&
              file.expected_destination_id === destinationID && typeof file.id === 'string' ? file.id : null;
            """) as? String
        guard current(), let receipt, NativePromptRequest.validScreenshotID(receipt) else { return nil }
        return receipt
    }
    #endif

    func sendPrompt(_ request: NativePromptRequest,
                    onDelivered: (@MainActor () -> Void)? = nil) async -> NativePromptOutcome {
        guard request.isValid, let workspace,
              request.workspaceScope == ActivityWidgetData.currentScope(for: endpoint.origin), isWidgetWorkspaceCurrent(), widgetContextCurrent,
              hasCommittedWorkspace, case .idle = provisionalLoad,
              workspace.url.map(endpoint.owns) == true else { return .unavailable }
        let revision = documentRevision
        // What the page says of the device with every request of its own (`web/src/place/device.ts`).
        let arguments: [String: Any] = [
            "sessionID": request.recipientID, "requestID": request.requestID, "prompt": request.text,
            "screenshotID": request.screenshotID ?? "",
            "device": WhereIAm.shared.headers(for: endpoint.placeName),
        ]
        let current = { [self] in
            revision == documentRevision && isWidgetWorkspaceCurrent() && widgetContextCurrent &&
                workspace.url.map(endpoint.owns) == true
        }
        do {
            // The reply is awaited by the app, not the page, so it needs the page's credential before the send.
            guard let token = try await inspectWorkspace(in: workspace, body: "return token;") as? String else {
                return .unavailable
            }
            guard token.wholeMatch(of: /[A-Za-z0-9_-]{32,}/) != nil else { return .signIn }
            if request.screenshotID != nil {
                #if os(macOS)
                guard await request.confirmsScreenshot(using: pictureDestination) else { return .destinationUnconfirmed }
                #else
                return .destinationUnconfirmed
                #endif
            }
            guard current() else { return .unavailable }
            let inbox = try await inspectWorkspace(in: workspace, arguments: arguments, body: """
                const response = await fetch('/api/heinzel/chat', {
                    ...options, method: 'POST',
                    headers: { ...options.headers, ...device, 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: sessionID, request_id: requestID, message: prompt,
                        when_busy: 'follow_up', ...(screenshotID ? {things: [screenshotID]} : {}) })
                });
                if (response.status === 401 || response.status === 403) return 'sign-in';
                if (response.status === 404 || response.status === 422) return 'rejected';
                if (!response.ok) return 'unconfirmed';
                const answer = await response.json();
                if (answer.session_id !== sessionID || answer.request_id !== requestID ||
                    !['started', 'queued', 'steered'].includes(answer.disposition) ||
                    !Number.isInteger(answer.inbox_position) || answer.inbox_position <= 0) return 'unconfirmed';
                return 'delivered';
                """) as? String
            guard current() else { return .unconfirmed }
            switch inbox {
            case "delivered":
                #if os(iOS)
                if let activation = renewedActivation, activation.scope == request.workspaceScope {
                    PhoneWork.shared.turn(.received, session: request.recipientID, request: request.requestID,
                                          activation: activation, requested: .now)
                }
                #endif
                onDelivered?()
            case "sign-in", "": return .signIn
            case "rejected": return .rejected
            default: return .unconfirmed
            }
            // Acceptance only writes the inbox. The answer operation runs or safely recovers this exact turn; the
            // app waits for it, so a reload of this page (Open chat) or a closed window does not cut it off.
            let outcome = await answer.answer(origin: endpoint.origin, token: token,
                                              sessionID: request.recipientID, requestID: request.requestID)
            #if os(iOS)
            if let activation = renewedActivation, activation.scope == request.workspaceScope,
               PhoneWork.shared.permits(activation) {
                if outcome == .accepted {
                    PhoneWork.shared.turn(.finished, session: request.recipientID, request: request.requestID,
                                          activation: activation, requested: .now)
                } else if outcome == .signIn, current() {
                    PhoneWork.shared.forget()
                }
            }
            #endif
            return outcome
        } catch {
            return .unconfirmed
        }
    }

    #if os(macOS)
    /// Runs a countdown button the page asked for (`late`, `extend`, `ended`, `gonext`); set by the app at start.
    static var attentionAct: (@MainActor (String, String?, Int?) -> Void)?

    /// The key of an AI on all of the person's Macs (ADR 0212), and which workspace is this Mac's own; set at start, in
    /// a build that is signed for it.
    static var sharedKeys: (keys: SharedKeys, isLocal: (Endpoint) -> Bool)?

    /// One request of the page about a shared key: facts, a press, or the act that press is for. Never answers a key.
    private func sharedKey(_ body: Any, at revision: Int) async -> (Any?, String?) {
        guard let shared = Self.sharedKeys, shared.isLocal(endpoint), isSelected(), revision == documentRevision,
              case .idle = provisionalLoad, let request = body as? [String: Any],
              let action = request["action"] as? String, let option = request["option"] as? String else {
            return (nil, SharedKeyProblem.build.rawValue)
        }
        let keys = shared.keys
        let press = (request["press"] as? String).flatMap(UUID.init(uuidString:))
        do {
            switch action {
            case "facts": break
            case "press":
                guard let act = (request["act"] as? String).flatMap(SharedKeyPress.Act.init(rawValue:)),
                      let press = keys.pressed(act, option: option) else { throw SharedKeyProblem.press }
                return (press.uuidString, nil)
            case "share": try await keys.share(option: option, typed: request["key"] as? String, press: press)
            case "take": try await keys.take(option: option, press: press)
            case "back": try await keys.takeBack(option: option, everywhere: false, press: press)
            case "everywhere": try await keys.takeBack(option: option, everywhere: true, press: press)
            default: throw SharedKeyProblem.build
            }
            let encoder = JSONEncoder()
            encoder.dateEncodingStrategy = .iso8601
            return (String(decoding: try encoder.encode(await keys.facts(option: option)), as: UTF8.self), nil)
        } catch {
            return (nil, (error as? SharedKeyProblem ?? .cloud).rawValue)
        }
    }

    /// Tells the workspace's page about the countdown (`heinzel:panel { countdown }`) so its sidebar can show the strip.
    func sendPanel(_ detail: [String: Any]) {
        guard isSelected(), let workspace, let script = MenuBarPageScript.dispatch(detail) else { return }
        workspace.evaluateJavaScript(script, completionHandler: nil)
    }

    /// The sections surface of this workspace with its current session, for the menu bar window's one web view.
    /// `mode` is the window's appearance (`light` or `dark`); `meetings` and `plugins` are the ids switched on.
    func menuBarSectionsURL(mode: String, meetings: String, plugins: String) async -> URL? {
        guard let base = await menuBarCalendarURL(mode: mode),
              var url = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return nil }
        url.queryItems = (url.queryItems ?? []) + [
            URLQueryItem(name: "layout", value: "sections"),
            URLQueryItem(name: "meetings", value: meetings),
            URLQueryItem(name: "plugins", value: plugins),
        ]
        return url.url
    }

    /// The calendar surface of this workspace with its current session. `mode` is the window's appearance.
    func menuBarCalendarURL(mode: String) async -> URL? {
        guard let workspace, isWidgetWorkspaceCurrent(), widgetContextCurrent, hasCommittedWorkspace,
              case .idle = provisionalLoad, workspace.url.map(endpoint.owns) == true,
              let token = try? await inspectWorkspace(in: workspace, body: "return token;") as? String,
              token.wholeMatch(of: /[A-Za-z0-9_-]{32,}/) != nil,
              workspace.url.map(endpoint.owns) == true,
              var url = URLComponents(url: endpoint.origin, resolvingAgainstBaseURL: false) else { return nil }
        url.path = "/"
        url.queryItems = [URLQueryItem(name: "surface", value: "menubar-calendar"),
                          URLQueryItem(name: "mode", value: mode == "dark" ? "dark" : "light")]
        url.fragment = "token=" + token
        return url.url
    }
    #endif

    #if os(macOS)
    /// The read credential of this Mac's countdown, issued over the page's paired connection by the route widgets
    /// use. The device token stays in the page; only the widget credential crosses, and the app keeps it in memory.
    func countdownCredential() async -> (token: String, workspaceID: String)? {
        guard isSelected(), let workspace, workspace.url.map(endpoint.owns) == true else { return nil }
        let value = try? await workspace.callAsyncJavaScript("""
            if (location.origin !== new URL(origin).origin) return null;
            const device = localStorage.getItem('hz.device');
            if (!device) return null;
            const response = await fetch('/api/_web/widget-credential', {
                method: 'POST', headers: { Authorization: `Bearer ${device}` }, redirect: 'error',
                credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(5000)
            });
            if (!response.ok) return null;
            const { token, workspace_id } = await response.json();
            return [token, workspace_id];
            """, arguments: ["origin": endpoint.origin.absoluteString], in: nil, contentWorld: .defaultClient)
        guard self.workspace === workspace, let pair = value as? [String], pair.count == 2,
              pair[0].wholeMatch(of: /hzw_[A-Za-z0-9_-]{32,128}/) != nil,
              pair[1].wholeMatch(of: /[a-f0-9]{64}/) != nil else { return nil }
        return (pair[0], pair[1])
    }

    /// One countdown act through this page's signed-in session (`attention-web-act`, what the web app sends): the
    /// status and body the signed device route would answer; a nil body when the web head itself refused with that
    /// status; nil when the page could not ask. The session token stays in the page.
    func countdownWebAct(_ body: String, timeout: Int) async -> (Int, Data?)? {
        guard isSelected(), let workspace, workspace.url.map(endpoint.owns) == true,
              let value = try? await inspectWorkspace(in: workspace, arguments: ["act": body, "timeout": timeout * 1000],
                                                      body: Self.countdownWebActScript)
        else { return nil }
        guard self.workspace === workspace, let pair = value as? [Any], pair.count == 2,
              let status = (pair[0] as? NSNumber)?.intValue else { return nil }
        guard let text = pair[1] as? String else { return (status, nil) }
        guard text.utf8.count <= AttentionClient.maxBody else { return nil }
        return (status, Data(text.utf8))
    }

    /// Runs inside `inspectWorkspace`, after its origin and token checks.
    static let countdownWebActScript = """
        const response = await fetch('/api/org/attention-web-act', {
            ...options, method: 'POST', signal: AbortSignal.timeout(timeout),
            headers: { ...options.headers, 'Content-Type': 'application/json' },
            body: JSON.stringify({ body: act })
        });
        if (!response.ok) return [response.status, null];
        const answer = await response.json();
        return [answer.status, JSON.stringify(answer.body ?? {})];
        """

    var countdownEndpoint: Endpoint { endpoint }

    /// One request of the alerts window through this page's signed-in session (ADR 0245): the body hz answered with,
    /// or nil. A `body` makes it a POST. The session token stays in the page.
    func alertRequest(_ path: String, body: String? = nil, post: Bool = false) async -> Data? {
        guard isSelected(), let workspace, workspace.url.map(endpoint.owns) == true,
              let value = try? await inspectWorkspace(
                in: workspace, arguments: ["path": path, "body": body ?? "", "post": post || body != nil], body: """
                    const response = await fetch(path, {
                        ...options, method: post ? 'POST' : 'GET',
                        headers: { ...options.headers, 'Content-Type': 'application/json' },
                        ...(body ? { body } : {})
                    });
                    return response.ok ? await response.text() : null;
                    """) as? String,
              self.workspace === workspace, value.utf8.count <= 131_072 else { return nil }
        return Data(value.utf8)
    }

    /// Has the page go where an alert leads; hz made the path.
    func openAlert(route: String) {
        guard let workspace, workspace.url.map(endpoint.owns) == true,
              let data = try? JSONEncoder().encode(route) else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new CustomEvent('hz:alert-open', { detail: { route: "
            + String(decoding: data, as: UTF8.self) + " } }))", completionHandler: nil)
    }
    #endif

    func openChat(_ request: HeinzelChatRequest) {
        guard NativeRoute.isSessionID(request.id),
              let ready = chatLink.offer(request, ready: chatDestination(for: request) != nil, permits: permitsChat) else { return }
        load(chat: ready)
    }

    /// A chat link that arrived while the page was reloading or not yet current opens once the page is ready.
    private func openQueuedChat() {
        guard let queued = chatLink.queued, let ready = chatLink.retry(ready: chatDestination(for: queued) != nil, permits: permitsChat) else { return }
        load(chat: ready)
    }

    private var chatOpening: Task<Void, Never>?

    /// A page that is up goes to the chat in place (ADR 0170), with what it already knows; loading it anew is for a page
    /// that does not know the contract, or has no answer in time.
    private func load(chat request: HeinzelChatRequest) {
        guard let workspace, chatDestination(for: request) != nil else { return }
        let revision = documentRevision
        // Of two taps while the page loads, the later one counts: the earlier must not land after it.
        chatOpening?.cancel()
        chatOpening = Task { [weak self, weak workspace] in
            guard let self, let workspace else { return }
            if await openInPlace(request, in: workspace) { return }
            guard !Task.isCancelled, self.workspace === workspace, revision == documentRevision,
                  permitsChat(request), let again = chatDestination(for: request),
                  workspace.url != again else { return }
            workspace.load(URLRequest(url: again))
        }
    }

    private func openInPlace(_ request: HeinzelChatRequest, in view: WKWebView) async -> Bool {
        let envelope: [String: Any] = ["v": 1, "id": request.request.uuidString.lowercased(), "action": "open-chat",
                                       "args": ["heinzel": request.id]]
        for _ in 0..<15 where !Task.isCancelled {
            guard workspace === view, permitsChat(request), chatDestination(for: request) != nil else { return false }
            let answer = try? await view.callAsyncJavaScript("""
                const contract = window.heinzelNativeContract;
                if (!contract) return "not-ready";
                if (!contract.versions.includes(1)) return "none";
                const ack = await contract.deliver(envelope);
                return ack && ack.ok === false ? ack.reason : "ok";
                """, arguments: ["envelope": envelope], contentWorld: .page) as? String
            if answer == "ok" { return true }
            // Right after the first load it has not published itself yet, or its list of Heinzels is still on the way.
            guard answer == "not-ready" else { return false }
            try? await Task.sleep(for: .milliseconds(200))
        }
        return false
    }

    private func permitsChat(_ request: HeinzelChatRequest) -> Bool {
        guard let ticket = request.workTicket else { return true }
        #if os(iOS)
        return PhoneWork.shared.destination(ticket) == .chat(workspace: request.workspaceScope, id: request.id)
        #else
        return false
        #endif
    }

    private func chatDestination(for request: HeinzelChatRequest) -> URL? {
        guard let workspace,
              request.workspaceScope == ActivityWidgetData.currentScope(for: endpoint.origin), isWidgetWorkspaceCurrent(), widgetContextCurrent,
              hasCommittedWorkspace, case .idle = provisionalLoad,
              workspace.url.map(endpoint.owns) == true,
              var url = URLComponents(url: endpoint.origin, resolvingAgainstBaseURL: false) else { return nil }
        url.path = "/heinzel"
        url.queryItems = [URLQueryItem(name: "chat", value: request.id)]
        return url.url
    }

    func setWidgetActivityEnabled(_ enabled: Bool, revision: Int = 0) {
        #if os(macOS)
        guard enabled, isWidgetWorkspaceCurrent(), widgetContextCurrent, let host = workspace else {
            MacMenuHostSource.scheduler.remove(owner: ObjectIdentifier(self))
            return
        }
        // The retained host is the only Mac refresh source. iOS retains its own cadence.
        MacMenuHostSource.scheduler.install(owner: ObjectIdentifier(self), revision: revision) { [self, host] in
            guard !Task.isCancelled, workspace === host else { return }
            await refreshWidgetActivity()
            // Asked for here too, for an hz whose page does not say when a card changed.
            HeinzelCardMacFeed.shared.page = { [weak self] in self?.cardPage() }
            await HeinzelCardMacFeed.shared.refresh()
        }
        #else
        // A verified page can finish behind the chooser. A first sign-in has no widget scope yet.
        if deferredEnrollmentRevision == documentRevision, let workspace, hasCommittedWorkspace, case .idle = provisionalLoad {
            scheduleWidgetEnrollment(in: workspace, revision: documentRevision)
        }
        guard enabled else {
            guard widgetActivity != nil else { return }
            widgetActivity?.cancel()
            widgetActivity = nil
            // What was answered since the last round shows at once: each card asks the workspace itself.
            ActivityWidgetData.reload()
            return
        }
        guard widgetActivity == nil || widgetRefreshRevision != revision else { return }
        widgetRefreshRevision = revision
        widgetActivity?.cancel()
        widgetActivity = Task { [weak self] in
            while !Task.isCancelled, self != nil {
                await self?.refreshWidgetActivity()
                do { try await Task.sleep(for: .seconds(45)) } catch { return }
            }
        }
        #endif
    }

    #if os(macOS)
    /// Lets the cards of the widget "From my Heinzels" be asked for through this page, while it is the current one.
    private func cardPage() -> (scope: String, ask: HeinzelCardMacFeed.Ask)? {
        guard isWidgetWorkspaceCurrent(), widgetContextCurrent, hasCommittedWorkspace, let workspace,
              workspace.url.map(endpoint.owns) == true, let scope = ActivityWidgetData.currentScope(for: endpoint.origin) else { return nil }
        let revision = documentRevision, invalidation = ActivityWidgetData.invalidation
        return (scope, { [weak self, weak workspace] name, query, tag, body, most in
            guard let self, let workspace, revision == self.documentRevision, self.workspace === workspace else { return nil }
            var address = URLComponents()
            address.path = "/api/_web/" + name
            if !query.isEmpty { address.queryItems = query }
            let arguments: [String: Any] = ["path": address.string ?? "", "tag": tag ?? "", "sent": body.map { String(decoding: $0, as: UTF8.self) } ?? "", "most": most]
            let result = try? await self.inspectWorkspace(in: workspace, arguments: arguments, body: """
                const headers = { ...options.headers };
                if (tag) headers['If-None-Match'] = tag;
                if (sent) headers['Content-Type'] = 'application/json';
                const response = await fetch(path, { ...options, headers, ...(sent ? { method: 'POST', body: sent } : {}) });
                const bytes = new Uint8Array(await response.arrayBuffer());
                if (bytes.length > most) return null;
                let text = '';
                for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
                return JSON.stringify([String(response.status), response.headers.get('etag') ?? '', btoa(text)]);
                """) as? String
            // The pairing may have ended meanwhile: nothing of it is kept then.
            guard let result, revision == self.documentRevision, invalidation == ActivityWidgetData.invalidation,
                  self.isWidgetWorkspaceCurrent(), self.widgetContextCurrent,
                  let parts = try? JSONDecoder().decode([String].self, from: Data(result.utf8)), parts.count == 3,
                  let status = Int(parts[0]), let data = Data(base64Encoded: parts[2]) else { return nil }
            return .init(status: status, body: data, tag: HeinzelCardAnswer.tag(parts[1]))
        })
    }
    #endif

    private func refreshWidgetActivity() async {
        guard isWidgetWorkspaceCurrent(), widgetContextCurrent, let workspace, workspace.url.map(endpoint.owns) == true else { return }
        let revision = documentRevision
        let invalidation = ActivityWidgetData.invalidation
        guard let refreshToken = widgetActivation == nil ? ActivityWidgetData.legacyRefreshToken() : ActivityWidgetData.refreshToken() else { return }
        guard widgetContextCurrent else { return }
        let refreshActivation = renewedActivation
        // The session and device tokens stay inside WebKit.
        guard let scope = ActivityWidgetData.currentScope(for: endpoint.origin) else { return }
        let details = ActivityWidgetData.requestedDetails(scope: scope)
        let artwork = Self.widgetArtwork
        #if os(iOS)
        let requested = Date.now
        #endif
        let result = try? await inspectWorkspace(in: workspace, arguments: ["detailIDs": details], body: """
            \(artwork)
            const response = await fetch('/api/heinzel/sessions', options);
            if (response.status === 401 || response.status === 403) return '';
            if (!response.ok) return null;
            const { sessions } = await response.json();
            if (!Array.isArray(sessions) || sessions.some(session => typeof session?.state !== 'string')) return null;
            const poses = {
                paused: 'paused', stuck: 'blocked', waiting_for_you: 'waiting', overloaded: 'overloaded',
                working: 'hammering', waiting_on_others: 'watching', proud: 'done', asleep: 'asleep'
            };
            const seconds = value => typeof value === 'string' && Number.isFinite(Date.parse(value))
                ? Date.parse(value) / 1000 : null;
            const makePortrait = async (appearance, activity) => {
                if (typeof heinzelSvg !== 'function') return null;
                const svg = heinzelSvg({ ...appearance, state: poses[activity] ?? 'dozing' }, 'bust');
                const image = new Image();
                image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
                await image.decode();
                const canvas = document.createElement('canvas');
                canvas.width = canvas.height = 100;
                const context = canvas.getContext('2d');
                if (!context) return null;
                context.drawImage(image, 0, 0, 100, 100);
                return canvas.toDataURL('image/png').split(',')[1] ?? null;
            };
            const eligible = sessions.filter(item =>
                typeof item.session_id === 'string' && /^hz-[0-9A-HJKMNP-TV-Z]{26}$/.test(item.session_id) &&
                typeof item.name === 'string' && item.state !== 'retired');
            const catalog = eligible.map(item => ({
                id: item.session_id, name: item.name.slice(0, 128), state: item.state.slice(0, 32),
                activity: typeof item.activity === 'string' ? item.activity.slice(0, 32) : null,
                asks: Number.isInteger(item.waiting_count) && item.waiting_count >= 0 ? item.waiting_count : null,
                lastApproved: seconds(item.last_approved_at)
            }));
            const chosen = eligible.filter(item => detailIDs.includes(item.session_id));
            const selected = new Set(chosen.map(item => item.session_id));
            const rich = [...chosen, ...eligible.filter(item => !selected.has(item.session_id))].slice(0, 40);
            // The first dozen carry their latest words. A workspace without that operation answers 404: then none do.
            const asked = rich.slice(0, 12).map(item => 'session_ids=' + encodeURIComponent(item.session_id)).join('&');
            const said = asked ? await fetch('/api/heinzel/last-words?' + asked, options)
                .then(response => response.ok ? response.json() : []).catch(() => []) : [];
            const words = new Map((Array.isArray(said) ? said : []).map(one => [one.session_id, one]));
            const roster = await Promise.all(rich.map(async item => {
                const last = words.get(item.session_id);
                const details = detailIDs.includes(item.session_id) ? fetch(
                    '/api/heinzel/session?session_id=' + encodeURIComponent(item.session_id) + '&limit=1', options
                ).then(response => response.ok ? response.json() : null).catch(() => null) : null;
                const [portrait, calm, detail] = await Promise.all([
                    makePortrait(item.appearance ?? {}, item.activity).catch(() => null),
                    last && poses[item.activity] ? makePortrait(item.appearance ?? {}, 'idle').catch(() => null) : null, details
                ]);
                return {
                    id: item.session_id, name: item.name.slice(0, 128), state: item.state,
                    activity: typeof item.activity === 'string' ? item.activity : null,
                    asks: Number.isInteger(item.waiting_count) && item.waiting_count >= 0 ? item.waiting_count : null,
                    lastApproved: seconds(item.last_approved_at),
                    nextWake: detail?.schedule?.status === 'active' ? seconds(detail.schedule.next_wake) : null,
                    portrait, calm,
                    ...(last ? {
                        says: last.words, said_by: last.by, said_at: seconds(last.at), wants: last.asks,
                        question: last.question === true, wrote_at: seconds(last.wrote_at),
                        ...(eligible.length === 1 ? { talk: last.talk } : {})
                    } : {})
                };
            }));
            return JSON.stringify({
                awake: Math.min(9999, sessions.filter(session => session.state === 'awake').length),
                waiting: Math.min(9999, sessions.filter(session => session.state !== 'retired' && Number.isInteger(session.waiting_count) && session.waiting_count > 0).length),
                roster, catalog
            });
            """) as? String
        guard !Task.isCancelled, revision == documentRevision, invalidation == ActivityWidgetData.invalidation, self.workspace === workspace,
              let result, isWidgetWorkspaceCurrent(), widgetContextCurrent else { return }
        let changed: Bool
        if result.isEmpty {
            if let refreshActivation {
                _ = WidgetCredentialStore.invalidateShared(refreshActivation)
            } else {
                _ = WidgetCredentialStore.clearShared(expectedToken: refreshToken)
            }
            ActivityWidgetData.reload()
            return
        }
        else if let snapshot = try? JSONDecoder().decode(WidgetSnapshotResponse.self, from: Data(result.utf8)) {
            changed = ActivityWidgetData.save(awake: snapshot.awake, waiting: snapshot.waiting, heinzels: snapshot.roster,
                                              entries: snapshot.catalog, workspaceScope: scope, expectedToken: refreshToken)
            #if os(iOS)
            if changed, hasCommittedWorkspace, isSelected(), !requiresVerification(), case .idle = provisionalLoad {
                let statuses = snapshot.catalog.map { WorkWatch.Row(id: $0.id, state: $0.state, activity: $0.activity) }
                PhoneWork.shared.observe(statuses, scope: scope, activation: refreshActivation, requested: requested)
            }
            #endif
        } else { return }
        if changed { ActivityWidgetData.reload() }
    }


    private static let widgetArtwork: String = {
        guard let url = Bundle.main.url(forResource: "HeinzelArtwork", withExtension: "js") else { return "" }
        return (try? String(contentsOf: url, encoding: .utf8)) ?? ""
    }()

    private struct WidgetSnapshotResponse: Decodable {
        let awake: Int
        let waiting: Int
        let roster: [WidgetHeinzel]
        let catalog: [CatalogHeinzel]
    }

    #if os(iOS)
    /// Told to every document as it begins, and to the shown one on each change.
    var surroundings = PageSurroundings() {
        didSet { if surroundings != oldValue { tellSurroundings() } }
    }

    private func tellSurroundings() {
        if let workspace { surroundings.apply(to: workspace) }
    }

    func observeBackground(of view: WKWebView, onChange: @escaping @MainActor @Sendable (Color) -> Void) {
        backgroundObservation = view.observe(\.underPageBackgroundColor, options: [.initial, .new]) { [weak view] _, _ in
            Task { @MainActor in
                guard let view else { return }
                onChange(Color(uiColor: view.underPageBackgroundColor))
            }
        }
    }
    #endif
    private let browser = IntegratedBrowser()
    private var nativeAudio: AnyObject?
    private var audioWatch: Task<Void, Never>?
    #if os(macOS)
    /// The kept yes, the capture and the window as the bridge sees them; a test puts its own here and opens no tap.
    var systemAudioDefaults = UserDefaults.standard
    var makeSystemAudio: () -> any SystemAudioCapture = { SystemAudio() }
    var systemAudioWindow: (NSWindow?) -> SystemAudioWindow = { .of($0) }
    /// The app ended a capture whose page is reached over the network: only the person's press starts the next.
    var audioNeedsPress = false
    private var audioOffer: (revision: Int, answer: Task<Bool, Never>)?
    #endif
    private var externalLinks = ExternalLinkHandoff()
    private var guestExternalLinks = ExternalLinkHandoff()
    private let guestDNS = BoundedGuestDNS()
    private var provisionalLoad = ProvisionalLoad.idle
    private var hasCommittedWorkspace = false
    private var documentRevision = 0
    private var currentNavigation: WKNavigation?
    /// The page whose session is asked after since its first bytes came; its end has nothing left to ask.
    private var verifying: WKNavigation?
    #if os(macOS)
    private weak var observedWindow: NSWindow?
    private var mouseMonitor: Any?
    private var dragLayout: TitleBarDragLayout?
    #else
    private var noticeConfirmation: CheckedContinuation<Bool, Never>?
    private weak var noticeAlert: UIAlertController?
    #endif
    private let reportError: (WorkspaceProblem) -> Void
    var isWidgetWorkspaceCurrent: () -> Bool
    private let isMenuWorkspaceCurrent: () -> Bool
    private let openWorkspaceChooser: () -> Bool
    private let selectedWorkspaceName: () -> String?
    private let severalWorkspaces: () -> Bool
    private let isOwnWorkspace: () -> Bool
    private let machineWorkspaces: () -> [MachineWorkspace]
    private let openChatElsewhere: (_ address: String, _ heinzel: String) -> Bool
    private let isEnrollmentViewCurrent: () -> Bool

    init(endpoint: Endpoint, isSelected: @escaping () -> Bool, requiresVerification: @escaping () -> Bool, ready: @escaping () -> Void, reportHostName: @escaping (String) -> Void,
         reportBackendVersion: @escaping (WorkspaceVersionObservation) -> Void,
         reportWidgetBackendUnsupported: @escaping (Bool) -> Void = { _ in },
         reportError: @escaping (WorkspaceProblem) -> Void, isWidgetWorkspaceCurrent: @escaping () -> Bool,
         isMenuWorkspaceCurrent: @escaping () -> Bool, selectedWorkspaceName: @escaping () -> String?,
         severalWorkspaces: @escaping () -> Bool = { false },
         isOwnWorkspace: @escaping () -> Bool = { false },
         openWorkspaceChooser: @escaping () -> Bool = { false },
         machineWorkspaces: @escaping () -> [MachineWorkspace] = { [] },
         openChatElsewhere: @escaping (_ address: String, _ heinzel: String) -> Bool = { _, _ in false },
         isEnrollmentViewCurrent: @escaping () -> Bool) {
        self.endpoint = endpoint
        self.requiresVerification = requiresVerification
        self.isSelected = isSelected
        let activation = ActivityWidgetData.currentActivation()
        self.widgetActivation = activation?.endpoint == endpoint.origin.absoluteString ? activation : nil
        self.ready = ready
        self.reportHostName = reportHostName
        self.reportBackendVersion = reportBackendVersion
        self.reportWidgetBackendUnsupported = reportWidgetBackendUnsupported
        self.reportError = reportError
        self.isWidgetWorkspaceCurrent = isWidgetWorkspaceCurrent
        self.isMenuWorkspaceCurrent = isMenuWorkspaceCurrent
        self.openWorkspaceChooser = openWorkspaceChooser
        self.selectedWorkspaceName = selectedWorkspaceName
        self.severalWorkspaces = severalWorkspaces
        self.isOwnWorkspace = isOwnWorkspace
        self.machineWorkspaces = machineWorkspaces
        self.openChatElsewhere = openChatElsewhere
        self.isEnrollmentViewCurrent = isEnrollmentViewCurrent
        super.init()
        NotificationCenter.default.addObserver(self, selector: #selector(openSoundDock),
                                               name: SoundscapePlayback.dockRequested, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(widgetAlbumPlaybackRequested),
                                               name: SoundscapePlayback.widgetPlaybackRequested, object: nil)
        for name in [AlbumLibrary.changed, AlbumLibrary.progress, SoundscapePlayback.changed] {
            NotificationCenter.default.addObserver(self, selector: #selector(albumChanged), name: name, object: nil)
        }
        #if os(iOS) && HEINZEL_APP_INTENTS
        NotificationCenter.default.addObserver(self, selector: #selector(webNowPlayingCommand(_:)),
                                               name: SoundscapePlayback.webCommandRequested, object: nil)
        #endif
        NotificationCenter.default.addObserver(
            self, selector: #selector(nativeNoticeOpened), name: WorkspaceNotifications.opened, object: nil
        )
        NotificationCenter.default.addObserver(
            self, selector: #selector(nativeNoticeChanged), name: WorkspaceNotifications.changed, object: nil
        )
        NotificationCenter.default.addObserver(
            self, selector: #selector(pushTokenChanged), name: PushNotifications.tokenChanged, object: nil
        )
        NotificationCenter.default.addObserver(
            self, selector: #selector(placeChanged), name: .heinzelPlaceChanged, object: nil
        )
        NotificationCenter.default.addObserver(
            self, selector: #selector(resumeWidgetRenewal), name: WidgetCredentialStore.resumeRenewal, object: nil
        )
        #if os(macOS)
        NotificationCenter.default.addObserver(
            self, selector: #selector(menuAction), name: WorkspaceMenuRequest.notification, object: nil
        )
        #endif
    }

    /// What the activation this page was loaded with is by now: itself, or what renewals made of just that one, as the
    /// widget's own list says. Another pairing is never taken up here; it gets a page of its own.
    private var renewedActivation: ActivityCatalog.Activation? {
        guard let loaded = widgetActivation, let current = ActivityWidgetData.currentActivation(), current != loaded,
              HeinzelCardStore.renewed(loaded, into: current, root: HeinzelCardStore.sharedRoot) else { return widgetActivation }
        return current
    }

    private var widgetContextCurrent: Bool {
        ActivityWidgetData.currentActivation() == renewedActivation
    }

    /// Takes up a renewal that got no answer: the same recorded operation goes on, as it would after a reload. An app
    /// that comes back after more than an hour gives the widgets a new credential.
    @objc private func resumeWidgetRenewal() {
        guard let workspace, !enrolling, hasCommittedWorkspace, isSelected(), !requiresVerification(), case .idle = provisionalLoad,
              let store = WidgetCredentialStore.configured() else { return }
        #if os(iOS)
        let active = ActivityCatalog.activation(url: store.catalogURL)
        let due = active?.credentialGeneration == nil || HeinzelCardHost.pageIsDue(active, after: 3600)
        #else
        let due = false
        #endif
        guard due || ActivityCatalog.pendingEnrollment(url: store.catalogURL) != nil else { return }
        attemptedEnrollment = false
        scheduleWidgetEnrollment(in: workspace, revision: documentRevision)
    }

    private func scheduleWidgetEnrollment(in view: WKWebView, revision: Int) {
        guard !attemptedEnrollment, revision == documentRevision, endpoint.origin.scheme == "https",
              let store = WidgetCredentialStore.configured() else { return }
        guard isEnrollmentViewCurrent() else {
            deferredEnrollmentRevision = revision
            return
        }
        deferredEnrollmentRevision = nil
        attemptedEnrollment = true
        enrolling = true
        enrollmentTask = Task { [weak self, weak view] in
            defer {
                if self?.documentRevision == revision { self?.enrolling = false }
            }
            guard let self, let view else { return }
            let current = { [weak self, weak view] in
                guard let self, let view else { return false }
                return !Task.isCancelled && self.workspace === view && self.documentRevision == revision &&
                    self.isEnrollmentViewCurrent() && view.url.map(self.endpoint.owns) == true
            }
            guard current() else { return }
            let pairing = await WidgetEnrollmentTransport.pairedDeviceFingerprint(in: view, endpoint: endpoint.origin, isCurrent: current)
            guard current() else { return }
            let fingerprint = pairing?.journal
            #if os(iOS)
            // Whatever comes of it below: from here on the widget keeps its credential up without the page.
            var issued = false
            let before = ActivityCatalog.activation(url: store.catalogURL) ?? ActivityCatalog.pendingEnrollment(url: store.catalogURL)?.previous
            let previousPairing = before.flatMap { HeinzelCardStore.shared(scope: $0.scope)?.renewal?.fingerprint }
            let changedPairing = previousPairing != nil && previousPairing != fingerprint
            defer {
                if let fingerprint, current(), issued || !changedPairing {
                    HeinzelCardHost.opened(endpoint: endpoint.origin.absoluteString, fingerprint: fingerprint,
                                           before: changedPairing || before?.credentialGeneration == nil ? nil : before, issued: issued)
                }
            }
            let continues = before.map { $0.credentialGeneration != nil && $0 == renewedActivation } ?? false
            let enrollment = WidgetFencedEnrollment(store: store, follows: !changedPairing && continues)
            #else
            let enrollment = WidgetFencedEnrollment(store: store)
            #endif
            let coordinator = WidgetEnrollmentCoordinator(enrollment: enrollment, pairing: pairing)
            let result: WidgetEnrollmentOutcome
            if let pending = ActivityCatalog.pendingEnrollment(url: store.catalogURL) {
                let recorded = pending.previous.endpoint == endpoint.origin.absoluteString && current()
                    ? enrollment.finishRecordedRemoteRecovery(pending) : ActivityCatalog.ClearResult(revoked: false, purged: false, stale: true)
                if recorded.revoked {
                    result = .identityMismatch(recorded)
                } else if let fingerprint, ActivityCatalog.cancelledRecoveryMatches(url: store.catalogURL, expected: pending, fingerprint: fingerprint) {
                    result = await coordinator.recover(pending, in: view, endpoint: endpoint.origin, fingerprint: fingerprint, isCurrent: current)
                } else {
                    let matchesPairing = fingerprint.map { ActivityCatalog.enrollmentPairingMatches(url: store.catalogURL, expected: pending, fingerprint: $0) } ?? false
                    guard matchesPairing && enrollment.canResume(pending) else {
                        if pending.previous.endpoint == endpoint.origin.absoluteString, current() {
                            if matchesPairing, let installed = enrollment.finishInterruptedInstallation(pending), current(),
                               ActivityCatalog.activation(url: store.catalogURL) == installed {
                                NotificationCenter.default.post(name: WidgetCredentialStore.activationChanged, object: installed.id)
                            } else if let expired = enrollment.finishExpiredReceipt(pending), expired.revoked {
                                ActivityWidgetData.didInvalidate(); ActivityWidgetData.reload()
                                if !expired.complete { ActivityWidgetData.reportClearFailure("an expired widget sign-in could not be removed") }
                            } else if enrollment.abandonInterruptedPreparation(pending), current(),
                                      ActivityCatalog.activation(url: store.catalogURL) == pending.previous {
                                NotificationCenter.default.post(name: WidgetCredentialStore.preparationRecovered, object: pending.previous.id)
                            }
                        }
                        return
                    }
                    guard let fingerprint else { return }
                    result = await coordinator.resume(pending, in: view, endpoint: endpoint.origin, fingerprint: fingerprint, isCurrent: current)
                }
            } else {
                guard let fingerprint else { return }
                var active = ActivityCatalog.activation(url: store.catalogURL)
                if let active, active.endpoint != endpoint.origin.absoluteString { return }
                #if os(iOS)
                // Never adopt the previous pairing's read credential or its renewal history.
                if changedPairing, let previous = active, previous.credentialGeneration != nil {
                    guard previous == before, current(), WidgetCredentialStore.invalidateShared(previous) else { return }
                    ActivityWidgetData.reload()
                    active = nil
                }
                #endif
                if let active, active.credentialGeneration != nil {
                    guard let existing = store.renewalCredential(expected: active) else { return }
                    #if os(iOS)
                    let due = HeinzelCardHost.pageIsDue(active, after: 600)
                    #else
                    let due = false
                    #endif
                    if existing.expiresAt.timeIntervalSinceNow > 3600, !due { return }
                }
                guard store.keychain.preflight(), current() else { return }
                guard let expected = active ?? ActivityCatalog.activate(url: store.catalogURL, endpoint: endpoint.origin.absoluteString) else { return }
                result = await coordinator.begin(expected: expected, in: view, endpoint: endpoint.origin, fingerprint: fingerprint, isCurrent: current)
            }
            guard current() else { return }
            if case .backendUnsupported = result { reportWidgetBackendUnsupported(true) }
            if case .installed = result { reportWidgetBackendUnsupported(false) }
            #if os(iOS)
            if case .installed = result { issued = true }
            #endif
            if case .identityMismatch(let clear) = result {
                if clear.revoked { ActivityWidgetData.didInvalidate(); ActivityWidgetData.reload() }
                if !clear.stale && !clear.complete { ActivityWidgetData.reportClearFailure("the previous workspace's widget sign-in could not be removed") }
            }
        }
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void
    ) {
        // Keep the decision ordered with WebKit's input messages and navigation callbacks.
        if let url = action.request.url, let frame = action.targetFrame,
           endpoint.permitsNavigation(to: url, inMainFrame: frame.isMainFrame) {
            decisionHandler(.allow)
            return
        }
        if action.targetFrame?.isMainFrame == true && !hasCommittedWorkspace {
            reportError(.denied)
        } else if action.targetFrame?.isMainFrame != false {
            handOffExternalNavigation(action, from: webView)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard webView === workspace, let url = response.response.url,
              endpoint.permitsNavigation(to: url, inMainFrame: response.isForMainFrame) else { return .cancel }
        if response.isForMainFrame, let http = response.response as? HTTPURLResponse,
           let problem = WorkspaceProblem(response: http.statusCode) {
            navigationFailed(problem, in: webView)
            return .cancel
        }
        return .allow
    }

    private func navigationFailed(_ problem: WorkspaceProblem, in view: WKWebView) {
        guard isSelected(), hasCommittedWorkspace, !requiresVerification() else {
            reportError(problem)
            return
        }
        // A failed resource navigation leaves the current document mounted. Only that
        // document's authenticated lifecycle response can establish a workspace problem.
        let revision = documentRevision
        Task { [weak self, weak view] in
            guard let self, let view else { return }
            let issue = await WorkspaceWebSession.issue(in: view, for: endpoint, requireRenderedShell: false)
            guard isSelected(), workspace === view, revision == documentRevision, !requiresVerification(),
                  let issue else { return }
            if issue.revokesAccess, let widgetActivation = renewedActivation {
                _ = WidgetCredentialStore.invalidateShared(widgetActivation)
                ActivityWidgetData.reload()
            }
            reportError(issue)
        }
    }

    func webView(
        _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if action.targetFrame == nil { handOffExternalNavigation(action, from: webView) }
        return nil
    }

    private func handOffExternalNavigation(_ action: WKNavigationAction, from webView: WKWebView) {
        // A button can use window.open or assign location. Redirects from a provisional load may
        // call the same delegate, so allow handoffs only from the committed workspace.
        guard isSelected(), case .idle = provisionalLoad, webView === workspace, webView.url.map(endpoint.owns) == true,
              action.navigationType == .linkActivated || action.navigationType == .other,
              action.sourceFrame.isMainFrame,
              action.sourceFrame.request.url.map(endpoint.owns) == true,
              !action.shouldPerformDownload, action.request.httpMethod == "GET",
              let value = action.request.url?.absoluteString,
              let target = externalLinks.take(value, from: endpoint, needsActivation: true) else { return }
        Task { [weak self, weak webView] in
            guard let self, isSelected(), let webView, case .idle = provisionalLoad,
                  webView === workspace, webView.url.map(endpoint.owns) == true else { return }
            _ = await openExternal(target)
        }
    }

    func webView(
        _ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
        initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType
    ) async -> WKPermissionDecision {
        isSelected() && endpoint.permitsCapture(type, by: frame.request.url, inMainFrame: frame.isMainFrame) ? .prompt : .deny
    }

    #if os(macOS)
    /// The Mac's own panel for a file field of the page. Without it, WebKit answers such a field as if it was cancelled.
    func webView(
        _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo
    ) async -> [URL]? {
        guard isSelected(), webView === workspace, frame.isMainFrame,
              frame.request.url.map(endpoint.owns) == true, let window = webView.window else { return nil }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        return await panel.beginSheetModal(for: window) == .OK ? panel.urls : nil
    }
    #endif

    func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage,
        replyHandler: @escaping @MainActor (Any?, String?) -> Void
    ) {
        #if os(macOS)
        // Before the check below: a page asks while it loads, and one the app switches to is selected only afterwards.
        if message.name == "heinzelAudio", message.body as? String == "available" {
            guard message.frameInfo.isMainFrame, message.webView === workspace,
                  message.frameInfo.request.url.map(endpoint.owns) == true else {
                replyHandler(false, nil)
                return
            }
            let revision = documentRevision
            // One waiting answer for each page, however often it asks.
            let answer = audioOffer.flatMap { $0.revision == revision ? $0.answer : nil }
                ?? Task { await offersSystemAudio(at: revision) }
            audioOffer = (revision, answer)
            Task {
                let offered = await answer.value
                if audioOffer?.revision == revision { audioOffer = nil }
                replyHandler(offered, nil)
            }
            return
        }
        #endif
        guard isSelected() else { replyHandler(nil, "Workspace is not selected"); return }
        if message.name == "heinzelExternalLink", let action = message.body as? String,
           let handoff = GuestHandoff(rawValue: action) {
            guard case .idle = provisionalLoad, let workspace = verifiedWorkspace(for: message),
                  workspace.window?.isKeyWindow == true, let target = handoff.target(in: browser),
                  guestExternalLinks.take(target.url.absoluteString, from: endpoint, needsActivation: false) != nil,
                  let host = target.url.host() else {
                replyHandler(false, nil)
                return
            }
            let revision = documentRevision
            let requestedAt = ContinuousClock.now
            Task { [weak self, weak workspace] in
                guard let self else { replyHandler(false, nil); return }
                let resolved = await guestDNS.resolve(host) { BrowserAddress.resolve($0) != nil }
                guard isSelected(), let workspace, resolved, requestedAt.duration(to: .now) <= .seconds(1), self.workspace === workspace,
                      revision == documentRevision, case .idle = provisionalLoad,
                      workspace.window?.isKeyWindow == true, handoff.target(in: browser) == target else {
                    replyHandler(false, nil)
                    return
                }
                switch handoff {
                case .external: replyHandler(await openExternal(target.url), nil)
                #if os(iOS)
                case .safari: replyHandler(presentSafari(target.url, from: workspace), nil)
                #endif
                }
            }
            return
        }
        // Record trusted input before WebKit's synchronous new-window callback can run.
        if message.name == "heinzelExternalLink", message.body as? String == "activate" {
            guard case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil else {
                replyHandler(nil, "Workspace command unavailable")
                return
            }
            externalLinks.activate()
            replyHandler(true, nil)
            return
        }
        let startsAudio = message.name == "heinzelAudio" && message.body as? String == "start"
        let enablesNotices = message.name == "heinzelNotices"
            && (message.body as? [String: Any])?["action"] as? String == "enable"
        // Share opens a system sheet: only right after the person's own click or key press.
        if message.name == "heinzelShare" {
            guard case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil,
                  externalLinks.consumeActivation() else {
                replyHandler(false, nil)
                return
            }
        }
        // A picture of the screen, too: no page takes one by itself.
        if message.name == "heinzelScreenshot" {
            guard case .idle = provisionalLoad, let workspace = verifiedWorkspace(for: message),
                  workspace.window?.isKeyWindow == true, externalLinks.consumeActivation() else {
                replyHandler(ScreenshotAnswer.failed.page, nil)
                return
            }
        }
        #if os(macOS)
        // Each act on a shared key needs the person's own press: it is taken here, and the act that follows names it.
        if message.name == "heinzelKeys", (message.body as? [String: Any])?["action"] as? String == "press" {
            guard case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil,
                  externalLinks.consumeActivation() else {
                replyHandler(nil, SharedKeyProblem.press.rawValue)
                return
            }
        }
        #endif
        if message.name == "heinzelAlbum", message.body as? String != "status" {
            guard case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil,
                  externalLinks.consumeActivation() else {
                replyHandler(nil, "Choose an album action in Sound.")
                return
            }
        }
        if startsAudio || enablesNotices {
            guard case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil,
                  externalLinks.consumeActivation() else {
                if startsAudio { replyHandler(false, nil) }
                else { replyHandler(nil, "Choose notifications in workspace settings") }
                return
            }
        }
        // Where this device is: a question of the app or of the system, and its settings, need the person's own press.
        let pressed = message.name == "heinzelPlace" && ["ask", "settings", "always"].contains(message.body as? String)
            && externalLinks.consumeActivation()
        let revision = documentRevision
        Task {
            let (value, error) = await handle(message, at: revision, pressed: pressed)
            replyHandler(value, error)
        }
    }

    /// On a Mac an area or a window of the screen, on an iPhone and iPad one of the screenshots there are (ADR 0233).
    private func takeScreenshot(_ way: String?, over view: WKWebView) async -> ScreenshotAnswer {
        #if os(macOS)
        return way == "window" ? await WindowScreenshot().take() : await AreaScreenshot().take()
        #else
        guard let window = view.window, window.windowScene?.activationState == .foregroundActive,
              let presenter = window.rootViewController, presenter.presentedViewController == nil else { return .failed }
        return await ChosenScreenshot().take(over: presenter)
        #endif
    }

    /// The platform's share sheet for one public listening link (q0h28).
    private func presentShare(_ target: ShareTarget, from view: WKWebView) -> Bool {
        #if os(macOS)
        guard let window = view.window, window.isKeyWindow, window.attachedSheet == nil else { return false }
        let point = view.convert(window.mouseLocationOutsideOfEventStream, from: nil)
        let picker = NSSharingServicePicker(items: [target.url as NSURL])
        picker.show(relativeTo: NSRect(x: point.x, y: point.y, width: 1, height: 1), of: view, preferredEdge: .minY)
        return true
        #else
        guard let window = view.window, window.isKeyWindow,
              window.windowScene?.activationState == .foregroundActive,
              let presenter = window.rootViewController, presenter.presentedViewController == nil else { return false }
        let sheet = UIActivityViewController(activityItems: [target.url], applicationActivities: nil)
        sheet.popoverPresentationController?.sourceView = view
        sheet.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
        presenter.present(sheet, animated: true)
        return true
        #endif
    }

    @objc private func albumChanged() {
        guard isSelected(), case .idle = provisionalLoad, let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-album-change'))")
    }

    #if os(iOS) && HEINZEL_APP_INTENTS
    /// The page's report: `{title, artist, playing}` for its player, or `null` once it is gone.
    /// The outer optional is a malformed report; the inner nil clears the page's Now Playing.
    static func webNowPlaying(_ body: Any) -> SoundscapePlayback.WebNowPlaying?? {
        if body is NSNull { return .some(nil) }
        guard let body = body as? [String: Any], Set(body.keys) == Set(["title", "artist", "playing"]),
              let title = body["title"] as? String, !title.isEmpty, title.utf8.count <= 256,
              let artist = body["artist"] as? String, artist.utf8.count <= 256,
              let playing = body["playing"] as? NSNumber, CFGetTypeID(playing) == CFBooleanGetTypeID() else { return nil }
        return .some(SoundscapePlayback.WebNowPlaying(title: title, artist: artist, playing: playing.boolValue))
    }

    /// A system transport command for the page's own player.
    @objc private func webNowPlayingCommand(_ note: Notification) {
        guard let action = note.userInfo?["action"] as? String, ["play", "pause", "stop"].contains(action),
              isSelected(), hasCommittedWorkspace, case .idle = provisionalLoad,
              let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript(
            "window.dispatchEvent(new CustomEvent('heinzel-now-playing-command', { detail: { action: '\(action)' } }))"
        )
    }
    #endif

    @objc private func widgetAlbumPlaybackRequested() {
        guard isSelected(), hasCommittedWorkspace, case .idle = provisionalLoad,
              let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-album-widget-playback'))")
    }

    @objc private func openSoundDock() {
        guard isSelected(), hasCommittedWorkspace, case .idle = provisionalLoad,
              let workspace, workspace.url.map(endpoint.owns) == true else { return }
        let playback = SoundscapePlayback.shared
        guard let request = playback.dockRequest else { return }
        let revision = documentRevision
        workspace.evaluateJavaScript("""
            !window.dispatchEvent(new CustomEvent('heinzel-album-dock', {
                detail: { picker: \(request.destination == .picker ? "true" : "false") }, cancelable: true
            }))
            """) { [weak self, weak workspace] result, _ in
                guard result as? Bool == true, let self, let workspace, isSelected(),
                      workspace === self.workspace, workspace.url.map(endpoint.owns) == true,
                      documentRevision == revision, case .idle = provisionalLoad else { return }
                playback.acknowledgeDockRequest(request)
            }
    }

    private func verifiedWorkspace(for message: WKScriptMessage) -> WKWebView? {
        guard isSelected(), message.frameInfo.isMainFrame, message.frameInfo.request.url.map(endpoint.owns) == true,
              let workspace, message.webView === workspace,
              workspace.url.map(endpoint.owns) == true else { return nil }
        return workspace
    }

    #if os(iOS)
    private var turnCheck = 0

    /// The main frame can request a check. Only an authenticated response in the isolated content world can
    /// supply the state, and only for this exact session and request in the currently selected document.
    private func checkTurn(_ message: WKScriptMessage, body: [String: String], revision: Int) async {
        guard body.count == 3, let session = body["session"], NativeRoute.isSessionID(session),
              let request = body["request"], request.wholeMatch(of: /[A-Za-z0-9][A-Za-z0-9_-]{0,127}/) != nil,
              revision == documentRevision, let view = verifiedWorkspace(for: message), hasCommittedWorkspace,
              !requiresVerification(), case .idle = provisionalLoad, isWidgetWorkspaceCurrent(), widgetContextCurrent,
              let activation = renewedActivation, activation.endpoint == endpoint.origin.absoluteString,
              PhoneWork.shared.permits(activation) else { return }
        turnCheck += 1
        let check = turnCheck, requested = Date.now
        let result = try? await inspectWorkspace(in: view, arguments: ["session": session, "request": request], body: """
            const query = new URLSearchParams({ session_id: session, request_id: request });
            const response = await fetch('/api/heinzel/chat-turn-state?' + query, options);
            if (response.status === 401 || response.status === 403) return 'refused';
            if (!response.ok) return null;
            const turn = await response.json();
            if (turn.session_id !== session || turn.request_id !== request) return null;
            if (turn.status === 'pending') return 'received';
            if (turn.status === 'unresolved' && turn.running === true) return 'working';
            return ['completed', 'abandoned', 'unresolved'].includes(turn.status) ? 'finished' : null;
            """) as? String
        guard check == turnCheck, revision == documentRevision, verifiedWorkspace(for: message) === view,
              hasCommittedWorkspace, !requiresVerification(), case .idle = provisionalLoad, isWidgetWorkspaceCurrent(),
              widgetContextCurrent, renewedActivation == activation, let result else { return }
        if result == "refused" { PhoneWork.shared.forget(); return }
        guard let state = WorkWatch.Turn(rawValue: result) else { return }
        PhoneWork.shared.turn(state, session: session, request: request, activation: activation, requested: requested)
    }
    #endif

    private func handle(_ message: WKScriptMessage, at revision: Int, pressed: Bool) async -> (Any?, String?) {
        guard let workspace = verifiedWorkspace(for: message) else { return (nil, "Workspace command unavailable") }
        if message.name == "heinzelAlbum" {
            guard revision == documentRevision, case .idle = provisionalLoad,
                  let action = (message.body as? String) ?? ((message.body as? [String: Any])?["action"] as? String) else { return (nil, "Workspace command unavailable") }
            let playback = SoundscapePlayback.shared
            do {
                switch action {
                case "status":
                    if playback.dockRequest != nil { openSoundDock() }
                case "catalog": _ = try await playback.library.catalogTracks()
                case "select":
                    guard let body = message.body as? [String: Any],
                          Set(body.keys).subtracting(["albumID"]) == Set(["action", "trackID"]),
                          let id = body["trackID"] as? String, !id.isEmpty, id.utf8.count <= 256,
                          body["albumID"] == nil || body["albumID"] as? String == SoundscapeAlbum.of(track: id)?.id else {
                        return (nil, "Choose a catalog track")
                    }
                    try await playback.selectApp(id)
                case "volume":
                    guard let body = message.body as? [String: Any],
                          Set(body.keys) == Set(["action", "gain"]),
                          let gain = body["gain"] as? NSNumber,
                          CFGetTypeID(gain) != CFBooleanGetTypeID() else {
                        return (nil, "Volume must be a number from 0 to 1")
                    }
                    try playback.setVolume(gain.doubleValue)
                case "cover": playback.chooseAlbumArtwork()
                case "play":
                    // A page from before there were two albums names none and means the first.
                    let named = (message.body as? [String: Any])?["albumID"]
                    let album = named == nil ? SoundscapeAlbum.first : SoundscapeAlbum.all.first { $0.id == named as? String }
                    guard let album else { return (nil, "Choose an album") }
                    try await playback.playAlbum(album)
                    playback.chooseAlbumArtwork()
                #if os(iOS)
                case "releasePlayback": playback.releasePlayback()
                #endif
                case "pausePlayback": playback.pause()
                case "toggle": try await playback.toggleApp()
                case "previous": try await playback.previousApp()
                case "next": try await playback.nextApp()
                case "seek":
                    guard let body = message.body as? [String: Any], Set(body.keys) == Set(["action", "trackID", "seconds"]),
                          let id = body["trackID"] as? String, !id.isEmpty, id.utf8.count <= 256,
                          let value = body["seconds"] as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID(),
                          await playback.seekSelectedTrack(id, to: value.doubleValue) else {
                        return (nil, "Track position unavailable")
                    }
                case "repeat": playback.cycleRepeat()
                case "picker": playback.openPicker()
                case "openVideo":
                    let geometry = (message.body as? [String: Any])?["geometry"] as? [String: NSNumber]
                    playback.dockWidth = SoundDockGeometry.requestedWidth(geometry, viewport: workspace.bounds.width)
                    playback.openVideo(trackID: (message.body as? [String: Any])?["trackID"] as? String ?? playback.selectedID)
                case "pauseDownload": try playback.library.pauseDownloads()
                case "resumeDownload": try playback.library.resumeDownloads()
                case "cancelDownload": try playback.library.cancelDownloads()
                default: return (nil, "Unknown album action")
                }
                var snapshot = playback.library.snapshot()
                guard revision == documentRevision, verifiedWorkspace(for: message) != nil else {
                    return (nil, "Workspace command unavailable")
                }
                snapshot["media"] = playback.library.mediaSnapshot(selectedID: playback.selectedID)
                snapshot.merge(playback.transportSnapshot()) { _, transport in transport }
                return (snapshot, nil)
            } catch { return (nil, "Album action failed. Check Sound for download status.") }
        }
        #if os(iOS) && HEINZEL_APP_INTENTS
        if message.name == "heinzelNowPlaying" {
            guard revision == documentRevision, case .idle = provisionalLoad else {
                return (nil, "Workspace command unavailable")
            }
            guard let state = Self.webNowPlaying(message.body) else { return (nil, "Now Playing state unavailable") }
            SoundscapePlayback.shared.publishWebNowPlaying(state)
            return (true, nil)
        }
        #endif
        if message.name == "heinzelShare" {
            guard revision == documentRevision, case .idle = provisionalLoad,
                  let target = ShareTarget(message.body) else { return (false, nil) }
            return (presentShare(target, from: workspace), nil)
        }
        if message.name == "heinzelScreenshot" {
            let answer = await takeScreenshot(message.body as? String, over: workspace)
            // Another page or workspace by now: the picture was not taken for it.
            guard revision == documentRevision, case .idle = provisionalLoad, verifiedWorkspace(for: message) != nil else {
                return (ScreenshotAnswer.givenUp.page, nil)
            }
            return (answer.page, nil)
        }
        if message.name == "heinzelWidgetCards" {
            guard revision == documentRevision, case .idle = provisionalLoad else { return (false, nil) }
            // Only that something changed: the cards themselves are asked for, never taken from the page's message.
            #if os(macOS)
            HeinzelCardMacFeed.shared.page = { [weak self] in self?.cardPage() }
            #endif
            HeinzelCardHost.changed()
            return (true, nil)
        }
        if message.name == "heinzelPlace" {
            guard revision == documentRevision, case .idle = provisionalLoad, let action = message.body as? String else {
                return (nil, "Workspace command unavailable")
            }
            return (await handlePlace(action, pressed: pressed), nil)
        }
        if message.name == "heinzelNotices", let request = message.body as? [String: Any] {
            guard revision == documentRevision, case .idle = provisionalLoad else {
                return (nil, "Workspace command unavailable")
            }
            return (await handleNotice(request, in: workspace), nil)
        }
        if message.name == "heinzelExternalLink" {
            guard let value = message.body as? String,
                  let target = externalLinks.take(value, from: endpoint, needsActivation: false) else { return (false, nil) }
            return (await openExternal(target), nil)
        }
        #if os(iOS)
        if message.name == "heinzelWorkspaces", let body = message.body as? [String: String], body["action"] == "turn" {
            await checkTurn(message, body: body, revision: revision)
            return (nil, nil)
        }
        #endif
        if message.name == "heinzelWorkspaces", message.body as? String == "machines" {
            guard revision == documentRevision, case .idle = provisionalLoad else { return (nil, "Workspaces unavailable") }
            return (machineWorkspaces().map(\.page), nil)
        }
        if message.name == "heinzelWorkspaces", let body = message.body as? [String: Any],
           body["action"] as? String == "chat" {
            guard revision == documentRevision, case .idle = provisionalLoad, isMenuWorkspaceCurrent(),
                  let address = body["address"] as? String, let heinzel = body["id"] as? String,
                  NativeRoute.isSessionID(heinzel) else { return (false, nil) }
            return (openChatElsewhere(address, heinzel), nil)
        }
        if message.name == "heinzelWorkspaces", let body = message.body as? [String: Any] {
            guard revision == documentRevision, case .idle = provisionalLoad,
                  body["action"] as? String == "machine", let kind = body["kind"] as? String,
                  ["status", "widgets"].contains(kind),
                  let target = machineWorkspaces().first(where: { $0.id == body["id"] as? String })
            else { return (nil, "Workspaces unavailable") }
            let answer = await MachineGallery.read(await MachineGallery.signIn(target), kind: kind)
            guard revision == documentRevision, verifiedWorkspace(for: message) != nil else {
                return (nil, "Workspaces unavailable")
            }
            return (answer, nil)
        }
        if message.name == "heinzelWorkspaces", message.body as? String == "workspace-several" {
            return (severalWorkspaces(), nil)
        }
        if message.name == "heinzelWorkspaces", let action = message.body as? String {
            #if os(macOS)
            guard workspace.window?.attachedSheet == nil, acceptsMenuAction(in: workspace) else {
                return (nil, "Workspace selector unavailable")
            }
            #else
            guard workspace.window?.isKeyWindow == true else { return (nil, "Workspace selector unavailable") }
            #endif
            guard revision == documentRevision, case .idle = provisionalLoad, hasCommittedWorkspace,
                  isMenuWorkspaceCurrent(), let name = selectedWorkspaceName() else {
                return (nil, "Workspace selector unavailable")
            }
            if action == "workspace-name" { return (name, nil) }
            guard action == "workspaces" else { return (nil, "Unknown workspace action") }
            return (openWorkspaceChooser(), nil)
        }
        #if os(macOS)
        if message.name == "heinzelWindow", message.body as? String == "fullscreen" {
            observeWindow(workspace.window)
            return (workspace.window?.styleMask.contains(.fullScreen) == true, nil)
        }
        if message.name == "heinzelWindow", message.body as? String == "about" {
            guard endpoint.origin.scheme == "http",
                  let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
            else { return (nil, "App details unavailable") }
            return (["version": version, "path": Bundle.main.bundleURL.path], nil)
        }
        if message.name == "heinzelWindow", message.body as? String == "lifecycle" {
            guard endpoint.origin.scheme == "http", revision == documentRevision, case .idle = provisionalLoad,
                  let state = try? await endpoint.readLifecycle(),
                  isSelected(), self.workspace === workspace, revision == documentRevision else {
                return (nil, "Local service unavailable")
            }
            return (["instance": state.instance, "version": state.version, "restartable": state.restartable == true], nil)
        }
        if message.name == "heinzelWindow", message.body as? String == "in-use" {
            // Asked before the app restarts itself for an update. The bridge offers it to the local workspace alone,
            // but any page can post here, so the answer is refused here too.
            guard isSelected(), revision == documentRevision, case .idle = provisionalLoad,
                  let used = await IntegratedBrowser.inUse(for: endpoint) else { return (nil, "Not available") }
            return (used, nil)
        }
        if message.name == "heinzelKeys" { return await sharedKey(message.body, at: revision) }
        if message.name == "heinzelAttention" {
            // A card's button in the app's calendar sidebar: the act is one the countdown offers, run by the Mac's model.
            let body = message.body
            let act = (body as? [String: Any])?["act"] as? String ?? body as? String
            guard isSelected(), self.workspace === workspace, let act, MenuBarPageMessage.acts.contains(act) else {
                return (nil, "Not available")
            }
            let shown = body as? [String: Any]
            Self.attentionAct?(act, shown?["id"] as? String, shown?["rev"] as? Int)
            return (true, nil)
        }
        if message.name == "heinzelDrag" {
            observeWindow(workspace.window)
            dragLayout = TitleBarDragLayout(message.body)
            return (true, nil)
        }
        #endif
        #if os(macOS) || canImport(ScreenCaptureKit)
        if #available(iOS 27, *), message.name == "heinzelAudio" {
            let action = message.body as? String
            guard revision == documentRevision, case .idle = provisionalLoad else {
                return (action == "read" ? NSNull() : false, nil)
            }
            switch action {
            #if os(iOS)
            case "available": return (SystemAudio.available, nil)
            #endif
            case "start", "resume":
                // "resume": the page restores system audio chosen before, at start, without a click (5325r).
                let resume = action == "resume"
                #if os(iOS)
                // The iOS picker needs the person's tap every time.
                if resume { return ("click", nil) }
                #endif
                guard SystemAudio.available, nativeAudio == nil,
                      let window = workspace.window, resume || window.isKeyWindow else { return (false, nil) }
                #if os(iOS)
                guard window.windowScene?.activationState == .foregroundActive else { return (false, nil) }
                #endif
                #if os(macOS)
                let consent = SystemAudioConsent(origin: endpoint.origin, defaults: systemAudioDefaults)
                guard consent.onThisMac || !requiresVerification() else { return (false, nil) }
                let step = consent.step(resume: resume, window: systemAudioWindow(window), needsPress: audioNeedsPress)
                if step == .awaitClick { return ("click", nil) }
                let capture = makeSystemAudio()
                #else
                let capture = SystemAudio()
                #endif
                nativeAudio = capture
                #if os(macOS)
                let question = consent.question(name: selectedWorkspaceName())
                let confirmed = step == .capture ? true : await capture.confirm(question, in: window)
                guard confirmed, isSelected(), revision == documentRevision, nativeAudio === capture,
                      consent.onThisMac || !requiresVerification() else {
                    if nativeAudio === capture { nativeAudio = nil }
                    return (false, nil)
                }
                #endif
                #if os(macOS)
                let started = await capture.start(consent.handover)
                #else
                let started = await capture.start()
                #endif
                guard started, isSelected(), revision == documentRevision, nativeAudio === capture else {
                    capture.stop()
                    if nativeAudio === capture { nativeAudio = nil }
                    return (false, nil)
                }
                #if os(macOS)
                consent.record()
                if !resume { audioNeedsPress = false }
                watchAudio(capture, for: consent, in: workspace, at: revision)
                if consent.handover == .levels { return (true, nil) }
                #endif
                return (capture.sampleRate, nil)
            case "read":
                #if os(macOS)
                return ((nativeAudio as? any SystemAudioCapture)?.read() ?? NSNull(), nil)
                #else
                return ((nativeAudio as? SystemAudio)?.read() as Any? ?? NSNull(), nil)
                #endif
            case "stop":
                stopAudio()
                return (true, nil)
            default: return (nil, "Unknown audio command")
            }
        }
        #endif
        guard message.name == "heinzelBrowser", revision == documentRevision, case .idle = provisionalLoad,
              let request = message.body as? [String: Any] else { return (nil, "Browser command unavailable") }
        return (await browser.handle(request, in: workspace, excluding: endpoint), nil)
    }

    #if os(macOS)
    /// Answered once this page is the workspace shown and, over the network, the confirmed one. The page asks once
    /// while it loads; an early no would leave system audio out for as long as the page is open.
    private func offersSystemAudio(at revision: Int) async -> Bool {
        let deadline = ContinuousClock.now + .seconds(60)
        while workspace != nil, revision == documentRevision, ContinuousClock.now < deadline {
            if isSelected(), endpoint.isThisMac || !requiresVerification() { return SystemAudio.available }
            do { try await Task.sleep(for: .milliseconds(100)) } catch { return false }
        }
        return false
    }

    /// Ends a capture on its own: a page that is gone, or refused, can't send "stop" any more. A page without a window
    /// gets one more look, half a second later: it may be on its way into or out of a full screen.
    private func watchAudio(_ capture: any SystemAudioCapture, for consent: SystemAudioConsent, in view: WKWebView, at revision: Int) {
        audioWatch?.cancel()
        audioWatch = Task { [weak self, weak view, weak capture] in
            var missed = false
            while true {
                do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                guard let self, let capture, nativeAudio === capture else { return }
                let standing = consent.standing(
                    selected: isSelected(), sameDocument: revision == documentRevision && workspace === view,
                    window: systemAudioWindow(view?.window), confirmed: !requiresVerification())
                if standing == .goesOn || (standing == .unsure && !missed) {
                    missed = standing == .unsure
                    continue
                }
                audioNeedsPress = true
                stopAudio()
                return
            }
        }
    }
    #endif

    private func stopAudio() {
        audioWatch?.cancel()
        audioWatch = nil
        #if os(macOS)
        // A page out of sight that stops by itself, before the watch looks, does not start again by itself either.
        if nativeAudio != nil, !systemAudioWindow(workspace?.window).attended { audioNeedsPress = true }
        (nativeAudio as? any SystemAudioCapture)?.stop()
        #elseif canImport(ScreenCaptureKit)
        if #available(iOS 27, *) { (nativeAudio as? SystemAudio)?.stop() }
        #endif
        nativeAudio = nil
    }

    private func handleNotice(_ request: [String: Any], in view: WKWebView) async -> Any? {
        let notices = WorkspaceNotifications.shared
        let revision = documentRevision
        let current = { self.isSelected() && self.workspace === view && self.documentRevision == revision }
        let widgets = request["widgets"] as? [String] ?? []
        switch request["action"] as? String {
        case "status": return await notices.status(for: endpoint)
        case "enable":
            return await notices.setEnabled(true, for: endpoint, workspaceIsCurrent: current) {
                await confirmNotices(in: view)
            }
        case "disable":
            return await notices.setEnabled(false, for: endpoint, workspaceIsCurrent: current) { false }
        case "show": return await notices.show(request, for: endpoint, workspaceIsCurrent: current)
        case "take": return notices.takeOpenedPath(for: endpoint)
        case "push-enable":
            guard current() else { return ["problem": "Open this workspace first."] }
            return await PushNotifications.shared.enable(
                scope: notices.scope(for: endpoint), paired: request["paired"] as? Bool == true, widgets: widgets)
        case "push-status":
            if let on = request["share"] as? Bool { PushNotifications.shared.setShares(on, scope: notices.scope(for: endpoint)) }
            return PushNotifications.shared.status(
                scope: notices.scope(for: endpoint), paired: request["paired"] as? Bool == true, widgets: widgets)
        case "push-key":
            return PushNotifications.shared.keyOnly(
                scope: notices.scope(for: endpoint), paired: request["paired"] as? Bool == true, widgets: widgets)
        case "push-disable":
            guard current() else { return ["problem": "Open this workspace first."] }
            return PushNotifications.shared.disable(scope: notices.scope(for: endpoint))
        default: return nil
        }
    }

    private func confirmNotices(in view: WKWebView) async -> Bool {
        let title = "Allow workspace notifications?"
        let source = endpoint.origin.scheme == "http" ? "this Mac workspace" : endpoint.origin.absoluteString
        let message = "Show notifications from \(source) on this device while Heinzel is open."
        #if os(macOS)
        guard let window = view.window, window.isKeyWindow, window.attachedSheet == nil else { return false }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Enable notifications")
        return await alert.beginSheetModal(for: window) == .alertSecondButtonReturn
        #else
        guard let window = view.window, window.isKeyWindow,
              window.windowScene?.activationState == .foregroundActive,
              let presenter = window.rootViewController, presenter.presentedViewController == nil else { return false }
        let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
        return await withCheckedContinuation { continuation in
            noticeConfirmation = continuation
            noticeAlert = alert
            alert.addAction(UIAlertAction(title: "Cancel", style: .cancel) { [weak self] _ in
                self?.finishNoticeConfirmation(false)
            })
            alert.addAction(UIAlertAction(title: "Enable notifications", style: .default) { [weak self] _ in
                self?.finishNoticeConfirmation(true)
            })
            presenter.present(alert, animated: true)
        }
        #endif
    }

    #if os(iOS)
    private func finishNoticeConfirmation(_ choice: Bool) {
        let confirmation = noticeConfirmation
        noticeConfirmation = nil
        noticeAlert = nil
        confirmation?.resume(returning: choice)
    }
    #endif

    /// APNs gave this device a new token: the page registers it again over its own connection (ADR 0176).
    @objc private func pushTokenChanged() {
        guard let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-push-refresh'))")
    }

    /// This device may be somewhere else now, so the page asks again and tells its workspace (ADR 0251).
    @objc private func placeChanged() {
        guard let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-place-change'))")
    }

    /// A workspace that a link brought may be another person's. Asked once, after a press, and before the system asks.
    private func askWhose(_ name: String) async -> PlaceConsent? {
        guard let window = workspace?.window, window.isKeyWindow else { return nil }
        #if os(macOS)
        guard window.attachedSheet == nil else { return nil }
        let alert = NSAlert()
        alert.messageText = WhereIAm.whose(name)
        alert.informativeText = WhereIAm.whoseMore
        for each in WhereIAm.choices { alert.addButton(withTitle: each.title) }
        let pressed = await alert.beginSheetModal(for: window).rawValue
            - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        return WhereIAm.choices.indices.contains(pressed) ? WhereIAm.choices[pressed].consent : nil
        #else
        guard let presenter = window.rootViewController, presenter.presentedViewController == nil else { return nil }
        return await withCheckedContinuation { continuation in
            let alert = UIAlertController(title: WhereIAm.whose(name), message: WhereIAm.whoseMore, preferredStyle: .alert)
            for each in WhereIAm.choices {
                alert.addAction(UIAlertAction(title: each.title, style: .default) { _ in
                    continuation.resume(returning: each.consent)
                })
            }
            presenter.present(alert, animated: true)
        }
        #endif
    }

    /// Where this device is, for the page of this workspace alone. The page cannot say whose workspace it is, nor that
    /// the person `pressed`: without that no question comes up and no settings open.
    private func handlePlace(_ action: String, pressed: Bool) async -> Any? {
        let where_ = WhereIAm.shared
        where_.question = { [weak self] in await self?.askWhose($0) }
        #if os(iOS)
        where_.inFront = { UIApplication.shared.applicationState == .active }
        where_.onNew = { NotificationCenter.default.post(name: .heinzelPlaceChanged, object: nil) }
        #endif
        switch action {
        case "now", "ask":
            let said = await where_.answer(
                ask: action == "ask" && pressed, workspace: endpoint.placeName,
                name: selectedWorkspaceName() ?? endpoint.origin.host() ?? "this",
                isOwn: endpoint.isThisMac || isOwnWorkspace(), isHere: endpoint.isThisMac
            )
            namedPlacesOpened()
            return said
        case "changed":
            if endpoint.isThisMac { where_.onSwitch() }
            namedPlacesOpened()
            return true
        case "may": return where_.isMine(endpoint.placeName) ? where_.may.rawValue : nil
        case "always":
            // The system asks once; afterwards only its settings help.
            if pressed, where_.isMine(endpoint.placeName), [.open, .no, .notPrecise].contains(where_.may), !where_.askAlways() {
                _ = await handlePlace("settings", pressed: true)
            }
            return where_.isMine(endpoint.placeName) ? where_.may.rawValue : nil
        case "settings":
            guard pressed else { return false }
            #if os(macOS)
            let pane = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_LocationServices")
            return pane.map { NSWorkspace.shared.open($0) } ?? false
            #else
            guard let pane = URL(string: UIApplication.openSettingsURLString) else { return false }
            return await UIApplication.shared.open(pane)
            #endif
        default: return nil
        }
    }

    /// The app itself asks this workspace for the places its person named there, and tells it of their comings and goings.
    private func namedPlacesOpened() {
        NamedPlaces.shared.opened(scope: WorkspaceNotifications.shared.scope(for: endpoint), workspace: endpoint.placeName)
    }

    @objc private func nativeNoticeChanged() {
        guard isSelected() else { return }
        guard let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-notification-permissions-changed'))")
    }

    @objc private func nativeNoticeOpened() {
        guard isSelected() else { return }
        guard let workspace, workspace.url.map(endpoint.owns) == true else { return }
        workspace.evaluateJavaScript("window.dispatchEvent(new Event('hz:native-notice'))") { _, _ in
            // The event is advisory; a disconnected page needs no completion action.
        }
        if let reply = PushNotifications.shared.takeReply(scope: WorkspaceNotifications.shared.scope(for: endpoint)) {
            Task { await deliverReply(reply, to: workspace) }
        }
    }

    /// Hand a notification's inline reply to the page as a v1 `compose` (ADR 0170), retrying while it isn't ready.
    private func deliverReply(_ envelope: [String: Any], to view: WKWebView) async {
        for _ in 0..<20 {
            guard workspace === view else { return }
            let answer = try? await view.callAsyncJavaScript("""
                const contract = window.heinzelNativeContract;
                if (!contract || !contract.versions.includes(1)) return "not-ready";
                const ack = await contract.deliver(envelope);
                return ack && ack.ok === false ? ack.reason : "ok";
                """, arguments: ["envelope": envelope], contentWorld: .page)
            guard answer as? String == "not-ready" else { return }
            try? await Task.sleep(for: .milliseconds(500))
        }
    }

    #if os(iOS)
    private func presentSafari(_ url: URL, from view: WKWebView) -> Bool {
        guard let window = view.window, window.isKeyWindow, window.windowScene?.activationState == .foregroundActive,
              let presenter = window.rootViewController, presenter.viewIfLoaded?.window === window,
              presenter.presentedViewController == nil, !presenter.isBeingDismissed else { return false }
        let safari = SFSafariViewController(url: url)
        presenter.present(safari, animated: true)
        return presenter.presentedViewController === safari
    }
    #endif

    private func openExternal(_ target: URL) async -> Bool {
        guard isSelected() else { return false }
        #if os(macOS)
        return NSWorkspace.shared.open(target)
        #else
        return await UIApplication.shared.open(target)
        #endif
    }

    #if os(macOS)
    private func observeWindow(_ window: NSWindow?) {
        guard observedWindow !== window || (window == nil && mouseMonitor != nil) else { return }
        let center = NotificationCenter.default
        if let observedWindow { center.removeObserver(self, name: nil, object: observedWindow) }
        if let mouseMonitor { NSEvent.removeMonitor(mouseMonitor) }
        mouseMonitor = nil
        observedWindow = window
        guard let window else { return }
        // The window buttons share the web title bar row's vertical centre (WindowButtons).
        WindowButtons.attach(window)
        for name in [NSWindow.didEnterFullScreenNotification, NSWindow.didExitFullScreenNotification] {
            center.addObserver(self, selector: #selector(windowChanged), name: name, object: window)
        }
        // Use WebKit's last layout while AppKit is still handling the original mouse-down.
        mouseMonitor = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { [weak self] event in
            guard let self, self.isSelected(), let window = self.observedWindow, event.window === window,
                  !window.styleMask.contains(.fullScreen), window.attachedSheet == nil,
                  let view = self.workspace, view.window === window,
                  let layout = self.dragLayout, layout.contains(event, in: view) else { return event }
            window.performDrag(with: event)
            return nil
        }
    }

    @objc private func windowChanged() {
        guard isSelected() else { return }
        workspace?.evaluateJavaScript("window.dispatchEvent(new Event('heinzel-window-change'))")
    }

    private func acceptsMenuAction(in workspace: WKWebView) -> Bool {
        let loading: Bool
        if case .idle = provisionalLoad { loading = false } else { loading = true }
        return MacMenuDelivery.allowed(available: isMenuWorkspaceCurrent(),
                                visible: !workspace.isHiddenOrHasHiddenAncestor,
                                keyWindow: workspace.window?.isKeyWindow == true,
                                ownsOrigin: workspace.url.map(endpoint.owns) == true,
                                committed: hasCommittedWorkspace, loading: loading)
    }

    @objc private func menuAction(_ notification: Notification) {
        guard let request = notification.object as? WorkspaceMenuRequest,
              let workspace else { return }
        guard acceptsMenuAction(in: workspace), request.claim() else { return }
        let action = request.action
        switch action {
        case .about, .suggest:
            // Only the mounted receiver cancels this event. An acknowledgment is the inverse of dispatchEvent's result.
            workspace.evaluateJavaScript("!window.dispatchEvent(new CustomEvent('hz:menu', { detail: '\(action.rawValue)', cancelable: true }))") { value, error in
                request.complete(value, error: error)
            }
        case .reload: workspace.reload()
        case .zoomIn: workspace.pageZoom = min(workspace.pageZoom * 1.2, 3)
        case .zoomOut: workspace.pageZoom = max(workspace.pageZoom / 1.2, 0.5)
        case .resetZoom: workspace.pageZoom = 1
        default:
            workspace.evaluateJavaScript("window.dispatchEvent(new CustomEvent('hz:menu', { detail: '\(action.rawValue)' }))")
        }
    }
    #endif

    func close(_ view: WKWebView) {
        NotificationCenter.default.removeObserver(self, name: SoundscapePlayback.dockRequested, object: nil)
        NotificationCenter.default.removeObserver(self, name: SoundscapePlayback.widgetPlaybackRequested, object: nil)
        NotificationCenter.default.removeObserver(self, name: SoundscapePlayback.webCommandRequested, object: nil)
        if workspace === view { reportWidgetBackendUnsupported(false); workspace = nil }
        documentRevision &+= 1
        #if os(iOS) && HEINZEL_APP_INTENTS
        // A new or lost document has no web player; only its replacement may report one.
        SoundscapePlayback.shared.publishWebNowPlaying(nil)
        #endif
        versionRefresh.cancel()
        enrollmentTask?.cancel()
        NotificationCenter.default.removeObserver(self, name: WorkspaceNotifications.opened, object: nil)
        NotificationCenter.default.removeObserver(self, name: WidgetCredentialStore.resumeRenewal, object: nil)
        NotificationCenter.default.removeObserver(self, name: WorkspaceNotifications.changed, object: nil)
        for name in [AlbumLibrary.changed, AlbumLibrary.progress, SoundscapePlayback.changed] {
            NotificationCenter.default.removeObserver(self, name: name, object: nil)
        }
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelWorkspaces", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelAlbum", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelShare", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelWidgetCards", contentWorld: .page)
        #if os(iOS) && HEINZEL_APP_INTENTS
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelNowPlaying", contentWorld: .page)
        #endif
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelNotices", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelPlace", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(
            forName: "heinzelExternalLink", contentWorld: .defaultClient
        )
        #if os(macOS)
        observeWindow(nil)
        NotificationCenter.default.removeObserver(self, name: WorkspaceMenuRequest.notification, object: nil)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelWindow", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelKeys", contentWorld: .page)
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelDrag", contentWorld: .defaultClient)
        #else
        backgroundObservation?.invalidate()
        pageEnd?.invalidate()
        noticeAlert?.dismiss(animated: false)
        finishNoticeConfirmation(false)
        #endif
        setWidgetActivityEnabled(false)
        stopAudio()
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelAudio", contentWorld: .page)
        browser.reset()
        view.configuration.userContentController.removeScriptMessageHandler(forName: "heinzelBrowser", contentWorld: .page)
        view.stopLoading()
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        guard webView === workspace, let navigation else { return }
        reportWidgetBackendUnsupported(false)
        enrollmentTask?.cancel()
        deferredEnrollmentRevision = nil
        attemptedEnrollment = false
        enrolling = false
        currentNavigation = navigation
        documentRevision &+= 1
        #if os(iOS) && HEINZEL_APP_INTENTS
        // A new or lost document has no web player; only its replacement may report one.
        SoundscapePlayback.shared.publishWebNowPlaying(nil)
        #endif
        versionRefresh.cancel()
        #if os(iOS)
        noticeAlert?.dismiss(animated: false)
        finishNoticeConfirmation(false)
        #endif
        provisionalLoad = .loading(navigation)
        externalLinks.clearActivation()
        #if os(macOS)
        dragLayout = nil
        #endif
        stopAudio()
        browser.reset()
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard webView === workspace, let navigation, currentNavigation === navigation else { return }
        endProvisionalLoad(navigation)
        hasCommittedWorkspace = true
        #if os(iOS)
        tellSurroundings()
        #endif
        // Not at `didFinish`: the page's end waits for its scripts and its manifest, and hz can answer meanwhile.
        if requiresVerification() { verify(webView, navigation) }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === workspace, let navigation, currentNavigation === navigation else { return }
        endProvisionalLoad(navigation)
        guard isSelected() || requiresVerification() else { return }
        openQueuedChat()
        if verifying === navigation {
            // Asked since the page's first bytes.
        } else if requiresVerification() {
            verify(webView, navigation)
        } else if endpoint.origin.scheme == "https", endpoint.token == nil {
            let revision = documentRevision
            Task {
                // A host installed before native onboarding may show its desktop command on a fresh phone.
                // Inspect only whether this workspace has credentials. Keep their values inside WebKit.
                let needsSignIn = try? await webView.evaluateJavaScript("""
                    document.getElementById('root') !== null &&
                    !sessionStorage.getItem('hz.token') && !localStorage.getItem('hz.device') &&
                    !new URLSearchParams(location.hash.slice(1)).has('token')
                    """) as? Bool
                guard isSelected(), workspace === webView, revision == documentRevision, currentNavigation === navigation else { return }
                if needsSignIn == true {
                    if let widgetActivation = renewedActivation { _ = WidgetCredentialStore.invalidateShared(widgetActivation); ActivityWidgetData.reload() }
                    reportError(.signIn)
                } else if needsSignIn == false {
                    ready()
                    scheduleWidgetEnrollment(in: webView, revision: revision)
                    refreshWorkspaceVersion()
                    await resolveWorkspaceName(in: webView)
                }
            }
        } else {
            ready()
            scheduleWidgetEnrollment(in: webView, revision: documentRevision)
            refreshWorkspaceVersion()
            Task { await resolveWorkspaceName(in: webView) }
        }
        #if DEBUG
        Task {
            for _ in 0..<30 {
                let ready = try? await webView.evaluateJavaScript(
                    "Boolean(document.getElementById('root')?.children.length && sessionStorage.getItem('hz.token'))"
                ) as? Bool
                if ready == true {
                    Logger(subsystem: "team.heinzel.apple", category: "workspace").notice("Authenticated workspace rendered")
                    return
                }
                try? await Task.sleep(for: .seconds(1))
            }
        }
        #endif
    }

    /// Ask hz whether this page may be used, once for each page, and show it as soon as it stands.
    private func verify(_ webView: WKWebView, _ navigation: WKNavigation) {
        verifying = navigation
        let revision = documentRevision
        Task {
            await WorkspaceWebSession.verify(in: webView, for: endpoint) {
                self.requiresVerification() && self.workspace === webView && revision == self.documentRevision &&
                    self.currentNavigation === navigation && self.verifying === navigation
            } completed: { issue in
                if let issue { self.reportError(issue) } else { self.ready(); self.openQueuedChat() }
            }
            guard isSelected(), revision == documentRevision, !requiresVerification() else { return }
            #if os(macOS)
            observeWindow(webView.window)
            windowChanged()
            #endif
            nativeNoticeChanged()
            nativeNoticeOpened()
            albumChanged()
            scheduleWidgetEnrollment(in: webView, revision: revision)
            refreshWorkspaceVersion()
            await resolveWorkspaceName(in: webView)
        }
    }

    func refreshWorkspaceVersion(revision: Int? = nil) {
        guard let view = workspace, hasCommittedWorkspace, case .idle = provisionalLoad,
              view.url.map(endpoint.owns) == true else { return }
        let document = documentRevision
        versionRefresh.request(revision: revision, read: { [weak self, weak view] in
            guard let self, let view else { return nil }
            return await self.resolveWorkspaceVersion(in: view)
        }, isCurrent: { [weak self, weak view] in
            guard let self, let view else { return false }
            return self.isSelected() && self.workspace === view && self.documentRevision == document &&
                view.url.map(self.endpoint.owns) == true
        }, report: { [weak self] observation in self?.reportBackendVersion(observation) })
    }

    private func resolveWorkspaceVersion(in view: WKWebView) async -> WorkspaceVersionObservation? {
        guard view.url.map(endpoint.owns) == true else { return nil }
        // The iOS app sends the same self-reported identity as the Mac app (5kx2d).
        let identity = ClientIdentity.current()
        let revision = documentRevision
        for attempt in 0..<5 {
            guard !Task.isCancelled, workspace === view, revision == documentRevision,
                  view.url.map(endpoint.owns) == true else { return nil }
            let observation = await WorkspaceDocumentFacts.version(in: view, origin: endpoint.origin, clientIdentity: identity)
            guard !Task.isCancelled, workspace === view, revision == documentRevision,
                  view.url.map(endpoint.owns) == true else { return nil }
            if let observation { return observation }
            if attempt < 4 { do { try await Task.sleep(for: .seconds(1)) } catch { return nil } }
        }
        return nil
    }

    private func resolveWorkspaceName(in view: WKWebView) async {
        guard !lookedUpHostName, endpoint.origin.scheme == "https", view.url.map(endpoint.owns) == true else { return }
        lookedUpHostName = true
        let revision = documentRevision
        let name = try? await inspectWorkspace(in: view, body: """
            const response = await fetch('/api/system/doctor', options);
            if (!response.ok && response.status !== 503) return null;
            const { checks } = await response.json();
            if (!checks || typeof checks !== 'object') return null;
            for (const items of Object.values(checks)) {
                if (!Array.isArray(items)) continue;
                const match = items.find(item => item?.name === 'hostname' && typeof item.detail === 'string');
                if (match) return match.detail;
            }
            return null;
            """) as? String
        guard isSelected(), workspace === view, revision == documentRevision, let name else { return }
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty && trimmed.count <= 128 && trimmed.rangeOfCharacter(from: .controlCharacters) == nil {
            reportHostName(trimmed)
        }
    }

    private func inspectWorkspace(in view: WKWebView, arguments: [String: Any] = [:], body: String) async throws -> Any? {
        var arguments = arguments
        arguments["origin"] = endpoint.origin.absoluteString
        return try await view.callAsyncJavaScript("""
            if (location.origin !== new URL(origin).origin) return null;
            const token = sessionStorage.getItem('hz.token') ?? localStorage.getItem('hz.device');
            if (!token) return '';
            const options = {
                headers: { Authorization: `Bearer ${token}` }, redirect: 'error',
                credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(5000)
            };
            \(body)
            """, arguments: arguments, in: nil, contentWorld: .defaultClient)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard webView === workspace, let navigation, currentNavigation === navigation else { return }
        endProvisionalLoad(navigation)
        pageFailed(error, in: webView)
        nativeNoticeOpened()
    }

    private func endProvisionalLoad(_ navigation: WKNavigation?) {
        if case .loading(let pending) = provisionalLoad, pending === navigation { provisionalLoad = .idle }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        guard webView === workspace, let navigation, currentNavigation === navigation else { return }
        verifying = nil  // the failure says what happened; a check of half a page would only speak over it
        pageFailed(error, in: webView)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard webView === workspace else { return }
        reportWidgetBackendUnsupported(false)
        documentRevision &+= 1
        #if os(iOS) && HEINZEL_APP_INTENTS
        // A new or lost document has no web player; only its replacement may report one.
        SoundscapePlayback.shared.publishWebNowPlaying(nil)
        #endif
        versionRefresh.cancel()
        currentNavigation = nil
        provisionalLoad = .idle
        hasCommittedWorkspace = false
        externalLinks.clearActivation()
        #if os(macOS)
        dragLayout = nil
        #endif
        stopAudio()
        browser.reset()
        reportError(.interrupted)
    }

    private func pageFailed(_ error: Error, in view: WKWebView) {
        let failure = error as NSError
        if failure.domain == NSURLErrorDomain, failure.code == NSURLErrorCancelled { return }
        // WebKit reports a cancelled policy decision as a frame load interruption. The previous
        // workspace remains visible when a cross-origin redirect or external handoff is denied.
        if failure.domain == "WebKitErrorDomain", failure.code == 102 { return }
        navigationFailed(WorkspaceProblem(navigationError: error), in: view)
    }
}
