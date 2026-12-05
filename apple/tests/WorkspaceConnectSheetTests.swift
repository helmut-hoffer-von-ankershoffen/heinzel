import SwiftUI
import UIKit

/// Renders the failed connect sheet as the app presents it (Mac Catalyst draws the iOS buttons without a simulator)
/// and measures the Retry label against its fill.
@main struct WorkspaceConnectSheetTests {
    static let ink = Color(red: 0.149, green: 0.231, blue: 0.196)
    static let accent = Color(red: 0.188, green: 0.282, blue: 0.227)
    static let surface = Color(red: 0.94, green: 0.96, blue: 0.98)

    struct Bitmap {
        let width: Int, height: Int, rgba: [UInt8]
        func rgb(_ x: Int, _ y: Int) -> [Double] {
            (0..<3).map { Double(rgba[(y * width + x) * 4 + $0]) / 255 }
        }
    }

    static func luminance(_ rgb: [Double]) -> Double {
        let linear = rgb.map { $0 <= 0.03928 ? $0 / 12.92 : pow(($0 + 0.055) / 1.055, 2.4) }
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    }

    static func contrast(_ a: [Double], _ b: [Double]) -> Double {
        let values = [luminance(a), luminance(b)].sorted()
        return (values[1] + 0.05) / (values[0] + 0.05)
    }

    @MainActor static func render(_ view: some View) -> Bitmap {
        let renderer = ImageRenderer(content: view.frame(width: 390).foregroundStyle(ink).tint(accent)
            .background(surface).environment(\.colorScheme, .light))
        renderer.scale = 2
        let image = renderer.uiImage!.cgImage!
        var rgba = [UInt8](repeating: 255, count: image.width * image.height * 4)
        rgba.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: image.width, height: image.height,
                                    bitsPerComponent: 8, bytesPerRow: image.width * 4,
                                    space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        }
        return Bitmap(width: image.width, height: image.height, rgba: rgba)
    }

    /// The best contrast any pixel inside a pill has against the pill's fill: its label.
    static func labelContrast(_ bitmap: Bitmap, isFill: ([Double]) -> Bool) -> Double {
        var xs: [Int] = [], ys: [Int] = []
        // Only long runs count: antialiased text can hit the fill colour, but never for 24 pixels in a row.
        for y in 0..<bitmap.height {
            var run = 0
            for x in 0..<bitmap.width {
                run = isFill(bitmap.rgb(x, y)) ? run + 1 : 0
                if run == 24 { xs.append(contentsOf: (x - 23)...x) }
                if run > 24 { xs.append(x) }
                if run >= 24 { ys.append(y) }
            }
        }
        precondition(xs.count > 1_000, "No button fill in the rendered view")
        let (left, right, top, bottom) = (xs.min()!, xs.max()!, ys.min()!, ys.max()!)
        let height = bottom - top
        let fill = bitmap.rgb(left + 6, top + height / 2)
        precondition(isFill(fill))
        var best = 1.0
        // Inset past the rounded ends, so only the label can differ from the fill.
        for y in (top + height / 5)...(bottom - height / 5) {
            for x in (left + height / 2)...(right - height / 2) {
                best = max(best, contrast(bitmap.rgb(x, y), fill))
            }
        }
        return best
    }

    static func near(_ rgb: [Double], _ target: [Double]) -> Bool {
        zip(rgb, target).allSatisfy { abs($0 - $1) < 0.02 }
    }

    @MainActor static func main() {
        let flow = WorkspaceConnectFlow(address: "https://studio.example", name: "Studio",
                                        phase: .failed("Check that the workspace host is running."))
        let sheet = render(WorkspaceConnectSheet(flow: flow, choose: { _ in
            // The sheet is only drawn: no choice is made.
        }))
        let enabled = labelContrast(sheet) { near($0, [0.188, 0.282, 0.227]) }
        precondition(enabled >= 4.5, "Retry label contrast \(enabled):1 is below 4.5:1")
        print("PASS: the failed sheet's Retry label contrasts with its fill")

        // A disabled button has a light fill: white would vanish on it.
        let button = render(Button("Retry") {
            // Disabled and only drawn: never tapped.
        }.prominentButtonStyle().disabled(true).padding())
        let background = button.rgb(1, 1)
        let disabled = labelContrast(button) { !near($0, background) && luminance($0) > 0.6 }
        precondition(disabled >= 3, "Disabled label contrast \(disabled):1 is below 3:1")
        print("PASS: a disabled prominent button keeps a readable label")
    }
}
