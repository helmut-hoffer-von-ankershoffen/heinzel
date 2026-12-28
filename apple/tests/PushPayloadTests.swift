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

    static func testAKeyWithoutPushCarriesNoPushFieldAndNoNoticeScope() {
        let identity = PushKeyStore.Identity(
            device: UUID().uuidString.lowercased(), agreement: Curve25519.KeyAgreement.PrivateKey(), workspace: "https://a.example")
        let key = Curve25519.Signing.PrivateKey()
        let plain = PushKeyStore.keyOnlyRegistration(identity: identity, actionKey: key, name: "Mac", platform: "macos", shares: false)
        precondition(plain["device"] as? String == identity.device && plain["platform"] as? String == "macos")
        precondition(plain["action_key"] as? String == key.publicKey.rawRepresentation.base64URL)
        precondition(plain["action_scopes"] as? [String] == ["attention"])
        for field in ["token", "public_key", "topic", "environment"] {
            precondition(plain[field] == nil, "\(field): nothing is pushed to a key-only device")
        }
        let shared = PushKeyStore.keyOnlyRegistration(identity: identity, actionKey: key, name: "Mac", platform: "macos", shares: true)
        precondition(shared["action_scopes"] as? [String] == ["attention", "share.send"])
        // The page names what its hz knows; nothing else of what it names is asked.
        let widget = PushKeyStore.keyOnlyRegistration(
            identity: identity, actionKey: key, name: "Mac", platform: "macos", shares: false, widgets: ["notice.decide", "widget.press"])
        precondition(widget["action_scopes"] as? [String] == ["attention", "widget.press"])
    }

    static func testAReplyReachesOnlyTheWorkspaceItAnswers() {
        // A notice from workspace A's older install, answered while workspace B is open: B's page gets nothing.
        var queue = PushReplyQueue()
        queue.put(scope: "https://a.example", envelope: ["action": "compose"])
        precondition(queue.take(scope: "https://b.example") == nil)
        precondition(queue.take(scope: "https://a.example") != nil)
        precondition(queue.take(scope: "https://a.example") == nil, "once")
    }

    static func notice(_ extra: String, actions: String) -> PushNotice {
        let text = #"{"v":1,"type":"notice","at":0,"id":"n","title":"t","body":"short","route":"/x","actions":["\#(actions)"]\#(extra)}"#
        guard case .notice(let notice) = try! PushPayload.decode(Data(text.utf8), now: epoch) else { preconditionFailure() }
        return notice
    }

    static let grant = String(repeating: "g", count: 32)
    static let digest = String(repeating: "a", count: 64)

    static func testTheGrantChoosesTheCategory() {
        let sent = #","grant":"\#(grant)""#
        let bound = sent + #","digest":"\#(digest)""#
        precondition(notice(sent, actions: "reply").category == PushCategory.replyDirect)
        precondition(notice("", actions: "reply").category == PushCategory.reply)
        precondition(notice(#","grant":"short""#, actions: "reply").category == PushCategory.reply)
        let direct = notice(bound + #","direct":true,"terms":"Pay 5""#, actions: "decide")
        precondition(direct.category == PushCategory.decideDirect)
        precondition(direct.content(workspace: "w").body == "Pay 5", "Approve shows the terms it acts on")
        precondition(direct.userInfo(workspace: "w")["direct"] == "1")
        let long = String(repeating: "x", count: PushGrant.maxTerms + 1)
        for extra in [#","direct":false"#, #","direct":true"#, #","direct":false,"terms":"Pay 5""#,
                      #","direct":true,"terms":"\#(long)""#] {
            let review = notice(bound + extra, actions: "decide")
            precondition(review.category == PushCategory.decideReview, extra)
            precondition(review.userInfo(workspace: "w")["direct"] == nil && review.content(workspace: "w").body == "short")
        }
        precondition(notice(sent, actions: "decide").category == PushCategory.decide, "no digest, no grant")
    }

    static func testOnlyANoticeSomebodyAskedASoundForMakesOne() {
        // The relay's push has no sound, so the extension hands on none: what is sealed decides (ADR 0043).
        precondition(notice(#","sound":true"#, actions: "reply").content(workspace: "w").sound == .default)
        for silent in ["", #","sound":false"#] {
            precondition(notice(silent, actions: "reply").content(workspace: "w").sound == nil, silent)
        }
        precondition(notice("", actions: "reply").content(workspace: "w", sound: .default).sound == .default)
        precondition(notice(#","sound":true"#, actions: "reply").userInfo(workspace: "w")["sound"] == nil)
    }

    static func testResponsesActOnlyAsAllowed() {
        let info = ["grant": grant, "digest": digest]
        func step(_ action: String, _ info: [String: String], text: String? = nil, unlocked: Bool = true) -> PushStep {
            PushStep.of(action: action, info: info, text: text, unlocked: unlocked, tap: "tap", newID: { "id-1" })
        }
        precondition(step(PushCategory.approveAction, info) == .open, "Approve needs direct")
        let direct = info.merging(["direct": "1"]) { $1 }
        precondition(step(PushCategory.approveAction, direct) == .decide(grant: grant, digest: digest, approve: true))
        precondition(step(PushCategory.approveAction, direct, unlocked: false) == .open)
        precondition(step(PushCategory.rejectAction, info) == .decide(grant: grant, digest: digest, approve: false))
        precondition(step(PushCategory.rejectAction, [:]) == .open)
        precondition(step(PushCategory.reviewAction, direct) == .open)
        precondition(step(PushCategory.replyAction, info, text: " ok ") == .reply(grant: grant, text: "ok", id: "id-1"))
        precondition(step(PushCategory.replyAction, [:], text: "ok") == .compose("ok"))
        precondition(step(PushCategory.replyAction, info, text: "  ") == .ignore)
        let unsent = PushFollowUp.unsent(info: ["notice": "n", "path": "/x", "workspace": "w", "direct": "1"],
                                         grant: grant, text: "ok", id: "id-1")
        precondition(unsent.title == PushFollowUp.notSent && unsent.userInfo["direct"] == nil)
        precondition(step("tap", unsent.userInfo as! [String: String]) == .retryReply(grant: grant, text: "ok", id: "id-1"))
        precondition(step("tap", direct) == .open)
    }

    /// A client whose hz gives these answers in turn (the last one again), keeping what was sent.
    static func client(_ answers: [(Int, String)?], seen: Seen) -> DeviceActionClient {
        let signer = DeviceActionSigner(device: "device", signing: .init())
        return DeviceActionClient(origin: URL(string: "https://a.example")!, signer: signer) { request in
            let index = seen.add(request)
            guard let (code, body) = answers[min(index, answers.count - 1)] else { throw URLError(.timedOut) }
            return (Data(body.utf8), HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!)
        }!
    }

    final class Seen: @unchecked Sendable {
        private let lock = NSLock()
        private var requests: [URLRequest] = []
        func add(_ request: URLRequest) -> Int {
            lock.withLock { requests.append(request); return requests.count - 1 }
        }
        var all: [URLRequest] { lock.withLock { requests } }
    }

    static func testAReplyIsRetriedWithTheSameIdAndSucceedsOnlyWhenHzSaysSo() async {
        let seen = Seen()
        let hz = client([nil, (503, "{}"), (200, #"{"status":"sent"}"#)], seen: seen)
        let sent = await hz.reply(grant: grant, text: "ok", id: "id-1", pause: .zero)
        precondition(sent == .sent && seen.all.count == 3)
        precondition(Set(seen.all.map { $0.httpBody! }).count == 1, "same id and text")
        precondition(Set(seen.all.map { $0.value(forHTTPHeaderField: "Heinzel-Nonce")! }).count == 3)
        let first = seen.all[0]
        precondition(first.url!.absoluteString == "https://a.example/api/_web/device-action/reply")
        precondition(first.value(forHTTPHeaderField: "Authorization") == nil)
        let message = DeviceActionSigner.canonical(
            device: "device", method: "POST", path: "/api/_web/device-action/reply",
            timestamp: Int(first.value(forHTTPHeaderField: "Heinzel-Timestamp")!)!,
            nonce: first.value(forHTTPHeaderField: "Heinzel-Nonce")!, body: first.httpBody!)
        precondition(hz.signer.signing.publicKey.isValidSignature(
            Data(base64URL: first.value(forHTTPHeaderField: "Heinzel-Signature")!)!, for: message))
        for code in [400, 403, 409] {
            let once = Seen()
            let refused = await client([(code, "{}")], seen: once).reply(grant: grant, text: "ok", id: "i", pause: .zero)
            precondition(refused == .refused && once.all.count == 1)
        }
        let silent = await client([(200, "{}")], seen: Seen()).reply(grant: grant, text: "ok", id: "i", window: 0)
        precondition(silent == .unconfirmed)
        let over = Seen()
        let long = await client([nil], seen: over).reply(grant: grant, text: String(repeating: "x", count: 4001), id: "i")
        precondition(long == .refused && over.all.isEmpty)
        precondition(DeviceActionClient(origin: URL(string: "http://a.example")!, signer: hz.signer) == nil)
    }

    static func testADecisionIsNeverShownAsDoneUnlessHzSaysSo() async {
        func decide(_ answer: (Int, String)?, approve: Bool = true) async -> NoticeDecisionOutcome {
            let seen = Seen()
            let outcome = await client([answer], seen: seen).decide(grant: grant, digest: digest, approve: approve)
            precondition(seen.all.count == 1, "a grant is spent by its first use")
            return outcome
        }
        let approved = await decide((200, #"{"status":"approved","text":"Approved: Pay"}"#))
        precondition(approved == .done("Approved: Pay"))
        let rejected = await decide((200, #"{"status":"rejected"}"#), approve: false)
        precondition(rejected == .done("Rejected"))
        let changed = await decide((409, #"{"status":"refused"}"#))
        precondition(changed == .failed("This changed. Open Heinzel to review."))
        for answer in [(200, #"{"status":"rejected"}"#), (200, "{}"), (403, "{}"), (503, "{}"), (400, "{}")] {
            if case .done = await decide(answer) { preconditionFailure(answer.1) }
        }
        if case .done = await decide(nil) { preconditionFailure("unreachable") }
    }

    /// What this device still has to tell the hz it signed out of, in memory.
    final class Farewells: PushFarewellStore, @unchecked Sendable {
        var held: [PushFarewell] = []
        func farewells() -> [PushFarewell] { held }
        func keep(_ farewell: PushFarewell) { held.append(farewell) }
        func drop(_ farewell: PushFarewell) { held.removeAll { $0 == farewell } }
    }

    /// Signed out without a network: hz hears it later, signed with the key that registered the device, and only once.
    static func testHzIsToldOfASignOutAlsoLater() async {
        let device = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f", signing = Curve25519.Signing.PrivateKey(), now = Date.now
        func farewell(_ age: TimeInterval = 0) -> PushFarewell {
            PushFarewell(origin: URL(string: "https://a.example")!, device: device, key: signing.rawRepresentation, since: now - age)
        }
        func tell(_ store: Farewells, _ code: Int?) async -> [URLRequest] {
            let seen = Seen()
            await store.tell(now: now, perform: { request in
                _ = seen.add(request)
                guard let code else { throw URLError(.notConnectedToInternet) }
                return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!)
            })
            return seen.all
        }
        let store = Farewells()
        store.keep(farewell())
        for silent in [nil, 503, 404, 429] {
            _ = await tell(store, silent)
            precondition(store.held.count == 1, "\(silent ?? 0): hz has not heard it")
        }
        let sent = await tell(store, 200)
        precondition(store.held.isEmpty && sent.count == 1 && sent[0].url?.absoluteString == "https://a.example/api/_web/device-action/push-off")
        let field = { (name: String) in sent[0].value(forHTTPHeaderField: name)! }
        let message = DeviceActionSigner.canonical(device: device, method: "POST", path: "/api/_web/device-action/push-off",
                                                   timestamp: Int(field("Heinzel-Timestamp"))!, nonce: field("Heinzel-Nonce"),
                                                   body: sent[0].httpBody!)
        precondition(signing.publicKey.isValidSignature(Data(base64URL: field("Heinzel-Signature"))!, for: message))
        precondition(field("Heinzel-Device") == device && sent[0].value(forHTTPHeaderField: "Authorization") == nil)
        let again = await tell(store, 200)
        precondition(again.isEmpty, "told once")
        for refused in [401, 403] {  // removed there already
            store.keep(farewell())
            _ = await tell(store, refused)
            precondition(store.held.isEmpty, "\(refused)")
        }
        // The iCloud sign-in alone: the page registered without a key, so hz takes the sign-in itself, and only from there.
        for key in [nil, signing.rawRepresentation] {
            store.keep(PushFarewell(origin: URL(string: "https://a.example")!, device: device, key: key, since: now))
            let seen = Seen()
            await store.tell(now: now, signIn: { $0.host() == "a.example" ? "hzd_shared" : nil }, perform: { request in
                _ = seen.add(request)
                let bearer = request.value(forHTTPHeaderField: "Authorization") != nil
                return (Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: bearer ? 200 : 401, httpVersion: nil, headerFields: nil)!)
            })
            let last = seen.all.last!
            precondition(store.held.isEmpty && seen.all.count == (key == nil ? 1 : 2) && last.httpMethod == "POST")
            precondition(last.url?.absoluteString == "https://a.example/api/system/notify/push-unregister?device=\(device)&own=true")
            precondition(last.value(forHTTPHeaderField: "Authorization") == "Bearer hzd_shared")
        }
        store.keep(PushFarewell(origin: URL(string: "https://a.example")!, device: device, key: nil, since: now))
        await store.tell(now: now, signIn: { _ in "hzd_shared" }, perform: { _ in throw URLError(.timedOut) })
        precondition(store.held.count == 1, "not heard: asked again")
        store.held = []
        store.keep(farewell(31 * 24 * 3600))
        let late = await tell(store, nil)
        precondition(late.isEmpty && store.held.isEmpty, "hz forgot that key by itself")
    }

    static func main() async {
        await testHzIsToldOfASignOutAlsoLater()
        testTheGrantChoosesTheCategory()
        testOnlyANoticeSomebodyAskedASoundForMakesOne()
        testResponsesActOnlyAsAllowed()
        await testAReplyIsRetriedWithTheSameIdAndSucceedsOnlyWhenHzSaysSo()
        await testADecisionIsNeverShownAsDoneUnlessHzSaysSo()
        testIdentitiesAreBoundToTheirWorkspace()
        testAKeyWithoutPushCarriesNoPushFieldAndNoNoticeScope()
        testAReplyReachesOnlyTheWorkspaceItAnswers()
        testThePythonSealedFixtureOpens()
        testMalformedPayloadsAreRefused()
        testClearKeepsOnlyValidIds()
        testDraftsOfferDecideAndOthersNothing()
        testReplyBecomesTheComposeEnvelope()
        testChatSlugMatchesThePage()
        testACountdownStepRingsOnlyWhenNothingElseDoes()
        print("push payload probe passed")
    }

    final class Claims: CountdownClaimStore, @unchecked Sendable {
        var held: [String: String] = [:]
        func add(_ key: String, _ value: String) -> Bool {
            guard held[key] == nil else { return false }
            held[key] = value
            return true
        }
        func value(_ key: String) -> String? { held[key] }
        func set(_ key: String, _ value: String) { held[key] = value }
        func remove(_ key: String) { held[key] = nil }
        func keys() -> [String] { Array(held.keys) }
    }

    static func testACountdownStepRingsOnlyWhenNothingElseDoes() {
        let now = Date()
        let at = Int(now.timeIntervalSince1970)
        let wire = """
        {"v":1,"type":"notice","at":\(at),"id":"countdown-a1--5","kind":"calendar","title":"Mina","body":"Now.",\
        "route":"/","actions":[],"countdown":{"object":"a1","offset":-5,"due":\(at),"sound":"standard"}}
        """
        guard case .notice(let notice)? = try? PushPayload.decode(Data(wire.utf8), now: now),
              let step = notice.countdown else { preconditionFailure("a countdown step decodes") }
        precondition(step.identifier == "heinzel.attention.a1.-5")
        let claims = Claims()
        let first = notice.content(workspace: "local")
        step.apply(to: first, claims: claims, now: now)
        precondition(first.sound != nil && first.body == "Now.")
        let again = notice.content(workspace: "local", sound: .default)
        step.apply(to: again, claims: claims, now: now)
        precondition(again.sound == nil && again.interruptionLevel == .passive)
    }
}
