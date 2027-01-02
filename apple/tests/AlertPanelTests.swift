// Offscreen probe of the Mac's alert window (ADR 0245): what it asks hz, the 700 ms, its three answers, when it stays
// away and what others may read, through a made-up hz. With a second argument it also writes pictures of the window's
// content into that directory. A plain binary: no app bundle, no network, no window on screen. From the repository root:
//
//   xcrun swiftc -parse-as-library -swift-version 6 apple/Shared/AttentionState.swift apple/Shared/AttentionClient.swift \
//     apple/Shared/DeviceActionSigner.swift apple/Shared/PushPayload.swift apple/App/CountdownPanel.swift \
//     apple/App/CountdownSound.swift apple/App/AlertMarkup.swift apple/App/AlertPanel.swift apple/tests/AlertPanelTests.swift \
//     -o apple/.build/alert-panel-tests
//   apple/.build/alert-panel-tests [snapshot-directory]
#if os(macOS)
import AppKit
import SwiftUI
import WebKit

/// Answers as hz would, from memory.
@MainActor
final class MadeUpHz {
    var up: [[String: Any]] = []
    var reachable = true
    var asked: [(path: String, body: [String: Any], post: Bool)] = []
    var opened: [String] = []
    var veiled = false
    var meeting = false
    var present = true
    var hidesTitles = false
    var now = Date(timeIntervalSince1970: 1_800_000_000)

