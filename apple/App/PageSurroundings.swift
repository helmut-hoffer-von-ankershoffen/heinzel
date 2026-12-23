import CoreGraphics
import Foundation
import WebKit

/// What surrounds the workspace page on an iPhone or iPad and the page cannot know by itself. The app hands it over as
/// CSS variables of its own; the rules that use them stand here too, so a page of an older hz gets them as well.
struct PageSurroundings: Equatable {
    /// The top left corner of an iPad window that is not full screen: its close, minimise and full-screen buttons lie
    /// over the app there. Zero without them.
    var windowControls = CGSize.zero
    /// The text size chosen in the device's settings: 1 is the usual one.
    var textScale: CGFloat = 1

    /// The corner as the system reports it, measured from the window's own corner; the page begins `below` its top. A
    /// corner that is only round is narrower than any of the buttons.
    static func windowControls(corner: CGSize, below: CGFloat) -> CGSize {
        guard corner.width > 48 else { return .zero }
        return CGSize(width: corner.width.rounded(.up), height: max(0, corner.height - below).rounded(.up))
    }

    /// `body`: the size of body text now, 17 points at the usual setting. All text of the page grows, so in effect it gets
    /// narrower: never under the 320 points its layouts are made for, where buttons of the top bar would leave the screen.
    /// One and a half is the most: larger text is higher than the 36 points of a row in the page's lists.
    static func textScale(body: CGFloat, width: CGFloat) -> CGFloat {
        let most = min(1.5, max(1, width / 320))
        return (min(most, max(1, body / 17)) * 100).rounded(.down) / 100
    }

    /// Before the web view is made. WebKit on an iPad shows pages as a Mac does, and ignores `text-size-adjust` then.
    static func prepare(_ configuration: WKWebViewConfiguration) {
        configuration.defaultWebpagePreferences.preferredContentMode = .mobile
    }

    /// Once per document, before the page draws. A tapped control keeps no focus ring: WebKit shows one whenever the
    /// page moves the focus itself, as after a closed menu. The first key press brings the rings back.
    static let rules = """
        (() => {
            const sheet = new CSSStyleSheet();
            sheet.replaceSync(`
                html { -webkit-text-size-adjust: var(--hz-app-text, 100%); }
                :not(:has(> aside)) > .workspace-area .workspace-topbar { padding-left: max(0.5rem, var(--hz-app-controls-width, 0px)); }
                aside:has(+ .workspace-area), .mobile-navigation { padding-top: var(--hz-app-controls-height, 0px); }
                html[data-hz-touch] :focus-visible:not(input, textarea, select, [contenteditable]) { outline: none; }
            `);
            document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
            const touch = on => document.documentElement?.toggleAttribute("data-hz-touch", on);
            addEventListener("pointerdown", event => { if (event.pointerType === "touch") touch(true); }, true);
            addEventListener("keydown", event => { if (event.key === "Tab" || event.key.startsWith("Arrow")) touch(false); }, true);
        })();
        """

    /// Tells the document in `view`: for each new one, and on each change.
    @MainActor func apply(to view: WKWebView) {
        view.evaluateJavaScript("""
            (() => {
                const style = document.documentElement?.style;
                style?.setProperty("--hz-app-text", "\(Int((textScale * 100).rounded()))%");
                style?.setProperty("--hz-app-controls-width", "\(Int(windowControls.width))px");
                style?.setProperty("--hz-app-controls-height", "\(Int(windowControls.height))px");
            })();
            """, in: nil, in: .defaultClient)
    }
}
