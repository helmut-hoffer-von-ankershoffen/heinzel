import AppKit
import Security
import SwiftUI
import WebKit
@testable import Heinzel

/// Allow the native menu guard to run without ordering a fixture window onto the user's desktop.
private final class FixtureWindow: NSWindow {
    override var isKeyWindow: Bool { true }
}

/// Keeps the yes in memory: macOS writes a probe's own preferences to the person's real folder, whatever HOME says.
final class MemoryDefaults: UserDefaults {
    private var values: [String: Any] = [:]
    override func object(forKey key: String) -> Any? { values[key] }
    override func bool(forKey key: String) -> Bool { values[key] as? Bool ?? false }
    override func stringArray(forKey key: String) -> [String]? { values[key] as? [String] }
    override func set(_ value: Any?, forKey key: String) { values[key] = value }
    override func set(_ value: Bool, forKey key: String) { values[key] = value }
    override func removeObject(forKey key: String) { values[key] = nil }
}

/// Stands for the tap: no test opens one.
@MainActor private final class FixtureCapture: SystemAudioCapture {
    let sampleRate = 48_000.0
    private(set) var handover: SystemAudioConsent.Handover?
    private(set) var stopped = false

    func confirm(_ question: SystemAudioConsent.Question, in window: NSWindow) async -> Bool {
        preconditionFailure("A page asked for system audio by itself")
    }
    func start(_ handover: SystemAudioConsent.Handover) async -> Bool { self.handover = handover; return true }
    func read() -> Any? { stopped ? nil : [Int](repeating: 1, count: CoarseSpectrum.count) }
    func stop() { stopped = true }
}

/// Forward navigation to the app's delegate. Trust only the ephemeral loopback certificate.
@MainActor private final class FixtureTrust: NSObject, WKNavigationDelegate {
    let navigation: Navigation
    let port: Int
    let certificate: Data
    let endpoint: Endpoint

    init(_ navigation: Navigation, endpoint: Endpoint, certificate: Data) {
        self.navigation = navigation
        self.endpoint = endpoint
        self.port = endpoint.origin.port!
        self.certificate = certificate
    }

    private func permits(_ url: URL?, inMainFrame: Bool) -> Bool {
        guard let url else { return false }
        return endpoint.permitsNavigation(to: url, inMainFrame: inMainFrame)
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard permits(action.request.url, inMainFrame: action.targetFrame?.isMainFrame ?? true) else {
            decisionHandler(.cancel)
            return
        }
        navigation.webView(view, decidePolicyFor: action, decisionHandler: decisionHandler)
    }

    func webView(_ view: WKWebView, decidePolicyFor response: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard permits(response.response.url, inMainFrame: response.isForMainFrame) else { return .cancel }
        return await navigation.webView(view, decidePolicyFor: response)
    }

    nonisolated override func responds(to selector: Selector!) -> Bool {
        super.responds(to: selector) || MainActor.assumeIsolated { navigation.responds(to: selector) }
    }

    nonisolated override func forwardingTarget(for selector: Selector!) -> Any? { navigation }

