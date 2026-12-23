import SwiftUI

extension View {
    /// For a sheet in which nothing is typed. On an iPad that was turned to landscape after the app started, SwiftUI opens
    /// every sheet with room for the keyboard that was there last, also long after it is gone, and never takes it back:
    /// up to 356 points, more than a small sheet has. Its footer then stands over its list. UIKit knows better, but
    /// `ignoresSafeArea(.keyboard)` only moves the content up instead; the sheet's own controller can leave the keyboard
    /// out altogether. In a `NavigationStack` this goes inside: the stack's own controller keeps the room too.
    /// `apple/tests/SheetKeyboard` shows it with SwiftUI alone and says when this can go.
    func makesNoRoomForKeyboard() -> some View {
        #if os(iOS)
        background(KeyboardRoomOff())
        #else
        self
        #endif
    }
}

#if os(iOS)
/// Finds the controller SwiftUI shows the sheet with. Should a later iOS use another one, the sheet is as SwiftUI makes it.
private struct KeyboardRoomOff: UIViewControllerRepresentable {
    final class Finder: UIViewController {
        override func didMove(toParent parent: UIViewController?) {
            super.didMove(toParent: parent)
            var above = parent
            while let controller = above {
                (controller as? UIHostingController<AnyView>)?.safeAreaRegions = .container
                above = controller.parent
            }
        }
    }

    func makeUIViewController(context: Context) -> Finder {
        let finder = Finder()
        finder.view.isUserInteractionEnabled = false
        return finder
    }

    func updateUIViewController(_ finder: Finder, context: Context) { }
}
#endif
