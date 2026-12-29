// Render probe for the Music and Chat widget, compiled into one file with apple/Widgets/HeinzelWidgets.swift
// (its private views are file scope). Fictional roster, the real album metadata and a real album poster.
import AppKit
import ImageIO

/// A link the probe saw laid out: where it goes and where it sits in the widget.
struct ProbeLink: Equatable {
    let url: String
    let frame: CGRect
}

struct ProbeLinks: PreferenceKey {
    static let defaultValue: [ProbeLink] = []
    static func reduce(value: inout [ProbeLink], nextValue: () -> [ProbeLink]) { value += nextValue() }
}

/// ImageRenderer draws SwiftUI.Link as a placeholder; the probe renders the link's label instead and reports the
/// link. ViewThatFits passes on only the preferences of the child it shows, so these are the visible links.
struct Link<Label: View>: View {
    let destination: URL
    let label: Label
    init(destination: URL, @ViewBuilder label: () -> Label) {
        self.destination = destination
        self.label = label()
    }

    var body: some View {
        label.background(GeometryReader { geometry in
            Color.clear.preference(key: ProbeLinks.self,
                                   value: [ProbeLink(url: destination.absoluteString,
                                                     frame: geometry.frame(in: .named("widget")))])
        })
    }
}

@MainActor final class ProbeCapture { var links: [ProbeLink] = [] }

@main @MainActor private struct MusicChatRenderProbe {
    struct Case {
        let name: String
        let family: WidgetFamily
        let size: CGSize
        let entry: MusicChatEntry
        let dark: Bool
        var typeSize: DynamicTypeSize = .large
    }

    // iPad mini (744 x 1133 pt) widget sizes; WidgetKit's default content margin is 16 pt.
    static let large = CGSize(width: 305.5, height: 305.5)
    static let extraLarge = CGSize(width: 634.5, height: 305.5)
    static let cell = 8

    static func cases(now: Date) -> [Case] {
        var music = SoundscapeWidgetState()
        music.title = "Berlin Evening (Extended Version)"
        music.selectedID = "berlin-evening-extended"
        music.playing = true
        music.position = 83
        music.duration = 245
        music.sampledAt = now
        music.repeatMode = "Album"
        music.canNext = true
        music.canPrevious = true
        music.origin = "saved"
        music.phase = "ready"
        music.verified = 12
        music.total = 12
        func heinzel(_ index: Int, _ name: String, _ activity: String, asks: Int = 0, says: String? = nil) -> WidgetHeinzel {
            WidgetHeinzel(id: "hz-" + String(repeating: "0", count: 25) + String(index), name: name, state: "active",
                          activity: activity, asks: asks, lastApproved: nil, nextWake: nil, portrait: nil, says: says,
                          // Midnight: always today and never ahead, whenever the probe runs.
                          saidAt: says == nil ? nil : Calendar.current.startOfDay(for: now).timeIntervalSince1970)
        }
        let roster = [heinzel(1, "Mika", "working", asks: 2), heinzel(2, "Nora", "waiting_for_you", asks: 1, says: "Shall I book the train at 9:12?"),
                      heinzel(3, "Sam", "proud", says: "Dinner for eight is planned."), heinzel(4, "Lea", "stuck"), heinzel(5, "Kai", "working"),
                      heinzel(6, "Otto with a very long name for the row", "asleep"), heinzel(7, "Ida", "idle")]
        var snapshot = ActivityWidgetData(awake: 7, waiting: 1, updatedAt: now.addingTimeInterval(-90), heinzels: roster)
        snapshot.workspaceScope = String(repeating: "a", count: 64)
        snapshot.rosterCount = 11
        let empty = ActivityWidgetData(awake: 0, waiting: 0, updatedAt: now.addingTimeInterval(-60), heinzels: [])
        let states: [(String, MusicChatEntry)] = [
            ("full", MusicChatEntry(date: now, chat: ActivityEntry(date: now, activity: snapshot), music: music)),
            ("empty", MusicChatEntry(date: now, chat: ActivityEntry(date: now, activity: empty), music: nil)),
            ("signedout", MusicChatEntry(date: now, chat: ActivityEntry(date: now, activity: nil, fresh: false,
                                                                          signedOut: true), music: nil)),
        ]
        var result: [Case] = []
        for (family, size, prefix) in [(WidgetFamily.systemLarge, large, "large"), (.systemExtraLarge, extraLarge, "xl")] {
            for (state, entry) in states {
                for dark in [false, true] {
                    result.append(Case(name: "\(prefix)-\(state)-\(dark ? "dark" : "light")", family: family, size: size,
                                       entry: entry, dark: dark))
                }
            }
        }
        return result
    }

