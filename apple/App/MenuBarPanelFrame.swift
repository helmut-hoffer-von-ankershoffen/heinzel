#if os(macOS)
import SwiftUI

/// The menu bar panel's size: 380 pt wide, as tall as its content up to 640 pt, then it scrolls.
///
/// A `.window` menu bar extra sizes its panel from the root view's size range. A bare `ScrollView` accepts any height
/// down to zero, so the panel opened as an empty rounded bar under the icon. Fixing the height to the content's
/// (capped) height gives the panel one size for every proposal.
struct MenuBarPanelFrame: ViewModifier {
    static let width: CGFloat = 380
    static let maxHeight: CGFloat = 640

    func body(content: Content) -> some View {
        content
            .frame(width: Self.width)
            .frame(maxHeight: Self.maxHeight)
            .fixedSize(horizontal: false, vertical: true)
    }
}

extension View {
    /// Scrollable menu bar panel content at its own height (see `MenuBarPanelFrame`).
    func menuBarPanelFrame() -> some View { modifier(MenuBarPanelFrame()) }
}
#endif
