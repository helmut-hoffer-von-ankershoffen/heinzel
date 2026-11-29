import CryptoKit
import Foundation

// Standalone probe of the push payload (ADR 0176): the fixture hz's Python sealed opens here with CryptoKit, a
// payload is bounded and checked, and an inline reply becomes the v1 `compose` envelope. No app, no network.
private let epoch = Date(timeIntervalSince1970: 60)

@main
struct PushPayloadTests {
    static func fixture() -> [String: Any] {
        let path = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "apple/tests/fixtures/push-sealed.json"
        let data = try! Data(contentsOf: URL(fileURLWithPath: path))
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    static func testThePythonSealedFixtureOpens() {
        let fixture = fixture()
        let seed = Data(SHA256.hash(data: Data((fixture["label"] as! String).utf8)))
        let key = try! Curve25519.KeyAgreement.PrivateKey(rawRepresentation: seed)
        precondition(key.publicKey.rawRepresentation.base64URL == fixture["public_key"] as! String)
        let device = fixture["device"] as! String
        precondition(PushKeyStore.Identity.hint(for: key.publicKey) == fixture["hint"] as! String)
        let opened = try! PushSeal.open(fixture["sealed"] as! String, key: key, device: device)
        let expected = fixture["payload"] as! [String: Any]
        let sent = Date(timeIntervalSince1970: expected["at"] as! Double)
        guard case .notice(let notice) = try! PushPayload.decode(opened, now: sent.addingTimeInterval(60))
        else { preconditionFailure("not a notice") }
        // Stale (older than APNs' 12 hours) or from the future: dropped, the placeholder stays.
        precondition((try? PushPayload.decode(opened, now: sent.addingTimeInterval(12 * 3600 + 1))) == nil)
        precondition((try? PushPayload.decode(opened, now: sent.addingTimeInterval(-301))) == nil)
        precondition(notice.id == expected["id"] as! String)
        precondition(notice.title == "Ada checked in")
        precondition(notice.body == expected["body"] as! String)
        precondition(notice.actions == [.reply])
        precondition(notice.category == PushCategory.reply)
        precondition(notice.chatSession == "s-123")
        precondition(notice.userInfo(workspace: "local") == [
            "notice": notice.id, "path": notice.route, "session": "s-123", "heinzel": "ada", "workspace": "local",
        ])
        // Another device's id is another `info`: it does not open.
        precondition((try? PushSeal.open(fixture["sealed"] as! String, key: key, device: "other")) == nil)
        let stranger = Curve25519.KeyAgreement.PrivateKey()
        precondition((try? PushSeal.open(fixture["sealed"] as! String, key: stranger, device: device)) == nil)
    }

    static func testMalformedPayloadsAreRefused() {
        let refused = [
            #"{"v":2,"type":"notice","at":0,"id":"a","title":"t","route":"/"}"#,
            #"{"v":1,"type":"notice","id":"a","title":"t","route":"/"}"#,
            #"{"v":1,"type":"notice","at":0,"id":"a b","title":"t","route":"/"}"#,
            #"{"v":1,"type":"notice","at":0,"id":"a","title":"","route":"/"}"#,
            #"{"v":1,"type":"notice","at":0,"id":"a","title":"t","route":"//evil.example"}"#,
            #"{"v":1,"type":"notice","at":0,"id":"a","title":"t","route":"https://evil.example"}"#,
            #"{"v":1,"type":"unknown","at":0}"#,
        ]
        for text in refused { precondition((try? PushPayload.decode(Data(text.utf8), now: epoch)) == nil, text) }
        precondition((try? PushSeal.open("not base64!", key: .init(), device: "d")) == nil)
        precondition((try? PushSeal.open(String(repeating: "A", count: 3601), key: .init(), device: "d")) == nil)
    }

    static func testClearKeepsOnlyValidIds() {
        let data = Data(#"{"v":1,"type":"clear","at":0,"ids":["n-1","bad id","n-2"]}"#.utf8)
        precondition(try! PushPayload.decode(data, now: epoch) == .clear(["n-1", "n-2"]))
    }

    static func testDraftsOfferDecideAndOthersNothing() {
        let draft = #"{"v":1,"type":"notice","at":0,"id":"n","kind":"draft","title":"t","route":"/contracts/x","actions":["decide","bogus"]}"#
        guard case .notice(let notice) = try! PushPayload.decode(Data(draft.utf8), now: epoch) else { preconditionFailure() }
        precondition(notice.actions == [.decide] && notice.category == PushCategory.decide && notice.chatSession == nil)
        let plain = #"{"v":1,"type":"notice","at":0,"id":"n","title":"t","route":"/doctor"}"#
        guard case .notice(let other) = try! PushPayload.decode(Data(plain.utf8), now: epoch) else { preconditionFailure() }
        precondition(other.category == nil && other.userInfo(workspace: "w") == ["notice": "n", "path": "/doctor", "workspace": "w"])
    }

    static func testReplyBecomesTheComposeEnvelope() {
        let id = UUID(uuidString: "0F8C4F5E-1D2B-4C3A-9E8F-7A6B5C4D3E2F")!
        let info: [AnyHashable: Any] = ["heinzel": "ada", "session": "s-123"]
        let envelope = PushReply.envelope(id: id, userInfo: info, text: "  yes, go ahead \n")!
        precondition(envelope["v"] as! Int == 1 && envelope["action"] as! String == "compose")
        precondition(envelope["id"] as! String == "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f")
        let args = envelope["args"] as! [String: Any]
        precondition(args["text"] as! String == "yes, go ahead" && args["heinzel"] as! String == "s-123")
        precondition((PushReply.envelope(id: id, userInfo: ["heinzel": "ada"], text: "hi")!["args"] as! [String: Any])["heinzel"] as! String == "ada")
        precondition(PushReply.envelope(id: id, userInfo: info, text: "   ") == nil)
        precondition(PushReply.envelope(id: id, userInfo: info, text: String(repeating: "x", count: 4001)) == nil)
        precondition(PushReply.envelope(id: id, userInfo: [:], text: "hi") == nil)
    }

    static func testChatSlugMatchesThePage() {
        precondition(PushNotice.chatSlug("Ada Lovelace") == "ada-lovelace")
        precondition(PushNotice.chatSlug("  Mr. Tidy!! 2 ") == "mr-tidy-2")
        precondition(PushNotice.chatSlug("Zoë") == "zo")
    }

    static func testIdentitiesAreBoundToTheirWorkspace() {
        let key = Curve25519.KeyAgreement.PrivateKey()
        let identity = PushKeyStore.Identity(device: UUID().uuidString.lowercased(), agreement: key, workspace: "https://a.example")
        let decoded = PushKeyStore.Identity(encoded: identity.encoded)!
        precondition(decoded.workspace == "https://a.example" && decoded.device == identity.device && decoded.hint == identity.hint)
        precondition(PushKeyStore.account(for: "https://a.example") != PushKeyStore.account(for: "https://b.example"))
        precondition(PushKeyStore.Identity(encoded: identity.encoded.prefix(68)) == nil, "no workspace, no identity")
    }

    static func testAReplyReachesOnlyTheWorkspaceItAnswers() {
        // A notice from workspace A's older install, answered while workspace B is open: B's page gets nothing.
        var queue = PushReplyQueue()
        queue.put(scope: "https://a.example", envelope: ["action": "compose"])
        precondition(queue.take(scope: "https://b.example") == nil)
        precondition(queue.take(scope: "https://a.example") != nil)
        precondition(queue.take(scope: "https://a.example") == nil, "once")
    }

    static func main() {
        testIdentitiesAreBoundToTheirWorkspace()
        testAReplyReachesOnlyTheWorkspaceItAnswers()
        testThePythonSealedFixtureOpens()
        testMalformedPayloadsAreRefused()
        testClearKeepsOnlyValidIds()
        testDraftsOfferDecideAndOthersNothing()
        testReplyBecomesTheComposeEnvelope()
        testChatSlugMatchesThePage()
        print("push payload probe passed")
    }
}
