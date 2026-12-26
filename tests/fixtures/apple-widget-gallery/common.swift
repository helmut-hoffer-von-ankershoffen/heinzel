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

@MainActor func draw(_ shots: [Shot], out: URL) {
    for shot in shots {
        for dark in shot.bare ? [true] : [false, true] {
            let ownColours = shot.mode == .fullColor && !shot.bare
            let paper = shot.bare ? Color(red: 0.12, green: 0.14, blue: 0.18) : ownColours
                ? (dark ? Color(red: 0.10, green: 0.15, blue: 0.13) : Color(red: 0.97, green: 0.95, blue: 0.90))
                : Color(white: dark ? 0.16 : 0.42)
            let view = shot.view
                .padding(shot.size.height < 100 ? 0 : 16)
                .frame(width: shot.size.width, height: shot.size.height)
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
    }
    print("DREW \(shots.count)")
}
