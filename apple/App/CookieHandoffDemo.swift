#if os(iOS) && DEBUG
import CryptoKit
import SwiftUI
import WebKit

/// Debug builds only (bead qb6uo): `-HeinzelFeatureCookieHandoff YES -HeinzelDemoCookieHandoff <sealed>
/// -HeinzelDemoCookieDevice <id> -HeinzelDemoCookieAt <at>` pins the fixture Mac key, opens a batch signed by it and
/// sealed for the fixture device key (`apple/tests/fixtures/cookie-handoff-sealed.json`), writes it into the Browser
/// panel's one store (`IntegratedBrowser.guestStore()`), reads it back, delivers the same batch again (refused) and
/// shows a page of the fixture site from that store. `-HeinzelDemoCookieStep pin` shows the code sheet instead;
/// `-HeinzelDemoCookieStep reload` writes nothing and only shows the page, to check a write survived a restart.
/// No network: the page is local HTML under the fixture site's origin. Release builds have none of this, and the
/// archive check (`apple/scripts/widget_configuration.py`) fails if its markers are ever in one.
struct CookieHandoffDemo: ViewModifier {
    static let site = "cookie-fixture.example"
    static let phoneLabel = "heinzel-cookie-fixture-v1"
    static let macLabel = "heinzel-cookie-fixture-mac-v1"
    @State private var outcome: String?
    @State private var pin: String?

    func body(content: Content) -> some View {
        content
            .task { @MainActor in
                if UserDefaults.standard.string(forKey: "HeinzelDemoCookieStep") == "pin" {
                    pin = Self.code()
                } else {
                    outcome = await Self.run()
                }
            }
            .fullScreenCover(isPresented: .constant(pin != nil)) {
                CookiePinSheet(code: pin ?? "", peer: "Fixture Mac", confirm: { pin = nil }, cancel: { pin = nil })
            }
            .fullScreenCover(isPresented: .constant(outcome != nil)) {
                VStack(alignment: .leading, spacing: 12) {
                    Text("Cookie hand-off (Debug)").font(.headline)
                    Text(outcome ?? "").font(.footnote).accessibilityIdentifier("cookie-handoff-outcome")
                    FixturePage().frame(maxWidth: .infinity, maxHeight: .infinity).border(.secondary)
                }
                .padding()
            }
    }

    static func keys() -> (phone: Curve25519.KeyAgreement.PrivateKey, mac: Curve25519.Signing.PrivateKey)? {
        func seed(_ label: String) -> Data { Data(SHA256.hash(data: Data(label.utf8))) }
        guard let phone = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: seed(phoneLabel)),
              let mac = try? Curve25519.Signing.PrivateKey(rawRepresentation: seed(macLabel)) else { return nil }
        return (phone, mac)
    }

    static func code(_ defaults: UserDefaults = .standard) -> String? {
        guard let keys = keys(), let device = defaults.string(forKey: "HeinzelDemoCookieDevice") else { return nil }
        return CookiePinning.code(mac: keys.mac.publicKey, phone: keys.phone.publicKey, device: device)
    }

    @MainActor
    static func run(_ defaults: UserDefaults = .standard) async -> String? {
        guard defaults.string(forKey: "HeinzelDemoCookieStep") != "reload" else {
            let stored = await IntegratedBrowser.guestStore().httpCookieStore.allCookies()
                .filter { CookieHandoff.belongs($0.domain, to: site) }.count
            return "Reload: nothing written; \(stored) cookies of \(site) in the Browser store."
        }
        guard let sealed = defaults.string(forKey: "HeinzelDemoCookieHandoff"),
              let device = defaults.string(forKey: "HeinzelDemoCookieDevice"), let keys = keys() else { return nil }
        let pins = CookieMemoryPins()
        let ledger = CookieMemoryLedger()
        do {
            try CookiePinning.pinMac(key: keys.mac.publicKey, name: "Fixture Mac", in: pins)
            // The fixture was sealed at a fixed time; the demo checks age against that time, not the clock.
            let now = Date(timeIntervalSince1970: defaults.double(forKey: "HeinzelDemoCookieAt") + 60)
            let batch = try CookieHandoff.receive(
                sealed, key: keys.phone, device: device, senders: pins, ledger: ledger, now: now
            )
            guard CookieHandoff.answer(batch, allow: true, ledger: ledger) else { return nil }
            let written = await CookieHandoff.write(
                batch, into: IntegratedBrowser.guestStore(), policy: .current(defaults), now: Date()
            )
            let again: String
            do {
                _ = try CookieHandoff.receive(sealed, key: keys.phone, device: device, senders: pins, ledger: ledger,
                                              now: now)
                again = "opened (wrong)"
            } catch { again = "refused (\(error))" }
            return "Code \(CookiePinSheet.grouped(code(defaults) ?? "")) pinned \(batch.senderName). "
                + "Batch \(batch.seq) for \(batch.site): \(written.count) of \(batch.cookies.count) read back from "
                + "the Browser store. Same batch again: \(again)."
        } catch {
            return "Refused: \(error)"
        }
    }

    /// A page of the fixture site in the Browser panel's store: it names the cookies script can see.
    struct FixturePage: UIViewRepresentable {
        func makeUIView(context: Context) -> WKWebView {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = IntegratedBrowser.guestStore()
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
