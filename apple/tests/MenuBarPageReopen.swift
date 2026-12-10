#if os(macOS)
import AppKit
import SwiftUI
import WebKit

// Reopening the menu bar window keeps the page (owner report of 2026-12-08, reproduced on the Mini with 0.9.76: close
// the window, reopen it, the right column is blank). Each open makes a new holder; the kept web view must move into
// it, sit in the new window with a size, and draw. Offscreen windows only. Part of the menu bar
// panel harness (tests/integration/apple_menu_bar_panel_test.py).

@MainActor
private func spin(_ seconds: Double, until done: () -> Bool = { false }) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end, !done() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

@MainActor
private func host(_ page: MenuBarSectionsPage) -> NSWindow {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 300), styleMask: [.borderless],
                          backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.contentView = NSHostingView(rootView: MenuBarSectionsView(page: page).frame(width: 400, height: 300))
    window.orderBack(nil)
    return window
}

@MainActor
private func awaitValue<T>(_ seconds: Double, _ work: @escaping () async -> T) -> T? {
    var result: T?
    var finished = false
    Task { @MainActor in result = await work(); finished = true }
    spin(seconds) { finished }
    return result
}

/// Whether an image has more than one colour: a page that draws text is not one flat area.
private func draws(_ image: NSImage?) -> Bool {
    guard let image, let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff) else { return false }
    var seen = Set<UInt32>()
    for y in stride(from: 0, to: bitmap.pixelsHigh, by: 4) {
        for x in stride(from: 0, to: bitmap.pixelsWide, by: 4) {
            guard let colour = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
            seen.insert(UInt32(colour.redComponent * 255) << 16 | UInt32(colour.greenComponent * 255) << 8
                | UInt32(colour.blueComponent * 255))
            if seen.count > 1 { return true }
        }
    }
    return false
}

enum MenuBarPageReopen {
    @MainActor
    static func run() {
        let html = """
            <html><body style="margin:0;background:#fff"><main><section style="font:24px sans-serif;color:#000">
            Calendar</section><section>Weather</section></main><script>
            webkit.messageHandlers.heinzelMenuBar.postMessage({type: 'ready'});</script></body></html>
            """
        let address = URL(string: "data:text/html;charset=utf-8," + html.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!)!
        let page = MenuBarSectionsPage()
        let load = { page.load(scope: "s", mode: "light", meetings: "meetings", plugins: "clock:zones") { address } }

        // First open: the page loads, says ready, and a probe sees it draw.
        let first = host(page)
        load()
        spin(15) { page.phase == .ready && page.drawnHeight > 0 }
        precondition(page.phase == .ready && page.drawnHeight > 0, "first open: \(page.phase) drawn \(page.drawnHeight)")
        precondition(page.hostWindow === first, "first open: the web view is not in the window")

        // Close: the window's view goes away, the page and its web view are kept.
        first.contentView = nil
        first.close()
        spin(0.5)

        // Reopen: a new window and holder; the kept web view must move in, have a size and draw.
        let second = host(page)
        load()
        spin(15) { page.hostWindow === second && page.phase == .ready && page.drawnHeight > 0 }
        precondition(page.hostWindow === second, "reopen: the web view stayed out of the new window")
        precondition(page.phase == .ready, "reopen: \(page.phase) \(page.reason ?? "")")
        let probe = awaitValue(5) { await page.probeNow() } ?? nil
        precondition(probe?.drawsSomething == true, "reopen: the page measures \(String(describing: probe))")
        let image = awaitValue(5) { await page.snapshotNow() } ?? nil
        precondition(draws(image), "reopen: the web view draws one flat area")

        // A web view without a window is never kept: the next open loads again.
        precondition(!MenuBarPageHealth.keepsPage(sameKey: true, ready: true, hosted: false, drawnHeight: 500, age: 1))
        precondition(!MenuBarPageHealth.keepsPage(sameKey: true, ready: true, hosted: true, drawnHeight: 0, age: 1))
        precondition(MenuBarPageHealth.keepsPage(sameKey: true, ready: true, hosted: true, drawnHeight: 500, age: 1))
        precondition(!MenuBarPageHealth.keepsPage(sameKey: true, ready: true, hosted: true, drawnHeight: 500, age: 4000))
        second.close()
        print("PASS page reopen")
        failures()
    }

    private static func dataURL(_ html: String) -> URL {
        URL(string: "data:text/html;charset=utf-8," + html.addingPercentEncoding(withAllowedCharacters: .alphanumerics)!)!
    }

    /// Owner report of 2026-12-08 on 0.9.77: the column said only "did not draw", and Try again did not recover.
    /// Each failure is named with its kind, and Try again asks for the address afresh and draws again.
    @MainActor
    static func failures() {
        let settled = { (page: MenuBarSectionsPage) in page.phase == .unavailable || (page.phase == .ready && page.drawnHeight > 0) }
        // A script error after "ready" unmounts the page: no <main> is left. Named "not-started" after one reload.
        let unmounts = dataURL("""
            <html><body><main><section>Calendar</section></main><script>
            webkit.messageHandlers.heinzelMenuBar.postMessage({type: 'ready'});
            document.querySelector('main').remove();</script></body></html>
            """)
        // The page's root error boundary tells the host the error.
        let reports = dataURL("""
            <html><body><main><section>Heinzel could not be shown</section></main><script>
            webkit.messageHandlers.heinzelMenuBar.postMessage({type: 'ready'});
            webkit.messageHandlers.heinzelMenuBar.postMessage({type: 'failed', message: 'TypeError: null is not an object'});
            </script></body></html>
            """)
        let good = dataURL("""
            <html><body><main><section>Calendar</section></main><script>
            webkit.messageHandlers.heinzelMenuBar.postMessage({type: 'ready'});</script></body></html>
            """)
        for (bad, kind) in [(unmounts, "(not-started)"), (reports, "(script-error)")] {
            var asked = 0
            let page = MenuBarSectionsPage()
            let window = host(page)
            // The first two asks give the failing page (the load and its one reload); later asks, a working one,
            // as a restarted Heinzel's new address would.
            page.load(scope: "s", mode: "light", meetings: "meetings", plugins: "") {
                asked += 1
                return asked <= 2 ? bad : good
            }
            spin(20) { page.phase == .unavailable }
            precondition(page.phase == .unavailable && page.reason?.hasSuffix(kind) == true,
                         "\(kind): \(page.phase) \(page.reason ?? "")")
            precondition(asked == 2, "\(kind): loaded once and reloaded once, asked \(asked)")
            if kind == "(script-error)" {
                precondition(page.reason?.contains("TypeError: null is not an object") == true, page.reason ?? "")
            }
            // Try again asks for the address again and draws.
            page.retry()
            spin(15) { settled(page) && page.phase == .ready }
            precondition(asked == 3, "\(kind): Try again did not ask for the address again (\(asked))")
            precondition(page.phase == .ready && page.drawnHeight > 0, "\(kind): Try again did not recover: \(page.phase)")
            window.close()
        }

        // A load that never says ready is named "no-ready", never left loading.
        let silent = dataURL("<html><body><main><section>Old page</section></main></body></html>")
        let page = MenuBarSectionsPage()
        page.readySeconds = 1
        let window = host(page)
        page.load(scope: "s", mode: "light", meetings: "meetings", plugins: "") { silent }
        spin(15) { page.phase == .unavailable }
        precondition(page.phase == .unavailable && page.reason?.hasSuffix("(no-ready)") == true,
                     "no ready: \(page.phase) \(page.reason ?? "")")
        window.close()
        print("PASS page failures named")
    }
}
#endif
