#if os(macOS)
import SwiftUI
import WebKit

/// Static alert content has its own ephemeral WebKit view without a workspace session or a script bridge.
struct AlertMarkup: NSViewRepresentable {
    let html: String
    static let head = """
        <!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><meta name="referrer" content="no-referrer">
        <style>:root{color-scheme:light dark}body{margin:8px;font:14px/1.4 system-ui}svg,img{max-width:100%}table{border-collapse:collapse}th,td{padding:3px 6px;text-align:start}figure{margin:0}</style>
        """

    final class Navigation: NSObject, WKNavigationDelegate {
        var initial = true

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
            let allowed = initial && action.targetFrame?.isMainFrame == true &&
                action.navigationType == .other && action.request.url?.absoluteString == "about:blank"
            initial = false
            decisionHandler(allowed ? .allow : .cancel)
        }
    }

    func makeCoordinator() -> Navigation { Navigation() }

    static func makeView(_ navigation: Navigation, html: String) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.defaultWebpagePreferences.allowsContentJavaScript = false
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = navigation
        view.allowsLinkPreview = false
        view.loadHTMLString(head + html, baseURL: nil)
        return view
    }

    func makeNSView(context: Context) -> WKWebView { Self.makeView(context.coordinator, html: html) }
    // A changed alert identity creates a fresh view and discards this document.
    func updateNSView(_ view: WKWebView, context: Context) {}
}
#endif
