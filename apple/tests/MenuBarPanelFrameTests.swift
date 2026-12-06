import AppKit
import SwiftUI

/// The menu bar window must have one size for every size proposal, and the three layouts must follow the screen and
/// the plugin sections (bead p356a, design v3). Offscreen only: hosting controllers are measured, never shown.
@MainActor
func sizes<V: View>(_ view: V) -> (zero: CGSize, large: CGSize, fitting: CGSize) {
    let host = NSHostingController(rootView: view)
    return (host.sizeThatFits(in: .zero), host.sizeThatFits(in: NSSize(width: 10_000, height: 10_000)), host.view.fittingSize)
}

@main
struct MenuBarPanelFrameTests {
    @MainActor
    static func main() {
        NSApplication.shared.setActivationPolicy(.prohibited)
        // The premise: a flexible view lets a zero proposal collapse the panel.
        let flexible = sizes(ScrollView { Text("Row") }.frame(maxHeight: 900))
        precondition(flexible.zero.height == 0, "The unfixed panel no longer collapses: the test would prove nothing")

        let fixed = sizes(ScrollView { Text("Row") }.menuBarPanelFrame(width: 1000, height: 700))
        precondition(fixed.zero == fixed.large && fixed.zero == fixed.fitting, "Size depends on the proposal: \(fixed)")
        precondition(fixed.zero == CGSize(width: 1000, height: 700), "Unexpected size \(fixed.zero)")

        // Layouts.
        typealias F = MenuBarPanelFrame
        for width in [1040, 1440, 3000] as [CGFloat] {
            precondition(F.layout(screenWidth: width, pluginSections: 1) == .three, "three at \(width)")
            precondition(F.layout(screenWidth: width, pluginSections: 0) == .two, "two without plugin sections at \(width)")
        }
        for width in [1039, 900, 800] as [CGFloat] {
            precondition(F.layout(screenWidth: width, pluginSections: 2) == .two, "two at \(width)")
        }
        for width in [799, 600] as [CGFloat] {
            precondition(F.layout(screenWidth: width, pluginSections: 2) == .one, "one at \(width)")
            precondition(F.layout(screenWidth: width, pluginSections: 0) == .one, "one at \(width) without sections")
        }
        precondition([MenuBarLayout.three, .two, .one].map(F.width(for:)) == [1000, 760, 440], "widths")
        precondition([MenuBarLayout.three, .two, .one].map(F.pageWidth(for:)) == [650, 410, 400], "page widths")

        // Heights: 600 for short content, min(screen - 24, 900) for long content.
        precondition(F.height(content: 300, screen: 1200) == 600, "short content")
        precondition(F.height(content: 2000, screen: 700) == 676, "long content on 700")
        precondition(F.height(content: 2000, screen: 900) == 876, "long content on 900")
        precondition(F.height(content: 2000, screen: 1400) == 900, "long content on 1400")
        precondition(F.height(content: 750, screen: 1400) == 750, "content between the bounds")
        precondition(F.maxHeight(screen: 1400) == 900 && F.maxHeight(screen: 700) == 676, "max height")
        print("PASS menu bar panel frame")
    }
}
