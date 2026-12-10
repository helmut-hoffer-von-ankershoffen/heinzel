#if os(macOS)
import SwiftUI

/// How many columns the large window has, from the screen it opens on and whether any plugin section is on.
enum MenuBarLayout: Equatable {
    /// Chat 290, meetings and calendar 360, plugins 270.
    case three
    /// Chat 290, then meetings and calendar with the plugin sections under them.
    case two
    /// One scroll view: meetings, chat, calendar, plugins, Heinzels.
    case one
}

/// The menu bar window's size: 1000, 760 or 440 pt wide, as tall as its content between 600 pt and the screen's
/// visible height minus 24 pt, never above 900 pt.
///
/// A `.window` menu bar extra sizes its panel from the root view's size range. A flexible view accepts any height
/// down to zero, so the panel once opened as an empty rounded bar under the icon. The window therefore gets one
/// fixed width and one fixed height for every proposal.
struct MenuBarPanelFrame: ViewModifier {
    static let minHeight: CGFloat = 600
    static let ceiling: CGFloat = 900
    /// The widths of the three layouts, and the narrowest screen each is for.
    static let threeWidth: CGFloat = 1000, twoWidth: CGFloat = 760, oneWidth: CGFloat = 440
    static let threeScreen: CGFloat = 1040, twoScreen: CGFloat = 800

    static func layout(screenWidth: CGFloat, pluginSections: Int) -> MenuBarLayout {
        if screenWidth >= threeScreen, pluginSections > 0 { return .three }
        return screenWidth >= twoScreen ? .two : .one
    }

    static func width(for layout: MenuBarLayout) -> CGFloat {
        switch layout {
        case .three: threeWidth
        case .two: twoWidth
        case .one: oneWidth
        }
    }

    /// The width the workspace's page gets, which it lays out in one or two columns of its own (from 600 px).
    static func pageWidth(for layout: MenuBarLayout) -> CGFloat {
        switch layout {
        case .three: 650
        case .two: 410
        case .one: 400
        }
    }

    static func maxHeight(screen: CGFloat) -> CGFloat { min(screen - 24, ceiling) }

    /// `content` is the header plus the taller of the chat column and the page.
    static func height(content: CGFloat, screen: CGFloat) -> CGFloat {
        min(max(content, minHeight), max(maxHeight(screen: screen), minHeight))
    }

    let width: CGFloat
    let height: CGFloat

    func body(content: Content) -> some View {
        content.frame(width: width, height: height)
    }
}

/// The Settings window's frame: 520 pt wide, as tall as its content but never above 760 pt, and always inside the
/// screen's visible frame (below the menu bar, above the Dock) with a 12 pt margin. The content scrolls when the
/// window is shorter than it. A saved position keeps its top left corner but is moved back inside the visible frame.
enum MenuBarSettingsFrame {
    static let width: CGFloat = 520
    static let ceiling: CGFloat = 760
    static let minHeight: CGFloat = 240
    static let margin: CGFloat = 12

    /// The window's height, title bar included, for `content` points of content under `titleBar` points of title bar.
    static func height(content: CGFloat, titleBar: CGFloat, visibleHeight: CGFloat) -> CGFloat {
        let room = max(visibleHeight - 2 * margin, 0)
        return min(content + titleBar, ceiling, room).rounded(.down).clamped(min(minHeight, room), .greatestFiniteMagnitude)
    }

    /// The window's frame in screen coordinates (origin bottom left, like `NSScreen.visibleFrame`).
    static func frame(content: CGFloat, titleBar: CGFloat, visible: CGRect, saved: CGRect?) -> CGRect {
        let height = height(content: content, titleBar: titleBar, visibleHeight: visible.height)
        let inner = visible.insetBy(dx: margin, dy: margin)
        let width = min(width, max(inner.width, 0))
        var x = saved?.minX ?? (visible.midX - width / 2)
        var top = saved?.maxY ?? (visible.midY + height / 2)
        x = x.clamped(inner.minX, max(inner.maxX - width, inner.minX))
        top = top.clamped(inner.minY + height, max(inner.maxY, inner.minY + height))
        return CGRect(x: x.rounded(), y: (top - height).rounded(), width: width, height: height)
    }
}

extension CGFloat {
    fileprivate func clamped(_ low: CGFloat, _ high: CGFloat) -> CGFloat { Swift.min(Swift.max(self, low), high) }
}

extension View {
    /// The window's content at its own size (see `MenuBarPanelFrame`).
    func menuBarPanelFrame(width: CGFloat, height: CGFloat) -> some View {
        modifier(MenuBarPanelFrame(width: width, height: height))
    }
}
#endif
