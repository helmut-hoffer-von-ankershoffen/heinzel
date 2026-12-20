#if os(iOS) && DEBUG
import CryptoKit
import SwiftUI
import WebKit

/// Debug builds only (bead qb6uo, first slice): `-HeinzelDemoCookieHandoff <sealed> -HeinzelDemoCookieDevice <id>`
/// opens a batch sealed for the fixture device key (SHA-256 of "heinzel-cookie-fixture-v1", the same fictional key as
/// `apple/tests/fixtures/cookie-handoff-sealed.json`), writes it into the Browser panel's store
/// (`IntegratedBrowser.guestStore()`) and shows a page of the fixture site that reads its cookies from that store.
/// No network: the page is local HTML under the fixture site's origin. Release builds have none of this.
struct CookieHandoffDemo: ViewModifier {
    static let site = "cookie-fixture.example"
    @State private var outcome: String?
    /// One store object for the write and the page, as one Browser panel holds it.
    @MainActor static let store = IntegratedBrowser.guestStore()

    func body(content: Content) -> some View {
        content
            .task { @MainActor in outcome = await Self.run() }
            .fullScreenCover(isPresented: .constant(outcome != nil)) {
                VStack(alignment: .leading, spacing: 12) {
                    Text("Cookie hand-off (Debug)").font(.headline)
                    Text(outcome ?? "").font(.footnote).accessibilityIdentifier("cookie-handoff-outcome")
                    FixturePage().frame(maxWidth: .infinity, maxHeight: .infinity).border(.secondary)
                }
                .padding()
            }
    }

    @MainActor
    static func run(_ defaults: UserDefaults = .standard) async -> String? {
        guard let sealed = defaults.string(forKey: "HeinzelDemoCookieHandoff"),
              let device = defaults.string(forKey: "HeinzelDemoCookieDevice") else { return nil }
        let seed = Data(SHA256.hash(data: Data("heinzel-cookie-fixture-v1".utf8)))
        guard let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: seed) else { return nil }
        do {
            // The fixture was sealed at a fixed time; the demo checks age against that time, not the clock.
            let at = defaults.double(forKey: "HeinzelDemoCookieAt")
            let batch = try CookieHandoff.open(
                sealed, key: key, device: device, chosen: [site], now: Date(timeIntervalSince1970: at + 60)
            )
            let written = await CookieHandoff.write(batch, into: store.httpCookieStore)
            let stored = await IntegratedBrowser.guestStore().httpCookieStore.allCookies()
                .filter { CookieHandoff.belongs($0.domain, to: site) }.count
            return "Opened a batch for \(batch.site): \(written) written, \(stored) in the Browser store."
        } catch {
            return "Refused: \(error)"
        }
    }

    /// A page of the fixture site in the Browser panel's store: it names the cookies script can see.
    struct FixturePage: UIViewRepresentable {
        func makeUIView(context: Context) -> WKWebView {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = CookieHandoffDemo.store
            let view = WKWebView(frame: .zero, configuration: configuration)
            view.accessibilityIdentifier = "cookie-fixture-page"
            let html = """
            <!doctype html><meta name="viewport" content="width=device-width">
            <body style="font: 20px -apple-system; padding: 12px">
            <h2 id="state">Checking…</h2><p id="names"></p>
            <script>
            const names = document.cookie.split("; ").filter(Boolean).map(c => c.split("=")[0]);
            document.getElementById("state").textContent =
              names.includes("hz_test") ? "Signed in (hz_test from the Mac)" : "Not signed in";
            document.getElementById("names").textContent = "Script sees: " + (names.join(", ") || "none")
              + ". hz_session is HttpOnly: " + (names.includes("hz_session") ? "visible (wrong)" : "hidden");
            </script>
            """
            view.loadHTMLString(html, baseURL: URL(string: "https://\(CookieHandoffDemo.site)/"))
            return view
        }

        func updateUIView(_ view: WKWebView, context: Context) {}
    }
}
#endif
