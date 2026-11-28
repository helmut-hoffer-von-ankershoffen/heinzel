import Foundation
#if os(iOS)
import SwiftUI
import UIKit
#endif

/// The iOS start directory refreshes by pulling down anywhere on the page, even when its few rows fit.
/// Build for the iOS Simulator and run with `simctl spawn`: a refresh control that sits only on the rows
/// (which do not bounce while they fit) cannot be pulled and fails here.
@main
struct WorkspaceStartRefreshTests {
    @MainActor static func main() {
        #if os(iOS)
        let size = CGSize(width: 402, height: 874)
        for rows in [0, 2] {
            let layout = WorkspaceStartLayout {
                Text("Heinzelmännchen").frame(height: 120)
            } heading: {
                Text("Workspaces").frame(height: 44)
            } rows: {
                VStack(spacing: 0) {
                    ForEach(0..<rows, id: \.self) { index in Text("Workspace " + String(index)).frame(height: 50) }
                }
            } footer: {
                Text("v0.1.0").frame(width: 92, height: 44)
            }
            .refreshable {}
            let host = UIHostingController(rootView: layout)
            let window = UIWindow(frame: CGRect(origin: .zero, size: size))
            window.rootViewController = host
            window.makeKeyAndVisible()
            let deadline = Date().addingTimeInterval(5)
            var pullable: UIScrollView?
            while pullable == nil, Date() < deadline {
                window.layoutIfNeeded()
                RunLoop.main.run(until: Date().addingTimeInterval(0.05))
                pullable = scrollViews(in: window).first { scroll in
                    let frame = scroll.convert(scroll.bounds, to: window)
                    return scroll.refreshControl != nil && scroll.alwaysBounceVertical && frame.height >= size.height * 0.8
                }
            }
            guard pullable != nil else {
                let found = scrollViews(in: window).map { scroll in
                    "\(scroll.convert(scroll.bounds, to: window)) refresh=\(scroll.refreshControl != nil) bounce=\(scroll.alwaysBounceVertical)"
                }
                print("FAIL: \(rows) rows: no page-height pull-to-refresh scroll view: \(found)")
                exit(1)
            }
            window.isHidden = true
        }
        print("PASS: the start directory can be pulled to refresh while its rows fit")
        #else
        print("SKIP: requires the iOS Simulator")
        #endif
    }

    #if os(iOS)
    @MainActor static func scrollViews(in view: UIView) -> [UIScrollView] {
        ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap { scrollViews(in: $0) }
    }
    #endif
}
