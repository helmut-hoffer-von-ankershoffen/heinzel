// Offscreen probe of the Mac's alert window (ADR 0245): what it asks hz, the 700 ms, its three answers, when it stays
// away and what others may read, through a made-up hz. With a second argument it also writes pictures of the window's
// content into that directory. A plain binary: no app bundle, no network, no window on screen. From the repository root:
//
//   xcrun swiftc -parse-as-library -swift-version 6 apple/Shared/AttentionState.swift apple/Shared/AttentionClient.swift \
//     apple/Shared/DeviceActionSigner.swift apple/Shared/PushPayload.swift apple/App/CountdownPanel.swift \
//     apple/App/CountdownSound.swift apple/App/AlertPanel.swift apple/tests/AlertPanelTests.swift \
//     -o apple/.build/alert-panel-tests
//   apple/.build/alert-panel-tests [snapshot-directory]
#if os(macOS)
import AppKit
import SwiftUI

/// Answers as hz would, from memory.
@MainActor
final class MadeUpHz {
    var up: [[String: Any]] = []
    var reachable = true
    var asked: [(path: String, body: [String: Any], post: Bool)] = []
    var opened: [String] = []
    var veiled = false
    var meeting = false
    var now = Date(timeIntervalSince1970: 1_800_000_000)

    func answer(_ path: String, _ body: String?, _ post: Bool) -> Data? {
        let said = body.flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] } ?? [:]
        asked.append((path, said, post))
        guard reachable else { return nil }
        if path == "/api/heinzel/answer-alerts" {
            let ids = said["alert_ids"] as? [String] ?? []
            up.removeAll { ids.contains($0["alert_id"] as? String ?? "") }
        }
        return try? JSONSerialization.data(withJSONObject: ["up": up, "next": NSNull()])
    }

    func model() -> AlertModel {
        AlertModel(wiring: AlertWiring(request: { self.answer($0, $1, $2) }, open: { self.opened.append($0) },
                                       veiled: { self.veiled }, waits: { self.meeting }),
                   clock: { self.now })
    }

    var answers: [[String]] {
        asked.filter { $0.path == "/api/heinzel/answer-alerts" }
            .map { [$0.body["answer"] as? String ?? ""] + ($0.body["alert_ids"] as? [String] ?? []) }
    }

    static func alert(_ id: String, title: String = "#mood", line: String = "a bit tired, but content",
                      writer: String? = "Nele", opens: String = "topic:mood", notice: String? = nil) -> [String: Any] {
        ["alert_id": id, "name": "Helmi", "session_id": "made-up", "title": title, "line": line,
         "writer": writer.map { $0 as Any } ?? NSNull(), "opens": opens, "route": "/heinzel/topic/mood",
         "at": "2027-01-15T08:00:00.250000Z", "notice": notice.map { $0 as Any } ?? NSNull(), "before": [[String: Any]](),
         "more": 0, "appearance": ["age": "grown", "build": "regular", "beard": NSNull(), "hat": "teal",
                                   "shirt": NSNull(), "accessories": [String]()]]
    }
}

@main
struct AlertPanelTests {
    @MainActor static func main() async throws {
        await shieldAndAnswers()
        await opening()
        await staysAway()
        await lostHz()
        window()
        if CommandLine.arguments.count > 1 { try await pictures(URL(filePath: CommandLine.arguments[1])) }
        print("alert panel probe passed")
    }

    @MainActor static func wake(_ hz: MadeUpHz, _ model: AlertModel) {
        hz.now += AlertModel.shield
        model.tick()
    }

