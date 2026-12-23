#if canImport(UIKit)
import UIKit

/// Keeps the workspace page from standing past its own end when nobody pulls it there.
///
/// Turning an iPhone upright while typing, WebKit looks for the field where it was before the turn and moves the page up
/// after it, by hundreds of points and past the page's end; it stayed there until the keyboard closed. A finger may
/// still pull the page over its edge: that springs back by itself.
/// `apple/tests/SheetKeyboard` shows the fault without Heinzel and says when this can go.
@MainActor enum PageEnd {
    /// The nearest place to `offset` at which the page fills the view, or its start when the page is the smaller one.
    static func within(_ offset: CGPoint, content: CGSize, view: CGSize, insets: UIEdgeInsets) -> CGPoint {
        func nearest(_ place: CGFloat, start: CGFloat, end: CGFloat) -> CGFloat { min(max(place, start), max(start, end)) }
        return CGPoint(x: nearest(offset.x, start: -insets.left, end: content.width + insets.right - view.width),
                       y: nearest(offset.y, start: -insets.top, end: content.height + insets.bottom - view.height))
    }

    /// As long as the answer is kept.
    static func hold(_ scroll: UIScrollView) -> NSKeyValueObservation {
        scroll.observe(\.contentOffset) { scroll, _ in
            MainActor.assumeIsolated {
                guard !scroll.isTracking, !scroll.isDecelerating, !scroll.isZooming, !scroll.isZoomBouncing else { return }
                let place = within(scroll.contentOffset, content: scroll.contentSize, view: scroll.bounds.size,
                                   insets: scroll.adjustedContentInset)
                // Half a point and less is the rounding of a page that fills its view exactly.
                if abs(place.x - scroll.contentOffset.x) > 0.5 || abs(place.y - scroll.contentOffset.y) > 0.5 {
                    scroll.setContentOffset(place, animated: false)
                }
            }
        }
    }
}
#endif