    static func widget(_ item: Case, artwork: URL?) -> some View {
        MusicChatView(entry: item.entry, family: item.family, artworkFile: artwork)
            .padding(16)
            .frame(width: item.size.width, height: item.size.height)
            .coordinateSpace(name: "widget")
            .environment(\.dynamicTypeSize, item.typeSize)
    }

    /// The links a laid-out widget shows. Fonts do not grow with Dynamic Type on macOS, but the layout's own
    /// accessibility-size branches do run.
    static func links(_ item: Case, artwork: URL?) -> [ProbeLink] {
        let capture = ProbeCapture()
        let host = NSHostingView(rootView: widget(item, artwork: artwork).onPreferenceChange(ProbeLinks.self) { links in
            MainActor.assumeIsolated { capture.links = links }
        })
        host.frame = CGRect(origin: .zero, size: item.size)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        return capture.links
    }

    /// Visible rows per size, the header and footer links, and nothing laid out outside the widget.
    static func checkLinks(_ item: Case, artwork: URL?) -> [String] {
        let links = links(item, artwork: artwork)
        let chats = links.filter { $0.url.hasPrefix("heinzel://app/chat/") }.count
        let count = { (url: URL) in links.filter { $0.url == url.absoluteString }.count }
        var problems: [String] = []
        let bounds = CGRect(origin: .zero, size: item.size).insetBy(dx: -0.5, dy: -0.5)
        for link in links where !bounds.contains(link.frame) {
            problems.append("\(link.url) at \(link.frame) is outside the widget")
        }
        let state = item.name.split(separator: "-")[1]
        let expectedChats = state == "full" ? (item.family == .systemExtraLarge ? 5 : 2) : 0
        if chats != expectedChats { problems.append("\(chats) chat rows, expected \(expectedChats)") }
        let prompts = count(NativeRoute.writePrompt.url)
        if prompts != 1 { problems.append("\(prompts) New links") }
        if state == "full", count(NativeRoute.chooseHeinzel.url) != 1 { problems.append("no '+N more' link") }
        // Without a Heinzel there is nobody to write to: the workspace is where one is made, or where one signs in.
        if state != "full", count(NativeRoute.workspace.url) != 1 { problems.append("no link to the workspace") }
        let art = links.filter { $0.url.contains("/sound/") }.count
        let expectedArt = item.typeSize.isAccessibilitySize && item.family == .systemLarge ? 2 : 3
        if art != expectedArt { problems.append("\(art) player links, expected \(expectedArt)") }
        return problems.map { "\(item.name): \($0)" }
    }

    /// The full state at the largest accessibility size: large drops the artwork so the chats stay in the widget.
    static func accessibility(now: Date) -> [Case] {
        let full = cases(now: now)
        return full.filter { $0.name == "large-full-light" || $0.name == "xl-full-light" }.map {
            Case(name: $0.name + "-ax5", family: $0.family, size: $0.size, entry: $0.entry, dark: false,
                 typeSize: .accessibility5)
        }
    }

    static func render(_ item: Case, artwork: URL?) -> CGImage {
        let paper = item.dark ? Color(red: 0.10, green: 0.15, blue: 0.13) : Color(red: 0.97, green: 0.95, blue: 0.90)
        let ink = item.dark ? Color(red: 0.96, green: 0.94, blue: 0.88) : Color(red: 0.15, green: 0.23, blue: 0.20)
        let view = widget(item, artwork: artwork)
            .foregroundStyle(ink)
            .clipped()
            .background(paper, in: RoundedRectangle(cornerRadius: 22))
            .environment(\.colorScheme, item.dark ? .dark : .light)
            // ImageRenderer on macOS ignores dynamicTypeSize, so accessibility text sizes need the iOS Simulator.
        let renderer = ImageRenderer(content: view)
        renderer.scale = 2
        guard let image = renderer.cgImage else { fatalError("FAIL render \(item.name)") }
        return image
    }

