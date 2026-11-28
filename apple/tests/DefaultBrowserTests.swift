import AppKit
import Foundation

@main
struct DefaultBrowserTests {
    @MainActor
    static func main() {
        precondition(DefaultBrowser.displayName("Safari.app") == "Safari")
        precondition(DefaultBrowser.displayName(" Firefox\u{7} ") == "Firefox")
        precondition(DefaultBrowser.displayName(" \u{1} ") == nil, "a name of nothing names no browser")

        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        precondition(DefaultBrowser.entry(name: "Arc", png: png)?["icon"]?.hasPrefix("data:image/png;base64,") == true)
        precondition(DefaultBrowser.entry(name: "Arc", png: Data("GIF89a".utf8))?["icon"] == nil, "only a PNG is an icon")
        precondition(DefaultBrowser.entry(name: "Arc", png: png + Data(count: 7000))?["icon"] == nil, "a large icon is dropped")
        precondition(DefaultBrowser.entry(name: "", png: png) == nil)

        let icon = DefaultBrowser.smallIcon(NSWorkspace.shared.icon(for: .applicationBundle))
        precondition(icon.map { NSBitmapImageRep(data: $0)?.pixelsWide } == 32, "the icon is drawn at 32 pixels")

        // This Mac's own answer: every Mac has a default browser, and the answer is kept for a minute.
        let now = Date()
        let found = DefaultBrowser.current(now: now)
        precondition(found?["name"]?.isEmpty == false, "macOS names the default browser")
        precondition(found?["icon"]?.hasPrefix("data:image/png;base64,") == true, "with its icon")
        precondition(DefaultBrowser.current(now: now.addingTimeInterval(30)) == found)
        print("DefaultBrowserTests passed")
    }
}
