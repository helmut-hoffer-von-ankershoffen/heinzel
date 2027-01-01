import CoreFoundation
import SwiftUI
import WebKit
#if os(iOS)
import UIKit
#endif
#if DEBUG
import OSLog
#endif

#if os(macOS)
typealias WebRepresentable = NSViewRepresentable
#else
typealias WebRepresentable = UIViewRepresentable
#endif

struct WorkspaceView: WebRepresentable {
    static var clientOS: String {
        #if os(macOS)
        "macOS"
        #else
        UIDevice.current.userInterfaceIdiom == .pad ? "iPadOS" : "iOS"
        #endif
    }

    let endpoint: Endpoint
    let isObscured: Bool
    #if os(iOS)
    var surroundings = PageSurroundings()
    #endif
    var registerPage: (WKWebView) -> Void = { _ in }
    var reportsWidgetActivity = false
    var isSelected: () -> Bool = { true }
    var requiresVerification: () -> Bool = { false }
    var isWidgetWorkspaceCurrent: () -> Bool = { false }
    var isMenuWorkspaceCurrent: () -> Bool = { false }
    var openWorkspaceChooser: () -> Bool = { false }
    var selectedWorkspaceName: () -> String? = { nil }
    var severalWorkspaces: () -> Bool = { false }
    /// Whether the workspace is this Mac's own, or came from the person's iCloud.
    var isOwnWorkspace: () -> Bool = { false }
    var machineWorkspaces: () -> [MachineWorkspace] = { [] }
    /// Opens a Heinzel's chat in another workspace this app is signed in to; false when it can't.
    var openChatElsewhere: (_ address: String, _ heinzel: String) -> Bool = { _, _ in false }
    var startChat: String?
    var isEnrollmentViewCurrent: () -> Bool = { false }
    var chatRequest: HeinzelChatRequest?
    var promptComposer: NativePromptComposer?
    var widgetRefreshRevision = 0
    var versionRefreshRevision = 0
    /// The `heinzelDesktop.appBuild` member (``AppBuildObservation/bridgeMember(_:observation:)``), read at page creation.
    var appBuildMember = ""
    var ready: () -> Void
    var reportHostName: (String) -> Void = { _ in
        // Hosts without a hostname display do not need this update.
    }
    var reportBackendVersion: (WorkspaceVersionObservation) -> Void = { _ in }
    var reportWidgetBackendUnsupported: (Bool) -> Void = { _ in }
    var reportError: (WorkspaceProblem) -> Void
    var appearance: @MainActor @Sendable (Color) -> Void = { _ in
        // Hosts without native appearance integration ignore this update.
    }

    func makeCoordinator() -> Navigation {
        Navigation(endpoint: endpoint, isSelected: isSelected, requiresVerification: requiresVerification, ready: ready, reportHostName: reportHostName, reportBackendVersion: reportBackendVersion,
                   reportWidgetBackendUnsupported: reportWidgetBackendUnsupported, reportError: reportError,
                   isWidgetWorkspaceCurrent: isWidgetWorkspaceCurrent, isMenuWorkspaceCurrent: isMenuWorkspaceCurrent,
                   selectedWorkspaceName: selectedWorkspaceName, severalWorkspaces: severalWorkspaces, isOwnWorkspace: isOwnWorkspace,
                   openWorkspaceChooser: openWorkspaceChooser,
                   machineWorkspaces: machineWorkspaces, openChatElsewhere: openChatElsewhere,
                   isEnrollmentViewCurrent: isEnrollmentViewCurrent)
    }

