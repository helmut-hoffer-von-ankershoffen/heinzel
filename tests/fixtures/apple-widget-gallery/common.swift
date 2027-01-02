// The common part of the widget gallery, compiled into one file with apple/Widgets/HeinzelWidgets.swift (its views are
// private to that file). ImageRenderer draws SwiftUI.Link as a placeholder and WidgetKit's family can't be set from
// outside, so the gallery brings its own of both. Everybody in it is made up.
import ImageIO

struct ProbeLink: Equatable {
    let url: String
    let frame: CGRect
}

struct ProbeLinks: PreferenceKey {
    static let defaultValue: [ProbeLink] = []
    static func reduce(value: inout [ProbeLink], nextValue: () -> [ProbeLink]) { value += nextValue() }
}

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

struct ProbeSpoken: PreferenceKey {
    static let defaultValue: [String] = []
    static func reduce(value: inout [String], nextValue: () -> [String]) { value += nextValue() }
}

extension View {
    func probeLabel(_ words: String) -> some View {
        accessibilityLabel(words).background(Color.clear.preference(key: ProbeSpoken.self, value: [words]))
    }

    func probeValue(_ words: String) -> some View {
        accessibilityValue(words).background(Color.clear.preference(key: ProbeSpoken.self, value: [words]))
    }
}

struct ProbeTaps: PreferenceKey {
    static let defaultValue: [String] = []
    static func reduce(value: inout [String], nextValue: () -> [String]) { value += nextValue() }
}

/// What a tap beside every link opens, and the only tap a small card has.
extension View {
    func probeTap(_ url: URL?) -> some View { preference(key: ProbeTaps.self, value: url.map { [$0.absoluteString] } ?? []) }
}

private struct FamilyKey: EnvironmentKey { static let defaultValue = WidgetFamily.systemSmall }
private struct ContainerKey: EnvironmentKey { static let defaultValue = true }
extension EnvironmentValues {
    var probeFamily: WidgetFamily {
        get { self[FamilyKey.self] }
        set { self[FamilyKey.self] = newValue }
    }
    var probeContainer: Bool {
        get { self[ContainerKey.self] }
        set { self[ContainerKey.self] = newValue }
    }
}

nonisolated(unsafe) var facesDirectory = ""

@MainActor func crewImage() -> Image {
    #if os(macOS)
    Image(nsImage: NSImage(contentsOfFile: facesDirectory + "/crew.png")!)
    #else
    Image(uiImage: UIImage(contentsOfFile: facesDirectory + "/crew.png")!)
    #endif
}

struct Shot {
    let name: String
    let family: WidgetFamily
    let size: CGSize
    let view: AnyView
    var mode = WidgetRenderingMode.fullColor
    /// False on the Lock Screen and in StandBy, where the system takes the card's background away.
    var container = true

    var bare: Bool { size.height < 100 || !container }
}

private final class Found {
    var links: [ProbeLink] = []
    var taps: [String] = []
    var spoken: [String] = []
}

/// One PNG for each shot, and `links.json`: what a tap opens, first the card's own address, then each link in it. All
/// links lie inside the card.
@MainActor func draw(_ shots: [Shot], out: URL) {
    var opens: [String: [String]] = [:]
    var speech: [String: [String]] = [:]
    for shot in shots {
        let found = Found()
        for dark in shot.bare ? [true] : [false, true] {
            let ownColours = shot.mode == .fullColor && !shot.bare
            let paper = shot.bare ? Color(red: 0.12, green: 0.14, blue: 0.18) : ownColours
                ? (dark ? Color(red: 0.10, green: 0.15, blue: 0.13) : Color(red: 0.97, green: 0.95, blue: 0.90))
                : Color(white: dark ? 0.16 : 0.42)
            let view = shot.view
                .padding(shot.size.height < 100 ? 0 : 16)
                .frame(width: shot.size.width, height: shot.size.height)
                .coordinateSpace(.named("widget"))
                .onPreferenceChange(ProbeLinks.self) { links in MainActor.assumeIsolated { found.links = links } }
                .onPreferenceChange(ProbeSpoken.self) { words in MainActor.assumeIsolated { found.spoken = words } }
                .onPreferenceChange(ProbeTaps.self) { taps in MainActor.assumeIsolated { found.taps = taps } }
                .clipped()
                .foregroundStyle(ownColours ? Color.primary : Color.white)
                .background(paper, in: RoundedRectangle(cornerRadius: shot.size.height < 100 ? 8 : 24))
                .environment(\.probeFamily, shot.family)
                .environment(\.probeContainer, !shot.bare)
                .environment(\.widgetRenderingMode, shot.mode)
                .environment(\.colorScheme, dark || !ownColours ? .dark : .light)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            let file = out.appendingPathComponent("\(shot.name)-\(dark ? "dark" : "light").png")
            guard let image = renderer.cgImage,
                  let target = CGImageDestinationCreateWithURL(file as CFURL, "public.png" as CFString, 1, nil)
            else { fatalError("FAIL \(shot.name)") }
            CGImageDestinationAddImage(target, image, nil)
            precondition(CGImageDestinationFinalize(target))
        }
        // WidgetKit leaves open which of two would count.
        guard found.taps.count < 2 else { fatalError("FAIL \(shot.name) has two addresses: \(found.taps)") }
        let card = CGRect(origin: .zero, size: shot.size).insetBy(dx: -0.5, dy: -0.5)
        for link in found.links where !card.contains(link.frame) { fatalError("FAIL \(shot.name): \(link) is outside") }
        if shot.name.hasPrefix("write-") {
            for (index, link) in found.links.enumerated() {
                precondition(link.frame.width >= 24 && link.frame.height >= 30, "Unusable target on \(shot.name): \(link)")
                for next in found.links.dropFirst(index + 1) {
                    precondition(!link.frame.intersects(next.frame), "Overlapping targets on \(shot.name)")
                }
            }
        }
        speech[shot.name] = found.spoken
        opens[shot.name] = found.taps + found.links.map(\.url)
    }
    do { try JSONEncoder().encode(opens).write(to: out.appendingPathComponent("links.json")) } catch { fatalError("FAIL \(error)") }
    do { try JSONEncoder().encode(speech).write(to: out.appendingPathComponent("speech.json")) } catch { fatalError("FAIL \(error)") }
    print("DREW \(shots.count)")
}
