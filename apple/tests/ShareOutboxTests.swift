// Send to Heinzel (ADR 0183): the manifest and its limits, the outbox that sends once, the picker order and what the
// Mac's Services entry and drop take. Compile with Shared/ShareOutbox, DeviceAction, DeviceActionSigner, PushPayload
// and App/MacSharePayload; run with a fresh private directory. It contacts no host and launches no app.
import AppKit
import CryptoKit
import Foundation

@main struct ShareOutboxTests {
    static func fields(_ data: Data) -> [String: Any] {
        (try! JSONSerialization.jsonObject(with: data)) as! [String: Any]
    }

    static func main() async throws {
        let id = UUID().uuidString, heinzel = "hz-" + String(repeating: "0", count: 26)

        // What is taken: web links and text. Files and other schemes are not.
        precondition(SharedItem.of(url: URL(fileURLWithPath: "/tmp/a.pdf"), title: nil, text: "x") == nil)
        precondition(SharedItem.of(url: URL(string: "javascript:alert(1)"), title: nil, text: nil) == nil)
        precondition(SharedItem.of(url: nil, title: nil, text: "  \n") == nil)
        precondition(SharedItem.of(url: nil, title: nil, text: "HTTPS://example.com/a") ==
            .link(url: "https://example.com/a", title: nil, text: nil))
        precondition(SharedItem.of(url: URL(string: "https://example.com"), title: "T", text: "picked") ==
            .link(url: "https://example.com", title: "T", text: "picked"))
        precondition(SharedItem.of(url: nil, title: nil, text: "two words") == .text("two words"))

        // The manifest: exactly hz's fields, limits in scalars, never over 16 KB, a long note refused.
        let link = SharedItem.link(url: "https://example.com/a", title: String(repeating: "t", count: 400), text: nil)
        var body = fields(ShareManifest.body(requestID: id, heinzel: heinzel, item: link, note: " read ")!)
        precondition(Set(body.keys) == ["v", "request_id", "heinzel", "type", "url", "title", "note"])
        precondition(body["v"] as? Int == 1 && body["type"] as? String == "link" && body["note"] as? String == "read")
        precondition((body["title"] as! String).count == 300)
        let long = ShareManifest.body(requestID: id, heinzel: heinzel,
                                      item: .text(String(repeating: "\u{1F600}", count: 5000)),
                                      note: String(repeating: "\u{1F600}", count: 1000))!
        body = fields(long)
        precondition(long.count <= ShareManifest.maxBody && body["type"] as? String == "text")
        precondition((body["text"] as! String).unicodeScalars.count <= 4000 && !(body["text"] as! String).isEmpty)
        precondition(ShareManifest.body(requestID: id, heinzel: heinzel, item: .text("a"),
                                        note: String(repeating: "n", count: 1001)) == nil)

        // The outbox: kept until hz answers, sent once, reported once.
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let outbox = ShareOutbox(directory: root)!
        let entry = ShareEntry(requestID: id, origin: "https://hz.example", workspace: "https://hz.example",
                               heinzelName: "Ada", body: long, created: .now)
        precondition(outbox.save(entry) && outbox.entries() == [entry])
        var sent: [String] = []
        var results = await outbox.drain { sent.append($0.requestID); return .saved }
        precondition(results.isEmpty && outbox.entries() == [entry])
        results = await outbox.drain { sent.append($0.requestID); return .sent }
        precondition(results.count == 1 && results[0].1 == .sent && outbox.entries().isEmpty)
        results = await outbox.drain { sent.append($0.requestID); return .sent }
        precondition(results.isEmpty && sent == [id, id], "a retry keeps the id; a delivered entry is not sent again")
        for _ in 0..<ShareOutbox.capacity {
            precondition(outbox.save(ShareEntry(requestID: UUID().uuidString, origin: "", workspace: "", heinzelName: "",
                                                body: Data(), created: .now)))
        }
        precondition(!outbox.save(entry), "a full outbox says so")

        // The signed request and hz's answers.
        let signer = DeviceActionSigner(device: id, signing: Curve25519.Signing.PrivateKey())
        func outcome(_ code: Int, _ answer: String) async -> ShareOutcome {
            let client = DeviceActionClient(origin: URL(string: "https://hz.example")!, signer: signer) { request in
                precondition(request.url?.path == "/api/_web/device-action/share" && request.httpBody == long)
                precondition(request.value(forHTTPHeaderField: "Heinzel-Signature") != nil)
                precondition(request.value(forHTTPHeaderField: "Authorization") == nil)
                let response = HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!
                return (Data(answer.utf8), response)
            }!
            return await client.share(entry)
        }
        let named = "{\"request_id\":\"\(id)\",\"inbox_position\":1}"
        var got = await outcome(200, named)
        precondition(got == .sent)
        got = await outcome(200, "{}")
        precondition(got == .saved)
        got = await outcome(415, "{\"error\":\"Not that.\",\"code\":\"file\"}")
        precondition(got == .refused("Not that."))
        for code in [401, 403, 429, 500, 503] {
            got = await outcome(code, "{}")
            precondition(got == .saved)
        }

        // The last used Heinzel is first; the rest keep their order.
        precondition(ShareOutbox.ordered(["a", "b", "c"], recent: "c", id: { $0 }) == ["c", "a", "b"])
        precondition(ShareOutbox.ordered(["a", "b"], recent: nil, id: { $0 }) == ["a", "b"])
        outbox.remember(heinzel, catalog: "scope")
        precondition(outbox.recent(catalog: "scope") == heinzel && outbox.recent(catalog: "other") == nil)

        // Services and drops.
        let board = NSPasteboard(name: NSPasteboard.Name("heinzel-share-test-\(id)"))
        defer { board.releaseGlobally() }
        board.clearContents()
        board.setString("selected words", forType: .string)
        precondition(MacSharePayload.read(board).item == .text("selected words"))
        board.clearContents()
        board.writeObjects([URL(string: "https://example.com/b")! as NSURL])
        precondition(MacSharePayload.read(board).item == .link(url: "https://example.com/b", title: nil, text: nil))
        board.clearContents()
        board.writeObjects([URL(fileURLWithPath: "/etc/hosts") as NSURL])
        precondition(MacSharePayload.read(board).item == nil, "files are refused")
        precondition(MacSharePayload.compose(draft: "", shared: "x") == "x")
        precondition(MacSharePayload.compose(draft: "mine", shared: "x") == "mine\n\nx")
        print("share outbox probe passed")
    }
}