    func webView(_ view: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping @MainActor @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.host == "127.0.0.1", space.port == port, let trust = space.serverTrust,
              let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first,
              SecCertificateCopyData(leaf) as Data == certificate,
              SecTrustSetAnchorCertificates(trust, [leaf] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil) else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

@main private struct WorkspaceNavigationTests {
    @MainActor static func wait(_ message: String, until check: () async throws -> Bool) async throws {
        let deadline = ContinuousClock.now + .seconds(10)
        while try await !check() {
            precondition(ContinuousClock.now < deadline, message)
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    /// The page's bridge to system audio. No yes is recorded here, so nothing can open a tap.
    @MainActor static func systemAudio(in tab: WKWebView, remote: Bool, select: (Bool) -> Void) async throws {
        func answer(_ call: String) async throws -> String? {
            try await tab.callAsyncJavaScript("return String(await \(call))", contentWorld: .page) as? String
        }
        let kinds = try await answer("['systemAudio', 'nativeAudio', 'systemLevels'].map(name => typeof window.heinzelDesktop[name])")
        precondition(kinds == (remote ? "undefined,undefined,function" : "function,function,undefined"), "Wrong bridge: \(kinds ?? "")")
        let bridge = remote ? "window.heinzelDesktop.systemLevels" : "window.heinzelDesktop.nativeAudio"
        let available = remote ? "\(bridge)('available')" : "window.heinzelDesktop.systemAudio()"
        let offered = try await answer(available), resumed = try await answer("\(bridge)('resume')")
        precondition(offered == "true", "System audio is not offered")
        precondition(resumed == "click", "A page restored system audio without a yes")
        // Past the bridge, straight to the app, as a changed page could: still no start without the person's click.
        let raw = try await answer("window.webkit.messageHandlers.heinzelAudio.postMessage('start')")
        let read = try await answer("window.webkit.messageHandlers.heinzelAudio.postMessage('read')")
        precondition(raw == "false" && read == "null", "A page started system audio on its own")
        // A page the app is still switching to asks before it is selected, and is answered once it is.
        select(false)
        _ = try await tab.evaluateJavaScript("window.offered = 'waiting'; void \(available).then(value => { window.offered = String(value); }); true")
        try await Task.sleep(for: .milliseconds(300))
        let early = try await tab.evaluateJavaScript("window.offered") as? String
        precondition(early == "waiting", "Answered a page that is not shown: \(early ?? "")")
        select(true)
        try await wait("The page never learned of system audio") {
            try await tab.evaluateJavaScript("window.offered") as? String == "true"
        }
    }

    /// The app's own watch over a running capture, with a stand-in for the tap: the page never says "stop" here.
    @MainActor static func systemAudioEnds(in tab: WKWebView, of navigation: Navigation, endpoint: Endpoint,
                                           select: (Bool) -> Void, confirm: (Bool) -> Void) async throws {
        let consent = SystemAudioConsent(origin: endpoint.origin, defaults: navigation.systemAudioDefaults), remote = !endpoint.isThisMac
        let front = SystemAudioWindow(onScreen: true, inFront: true)
        var window = front
        var captures: [FixtureCapture] = []
        navigation.systemAudioWindow = { _ in window }
        navigation.makeSystemAudio = { captures.append(FixtureCapture()); return captures.last! }
        func resume() async throws -> String? {
            try await tab.callAsyncJavaScript(
                "return String(await window.webkit.messageHandlers.heinzelAudio.postMessage('resume'))", contentWorld: .page) as? String
        }
        func start() async throws -> FixtureCapture {
            navigation.audioNeedsPress = false
            let count = captures.count
            let answer = try await resume()
            precondition(captures.count == count + 1 && answer == (remote ? "true" : "48000"), "Did not start: \(answer ?? "")")
            precondition(captures.last!.handover == (remote ? .levels : .samples), "Handed over the wrong kind")
            return captures.last!
        }
        func ends(_ why: String, _ change: () -> Void, _ restore: () -> Void) async throws {
            consent.record()
            let capture = try await start()
            change()
            try await wait("Capture went on: \(why)") { capture.stopped }
            restore()
            consent.record()
            // Back in front, a page reached over the network may not start again by itself.
            guard remote else { return }
            let again = try await resume()
            precondition(again == "click", "Started again without a press after: \(why)")
        }
        try await ends("another workspace", { select(false) }, { select(true) })
        try await ends("the yes was taken back", { consent.withdraw() }, {})
        try await ends("the window closed", { window = .gone }, { window = front })
        let unseen = [("minimised", SystemAudioWindow(minimised: true)), ("hidden", SystemAudioWindow(appHidden: true)),
                      ("locked", SystemAudioWindow(onScreen: true, locked: true))]
        if remote {
            for (why, changed) in unseen { try await ends(why, { window = changed }, { window = front }) }
            try await ends("the sign-in was refused", { confirm(false) }, { confirm(true) })
        }
        // What must not end it: another Space or a full screen, and one look between two windows on the way there.
        consent.record()
        let capture = try await start()
        for still in [SystemAudioWindow(onScreen: true)] + (remote ? [] : unseen.map(\.1)) {
            window = still
            try await Task.sleep(for: .milliseconds(1_200))
            precondition(!capture.stopped, "Ended by mistake: \(still)")
        }
        var looks = 0
        navigation.systemAudioWindow = { _ in looks += 1; return looks % 2 == 0 ? .gone : front }
        try await wait("The watch stopped looking") { looks >= 4 }
        precondition(!capture.stopped, "Ended on the way into a full screen")
        navigation.systemAudioWindow = { _ in front }
        // A page out of sight that says "stop" itself needs the press as well.
        guard remote else { return }
        navigation.systemAudioWindow = { _ in SystemAudioWindow(minimised: true) }
        _ = try await tab.callAsyncJavaScript(
            "return await window.webkit.messageHandlers.heinzelAudio.postMessage('stop')", contentWorld: .page)
        navigation.systemAudioWindow = { _ in front }
        let again = try await resume()
        precondition(capture.stopped && again == "click", "Started again without a press after its own stop")
    }

    @MainActor static func main() async throws {
        let args = CommandLine.arguments
        let token = ProcessInfo.processInfo.environment["FIXTURE_SESSION"]!
        let endpoint = Endpoint(args[1] + "/#token=" + token, loopback: args[1].hasPrefix("http://"))!
        let marker = URL(fileURLWithPath: args[2])
        let certificate = try Data(contentsOf: URL(fileURLWithPath: args[3]))
        var view: WKWebView?
        var established = false
        var selected = true
        var opened = 0
        var issues: [WorkspaceProblem] = []
        let host = NSHostingView(rootView: WorkspaceView(endpoint: endpoint, isObscured: false,
            registerPage: { view = $0 }, isSelected: { selected }, requiresVerification: { !established },
            isMenuWorkspaceCurrent: { true }, openWorkspaceChooser: { opened += 1; return true },
            selectedWorkspaceName: { "Studio" }, ready: { established = true }, reportError: { issues.append($0) }))
        let window = FixtureWindow(contentRect: NSRect(x: 0, y: 0, width: 580, height: 440),
                                   styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = host
        host.layoutSubtreeIfNeeded()
        let tab = view!
        let trust = FixtureTrust(tab.navigationDelegate as! Navigation, endpoint: endpoint, certificate: certificate)
        if endpoint.origin.scheme == "https" { tab.navigationDelegate = trust }
        defer { withExtendedLifetime((window, trust)) {} }
        try await wait("Workspace failed to authenticate") { established }
        _ = try await tab.evaluateJavaScript("document.querySelector('textarea').value = 'Unsent'; history.replaceState(null, '', '/draft');")
        for status in [503, 404, 410, 401, 403] {
            _ = try await tab.evaluateJavaScript("location.assign('/resource/\(status)')")
            try await wait("Resource \(status) did not prompt authenticated verification") {
                (try? String(contentsOf: marker, encoding: .utf8)) == String(status)
            }
            let draft = try await tab.evaluateJavaScript("location.pathname + ' ' + document.querySelector('textarea').value") as? String
            precondition(issues.isEmpty && draft == "/draft Unsent" && view === tab, "Healthy workspace lost on resource \(status)")
        }

        // A server from before 0.9.58 has no Workspaces item of its own; the app adds none (ADR 0180).
        _ = try await tab.evaluateJavaScript("window.modern = false; document.querySelector('#trigger').click()")
        try await wait("Profile menu did not open") {
            try await tab.evaluateJavaScript("document.querySelector('[role=menu]') !== null") as? Bool == true
        }
        try await Task.sleep(for: .milliseconds(200))
        let injected = try await tab.evaluateJavaScript("document.querySelectorAll('[role=menu] button').length") as? Int
        precondition(injected == 0 && opened == 0, "The app added a workspace item to an older server's menu")
        _ = try await tab.evaluateJavaScript("document.querySelector('#trigger').click()")

        // The server's own item reaches the native chooser, once.
        _ = try await tab.evaluateJavaScript("window.modern = true; document.querySelector('#trigger').click()")
        let item = "document.querySelector('[role=menu] button')"
        try await wait("Incorrect Profile workspace item") {
            try await tab.evaluateJavaScript("\(item)?.textContent === 'Current menu'") as? Bool == true
        }
        let count = try await tab.evaluateJavaScript("document.querySelectorAll('[role=menu] button').length") as? Int
        precondition(count == 1, "Duplicate workspace items")
        _ = try await tab.evaluateJavaScript("\(item).click()")
        try await wait("Chooser action did not reach native host") { opened == 1 }
        try await wait("Menu stayed open") { try await tab.evaluateJavaScript("document.querySelector('[role=menu]') === null") as? Bool == true }
        trust.navigation.systemAudioDefaults = MemoryDefaults()
        try await systemAudio(in: tab, remote: endpoint.origin.scheme == "https") { selected = $0 }
        try await systemAudioEnds(in: tab, of: trust.navigation, endpoint: endpoint) { selected = $0 } confirm: { established = $0 }
        // A 503 resource now coincides with lifecycle rejecting the credential. Only the latter reaches recovery.
        _ = try await tab.evaluateJavaScript("location.assign('/denied')")
        try await wait("Confirmed loss was not reported") { !issues.isEmpty }
        precondition(issues == [.denied], "Reported resource status instead of authenticated session loss")
    }
}
