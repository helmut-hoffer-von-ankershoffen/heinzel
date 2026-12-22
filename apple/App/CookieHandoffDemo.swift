#if os(iOS) && DEBUG
import CryptoKit
import SwiftUI
import WebKit

/// Debug builds only (bead qb6uo): `-HeinzelFeatureCookieHandoff YES -HeinzelDemoCookieHandoff <sealed>
/// -HeinzelDemoCookieDevice <id> -HeinzelDemoCookieAt <at>` pins the fixture Mac key, opens a batch signed by it and
/// sealed for the fixture device key (`apple/tests/fixtures/cookie-handoff-sealed.json`), writes it into the Browser
/// panel's one store (`IntegratedBrowser.guestStore()`), reads it back, delivers the same batch again (refused) and
/// shows a page of the fixture site from that store. `-HeinzelDemoCookieStep consent` then seals a second batch with
/// the fixture Mac key and shows its consent sheet, which now offers "always allow"; `-HeinzelDemoCookieStep reload`
/// writes nothing and only shows the page, to check a write survived a restart.
/// No network: the page is local HTML under the fixture site's origin. Release builds have none of this, and the
/// archive check (`apple/scripts/widget_configuration.py`) fails if its markers are ever in one.
struct CookieHandoffDemo: ViewModifier {
    static let site = "cookie-fixture.example"
    static let phoneLabel = "heinzel-cookie-fixture-v1"
    static let macLabel = "heinzel-cookie-fixture-mac-v1"
    @State private var outcome: String?
    @State private var second: CookieHandoff.Batch?

    func body(content: Content) -> some View {
        content
            .task { @MainActor in
                let run = await Self.run()
                outcome = run?.text
                if UserDefaults.standard.string(forKey: "HeinzelDemoCookieStep") == "consent" { second = run?.next }
            }
            .fullScreenCover(isPresented: .constant(outcome != nil)) {
                VStack(alignment: .leading, spacing: 12) {
                    Text("Cookie hand-off (Debug)").font(.headline)
                    Text(outcome ?? "").font(.footnote).accessibilityIdentifier("cookie-handoff-outcome")
                    if let second {
                        CookieConsentSheet(batch: second, offerAlways: true) { _ in self.second = nil }
                            .border(.secondary)
                    }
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

    @MainActor
    static func run(_ defaults: UserDefaults = .standard) async -> (text: String, next: CookieHandoff.Batch?)? {
        guard defaults.string(forKey: "HeinzelDemoCookieStep") != "reload" else {
            let stored = await IntegratedBrowser.guestStore().httpCookieStore.allCookies()
                .filter { CookieHandoff.belongs($0.domain, to: site) }.count
            return ("Reload: nothing written; \(stored) cookies of \(site) in the Browser store.", nil)
        }
        guard let sealed = defaults.string(forKey: "HeinzelDemoCookieHandoff"),
              let device = defaults.string(forKey: "HeinzelDemoCookieDevice"), let keys = keys() else { return nil }
        let pins = CookieMemoryPins()
        let ledger = CookieMemoryLedger()
        let grants = CookieDefaultsGrants(UserDefaults(suiteName: "cookie-handoff-demo")!)
        let workspace = "cookie-fixture-workspace"
        do {
            try CookiePinning.pinMac(workspace: workspace, key: keys.mac.publicKey, name: "Fixture Mac", in: pins,
                                     grants: grants, ledger: ledger)
            // The fixture was sealed at a fixed time; the demo checks age against that time, not the clock.
            let now = Date(timeIntervalSince1970: defaults.double(forKey: "HeinzelDemoCookieAt") + 60)
            let batch = try CookieHandoff.receive(
                sealed, key: keys.phone, device: device, workspace: workspace, senders: pins, ledger: ledger, now: now
            )
            guard CookieHandoff.consent(for: batch, ledger: ledger, grants: grants) == .ask(offerAlways: false),
                  CookieHandoff.answer(batch, .allow, ledger: ledger, grants: grants) else { return nil }
            let written = await CookieHandoff.write(
                batch, into: IntegratedBrowser.guestStore(), policy: .current(defaults), now: Date()
            )
            let again: String
            do {
                _ = try CookieHandoff.receive(sealed, key: keys.phone, device: device, workspace: workspace,
                                              senders: pins, ledger: ledger, now: now)
                again = "opened (wrong)"
            } catch { again = "refused (\(error))" }
            // The Mac's end with the fixture key: a second batch, sealed to the pinned phone key.
            let macPins = CookieMemoryPins()
            try CookiePinning.pinPhone(device: device, key: keys.phone.publicKey, name: "Fixture phone", in: macPins)
            let counter = CookieSeqCounter(UserDefaults(suiteName: "cookie-handoff-demo-seq")!)
            let sender = CookieHandoffSender(signing: keys.mac, pins: macPins, counter: counter) { $0 == site }
            let cookie: [String: Any] = ["url": "https://\(site)/", "name": "hz_test", "value": "fixture-second-2b",
                                         "path": "/", "secure": true, "httpOnly": false, "sameSite": "lax"]
            let sealedNext = try sender.seal(device: device, site: site, kind: nil, cookies: [cookie], now: now)
            let next = try CookieHandoff.receive(sealedNext, key: keys.phone, device: device, workspace: workspace,
                                                 senders: pins, ledger: ledger, now: now)
            let offer = CookieHandoff.consent(for: next, ledger: ledger, grants: grants)
            return ("Pinned \(batch.senderName) on first use. Batch \(batch.seq) for \(batch.site): "
                + "\(written.count) of \(batch.cookies.count) read back from the Browser store. Same batch again: "
                + "\(again). Batch \(next.seq): \(offer).", next)
        } catch {
            return ("Refused: \(error)", nil)
        }
    }

    /// A page of the fixture site in the Browser panel's store: it names the cookies script can see.
    struct FixturePage: UIViewRepresentable {
        @MainActor final class Coordinator {
            let gate = CookieHandoffNavigationGate(allowing: URL(string: "https://\(CookieHandoffDemo.site)/"))
        }

        func makeCoordinator() -> Coordinator { Coordinator() }

        func makeUIView(context: Context) -> WKWebView {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = IntegratedBrowser.guestStore()
            let view = WKWebView(frame: .zero, configuration: configuration)
            view.navigationDelegate = context.coordinator.gate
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
