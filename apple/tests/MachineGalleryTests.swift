import AppKit
import WebKit

@main @MainActor struct MachineGalleryTests {
    static func check(_ passed: Bool, _ name: String) {
        guard passed else {
            FileHandle.standardError.write(Data("FAIL: \(name)\n".utf8))
            exit(1)
        }
        print("PASS: \(name)")
    }

    static func main() async throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let token = String(repeating: "a", count: 40)
        let server = URL(string: CommandLine.arguments[1])!
        let local = Endpoint(server.absoluteString + "/#token=" + token, loopback: true)!

        func row(_ host: String, _ source: RecentWorkspace.Source) -> RecentWorkspace {
            RecentWorkspace(address: "https://\(host).example.test", lastUsed: .now, source: source)
        }
        let recent = [row("studio", .iCloud), row("laptop", .iCloud), row("shared", .pasted)]
        func list(_ shown: Endpoint, _ identity: ThisMacIdentity = ThisMacIdentity()) -> [MachineWorkspace] {
            MachineGallery.workspaces(shown: shown, recent: recent, thisMac: identity, thisMacName: "Desk",
                                      localSession: local)
        }
        let own = list(local)
        check(own.map(\.name) == ["Desk", "laptop.example.test", "shared.example.test", "studio.example.test"],
              "this Mac comes first, then iCloud and added workspaces")
        check(own[0].local && own[0].current && !own.dropFirst().contains(where: \.current), "the local one is current")
        let remote = list(Endpoint("https://studio.example.test")!)
        check(remote.first?.local == true && remote.first(where: \.current)?.name == "studio.example.test",
              "an iCloud workspace's page lists them too")
        check(list(Endpoint("https://shared.example.test")!).isEmpty, "an added workspace's page is told nothing")
        check(list(Endpoint("https://unknown.example.test")!).isEmpty, "an unknown page is told nothing")
        let alone = MachineGallery.workspaces(shown: local, recent: [], thisMac: ThisMacIdentity(), thisMacName: "Desk",
                                              localSession: local)
        check(alone.count == 1 && alone[0].current, "one Mac and no iCloud lists only itself")
        let manual = MachineGallery.workspaces(shown: local, recent: [row("shared", .pasted)], thisMac: ThisMacIdentity(),
                                              thisMacName: "Desk", localSession: local)
        check(manual.map(\.local) == [true, false], "without iCloud, this Mac and the added workspaces")
        check(!own.map { $0.page.description }.joined().contains("https"), "no address or token reaches the page")

        let desk = "https://desk.example.test", helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
        var named = ThisMacIdentity()
        named.ownOrigin = desk
        func other(_ address: String, _ shown: Endpoint = local) -> String? {
            MachineGallery.other(address, among: list(shown, named), thisMac: named)?.name
        }
        let studio = Endpoint("https://studio.example.test")!
        check(other("https://studio.example.test") == "studio.example.test", "a chat opens in a known workspace")
        check(other(desk, studio) == "Desk", "this Mac is found by the address the others know")
        check(other(desk) == nil && other("https://studio.example.test", studio) == nil, "nobody goes where they are")
        check(other("https://unknown.example.test") == nil && other("") == nil, "nobody goes to an unknown address")
        check(other("https://studio.example.test", Endpoint("https://shared.example.test")!) == nil,
              "an added workspace's page sends nobody anywhere")
        check(local.start(chat: helmi).absoluteString == server.absoluteString + "/heinzel?chat=\(helmi)#token=\(token)",
              "the page begins in the chat, signed in")
        check(local.start(chat: "../x") == local.url && local.start(chat: nil) == local.url,
              "anything that is no Heinzel begins at the start")

        var seen = ThisMacIdentity()
        seen.reachedHere = ["https://shared.example.test"]
        check(list(Endpoint("https://shared.example.test")!, seen).isEmpty,
              "a probe that reached this Mac grants an added workspace nothing")
        var published = ThisMacIdentity()
        published.publishedOrigin = "https://desk.example.test"
        check(!list(Endpoint("https://desk.example.test")!, published).isEmpty, "this Mac's own address lists them")

        let ok = await MachineGallery.read(local, kind: "status")
        let entry = ok["entry"] as? [String: Any] ?? [:]
        let item = entry["item"] as? [String: Any] ?? [:]
        let line = (item["detail"] as? [[String: Any]])?.first ?? [:]
        check(ok["state"] as? String == "ok" && line["text"] as? String == "CPU: 7%",
              "a readable workspace answers with its own readings")
        check(Set(entry.keys) == ["item"] && Set(item.keys) == ["detail"] && Set(line.keys) == ["text", "tone"],
              "only what the page draws is passed on")
        let card = MachineGallery.drawn(["kind": "graphic", "value": "CPU 7%", "effect": ["kind": "open"],
                                         "rows": [["label": "Load", "url": "https://x.example.test"]]], kind: "widgets")
        check(Set(card.keys) == ["kind", "value", "rows"] && (card["rows"] as? [[String: Any]])?.first?.keys.count == 1,
              "a card keeps its drawn fields only")
        for name in ["declared", "streamed"] {
            let large = Endpoint(server.absoluteString + "/#token=" + String(repeating: name == "declared" ? "c" : "d", count: 40),
                                 loopback: true)
            check(await MachineGallery.read(large, kind: "status")["state"] as? String == "unreachable",
                  "a \(name) answer over the limit is dropped")
        }
        let old = await MachineGallery.read(local, kind: "widgets")
        check(old["state"] as? String == "unsupported", "an older workspace says so")
        let refused = Endpoint(server.absoluteString + "/#token=" + String(repeating: "b", count: 40), loopback: true)
        check(await MachineGallery.read(refused, kind: "status")["state"] as? String == "signin", "a refused sign-in")
        check(await MachineGallery.read(nil, kind: "status")["state"] as? String == "signin", "no sign-in held")
        let closed = Endpoint("http://127.0.0.1:1/#token=" + token, loopback: true)
        check(await MachineGallery.read(closed, kind: "status")["state"] as? String == "unreachable", "nothing listens")

        let origin = own.first { $0.name == "laptop.example.test" }!
        let synced = await MachineGallery.signIn(origin, store: .nonPersistent(), synced: { _ in token })
        check(synced?.token == token && synced?.origin == origin.origin, "the iCloud item signs in")
        let store = WKWebsiteDataStore.nonPersistent()
        let page = await WorkspaceOriginStorage.page(origin.origin, in: store)
        _ = try await page.callAsyncJavaScript("localStorage.setItem('hz.device', t)", arguments: ["t": token],
                                              contentWorld: .defaultClient)
        let added = await MachineGallery.signIn(origin, store: store, synced: { _ in nil })
        check(added?.token == token, "an added workspace signs in with what its page stored")
    }
}