    private func makeWebView(_ context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.allowsInlineMediaPlaybackIfSupported()
        // The player's Full screen button takes the artwork or video element itself full screen (myc3g).
        configuration.preferences.isElementFullscreenEnabled = true
        #if os(iOS)
        PageSurroundings.prepare(configuration)
        #else
        // The page itself starts sound only on a click, or on start for what the person chose before (5325r): the
        // restored soundscape and the system audio analyser must not wait for another click.
        configuration.mediaTypesRequiringUserActionForPlayback = []
        configuration.applicationNameForUserAgent = [configuration.applicationNameForUserAgent, "HeinzelAlbum/1"].compactMap { $0 }.joined(separator: " ")
        #endif
        configuration.setURLSchemeHandler(ApprovedAlbumFilmHandler(origin: endpoint.origin), forURLScheme: "heinzel-album")
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .defaultClient, name: "heinzelExternalLink"
        )
        configuration.userContentController.addUserScript(WKUserScript(
            source: Self.externalLinkScript, injectionTime: .atDocumentStart,
            forMainFrameOnly: true, in: .defaultClient
        ))
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelBrowser"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelNotices"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelPlace"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelAlbum"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelShare"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelScreenshot"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelWidgetCards"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelWorkspaces"
        )
        #if os(iOS) && HEINZEL_APP_INTENTS
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelNowPlaying"
        )
        #endif
        var audioMember = ""
        #if os(macOS) || canImport(ScreenCaptureKit)
        if #available(iOS 27, *) {
            configuration.userContentController.addScriptMessageHandler(
                context.coordinator, contentWorld: .page, name: "heinzelAudio"
            )
            #if os(macOS)
            // A page from another computer finds only the levels: one from before them offers no system audio.
            audioMember = SystemAudioConsent(origin: endpoint.origin).handover == .samples
                ? "systemAudio: () => audio('available'), nativeAudio: audio," : "systemLevels: audio,"
            #else
            audioMember = "systemAudio: () => audio('available'), nativeAudio: audio,"
            #endif
        }
        #endif
        #if os(macOS)
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelWindow"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelAttention"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .page, name: "heinzelKeys"
        )
        configuration.userContentController.addScriptMessageHandler(
            context.coordinator, contentWorld: .defaultClient, name: "heinzelDrag"
        )
        configuration.userContentController.addUserScript(WKUserScript(
            source: Self.windowDragScript, injectionTime: .atDocumentStart,
            forMainFrameOnly: true, in: .defaultClient
        ))
        // The bundle path belongs to this Mac and is only shared with the local service it launched.
        let localCommands = endpoint.origin.scheme == "http"
            ? """
                about: () => window.webkit.messageHandlers.heinzelWindow.postMessage('about'),
                lifecycle: () => window.webkit.messageHandlers.heinzelWindow.postMessage('lifecycle'),
                inUse: () => window.webkit.messageHandlers.heinzelWindow.postMessage('in-use'),
                """ + (Navigation.sharedKeys == nil ? "" : """
                keys: request => window.webkit.messageHandlers.heinzelKeys.postMessage(request),
                """)
            : ""
        let chrome = """
            titlebar: Object.freeze({ height: \(Int(WindowButtons.rowHeight)), left: \(Int(WindowButtons.insetLeft)), right: 0 }), onFullscreen, browserPlayerCutout: true, alertWindow: true,
            \(localCommands)
            """
        #else
        #if HEINZEL_APP_INTENTS
        // The page reports its own player (YouTube) so iOS shows it in Now Playing and the Dynamic Island.
        let player = "nowPlaying: state => window.webkit.messageHandlers.heinzelNowPlaying.postMessage(state),"
        #else
        let player = ""
        #endif
        let chrome = """
            mobileWorkspace: true, albumRelease: true, \(player)
            checkTurn: (session, request) => window.webkit.messageHandlers.heinzelWorkspaces.postMessage({ action: 'turn', session, request }),
            """
        #endif
        // The bridge is there with the push keychain alone: the action key needs no push build (ADR 0181).
        let pushMember = PushKeyStore.current != nil ? "push," : ""
        let connection = endpoint.origin.scheme == "https"
            ? "remoteWorkspace: true,"
            : "workspaceLinkStyle: '\(Endpoint.sharesHTTPSLinks ? "https" : "scheme")',"
        configuration.userContentController.addUserScript(WKUserScript(
            source: """
            (() => {
                const origin = \(Self.javascriptString(endpoint.origin.absoluteString));
                if (location.origin !== new URL(origin).origin) return;
                const onFullscreen = (callback) => {
                    let active = true;
                    let revision = 0;
                    const notify = async () => {
                        const request = ++revision;
                        try {
                            const full = await window.webkit.messageHandlers.heinzelWindow.postMessage("fullscreen");
                            if (active && request === revision) callback(full === true);
                        } catch {}
                    };
                    window.addEventListener("resize", notify);
                    window.addEventListener("heinzel-window-change", notify);
                    void notify();
                    return () => {
                        active = false;
                        window.removeEventListener("resize", notify);
                        window.removeEventListener("heinzel-window-change", notify);
                    };
                };
                const workspaces = Object.freeze({
                    currentName: () => window.webkit.messageHandlers.heinzelWorkspaces.postMessage('workspace-name'),
                    open: () => window.webkit.messageHandlers.heinzelWorkspaces.postMessage('workspaces'),
                    several: () => window.webkit.messageHandlers.heinzelWorkspaces.postMessage('workspace-several'),
                    machines: () => window.webkit.messageHandlers.heinzelWorkspaces.postMessage('machines'),
                    machine: (id, kind) => window.webkit.messageHandlers.heinzelWorkspaces.postMessage({ action: 'machine', id, kind }),
                    chat: (address, id) => navigator.userActivation?.isActive
                        ? window.webkit.messageHandlers.heinzelWorkspaces.postMessage({ action: 'chat', address, id })
                        : Promise.resolve(false)
                });
                const audio = action => {
                    if (action === "start" && !navigator.userActivation?.isActive) return Promise.resolve(false);
                    return window.webkit.messageHandlers.heinzelAudio.postMessage(action);
                };
                const album = (action, options) => window.webkit.messageHandlers.heinzelAlbum.postMessage(
                    action === "seek" ? { action, trackID: options?.trackID, seconds: options?.seconds } :
                    action === "volume" ? { action, gain: options?.gain } :
                    action === "play" ? (options?.albumID ? { action, albumID: options.albumID } : action) :
                    ["select", "openVideo"].includes(action) ? { action, trackID: typeof options === "string" ? options : options?.trackID, ...(action === "openVideo" ? { geometry: options } : {}) } :
                        options ? { action, geometry: options } : action);
                const browser = request => window.webkit.messageHandlers.heinzelBrowser.postMessage(request);
                const notices = request => window.webkit.messageHandlers.heinzelNotices.postMessage(request);
                // Where this device is (`web/src/place`): the app asks and decides, and a question needs a press.
                const place = Object.freeze({
                    id: \(Self.javascriptString(WhereIAm.shared.id(for: endpoint.placeName))),
                    now: ask => window.webkit.messageHandlers.heinzelPlace.postMessage(
                        ask === true && navigator.userActivation?.isActive ? "ask" : "now"),
                    settings: () => navigator.userActivation?.isActive
                        ? window.webkit.messageHandlers.heinzelPlace.postMessage("settings") : Promise.resolve(false),
                    changed: () => window.webkit.messageHandlers.heinzelPlace.postMessage("changed"),
                    // For the places the person named: what the system allows, and also while the app is closed.
                    may: () => window.webkit.messageHandlers.heinzelPlace.postMessage("may"),
                    always: () => window.webkit.messageHandlers.heinzelPlace.postMessage(
                        navigator.userActivation?.isActive ? "always" : "may")
                });
                const share = request => window.webkit.messageHandlers.heinzelShare.postMessage({ title: String(request?.title ?? ""), url: String(request?.url ?? "") });
                const screenshot = way => window.webkit.messageHandlers.heinzelScreenshot.postMessage(way === "window" ? "window" : "area");
                const push = request => {
                    // Whether the page registers with its paired device token: it says so itself (an action key's
                    // registration), or it has no session token, which would come first (web/src/api/token.ts).
                    // Only the fact crosses the bridge, never a token.
                    let paired = false;
                    try {
                        paired = (request.paired === true || !sessionStorage.getItem("hz.token"))
                            && !!localStorage.getItem("hz.device");
                    } catch {}
                    const share = typeof request.share === "boolean" ? { share: request.share } : {};
                    const widgets = Array.isArray(request.widgets) ? { widgets: request.widgets.map(String) } : {};
                    return window.webkit.messageHandlers.heinzelNotices.postMessage({ action: "push-" + request.action, paired, ...share, ...widgets });
                };
                // `addFiles`: this app opens its file panel for the page. `camera`: it may use the camera.
                Object.defineProperty(window, "heinzelDesktop", {
                    value: Object.freeze({ clientFlavor: "native", clientOS: \(Self.javascriptString(Self.clientOS)), \(chrome) \(connection) workspaces, browser, \(agentsMember) notices, place, \(pushMember) album, albums: \(Self.albumIDs), \(Endpoint.cameraMember(Bundle.main.infoDictionary)) share, addFiles: true, screenshot, workspaceAudio: false, \(appBuildMember) \(audioMember) })
                });
            })();
            """,
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true
        ))
        let view = WKWebView(frame: .zero, configuration: configuration)
        context.coordinator.workspace = view
        registerPage(view)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsBackForwardNavigationGestures = true
        #if os(iOS)
        configuration.userContentController.addUserScript(WKUserScript(
            source: PageSurroundings.rules, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient
        ))
        context.coordinator.surroundings = surroundings
        context.coordinator.observeBackground(of: view, onChange: appearance)
        context.coordinator.pageEnd = PageEnd.hold(view.scrollView)
        #endif
        view.load(URLRequest(url: endpoint.start(chat: startChat)))
        return view
    }

    /// `browserAgents`: the switch of Settings > Browser, on this Mac's own workspace alone, whose agents it is about.
    private var agentsMember: String {
        #if os(macOS)
        guard endpoint.isThisMac else { return "" }
        return """
        browserAgents: on => browser({ action: "agents", ...(typeof on === "boolean" ? { on } : {}) })
            .then(state => state.agents !== false),
        """
        #else
        return ""
        #endif
    }

    #if os(iOS)
    private static let supportsGuestSafari = true
    #else
    private static let supportsGuestSafari = false
    #endif

    // An isolated listener can distinguish an actual input event from a page calling click().
    private static let externalLinkScript = """
    const activate = event => {
        if (event.isTrusted) window.webkit.messageHandlers.heinzelExternalLink.postMessage("activate").catch(() => {});
    };
    const openExternal = event => {
        if (!event.isTrusted || ![0, 1].includes(event.button) || event.defaultPrevented) return;
        const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
        if (!(anchor instanceof HTMLAnchorElement) || anchor.hasAttribute("download")) return;
        const target = new URL(anchor.href);
        if (target.origin === location.origin || !["https:", "http:", "mailto:"].includes(target.protocol)) return;
        event.preventDefault();
        window.webkit.messageHandlers.heinzelExternalLink.postMessage(target.href).catch(() => {});
    };
    const supportsGuestSafari = \(supportsGuestSafari);
    let guestOpenPending = false;
    const openGuest = event => {
        if (!event.isTrusted || event.button !== 0 || event.defaultPrevented) return;
        const externalButtons = "button[data-heinzel-browser-external], button[data-heinzel-browser-fallback]";
        const buttons = supportsGuestSafari ? externalButtons + ", button[data-heinzel-browser-safari]" : externalButtons;
        const button = event.target instanceof Element ? event.target.closest(buttons) : null;
        if (!(button instanceof HTMLButtonElement) || button.disabled) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (guestOpenPending) return;
        const safari = supportsGuestSafari && button.hasAttribute("data-heinzel-browser-safari");
        guestOpenPending = true;
        window.dispatchEvent(new Event("heinzel-guest-external-started"));
        const failed = () => {
            guestOpenPending = false;
            window.dispatchEvent(new Event("heinzel-guest-external-failed"));
        };
        try {
            window.webkit.messageHandlers.heinzelExternalLink.postMessage(safari ? "browser-safari" : "browser-external")
                .then(result => { if (result === true) guestOpenPending = false; else failed(); }, failed);
        } catch { failed(); }
    };
    addEventListener("pointerdown", activate, true);
    addEventListener("pointerup", event => {
        if (event.target instanceof HTMLInputElement && event.target.hasAttribute("data-album-seek")) activate(event);
    }, true);
    // A track chosen from the album's native select menu reaches the page only as a trusted change event.
    addEventListener("change", event => {
        if (event.target instanceof HTMLSelectElement && event.target.hasAttribute("data-album-track")) activate(event);
    }, true);
    addEventListener("keydown", activate, true);
    addEventListener("click", activate, true);
    addEventListener("click", openGuest, true);
    addEventListener("click", openExternal);
    addEventListener("auxclick", openExternal);
    """

    /// The albums this app plays, for the page's picker.
    private static var albumIDs: String {
        "Object.freeze([\(SoundscapeAlbum.all.map { javascriptString($0.id) }.joined(separator: ", "))])"
    }

    private static func javascriptString(_ value: String) -> String {
        guard let data = try? JSONEncoder().encode(value) else { return "null" }
        return String(decoding: data, as: UTF8.self)
    }

    #if os(macOS)
    private static let windowDragScript = """
    (() => {
        const bars = "[data-titlebar], .workspace-topbar, [data-placement='beside'] > .workspace-tabs, [data-placement='beside']:not(:has(> .workspace-tabs)) .chat-panel-header";
        const controls = "a, button, input, select, textarea, [role='tab'], [role='menuitem'], [tabindex]";
        const overlays = "[role='dialog'], [role='menu'], [role='listbox'], .viewport-overlay, .viewport-popover, [data-pane], [data-sidebar-resizer]";
        const rectangles = elements => Array.from(elements).flatMap(element =>
            Array.from(element.getClientRects(), ({ x, y, width, height }) => [x, y, width, height]));
        let last = "";
        let frame = 0;
        let observed = [];
        const update = () => {
            frame = 0;
            const modal = Array.from(document.querySelectorAll("dialog[open], [aria-modal='true']"))
                .some(element => element.getClientRects().length && !element.closest("[hidden], [inert]"));
            const draggable = !modal && document.documentElement.hasAttribute("data-desktop-titlebar")
                ? Array.from(document.querySelectorAll(bars)) : [];
            if (draggable.length !== observed.length || draggable.some((bar, index) => bar !== observed[index])) {
                sizes.disconnect();
                draggable.forEach(bar => sizes.observe(bar));
                observed = draggable;
            }
            const excluded = draggable.flatMap(bar => Array.from(bar.querySelectorAll(controls)));
            if (draggable.length) excluded.push(...document.querySelectorAll(overlays));
            const layout = {
                width: document.documentElement.clientWidth,
                regions: rectangles(draggable),
                excluded: rectangles(excluded),
            };
            const snapshot = JSON.stringify(layout);
            if (last === snapshot) return;
            last = snapshot;
            window.webkit.messageHandlers.heinzelDrag.postMessage(layout).catch(() => {});
        };
        const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
        const sizes = new ResizeObserver(schedule);
        new MutationObserver(schedule).observe(document, { subtree: true, attributes: true, childList: true });
        addEventListener("heinzel-window-change", () => { last = ""; schedule(); });
        addEventListener("resize", schedule);
        addEventListener("scroll", schedule, true);
        addEventListener("transitionend", schedule, true);
        addEventListener("transitioncancel", schedule, true);
        document.fonts.ready.then(schedule);
        schedule();
    })();
    """

    func makeNSView(context: Context) -> WKWebView { makeWebView(context) }
    func updateNSView(_ view: WKWebView, context: Context) {
        view.setAccessibilityHidden(isObscured)
        updateWidgetActivity(context.coordinator)
    }
    static func dismantleNSView(_ view: WKWebView, coordinator: Navigation) { coordinator.close(view) }
    #else
    func makeUIView(context: Context) -> WKWebView { makeWebView(context) }
    func updateUIView(_ view: WKWebView, context: Context) {
        view.accessibilityElementsHidden = isObscured
        view.isUserInteractionEnabled = !isObscured
        context.coordinator.surroundings = surroundings
        updateWidgetActivity(context.coordinator)
    }
    static func dismantleUIView(_ view: WKWebView, coordinator: Navigation) { coordinator.close(view) }
    #endif

    private func updateWidgetActivity(_ coordinator: Navigation) {
        coordinator.reportWidgetBackendUnsupported = reportWidgetBackendUnsupported
        coordinator.isWidgetWorkspaceCurrent = isWidgetWorkspaceCurrent
        guard isSelected() else { return }
        coordinator.refreshWorkspaceVersion(revision: versionRefreshRevision)
        promptComposer?.navigation = coordinator
        #if os(macOS)
        promptComposer?.pictureSupport = { [weak coordinator] scope, chat in
            await coordinator?.pictureDestination(scope: scope, chat: chat)
        }
        promptComposer?.onDelivery = { scope, chat in QuickEntryRecents.shared.remember(chat, scope: scope) }
        promptComposer?.uploadScreenshot = { [weak coordinator] scope, chat, png, destination in
            await coordinator?.addPromptScreenshot(png, scope: scope, chat: chat, destination: destination)
        }
        MenuBarWorkspaceLink.shared.navigation = coordinator
        #endif
        coordinator.setWidgetActivityEnabled(reportsWidgetActivity, revision: widgetRefreshRevision)
        if let chatRequest { coordinator.openChat(chatRequest) }
    }
}

