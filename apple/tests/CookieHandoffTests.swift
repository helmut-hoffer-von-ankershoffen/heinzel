import CryptoKit
import Foundation
import WebKit

// Standalone probe of the cookie hand-off (bead qb6uo): the batch hz's Python sealed for one device opens here with
// CryptoKit, is checked whole, and lands in a WebKit cookie store. No app, no network; a throwaway store.
@main
struct CookieHandoffTests {
    static func fixture() -> [String: Any] {
        let path = CommandLine.arguments.count > 1
            ? CommandLine.arguments[1] : "apple/tests/fixtures/cookie-handoff-sealed.json"
        let data = try! Data(contentsOf: URL(fileURLWithPath: path))
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    static func key(_ fixture: [String: Any]) -> Curve25519.KeyAgreement.PrivateKey {
        let seed = Data(SHA256.hash(data: Data((fixture["label"] as! String).utf8)))
        let key = try! Curve25519.KeyAgreement.PrivateKey(rawRepresentation: seed)
        precondition(key.publicKey.rawRepresentation.base64URL == fixture["public_key"] as! String)
        return key
    }

    static func testThePythonSealedBatchOpensForItsDeviceAlone() -> CookieHandoff.Batch {
        let fixture = fixture()
        let key = key(fixture)
        let device = fixture["device"] as! String
        let sealed = fixture["sealed"] as! String
        let site = fixture["site"] as! String
        let at = Date(timeIntervalSince1970: fixture["at"] as! Double)
        let batch = try! CookieHandoff.open(sealed, key: key, device: device, chosen: [site], now: at.addingTimeInterval(60))
        precondition(batch.site == "cookie-fixture.example")
        precondition(batch.cookies.map(\.name) == ["hz_test", "hz_session"])
        precondition(batch.cookies[0].domain == ".cookie-fixture.example" && !batch.cookies[0].httpOnly)
        precondition(batch.cookies[1].domain == nil && batch.cookies[1].httpOnly && batch.cookies[1].expires == nil)
        // Another device, another key, a site the person did not choose here, a stale or future batch: refused.
        let now = at.addingTimeInterval(60)
        precondition((try? CookieHandoff.open(sealed, key: key, device: "other", chosen: [site], now: now)) == nil)
        precondition((try? CookieHandoff.open(sealed, key: .init(), device: device, chosen: [site], now: now)) == nil)
        do {
            _ = try CookieHandoff.open(sealed, key: key, device: device, chosen: ["other.example"], now: now)
            preconditionFailure("an unchosen site was written")
        } catch { precondition(error as? CookieHandoff.Refusal == .notChosen) }
        for late in [at.addingTimeInterval(24 * 3600 + 1), at.addingTimeInterval(-301)] {
            do {
                _ = try CookieHandoff.open(sealed, key: key, device: device, chosen: [site], now: late)
                preconditionFailure("a stale batch was written")
            } catch { precondition(error as? CookieHandoff.Refusal == .stale) }
        }
        precondition((try? CookieHandoff.open("not base64!", key: key, device: device, chosen: [site], now: now)) == nil)
        let huge = String(repeating: "A", count: CookieHandoff.maxSealed + 1)
        precondition((try? CookieHandoff.open(huge, key: key, device: device, chosen: [site], now: now)) == nil)
        return batch
    }

    static func testAForeignCookieRefusesTheWholeBatch() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let device = "3c9d2a71-5b6e-4f80-9a1b-2c3d4e5f6a7b"
        func seal(_ cookies: [[String: Any]]) -> String {
            let body: [String: Any] = ["v": 1, "type": "cookies", "at": 60.0, "site": "a.example", "cookies": cookies]
            var sender = try! HPKE.Sender(recipientKey: key.publicKey, ciphersuite: CookieHandoff.suite,
                                          info: CookieHandoff.info(device: device))
            let sealed = try! sender.seal(try! JSONSerialization.data(withJSONObject: body))
            return (sender.encapsulatedKey + sealed).base64URL
        }
        func cookie(_ url: String, domain: String? = nil) -> [String: Any] {
            var field: [String: Any] = ["url": url, "name": "n", "value": "v", "path": "/", "secure": true,
                                        "httpOnly": true, "sameSite": "lax"]
            if let domain { field["domain"] = domain }
            return field
        }
        let now = Date(timeIntervalSince1970: 120)
        let fine = seal([cookie("https://a.example/"), cookie("https://www.a.example/", domain: ".a.example")])
        precondition((try? CookieHandoff.open(fine, key: key, device: device, chosen: ["a.example"], now: now))?
            .cookies.count == 2)
        for stranger in [cookie("https://b.example/"), cookie("https://evila.example/"),
                         cookie("https://a.example/", domain: ".example")] {
            let sealed = seal([cookie("https://a.example/"), stranger])
            do {
                _ = try CookieHandoff.open(sealed, key: key, device: device, chosen: ["a.example"], now: now)
                preconditionFailure("a foreign cookie was written")
            } catch { precondition(error as? CookieHandoff.Refusal == .foreignCookie) }
        }
        let plain = seal([cookie("http://a.example/")])
        precondition((try? CookieHandoff.open(plain, key: key, device: device, chosen: ["a.example"], now: now)) == nil)
    }

    @MainActor
    static func testTheBatchLandsInTheBrowserStore(_ batch: CookieHandoff.Batch) async {
        // A throwaway store; WebKit keeps a cookie only once a web view of the store exists.
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let view = WKWebView(frame: .zero, configuration: configuration)
        let store = view.configuration.websiteDataStore.httpCookieStore
        let written = await CookieHandoff.write(batch, into: store)
        precondition(written == 2)
        let stored = await store.allCookies()
        let test = stored.first { $0.name == "hz_test" }!
        precondition(test.value == "fixture-signed-in-7f3a" && test.domain == ".cookie-fixture.example" && test.isSecure)
        let session = stored.first { $0.name == "hz_session" }!
        precondition(session.isHTTPOnly && session.isSessionOnly && session.domain == "cookie-fixture.example")
    }

    static func main() async {
        let batch = testThePythonSealedBatchOpensForItsDeviceAlone()
        testAForeignCookieRefusesTheWholeBatch()
        await testTheBatchLandsInTheBrowserStore(batch)
        print("cookie handoff probe passed")
    }
}
