import SwiftUI
import WebKit

/// A page with a text field, sheets in which nothing is typed, and one with a field too. `PLAIN` leaves Heinzel's `makesNoRoomForKeyboard` out:
/// then this is SwiftUI alone. `CHAT` shows a web page with its field at the lower edge instead, as Heinzel's chat has it,
/// held by `PageEnd`; with `PLAIN` this is WebKit alone.
@main struct SheetKeyboardApp: App {
    private let environment = ProcessInfo.processInfo.environment
    var body: some Scene {
        WindowGroup {
            if environment["CHAT"] != nil { WebChat(plain: environment["PLAIN"] != nil) } else { Page() }
        }
    }
}

private struct Page: View {
    private enum Kind: String, CaseIterable, Identifiable {
        case small, medium, large, navigation, typed
        var id: Self { self }
        var detents: Set<PresentationDetent> {
            switch self {
            case .small: [.height(300), .large]
            case .medium: [.medium]
            case .large, .navigation, .typed: [.large]
            }
        }
    }

    @State private var sheet: Kind?
    @State private var text = ""
    private let environment = ProcessInfo.processInfo.environment

    var body: some View {
        VStack {
            HStack { ForEach(Kind.allCases) { kind in Button("Open \(kind.rawValue)") { sheet = kind } } }.padding()
            Button("Stop typing") {
                UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
            }
            if environment["WEB"] != nil {
                WebField()
            } else {
                Spacer()
                TextField("Message", text: $text).textFieldStyle(.roundedBorder).padding()
            }
        }
        .sheet(item: $sheet) { kind in
            let content = SheetContent(typed: kind == .typed)
                .modifier(Room(plain: environment["PLAIN"] != nil, whileTyping: kind == .typed))
            Group {
                if kind == .navigation { NavigationStack { content } } else { content }
            }
            .presentationDetents(kind.detents)
        }
    }
}

private struct Room: ViewModifier {
    let plain: Bool, whileTyping: Bool
    func body(content: Content) -> some View {
        if plain { content } else { content.makesNoRoomForKeyboard(exceptWhileTyping: whileTyping) }
    }
}

/// A list with a footer under it, and what the sheet keeps free below, as its text.
private struct SheetContent: View {
    let typed: Bool
    @State private var kept: CGFloat = 0
    @State private var search = ""
    @FocusState private var searching: Bool

    var body: some View {
        ScrollView {
            Text("List").font(.title).frame(maxWidth: .infinity).padding()
            if typed {
                TextField("Search", text: $search).textFieldStyle(.roundedBorder).focused($searching).padding(.horizontal)
                Button("Stop searching") { searching = false }
            }
        }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                Text("Footer").frame(maxWidth: .infinity).padding()
            }
            .background {
                GeometryReader { space in
                    Color.clear.onChange(of: space.safeAreaInsets.bottom, initial: true) { _, bottom in kept = bottom }
                }
            }
            .overlay(alignment: .topLeading) {
                Text("\(Int(kept))").font(.caption2).accessibilityIdentifier("kept")
            }
    }
}

/// As high as the room above the keyboard, so there is nothing to scroll.
private struct WebChat: UIViewRepresentable {
    let plain: Bool

    final class Holder { var end: NSKeyValueObservation? }
    func makeCoordinator() -> Holder { Holder() }

    func makeUIView(context: Context) -> WKWebView {
        let view = WKWebView()
        if !plain { context.coordinator.end = PageEnd.hold(view.scrollView) }
        view.loadHTMLString("""
            <!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
            <style>
                * { box-sizing: border-box } body { margin: 0; font: 17px system-ui }
                main { display: flex; flex-direction: column; height: var(--height, 100dvh) }
                p { flex: 1; min-height: 0; margin: 0 } textarea { height: 56px; margin: 12px; font: inherit }
                nav { height: 48px } [data-low] nav { display: none }
            </style>
            <main><nav>Top</nav><p>Messages</p><textarea aria-label="Message"></textarea><nav>End</nav></main>
            <script>
                const fit = () => {
                    document.documentElement.style.setProperty("--height", visualViewport.height + "px");
                    document.documentElement.toggleAttribute("data-low", visualViewport.height < 300);
                };
                fit();
                visualViewport.addEventListener("resize", fit);
            </script>
            """, baseURL: nil)
        return view
    }
    func updateUIView(_ view: WKWebView, context: Context) { }
}

private struct WebField: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView {
        let view = WKWebView()
        view.loadHTMLString("""
            <!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
            <body style="font:20px system-ui"><input aria-label="Message" style="font-size:20px;margin:20px">
            """, baseURL: nil)
        return view
    }
    func updateUIView(_ view: WKWebView, context: Context) { }
}