    func answer(_ path: String, _ body: String?, _ post: Bool) -> Data? {
        let said = body.flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] } ?? [:]
        asked.append((path, said, post))
        guard reachable else { return nil }
        if path == "/api/heinzel/press-alert-button" {
            up[0]["counts"] = ["values": [3], "version": 1] as [String: Any]
        }
        if path == "/api/heinzel/answer-alerts" {
            let ids = (said["alert_ids"] as? [String] ?? []) + (said["also_later"] as? [String] ?? [])
            guard Set(ids).isSubset(of: Set(up.compactMap { $0["alert_id"] as? String })) else { return nil }
            up.removeAll { ids.contains($0["alert_id"] as? String ?? "") }
        }
        return try? JSONSerialization.data(withJSONObject: ["up": up, "next": NSNull(), "hide_titles": hidesTitles])
    }

    func model() -> AlertModel {
        AlertModel(wiring: AlertWiring(request: { self.answer($0, $1, $2) }, open: { self.opened.append($0) },
                                       veiled: { self.veiled }, waits: { self.meeting }, present: { self.present }),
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
        await counterPress()
        await customSnooze()
        await dressed()
        await opening()
        await staysAway()
        await openingUnanswered()
        await hiddenByTheSetting()
        await unseen()
        try await othersRead()
        try await staticMarkup()
        await tallList()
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

    @MainActor static let water: [String: Any] = [
        "detail": "", "show_open": true, "choose_snooze": false,
        "counters": [["label":"Glasses", "buttons":[
            ["label":"Drink","by":1,"mode":"add"], ["label":"Reset","by":0,"mode":"set"]
        ]]]
    ]

    @MainActor static func counterPress() async {
        let hz = MadeUpHz()
        let model = hz.model()
        var one = MadeUpHz.alert("one.version")
        one["screen"] = water
        one["counts"] = ["values":[2],"version":0] as [String:Any]
        hz.up = [one]
        await model.refresh()
        let first = model.up[0]
        precondition(first.screen?.counters?.first?.buttons.map(\.title) == ["Drink +1", "Reset =0"])
        await model.count(first, counter: 0, button: 0)
        wake(hz, model)
        hz.veiled = true
        await model.count(first, counter: 0, button: 0)
        hz.veiled = false
        model.tick()
        precondition(!model.ready)
        wake(hz, model)
        await model.count(first, counter: 1, button: 0)
        await model.count(first, counter: 0, button: 0)
        await model.count(first, counter: 0, button: 0)
        let presses = hz.asked.filter { $0.path.hasSuffix("/press-alert-button") }
        precondition(presses.count == 1 && presses.first?.body["version"] as? Int == 0)
        precondition(model.up.first?.counts?.values == [3] && hz.answers.isEmpty)
    }

    @MainActor static func customSnooze() async {
        let hz = MadeUpHz()
        let model = hz.model()
        var one = MadeUpHz.alert("one.version")
        one["screen"] = ["detail": "Stretch now", "show_open": false, "choose_snooze": true] as [String: Any]
        hz.up = [one]
        await model.refresh()
        let first = model.up[0]
        precondition(first.screen?.detail == "Stretch now")
        await model.snooze(first, minutes: 5)
        wake(hz, model)
        await model.open(first)
        await model.snooze(first, minutes: 60)
        hz.veiled = true
        await model.snooze(first, minutes: 5)
        precondition(hz.answers.isEmpty && model.shown.isEmpty)
        hz.veiled = false
        one["alert_id"] = "two.version"
        hz.up = [one]
        await model.refresh()
        wake(hz, model)
        await model.snooze(first, minutes: 5)
        precondition(hz.answers.isEmpty)
        await model.snooze(model.up[0], minutes: 15)
        precondition(hz.answers == [["later", "two.version"]])
        precondition(hz.asked.last?.body["minutes"] as? Int == 15)
    }

    @MainActor static func opening() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a"), MadeUpHz.alert("b", opens: "artifact:x")]
        await model.refresh()
        precondition(model.up[1].openWords == "Open")
        wake(hz, model)
        await model.open(model.up[0])
        precondition(hz.answers == [["open", "a"]] && hz.opened == ["/heinzel/topic/mood"])
        precondition(hz.asked.last?.body["also_later"] as? [String] == ["b"])
        precondition(!model.windowShown)
        for changed in [0, 1] {
            hz.up = [MadeUpHz.alert("a"), MadeUpHz.alert("b")]
            await model.refresh()
            wake(hz, model)
            hz.up[changed]["alert_id"] = "new.version"
            hz.asked.removeAll()
            hz.opened.removeAll()
            await model.open(model.up[0])
            precondition(hz.answers == [["open", "a"]] && hz.opened.isEmpty && hz.up.count == 2)
            precondition(hz.asked.last?.body["also_later"] as? [String] == ["b"])
        }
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
        wake(hz, model)
        precondition(model.ready)
        // Back from the lock screen the buttons rest again.
        model.locked = false
        model.tick()
        precondition(model.windowShown && !model.ready)
        await model.say(.gotIt)
        precondition(hz.answers.isEmpty)
        hz.veiled = true
        model.tick()
        precondition(model.veiled && model.windowShown)
    }

    @MainActor static func openingUnanswered() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a")]
        await model.refresh()
        wake(hz, model)
        hz.reachable = false
        await model.open(model.up[0])
        precondition(hz.answers == [["open", "a"]] && hz.opened.isEmpty && model.windowShown && !model.busy)
    }

    /// Every part somebody chose reaches the drawing, and nothing but the values it knows.
    @MainActor static func dressed() async {
        let hz = MadeUpHz()
        let model = hz.model()
        var alert = MadeUpHz.alert("a")
        alert["appearance"] = ["age": "old", "build": "slim", "beard": "long", "hat": "blue", "shirt": "rose",
                               "hat_kind": "cap", "hair": "grey", "hair_style": "curls", "pattern": "stripes",
                               "trousers": "<script>", "boots": "red", "accessories": ["glasses", "monocle"]] as [String: Any]
        hz.up = [alert]
        await model.refresh()
        let look = model.up[0].look
        precondition(look.parts == ["hat_kind": "cap", "hair": "grey", "hair_style": "curls", "pattern": "stripes",
                                    "boots": "red"], "\(String(describing: look.parts))")
        precondition(look.accessories == ["glasses"] && look.hat == "blue")
    }

    /// The countdown has read nothing, or is off: the setting comes with the alerts.
    @MainActor static func hiddenByTheSetting() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a")]
        hz.hidesTitles = true
        await model.refresh()
        precondition(model.windowShown && model.veiled && model.shown.isEmpty)
        model.tick()
        precondition(model.veiled)
        hz.hidesTitles = false
        await model.refresh()
        precondition(!model.veiled && model.shown.count == 1)
    }

    /// Nobody at the Mac: the notice stays open, so a phone still gets it.
    @MainActor static func unseen() async {
        let hz = MadeUpHz()
        let model = hz.model()
        hz.up = [MadeUpHz.alert("a", notice: "n1")]
        hz.present = false
        await model.refresh()
        precondition(model.windowShown && !hz.asked.contains { $0.path.hasPrefix("/api/system/notify") })
        hz.present = true
        await model.acknowledge()
        precondition(hz.asked.contains { $0.path == "/api/system/notify/ack?ids=n1" })
    }

    /// The window's picture before others is the same whatever the private words are.
    @MainActor static func othersRead() async throws {
        func look(_ alerts: [[String: Any]], veiled: Bool) async -> (heading: String, picture: Data) {
            let hz = MadeUpHz()
            hz.up = alerts
            hz.veiled = veiled
            let model = hz.model()
            await model.refresh()
            wake(hz, model)
            return (model.heading, picture(model, .light))
        }
        let one = [MadeUpHz.alert("a")]
        var secret = MadeUpHz.alert("a", title: "Salaries", line: "a secret", writer: "Somebody")
        secret["screen"] = ["detail": "Private detail", "show_open": false, "choose_snooze": true] as [String: Any]
        let other = [secret]
        let two = one + [MadeUpHz.alert("b", title: "Price", writer: nil)]
        let others = other + [MadeUpHz.alert("b", title: "Another", line: "more secrets", writer: nil)]
        for (plain, secret, heading) in [(one, other, "Helmi has something for you"),
                                         (two, others, "Helmi has something for you")] {
            let first = await look(plain, veiled: true)
            let second = await look(secret, veiled: true)
            precondition(first.heading == heading && second.heading == heading)
            precondition(first.picture == second.picture)
            let seen = await look(plain, veiled: false)
            let told = await look(secret, veiled: false)
            precondition(seen.picture != told.picture)
        }
        let seen = await look(two, veiled: false)
        precondition(seen.heading == "2 things you asked to be alerted to")
    }

    @MainActor static func tallList() async {
        _ = NSApplication.shared
        let hz = MadeUpHz()
        var long = MadeUpHz.alert("a")
        let words = String(repeating: "words that fill more than one line of the window ", count: 4)
        long["line"] = words
        long["before"] = (1...6).map { ["writer": "Nele", "line": words, "at": "2027-01-15T08:0\($0):00Z"] }
        hz.up = [long]
        let model = hz.model()
        await model.refresh()
        let height = NSHostingView(rootView: AlertView(model: model)).fittingSize.height
        precondition(height > AlertView.listHeight && height < AlertView.listHeight + 300, "\(height)")
    }

    @MainActor static func picture(_ model: AlertModel, _ scheme: ColorScheme, art: CountdownArt = .shared) -> Data {
        let renderer = ImageRenderer(content: AlertView(model: model, art: art).environment(\.colorScheme, scheme))
        renderer.scale = 2
        guard let image = renderer.cgImage,
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
        else { preconditionFailure("no picture") }
        return png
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

    @MainActor static func staticMarkup() async throws {
        let fixture = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "fixtures/alert-report.html")
        let html = try String(contentsOf: fixture, encoding: .utf8)
        let navigation = AlertMarkup.Navigation()
        let view = AlertMarkup.makeView(navigation, html: html)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 180), styleMask: .borderless,
                              backing: .buffered, defer: false)
        window.contentView = view
        precondition(!view.configuration.websiteDataStore.isPersistent)
        precondition(!view.configuration.defaultWebpagePreferences.allowsContentJavaScript)
        let expected = "document.querySelector('img')?.naturalWidth === 64 && !!document.querySelector('svg polyline') && document.querySelectorAll('table tr').length === 3"
        var ready = false
        for _ in 0..<100 {
            if (try? await view.evaluateJavaScript(expected)) as? Bool == true { ready = true; break }
            try await Task.sleep(for: .milliseconds(50))
        }
        precondition(ready, "The native report should display its image, chart and table")
        if CommandLine.arguments.count > 1 {
            let picture = try await view.takeSnapshot(configuration: nil)
            let bitmap = NSBitmapImageRep(data: picture.tiffRepresentation!)!
            let file = URL(filePath: CommandLine.arguments[1]).appending(path: "native-report.png")
            try bitmap.representation(using: .png, properties: [:])!.write(to: file)
        }
        withExtendedLifetime(window) {}
        withExtendedLifetime(navigation) {}
    }

    @MainActor static func pictures(_ directory: URL) async throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let script = ProcessInfo.processInfo.environment["HEINZEL_ARTWORK"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) }
        let art = CountdownArt(script: script ?? "")
        let one = [MadeUpHz.alert("a")]
        let two = one + [MadeUpHz.alert("b", title: "Open pull requests", line: "None merged in the last hour.", writer: nil, opens: "chat")]
        var custom = MadeUpHz.alert("timer.version", title: "Time's up", line: "Focus time is over.", writer: nil)
        custom["screen"] = ["detail": "Stand up and stretch before your next session.", "show_open": false,
                            "choose_snooze": true] as [String: Any]
        var counting = MadeUpHz.alert("timer.count", title: "Time for water", line: "", writer: nil)
        counting["screen"] = water
        counting["counts"] = ["values":[2],"version":0] as [String:Any]
        for (name, alerts, veiled) in [("count", [counting], false), ("custom", [custom], false), ("one", one, false), ("two", two, false), ("veiled", one, true)] {
            for scheme in [ColorScheme.light, .dark] {
                let hz = MadeUpHz()
                hz.up = alerts
                hz.veiled = veiled
                let model = hz.model()
                await model.refresh()
                wake(hz, model)
                try picture(model, scheme, art: art)
                    .write(to: directory.appending(path: "alert-\(name)-\(scheme == .dark ? "dark" : "light").png"))
            }
        }
    }
}
#endif
