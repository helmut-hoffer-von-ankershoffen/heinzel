import SwiftUI
import UIKit
import WebKit

/// Lays the phone's own screens out at the largest text size and measures where things stand: nothing cut, nothing
/// covered, every button as high as a finger. Whole screens need a simulator (see README.md); Mac Catalyst, which CI
/// uses, measures single views only.
@main struct PhoneLookTests {
    /// An empty view behind a part of the screen: where it stands is where that part stands.
    struct Mark: UIViewRepresentable {
        let name: String
        func makeUIView(context: Context) -> UIView {
            let view = UIView()
            view.accessibilityIdentifier = name
            return view
        }
        func updateUIView(_ view: UIView, context: Context) { }
    }

    @MainActor static func place(_ name: String, in screen: UIViewController) -> CGRect {
        func find(_ view: UIView) -> UIView? {
            view.accessibilityIdentifier == name ? view : view.subviews.lazy.compactMap(find).first
        }
        return find(screen.view).map { $0.convert($0.bounds, to: screen.view) } ?? .zero
    }

    @MainActor static func laidOut(_ size: CGSize, _ view: some View) async -> UIViewController {
        let window = UIWindow(frame: CGRect(origin: .zero, size: size))
        let host = UIHostingController(rootView: view)
        window.rootViewController = host
        window.isHidden = false
        for _ in 0..<20 {
            window.layoutIfNeeded()
            try? await Task.sleep(for: .milliseconds(10))
        }
        window.isHidden = true
        return host
    }

    @MainActor static func fitting(_ view: some View, width: CGFloat = 340) -> CGSize {
        UIHostingController(rootView: view).sizeThatFits(in: CGSize(width: width, height: .infinity))
    }

    static let message = "I'm running 10 minutes late for the design review. Please start without me, I join as soon as the call before it is over."

    /// What is about to be sent is there in full, however large the text and however low the sheet.
    @MainActor static func theMessageIsNeverCut() async {
        let screen = await laidOut(CGSize(width: 390, height: 420), AttentionSheet {
            VStack(alignment: .leading, spacing: 16) {
                Text("Running late by").font(.headline)
                Text(message).background(Mark(name: "message"))
                AttentionButtons { QuietButton("Send") { }; QuietButton("Cancel") { } }
            }
        }.dynamicTypeSize(.accessibility5))
        let whole = fitting(Text(message).dynamicTypeSize(.accessibility5), width: 350).height
        let shown = place("message", in: screen).height
        precondition(whole > 420, "the text is not too long for the sheet, the test would prove nothing")
        precondition(shown >= whole - 1, "the message shows \(shown) of \(whole) points")
        print("PASS: a message about to be sent is never cut")
    }

    /// The list of workspaces is what the start screen is for: the logo and the checks never cover it.
    @MainActor static func theListKeepsItsPlace() async {
        for (name, size, type) in [("largest text", CGSize(width: 375, height: 667), DynamicTypeSize.accessibility5),
                                   ("usual text", CGSize(width: 375, height: 667), .large)] {
            let screen = await laidOut(size, WorkspaceStartLayout {
                WorkspaceBrandHeader(logo: Image(systemName: "house"), tagline: "Durable agents accelerating product teams,\nlike the little elves from Cologne.", compact: true)
            } heading: {
                WorkspaceDirectoryHeading { Text("+") }
            } rows: {
                Text("Studio").frame(minHeight: 44).background(Mark(name: "row"))
            } footer: {
                VStack { ForEach(["Internet", "Notifications", "System audio", "iCloud", "v1"], id: \.self) { Text($0) } }
                    .background(Mark(name: "footer"))
            }.dynamicTypeSize(type))
            let row = place("row", in: screen), footer = place("footer", in: screen)
            precondition(row.height >= 44 && footer.height > 0, "\(name): row \(row), footer \(footer)")
            precondition(row.maxY <= footer.minY + 1, "\(name): the checks at \(footer.minY) cover the row, which ends at \(row.maxY)")
            precondition(row.minY < size.height - 44, "\(name): the first row begins below the screen, at \(row.minY)")
            }
        print("PASS: the workspace list is there at the largest text size")
    }

    @MainActor static func buttonsAreAFingerHigh() {
        let quiet = fitting(QuietButton("OK") { })
        precondition(quiet.height >= 44 && quiet.width >= 44, "a quiet button is \(quiet)")
        func connecting(_ keeps: String?) -> some View {
            WorkspaceConnectSheet(flow: .init(address: "https://studio.example", name: "Studio"), keeps: keeps, choose: { _ in })
        }
        let without = fitting(VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) { ProgressView(); Text("Connecting to Studio…").font(.headline) }
            Text(WorkspaceConnectSheet.meanwhile(keeps: nil)).font(.subheadline).fixedSize(horizontal: false, vertical: true)
        }.padding(20)).height
        precondition(fitting(connecting(nil)).height >= without + 16 + 44 - 1, "Cancel is lower than a finger")
        precondition(!WorkspaceConnectSheet.meanwhile(keeps: nil).contains("stays open"), "nothing is open yet")
        precondition(WorkspaceConnectSheet.meanwhile(keeps: "Studio").contains("Studio stays open"))
        print("PASS: quiet buttons take a finger, and the sheet says only what is true")
    }

    @MainActor static func main() async {
        buttonsAreAFingerHigh()
        precondition(WorkspaceStartMetrics.flows(accessibilitySize: true, compactHeight: false))
        precondition(WorkspaceStartMetrics.flows(accessibilitySize: false, compactHeight: true))
        precondition(!WorkspaceStartMetrics.flows(accessibilitySize: false, compactHeight: false))
        #if targetEnvironment(simulator)
        await theMessageIsNeverCut()
        await theListKeepsItsPlace()
        #endif
    }
}
    /// The page's text follows the size chosen on the device, on an iPad too: WebKit there ignores it unless asked.
    @MainActor static func thePageFollowsTheTextSize() async {
        func width(_ scale: CGFloat) async -> Double {
            let configuration = WKWebViewConfiguration()
            PageSurroundings.prepare(configuration)
            configuration.userContentController.addUserScript(WKUserScript(
                source: PageSurroundings.rules, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
            let view = WKWebView(frame: CGRect(x: 0, y: 0, width: 834, height: 1194), configuration: configuration)
            view.loadHTMLString("<meta name=viewport content='width=device-width, initial-scale=1'><span style='font-size:15px'>Workspace</span>", baseURL: nil)
            repeat { try? await Task.sleep(for: .milliseconds(20)) } while view.isLoading
            PageSurroundings(textScale: scale).apply(to: view)
            let found = try? await view.callAsyncJavaScript(
                "return document.querySelector('span').getBoundingClientRect().width / (innerWidth / 834)",
                arguments: [:], in: nil, contentWorld: .defaultClient)
            return found as? Double ?? 0
        }
        let usual = await width(1), large = await width(1.5)
        precondition(usual > 0 && abs(large / usual - 1.5) < 0.05, "the page's text is \(usual) points wide, and \(large) at one and a half")
        print("PASS: the page follows the text size")
    }

        await thePageFollowsTheTextSize()
