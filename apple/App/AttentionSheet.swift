#if canImport(UIKit)
import SwiftUI

/// How the countdown's sheets stand on the phone. They come over whatever is open, also over the start screen, which is
/// always light: on glass their words were unreadable in dark mode. At the largest text sizes they take the whole
/// height at once, so that the buttons come with the words they are about.
struct AttentionSheetStyle: ViewModifier {
    @Environment(\.dynamicTypeSize) private var size

    func body(content: Content) -> some View {
        content
            .presentationDetents(size.isAccessibilitySize ? [.large] : [.medium, .large])
            .presentationDragIndicator(.visible)
            .presentationBackground(Color(uiColor: .systemBackground))
    }
}

/// A sheet whose words scroll: none is ever cut, least of all a message that is about to be sent.
struct AttentionSheet<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ScrollView {
            content
                .padding(20)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollBounceBehavior(.basedOnSize)
        .modifier(AttentionSheetStyle())
    }
}

/// Buttons beside each other, or below each other where their words need the width.
struct AttentionButtons<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { content }
            VStack(alignment: .leading, spacing: 8) { content }
        }
    }
}

/// Words alone as a button, with a finger's height around them.
struct QuietButton: View {
    static let beside: CGFloat = 8
    let title: String
    let action: () -> Void

    init(_ title: String, action: @escaping () -> Void) {
        (self.title, self.action) = (title, action)
    }

    var body: some View {
        Button(role: .cancel, action: action) {
            Text(title).padding(.horizontal, Self.beside).frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
        }
    }
}

/// Minutes to choose from: a row, or a menu at the largest text sizes, where the row would keep its small words.
struct MinutesPicker: ViewModifier {
    @Environment(\.dynamicTypeSize) private var size

    func body(content: Content) -> some View {
        if size.isAccessibilitySize { content.pickerStyle(.menu) } else { content.pickerStyle(.segmented) }
    }
}
#endif
