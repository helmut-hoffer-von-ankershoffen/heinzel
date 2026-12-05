import AppKit
import SwiftUI

/// The menu bar panel must have one height for every size proposal: its content's, capped at 640 pt. A bare
/// ScrollView accepts a zero height, and the menu bar extra then opened an empty rounded bar (bead p356a).
/// Offscreen only: hosting controllers are measured, never shown.
struct Rows: View {
    let count: Int
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextEditor(text: .constant("")).frame(minHeight: 44, maxHeight: 140).fixedSize(horizontal: false, vertical: true)
            ForEach(0..<count, id: \.self) { Text("Row \($0)") }
            DisclosureGroup("Menu bar settings") { Text("Hidden") }
        }
        .padding(16)
    }
}

@MainActor
func heights<V: View>(_ view: V) -> (zero: CGFloat, large: CGFloat, fitting: CGFloat) {
    let host = NSHostingController(rootView: view)
    let zero = host.sizeThatFits(in: .zero)
    let large = host.sizeThatFits(in: NSSize(width: 10_000, height: 10_000))
    precondition(zero.width == MenuBarPanelFrame.width || zero.width == 0, "unexpected width \(zero.width)")
    return (zero.height, large.height, host.view.fittingSize.height)
}

@main
struct MenuBarPanelFrameTests {
    @MainActor
    static func main() {
        NSApplication.shared.setActivationPolicy(.prohibited)
        // The premise: the old frame lets a zero proposal collapse the panel.
        let old = heights(ScrollView { Rows(count: 3) }.frame(width: 380).frame(maxHeight: 640))
        precondition(old.zero == 0, "The unfixed panel no longer collapses: the test would prove nothing (\(old))")

        let short = heights(ScrollView { Rows(count: 3) }.menuBarPanelFrame())
        precondition(short.zero > 100, "Panel collapsed: \(short)")
        precondition(short.zero == short.large && short.zero == short.fitting, "Panel height depends on the proposal: \(short)")
        precondition(short.zero < MenuBarPanelFrame.maxHeight, "Short content filled the cap: \(short)")

        let tall = heights(ScrollView { Rows(count: 80) }.menuBarPanelFrame())
        precondition(tall.zero == MenuBarPanelFrame.maxHeight && tall.large == MenuBarPanelFrame.maxHeight,
                     "Tall content must scroll inside \(MenuBarPanelFrame.maxHeight) pt: \(tall)")
        print("MenuBarPanelFrameTests passed: short \(short.zero) pt, tall \(tall.zero) pt")
    }
}
