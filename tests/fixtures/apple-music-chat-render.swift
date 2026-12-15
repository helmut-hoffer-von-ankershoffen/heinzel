// Render probe for the Music and Chat widget, compiled into one file with apple/Widgets/HeinzelWidgets.swift
// (its private views are file scope). Fictional roster, the real album metadata and a real album poster.
import AppKit
import ImageIO

/// ImageRenderer draws SwiftUI.Link as a placeholder; the probe renders the link's label instead.
struct Link<Label: View>: View {
    let label: Label
    init(destination _: URL, @ViewBuilder label: () -> Label) { self.label = label() }
    var body: some View { label }
}

@main @MainActor private struct MusicChatRenderProbe {
    struct Case {
        let name: String
        let family: WidgetFamily
        let size: CGSize
        let entry: MusicChatEntry
        let dark: Bool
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
        func heinzel(_ index: Int, _ name: String, _ activity: String, asks: Int = 0) -> WidgetHeinzel {
            WidgetHeinzel(id: "hz-" + String(repeating: "0", count: 25) + String(index), name: name, state: "active",
                          activity: activity, asks: asks, lastApproved: nil, nextWake: nil, portrait: nil)
        }
        let roster = [heinzel(1, "Mika", "working", asks: 2), heinzel(2, "Nora", "waiting_for_you", asks: 1),
                      heinzel(3, "Sam", "proud"), heinzel(4, "Lea", "stuck"), heinzel(5, "Kai", "working"),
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

    static func render(_ item: Case, artwork: URL?) -> CGImage {
        let paper = item.dark ? Color(red: 0.10, green: 0.15, blue: 0.13) : Color(red: 0.97, green: 0.95, blue: 0.90)
        let ink = item.dark ? Color(red: 0.96, green: 0.94, blue: 0.88) : Color(red: 0.15, green: 0.23, blue: 0.20)
        let view = MusicChatView(entry: item.entry, family: item.family, artworkFile: artwork)
            .foregroundStyle(ink)
            .padding(16)
            .frame(width: item.size.width, height: item.size.height)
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
        var failures: [String] = []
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
