import AppKit
import SwiftUI

/// Renders the start screen's brand, heading and one row and measures where their ink lands.
@MainActor struct Raster {
    let width: Int
    let height: Int
    let rgba: [UInt8]

    /// The picture of `view` on white. An overloaded Mac can hand back one it never drew: transparent all over, where a
    /// drawn one is opaque. Only such a picture is asked for again, so ink that a drawn one lacks still fails at once.
    init(_ view: some View, width: CGFloat, height: CGFloat) {
        for asked in 1...Self.most {
            let renderer = ImageRenderer(content: view.frame(width: width, height: height)
                .background(.white).environment(\.colorScheme, .light))
            renderer.scale = 2
            let image = renderer.cgImage!
            var rgba = [UInt8](repeating: 0, count: image.width * image.height * 4)
            rgba.withUnsafeMutableBytes { buffer in
                let context = CGContext(data: buffer.baseAddress, width: image.width, height: image.height,
                                        bitsPerComponent: 8, bytesPerRow: image.width * 4,
                                        space: CGColorSpaceCreateDeviceRGB(),
                                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
                context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
            }
            if stride(from: 3, to: rgba.count, by: 4).contains(where: { rgba[$0] > 0 }) {
                if asked > 1 { print("NOTE: drawn at picture \(asked), the ones before were never drawn") }
                self.width = image.width
                self.height = image.height
                self.rgba = rgba
                return
            }
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.05))
        }
        preconditionFailure("No picture was drawn in \(Self.most) tries: each was transparent, without even its white background")
    }

    private static let most = 50

    /// Ink: any pixel clearly darker than the white background. Rows are top-down.
    func ink(x: Int, y: Int) -> Bool {
        let offset = (y * width + x) * 4
        return Int(rgba[offset]) + Int(rgba[offset + 1]) + Int(rgba[offset + 2]) < 600
    }

    func bounds(xs: Range<Int>, ys: Range<Int>) -> (minX: Int, maxX: Int, minY: Int, maxY: Int)? {
        var box: (Int, Int, Int, Int)?
        for y in ys where y < height { for x in xs where x < width && ink(x: x, y: y) {
            box = box.map { (min($0.0, x), max($0.1, x), min($0.2, y), max($0.3, y)) } ?? (x, x, y, y)
        } }
        return box.map { (minX: $0.0, maxX: $0.1, minY: $0.2, maxY: $0.3) }
    }
}

@main struct WorkspaceStartAlignmentTests {
    @MainActor static func verifyActions() {
        for size in [DynamicTypeSize.medium, .xxxLarge, .accessibility2] {
            let width: CGFloat = 390
            let view = VStack(spacing: 0) {
                WorkspaceDirectoryHeading {
                    Image(systemName: "plus").font(.body.weight(.medium)).foregroundStyle(.black)
                        .frame(width: WorkspaceDirectoryMetrics.actionSize, height: WorkspaceDirectoryMetrics.actionSize)
                }
                .frame(height: 120)
                WorkspaceDirectoryRow(name: "Ivy", state: .online, version: "0.9.58", busy: false,
                                      open: {}, perform: { _ in })
                    .foregroundStyle(.black)
                    .frame(height: 140)
            }
            .environment(\.dynamicTypeSize, size)
            let raster = Raster(view, width: width, height: 260)
            let actionColumns = (raster.width - 140)..<raster.width
            guard let plus = raster.bounds(xs: actionColumns, ys: 0..<240),
                  let minus = raster.bounds(xs: actionColumns, ys: 240..<520) else {
                preconditionFailure("\(size): no action glyph rendered")
            }
            let plusCenter = Double(plus.minX + plus.maxX) / 2
            let minusCenter = Double(minus.minX + minus.maxX) / 2
            precondition(abs(plusCenter - minusCenter) <= 2,
                         "\(size): + centred at \(plusCenter / 2) pt, - at \(minusCenter / 2) pt")
            print("PASS: + and - share one vertical axis at \(size)")
        }
    }

    @MainActor static func verifyBrand(logo path: String) {
        guard let image = NSImage(contentsOfFile: path) else { preconditionFailure("Missing logo at \(path)") }
        let width: CGFloat = 390
        let logoPoints = 84
        let view = VStack(alignment: .leading, spacing: 0) {
            WorkspaceBrandHeader(logo: Image(nsImage: image), tagline: "Durable agents for a small team,\nlike elves.",
                                 compact: true, muted: .gray)
                .foregroundStyle(.black).frame(height: 120)
            WorkspaceDirectoryHeading { EmptyView() }.foregroundStyle(.black).frame(height: 60)
        }
        let raster = Raster(view, width: width, height: 180)
        let logoColumns = 0..<((Int(WorkspaceDirectoryMetrics.leadingInset) + logoPoints - 4) * 2)
        guard let logo = raster.bounds(xs: logoColumns, ys: 0..<240),
              let title = raster.bounds(xs: ((Int(WorkspaceDirectoryMetrics.leadingInset) + logoPoints + 6) * 2)..<raster.width, ys: 0..<240),
              let heading = raster.bounds(xs: 0..<raster.width, ys: 240..<360) else {
            preconditionFailure("The brand or heading did not render")
        }
        // Leading: logo ink on the rows' leading inset, like the Workspaces heading.
        precondition(abs(logo.minX - heading.minX) <= 4,
                     "Logo ink starts at \(Double(logo.minX) / 2) pt, heading at \(Double(heading.minX) / 2) pt")
        let logoCenter = Double(logo.minY + logo.maxY) / 2
        let titleCenter = Double(title.minY + title.maxY) / 2
        precondition(abs(logoCenter - titleCenter) <= 3,
                     "Logo ink centred at \(logoCenter / 2) pt, title block at \(titleCenter / 2) pt")
        print("PASS: the logo ink and title block share a centre and the rows' leading inset")
    }

    @MainActor static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        verifyActions()
        verifyBrand(logo: CommandLine.arguments[1])
    }
}