    @MainActor static func shieldAndAnswers() async {
        let hz = MadeUpHz()
        let model = hz.model()
        await model.refresh()
        precondition(!model.windowShown)
        hz.up = [MadeUpHz.alert("a", notice: "n1"), MadeUpHz.alert("b", title: "Price", writer: nil, opens: "chat")]
        await model.refresh()
        precondition(model.windowShown && !model.ready && model.up.count == 2)
        precondition(model.up[1].openWords == "Open the talk" && !model.up[0].moment.isEmpty)
        // The notice is acknowledged once.
        await model.refresh()
        precondition(hz.asked.filter { $0.path == "/api/system/notify/ack?ids=n1" && $0.post }.count == 1)
        // No press counts before 700 ms.
        await model.say(.gotIt)
        await model.open(model.up[0])
        precondition(hz.answers.isEmpty && hz.opened.isEmpty)
        wake(hz, model)
        await model.say(.later)
        precondition(hz.answers == [["later", "a", "b"]] && !model.windowShown)
        hz.up = [MadeUpHz.alert("c")]
        await model.refresh()
        precondition(!model.ready)
        wake(hz, model)
        // Another piece under the same key moves the buttons: they rest again.
        var more = MadeUpHz.alert("c")
        more["at"] = "2027-01-15T08:01:00Z"
        hz.up = [more]
        await model.refresh()
        precondition(!model.ready)
        wake(hz, model)
        await model.say(.gotIt)
        precondition(hz.answers.last == ["got-it", "c"] && !model.windowShown)
    }

    @MainActor static func opening() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a"), MadeUpHz.alert("b", opens: "artifact:x")]
        await model.refresh()
        precondition(model.up[1].openWords == "Open")
        wake(hz, model)
        await model.open(model.up[0])
        precondition(hz.answers == [["later", "b"], ["open", "a"]] && hz.opened == ["/heinzel/topic/mood"])
        precondition(!model.windowShown)
    }

    @MainActor static func staysAway() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a", notice: "n1")]
        hz.meeting = true
        await model.refresh()
        precondition(!model.windowShown && !hz.asked.contains { $0.path.hasPrefix("/api/system/notify") })
        hz.meeting = false
        model.tick()
        precondition(model.windowShown && !model.ready)
        model.locked = true
        precondition(!model.windowShown)
        model.locked = false
        hz.veiled = true
        model.tick()
        precondition(model.veiled && model.windowShown)
    }

    @MainActor static func lostHz() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a")]
        await model.refresh()
        hz.reachable = false
        for _ in 1..<AlertModel.lost { await model.refresh() }
        precondition(model.windowShown)
        await model.refresh()
        precondition(!model.windowShown)
    }

    @MainActor static func window() {
        _ = NSApplication.shared
        let window = AlertWindow()
        precondition(window.level == .statusBar && window.canBecomeKey && !window.canBecomeMain)
        precondition(window.styleMask.contains(.nonactivatingPanel))
        precondition(window.collectionBehavior.isSuperset(of: [.canJoinAllSpaces, .fullScreenAuxiliary]))
        var escapes = 0
        window.escape = { escapes += 1 }
        window.cancelOperation(nil)
        precondition(escapes == 1)
    }

    @MainActor static func pictures(_ directory: URL) async throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let script = ProcessInfo.processInfo.environment["HEINZEL_ARTWORK"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) }
        let art = CountdownArt(script: script ?? "")
        let one = [MadeUpHz.alert("a")]
        let two = one + [MadeUpHz.alert("b", title: "Open pull requests", line: "None merged in the last hour.", writer: nil, opens: "chat")]
        for (name, alerts, veiled) in [("one", one, false), ("two", two, false), ("veiled", one, true)] {
            for scheme in [ColorScheme.light, .dark] {
                let hz = MadeUpHz()
                hz.up = alerts
                hz.veiled = veiled
                let model = hz.model()
                await model.refresh()
                wake(hz, model)
                let renderer = ImageRenderer(content: AlertView(model: model, art: art).environment(\.colorScheme, scheme))
                renderer.scale = 2
                guard let image = renderer.cgImage,
                      let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
                else { preconditionFailure("no picture") }
                try png.write(to: directory.appending(path: "alert-\(name)-\(scheme == .dark ? "dark" : "light").png"))
            }
        }
    }
}
#endif