private extension WKWebViewConfiguration {
    func allowsInlineMediaPlaybackIfSupported() {
        #if os(iOS)
        allowsInlineMediaPlayback = true
        #endif
    }
}

/// Installed only on the trusted workspace configuration, never guest browser views.
@MainActor
final class ApprovedAlbumFilmHandler: NSObject, WKURLSchemeHandler {
    private let origin: URL
    private var deliveries: [ObjectIdentifier: Task<Void, Never>] = [:]
    init(origin: URL) { self.origin = origin }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        let request = task.request
        guard request.url?.absoluteString == AlbumLibrary.approvedFilmWebURL.absoluteString,
              request.httpMethod == "GET" || request.httpMethod == "HEAD",
              let document = webView.url,
              document.scheme == origin.scheme, document.host == origin.host, document.port == origin.port,
              let file = AlbumLibrary.of(.first).availableApprovedFilm(),
              let bytes = try? Data(contentsOf: file, options: .mappedIfSafe) else {
            task.didFailWithError(URLError(.resourceUnavailable)); return
        }
        let requestedRange = request.value(forHTTPHeaderField: "Range")
        let range = AlbumLibrary.byteRange(requestedRange, count: bytes.count)
        var headers = ["Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Cache-Control": "no-store"]
        let status: Int
        if let range {
            status = requestedRange == nil ? 200 : 206
            headers["Content-Length"] = String(range.count)
            if status == 206 { headers["Content-Range"] = "bytes \(range.lowerBound)-\(range.upperBound - 1)/\(bytes.count)" }
        } else {
            status = 416
            headers["Content-Range"] = "bytes */\(bytes.count)"
            headers["Content-Length"] = "0"
        }
        guard let response = HTTPURLResponse(url: AlbumLibrary.approvedFilmWebURL, statusCode: status,
                                             httpVersion: "HTTP/1.1", headerFields: headers) else {
            task.didFailWithError(URLError(.badServerResponse)); return
        }
        let key = ObjectIdentifier(task)
        deliveries[key] = Task { @MainActor [weak self] in
            defer { self?.deliveries.removeValue(forKey: key) }
            guard !Task.isCancelled else { return }
            task.didReceive(response)
            if request.httpMethod != "HEAD", let range {
                // Bounded callback chunks; no network fallback or forwarded request headers.
                var offset = range.lowerBound
                while offset < range.upperBound {
                    guard !Task.isCancelled else { return }
                    let end = min(offset + 256 * 1024, range.upperBound)
                    task.didReceive(bytes.subdata(in: offset..<end))
                    offset = end
                    await Task.yield()
                }
            }
            guard !Task.isCancelled else { return }
            task.didFinish()
        }
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        deliveries.removeValue(forKey: ObjectIdentifier(task))?.cancel()
    }
}
