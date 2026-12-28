import AppKit
import Security
import SwiftUI
import WebKit
@testable import Heinzel

/// Allow the native menu guard to run without ordering a fixture window onto the user's desktop.
private final class FixtureWindow: NSWindow {
    override var isKeyWindow: Bool { true }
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
        precondition(SystemAudioConsent.others().isEmpty && !UserDefaults.standard.bool(forKey: SystemAudioConsent.key))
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
        try await systemAudio(in: tab, remote: endpoint.origin.scheme == "https") { selected = $0 }
        // A 503 resource now coincides with lifecycle rejecting the credential. Only the latter reaches recovery.
        _ = try await tab.evaluateJavaScript("location.assign('/denied')")
        try await wait("Confirmed loss was not reported") { !issues.isEmpty }
        precondition(issues == [.denied], "Reported resource status instead of authenticated session loss")
    }
}
