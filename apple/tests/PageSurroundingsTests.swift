import AppKit
import WebKit

/// Runs the rules the app gives the workspace page in a real web view: room for an iPad's window buttons, the chosen
/// text size, and no focus ring after a touch.
@main struct PageSurroundingsTests {
    static let page = """
        <style>.workspace-topbar { padding: 0 8px } .ringed:not([data-focus-ring="parent"]) { outline: 2px solid red }
        dialog, aside { padding: 0 }</style>
        <div>ASIDE<div class="workspace-area"><header class="workspace-topbar"><button id="menu" class="ringed">Menu</button></header>
        <input id="field" class="ringed"></div></div>
        """

    @MainActor static func load(_ view: WKWebView, _ html: String) async throws {
        view.loadHTMLString(html, baseURL: nil)
        repeat { try await Task.sleep(for: .milliseconds(20)) } while view.isLoading
    }

    @MainActor static func ask(_ view: WKWebView, _ body: String) async throws -> String {
        try await view.callAsyncJavaScript(body, arguments: [:], in: nil, contentWorld: .page) as? String ?? "nothing"
    }

    @MainActor static func main() async throws {
        precondition(PageSurroundings.windowControls(corner: CGSize(width: 20, height: 20), below: 0) == .zero, "only round")
        precondition(PageSurroundings.windowControls(corner: CGSize(width: 77.4, height: 73.2), below: 32) == CGSize(width: 78, height: 42))
        precondition(PageSurroundings.textScale(body: 17, width: 402) == 1 && PageSurroundings.textScale(body: 14, width: 402) == 1)
        precondition(PageSurroundings.textScale(body: 19, width: 402) == 1.11 && PageSurroundings.textScale(body: 23, width: 1024) == 1.35)
        precondition(PageSurroundings.textScale(body: 53, width: 402) == 1.25, "a phone's page stays 320 points wide")
        precondition(PageSurroundings.textScale(body: 53, width: 1024) == 1.5 && PageSurroundings.textScale(body: 53, width: 0) == 1)
        precondition(PageSurroundings.textScale(body: 53, width: 390) == 1.21 && PageSurroundings.textScale(body: 53, width: 440) == 1.37)

        let configuration = WKWebViewConfiguration()
        // Nothing has the focus in a view without a window in front: a class stands for `:focus-visible` here.
        precondition(PageSurroundings.rules.contains(":focus-visible"))
        configuration.userContentController.addUserScript(WKUserScript(
            source: PageSurroundings.rules.replacingOccurrences(of: ":focus-visible", with: ".ringed"), injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
        let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 400, height: 600), configuration: configuration)
        let left = "return getComputedStyle(document.querySelector('.workspace-topbar')).paddingLeft"
        func tell(_ surroundings: PageSurroundings) async throws {
            surroundings.apply(to: view)
            _ = try await ask(view, "await new Promise(done => setTimeout(done, 50)); return ''")
        }

        try await load(view, page.replacingOccurrences(of: "ASIDE", with: ""))
        var got = try await ask(view, left)
        precondition(got == "8px", "without window buttons nothing moves: \(got)")
        try await tell(PageSurroundings(windowControls: CGSize(width: 78, height: 42)))
        got = try await ask(view, left)
        precondition(got == "78px", "the menu button stands beside the window buttons: \(got)")
        try await tell(PageSurroundings(textScale: 1.25))
        // Only WebKit on a phone knows the property that uses it.
        got = try await ask(view, "return getComputedStyle(document.documentElement).getPropertyValue('--hz-app-text')")
        precondition(got == "125%" && PageSurroundings.rules.contains("-webkit-text-size-adjust: var(--hz-app-text"), "the page's text grows with the phone's: \(got)")
        try await tell(PageSurroundings())
        got = try await ask(view, left)
        precondition(got == "8px", "full screen again: \(got)")

        // Beside a sidebar the buttons lie over the sidebar: its rows go below them, the top bar stays.
        try await load(view, page.replacingOccurrences(of: "ASIDE", with: "<aside>Home</aside>"))
        try await tell(PageSurroundings(windowControls: CGSize(width: 78, height: 42)))
        got = try await ask(view, left + " + ' ' + getComputedStyle(document.querySelector('aside')).paddingTop")
        precondition(got == "8px 42px", got)

        func outline(_ id: String) async throws -> String {
            try await ask(view, "return getComputedStyle(document.getElementById('\(id)')).outlineStyle")
        }
        got = try await outline("menu")
        precondition(got == "solid", "with a keyboard the ring shows: \(got)")
        _ = try await ask(view, "dispatchEvent(new PointerEvent('pointerdown', { pointerType: 'touch' })); return ''")
        got = try await outline("menu")
        precondition(got == "none", "a ring stays after a touch: \(got)")
        got = try await outline("field")
        precondition(got == "solid", "a field shows where the text goes: \(got)")
        _ = try await ask(view, "dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab' })); return ''")
        got = try await outline("menu")
        precondition(got == "solid", "a keyboard brings the ring back: \(got)")
        print("PASS: the page knows its surroundings")
    }
}