    /// Mean grey of each cell x cell point square: a coarse fingerprint that moves when the layout moves.
    static func fingerprint(_ image: CGImage, size: CGSize) -> [UInt8] {
        let columns = Int(size.width) / cell, rows = Int(size.height) / cell
        guard let context = CGContext(data: nil, width: columns, height: rows, bitsPerComponent: 8, bytesPerRow: columns,
                                      space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
        else { fatalError("FAIL context") }
        context.interpolationQuality = .medium
        context.draw(image, in: CGRect(x: 0, y: 0, width: columns, height: rows))
        return Array(UnsafeBufferPointer(start: context.data!.assumingMemoryBound(to: UInt8.self), count: columns * rows))
    }

    static func write(_ image: CGImage, to url: URL) {
        guard let destination = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil)
        else { fatalError("FAIL write \(url.path)") }
        CGImageDestinationAddImage(destination, image, nil)
        precondition(CGImageDestinationFinalize(destination))
    }

    static func main() throws {
        // probe ARTWORK GOLDENS [--record] [--out DIRECTORY]
        let arguments = CommandLine.arguments
        let artwork = URL(fileURLWithPath: arguments[1])
        let goldens = URL(fileURLWithPath: arguments[2])
        let record = arguments.contains("--record")
        let out = arguments.firstIndex(of: "--out").map { URL(fileURLWithPath: arguments[$0 + 1]) }
        precondition(NSImage(contentsOf: artwork) != nil, "FAIL the poster fixture does not decode")
        let now = Date.now
        var expected = (try? JSONDecoder().decode([String: Data].self, from: Data(contentsOf: goldens))) ?? [:]
        _ = NSApplication.shared
        var failures: [String] = []
        for item in cases(now: now) + accessibility(now: now) {
            failures += checkLinks(item, artwork: artwork)
        }
        precondition(WidgetChatPanel.Copy.title == "Chats" && WidgetChatPanel.Copy.newChat == "New"
            && WidgetChatPanel.Copy.more(6) == "+6 more" && WidgetChatPanel.Copy.openChats == "Open chats"
            && WidgetChatPanel.Copy.emptyTitle == "No Heinzel yet" && WidgetChatPanel.Copy.signedOutTitle == "Who needs you?")
        for item in cases(now: now) {
            let image = render(item, artwork: artwork)
            precondition(image.width == Int(item.size.width * 2) && image.height == Int(item.size.height * 2))
            if let out { write(image, to: out.appendingPathComponent(item.name + ".png")) }
            let print = fingerprint(image, size: item.size)
            if record {
                expected[item.name] = Data(print)
                continue
            }
            guard let golden = expected[item.name].map(Array.init), golden.count == print.count else {
                failures.append("\(item.name): no golden")
                continue
            }
            let differences = zip(golden, print).map { abs(Int($0) - Int($1)) }
            let mean = Double(differences.reduce(0, +)) / Double(differences.count)
            let moved = Double(differences.filter { $0 > 48 }.count) / Double(differences.count)
            // Font hinting and the relative "Updated" time move a few cells; a moved block or a clipped row moves many.
            if mean > 4 || moved > 0.02 {
                failures.append("\(item.name): mean grey difference \(mean), cells changed \(moved)")
            }
        }
        if record {
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.sortedKeys]
            try encoder.encode(expected).write(to: goldens)
            Swift.print("RECORDED \(expected.count)")
            return
        }
        guard failures.isEmpty else {
            Swift.print("FAIL layout changed:\n" + failures.joined(separator: "\n"))
            exit(1)
        }
        let link = NativeRoute.chatLink(workspace: String(repeating: "a", count: 64), id: "hz-" + String(repeating: "0", count: 26))
        precondition(link.flatMap(NativeRoute.init(url:)) != nil)
        for (scope, id) in [("bad", "hz-" + String(repeating: "0", count: 26)), (String(repeating: "a", count: 64), "../x"),
                            (String(repeating: "a", count: 64), "hz-0 0?x#y")] {
            precondition(NativeRoute.chatLink(workspace: scope, id: id) == nil)
        }
        Swift.print("PASS music and chat renders \(expected.count)")
    }
}
