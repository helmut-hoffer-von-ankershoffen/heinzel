import SwiftUI

extension View {
    /// For a sheet in which nothing is typed. On an iPad that was turned to landscape after the app started, SwiftUI opens
    /// every sheet with room for the keyboard that was there last, also long after it is gone, and never takes it back:
    /// up to 356 points, more than a small sheet has. Its footer then stands over its list. UIKit knows better, but
    /// `ignoresSafeArea(.keyboard)` only moves the content up instead; the sheet's own controller can leave the keyboard
    /// out altogether. In a `NavigationStack` this goes inside: the stack's own controller keeps the room too.
    /// `apple/tests/SheetKeyboard` shows it with SwiftUI alone and says when this can go.
    ///
    /// `whileTyping`: for a sheet with a text field. It makes room as long as a keyboard really shows, and only then.
    func makesNoRoomForKeyboard(exceptWhileTyping whileTyping: Bool = false) -> some View {
        #if os(iOS)
        background(KeyboardRoomOff(whileTyping: whileTyping))
        #else
        self
        #endif
    }
}

#if os(iOS)
/// Finds the controller SwiftUI shows the sheet with. Should a later iOS use another one, the sheet is as SwiftUI makes it.
private struct KeyboardRoomOff: UIViewControllerRepresentable {
    let whileTyping: Bool

    final class Finder: UIViewController {
        private let whileTyping: Bool
        private var shows = false

        init(whileTyping: Bool) {
            self.whileTyping = whileTyping
            super.init(nibName: nil, bundle: nil)
            guard whileTyping else { return }
            let center = NotificationCenter.default
            center.addObserver(self, selector: #selector(comes), name: UIResponder.keyboardWillShowNotification, object: nil)
            center.addObserver(self, selector: #selector(goes), name: UIResponder.keyboardWillHideNotification, object: nil)
        }

        @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

        @objc private func comes() { change(true) }
        @objc private func goes() { change(false) }

        private func change(_ shows: Bool) {
            self.shows = shows
            apply()
        }

        override func didMove(toParent parent: UIViewController?) {
            super.didMove(toParent: parent)
            apply()
        }

        private func apply() {
            var above = parent
            while let controller = above {
                (controller as? UIHostingController<AnyView>)?.safeAreaRegions = shows ? .all : .container
                above = controller.parent
            }
        }
    }

    func makeUIViewController(context: Context) -> Finder {
        let finder = Finder(whileTyping: whileTyping)
        finder.view.isUserInteractionEnabled = false
        return finder
    }

    func updateUIViewController(_ finder: Finder, context: Context) { }
}
#endif
