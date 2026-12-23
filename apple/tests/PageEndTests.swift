import UIKit

/// What a turned iPhone does to the workspace page, without the iPhone: something moves the page past its end. The turn
/// itself needs a simulator (`SheetKeyboard`).
@main struct PageEndTests {
    static let phone = CGSize(width: 402, height: 420)

    @MainActor static func page(height: CGFloat) -> UIScrollView {
        let scroll = UIScrollView(frame: CGRect(origin: .zero, size: phone))
        scroll.contentInsetAdjustmentBehavior = .never
        scroll.contentSize = CGSize(width: phone.width, height: height)
        return scroll
    }

    /// Where the page stands after it was moved to `place`.
    @MainActor static func moved(_ scroll: UIScrollView, to place: CGFloat) -> CGFloat {
        scroll.setContentOffset(CGPoint(x: 0, y: place), animated: false)
        return scroll.contentOffset.y
    }

    @MainActor static func main() {
        precondition(moved(page(height: 420), to: 312) == 312, "UIKit itself holds the page now: remove PageEnd")

        let full = page(height: 420), long = page(height: 1000), low = page(height: 114)
        let holds = [full, long, low].map(PageEnd.hold)
        defer { holds.forEach { $0.invalidate() } }
        precondition(moved(full, to: 312) == 0, "a page that fills its view left it by \(full.contentOffset.y) points")
        precondition(moved(low, to: 49) == 0, "a page shorter than its view stands at \(low.contentOffset.y)")
        precondition(moved(long, to: 312) == 312, "a long page was not left where it was moved: \(long.contentOffset.y)")
        precondition(moved(long, to: 900) == 580, "a long page does not stand at its end: \(long.contentOffset.y)")
        long.contentInset = UIEdgeInsets(top: 20, left: 0, bottom: 30, right: 0)
        precondition([-50, 0, 600, 900].map { moved(long, to: $0) } == [-20, 0, 600, 610], "the room of the bars belongs to the page")
        print("PASS: the page does not stand past its end")
    }
}
