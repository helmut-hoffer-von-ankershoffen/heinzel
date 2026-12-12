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

        let ok = await MachineGallery.read(local, kind: "status")
        check(ok["state"] as? String == "ok" && (ok["entry"] as? [String: Any])?["id"] as? String == MachineGallery.item,
              "a readable workspace answers with its own entry")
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
