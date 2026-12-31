import Foundation

// Fixed fictional identities for this isolated fixture; never production configuration.
private let fixtureEndpoint = "https://example.test"

@main struct WidgetSnapshotTests {
    @MainActor static func main() throws {
        let workspace = String(repeating: "a", count: 64)
        let id = "hz-" + String(repeating: "0", count: 26)
        let newID = "hz-" + String(repeating: "1", count: 26)
        let now = ISO8601DateFormatter().date(from: "2026-11-16T00:00:00Z")!
        func decode(_ changes: (String) -> String = { $0 }) throws -> WidgetSnapshotEnvelope {
            let json = """
            {"version":1,"workspace_id":"\(workspace)","generated_at":"2026-11-15T23:59:30Z","fresh_for_seconds":300,
             "awake":1,"waiting":1,"roster":[{"id":"\(id)","name":"Example","state":"awake","activity":"working","asks":1},
             {"id":"\(newID)","name":"New arrival","state":"awake","activity":"idle","asks":0}]}
            """
            return try JSONDecoder().decode(WidgetSnapshotEnvelope.self, from: Data(changes(json).utf8))
        }
        let valid = try decode()
        precondition(valid.valid(now: now))
        let version = try decode { $0.replacingOccurrences(of: "\"version\":1", with: "\"version\":2") }
        precondition(!version.valid(now: now))
        let old = try decode { $0.replacingOccurrences(of: "23:59:30Z", with: "23:50:00Z") }
        precondition(!old.valid(now: now))
        let future = try decode { $0.replacingOccurrences(of: "2026-11-15T23:59:30Z", with: "2026-11-16T00:01:00Z") }
        precondition(!future.valid(now: now))
        let nonUTC = try decode { $0.replacingOccurrences(of: "23:59:30Z", with: "23:59:30+01:00") }
        precondition(!nonUTC.valid(now: now))
        let rich = try decode { $0.replacingOccurrences(of: "\"asks\":1", with: "\"asks\":1,\"portrait\":\"eA==\"") }
        precondition(!rich.valid(now: now))
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("widget-partial-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let origin = URL(string: fixtureEndpoint)!
        let phone = directory.appendingPathComponent("phone")
        let tablet = directory.appendingPathComponent("tablet")
        let identifier = WidgetInstallation.identifier(for: origin, root: phone)!
        precondition(identifier.wholeMatch(of: /[0-9a-f]{32}/) != nil)
        precondition(WidgetInstallation.identifier(for: origin, root: phone) == identifier)
        precondition(WidgetInstallation.identifier(for: URL(string: fixtureEndpoint + ":443")!, root: phone) == identifier)
        let other = WidgetInstallation.identifier(for: origin, root: tablet)!
        precondition(other != identifier)
        let host = WidgetInstallation.identifier(for: URL(string: fixtureEndpoint + ":444")!, root: phone)!
        precondition(host != identifier)
        let folder = tablet.appendingPathComponent("WidgetInstallations")
        let values = try folder.resourceValues(forKeys: [.isExcludedFromBackupKey])
        precondition(values.isExcludedFromBackup == true)
        let file = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil).first!
        try Data("invalid".utf8).write(to: file)
        precondition(WidgetInstallation.identifier(for: origin, root: tablet) == nil)
        precondition(WidgetInstallation.identifier(for: origin, root: phone) == identifier)
        let url = directory.appendingPathComponent("catalog.sqlite")
        let catalog = ActivityCatalog(url: url)!
        let pending = ActivityCatalog.activate(url: url, endpoint: fixtureEndpoint)!
        let credential = WidgetCredential(endpoint: pending.endpoint, workspaceID: workspace, generation: UUID().uuidString,
            token: "hzw_" + String(repeating: "x", count: 40), expiresAt: now.addingTimeInterval(3600))
        let active = ActivityCatalog.installCredential(url: url, expected: pending, workspaceID: workspace,
                                                       generation: credential.generation, install: { true })!
        let rows = [CatalogHeinzel(id: id, name: "Old name", state: "awake")] +
            (0..<59).map { CatalogHeinzel(id: "item-\($0)", name: "Name \($0)", state: "awake") }
        let asked = try decode { $0.replacingOccurrences(of: "\"asks\":1", with: """
            "asks":1,"says":"Shall I book it?","said_by":"heinzel","said_at":1794787000.5,"question":true,"wants":"","wrote_at":null
            """) }
        precondition(asked.valid(now: now) && asked.roster[0].line == "Shall I book it?" && asked.roster[0].waits(at: now) == true)
        precondition(asked.roster[0].saidAt == 1_794_787_000.5 && asked.roster[1].line == nil)
        for (good, bad) in [("Shall I book it?", String(repeating: "x", count: 201)), ("Shall I book it?", "two\\nlines"),
                            ("\"heinzel\"", "\"stranger\""), ("1794787000.5", "9994787000")] {
            let broken = try decode { $0.replacingOccurrences(of: "\"asks\":1", with: """
                "asks":1,"says":"Shall I book it?","said_by":"heinzel","said_at":1794787000.5
                """).replacingOccurrences(of: good, with: bad) }
            precondition(!broken.valid(now: now), bad)
        }
        let said = #"{"by":"you","words":"Which train?"}"#
        for (talk, good) in [([said, said, said], true), ([said, said, said, said], false),
                             ([said.replacingOccurrences(of: "you", with: "stranger")], false),
                             ([said.replacingOccurrences(of: "train?", with: "\\u0007")], false),
                             ([said.replacingOccurrences(of: "Which train?", with: "")], false)] {
            let told = try decode { $0.replacingOccurrences(of: "\"asks\":1", with: "\"asks\":1,\"talk\":[\(talk.joined(separator: ","))]") }
            precondition(told.valid(now: now) == good && told.roster[0].talk?.count == talk.count, "\(talk)")
        }
        let drawn = WidgetHeinzel(id: id, name: "Old name", state: "awake", activity: "idle", asks: 0, lastApproved: nil,
                                  nextWake: nil, portrait: Data([1]), calm: Data([2]))
        precondition(valid.roster[0].drawn(like: drawn).portrait == Data([2]), "another state takes the face at rest")
        precondition(valid.roster[1].drawn(like: drawn).portrait == Data([1]), "the same state keeps its face")
        precondition(ActivityWidgetData.save(awake: 1, waiting: 0, heinzels: [drawn], entries: rows,
                     workspaceScope: active.scope!, expectedToken: ActivityCatalog.refreshToken(url: url)!,
                     now: now.addingTimeInterval(-600), catalogOverride: catalog))
        let capture = WidgetCredentialCapture(activation: active, credential: credential,
                                              writerToken: ActivityCatalog.refreshToken(url: url)!)
        precondition(ActivityWidgetData.savePartial(valid, capture: capture, now: now, catalogOverride: catalog, clock: { now }))
        let saved = try JSONDecoder().decode(ActivityWidgetData.self, from: catalog.snapshot()!)
        precondition(saved.updatedAt == valid.timestamp && saved.roster.count == 2)
        precondition(saved.roster[0].portrait == Data([2]) && saved.roster[0].name == "Example" && saved.roster[1].portrait == nil)
        precondition(saved.catalogUpdatedAt == now.addingTimeInterval(-600))
        precondition(saved.observationTime(for: id) == valid.timestamp)
        precondition(saved.observationTime(for: "item-58") == now.addingTimeInterval(-600))
        precondition(catalog.search(scope: active.scope!, generation: saved.generation!, offset: 50).count == 11)
        precondition(catalog.find(scope: active.scope!, generation: saved.generation!, id: id)?.name == "Example")
        precondition(catalog.find(scope: active.scope!, generation: saved.generation!, id: newID)?.name == "New arrival")
        precondition(!ActivityWidgetData.savePartial(valid, capture: capture, now: now, catalogOverride: catalog, clock: { now }))
        let freshCapture = WidgetCredentialCapture(activation: active, credential: credential,
                                                   writerToken: ActivityCatalog.refreshToken(url: url)!)
        precondition(!ActivityWidgetData.savePartial(old, capture: freshCapture, now: now, catalogOverride: catalog, clock: { now }))
        let later = try decode { $0.replacingOccurrences(of: "23:59:30Z", with: "23:59:45Z") }
        let expiring = WidgetCredential(endpoint: credential.endpoint, workspaceID: workspace, generation: credential.generation,
                                        token: credential.token, expiresAt: now.addingTimeInterval(10))
        let expiryCapture = WidgetCredentialCapture(activation: active, credential: expiring, writerToken: freshCapture.writerToken)
        precondition(!ActivityWidgetData.savePartial(later, capture: expiryCapture, now: now, catalogOverride: catalog,
                                                    clock: { now.addingTimeInterval(11) }))
        let afterExpiry = try JSONDecoder().decode(ActivityWidgetData.self, from: catalog.snapshot()!)
        precondition(afterExpiry.updatedAt == valid.timestamp)
        print("PASS: widget snapshot version, freshness and data bounds")
    }
}
