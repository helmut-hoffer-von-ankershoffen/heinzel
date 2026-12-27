import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

// No real picture of a screen: a small script stands in for `screencapture`, and the picture is made up.
private func fail(_ words: String) -> Never {
    FileHandle.standardError.write(Data("FAIL: \(words)\n".utf8))
    exit(1)
}
private func check(_ right: Bool, _ words: String) { if !right { fail(words) } }

private func madeUp() -> CGImage {
    let paint = CGContext(data: nil, width: 40, height: 30, bitsPerComponent: 8, bytesPerRow: 0,
                          space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    paint.setFillColor(CGColor(red: 0.2, green: 0.5, blue: 0.3, alpha: 1))
    paint.fill(CGRect(x: 0, y: 0, width: 40, height: 30))
    return paint.makeImage()!
}

#if os(macOS)
private final class Count: @unchecked Sendable { var asked = 0 }

@main struct ScreenshotTests {
    static func main() async throws {
        let files = FileManager.default
        let home = URL(filePath: CommandLine.arguments[1], directoryHint: .isDirectory)
        let room = home.appending(path: "room", directoryHint: .isDirectory)
        guard let png = WindowScreenshot.png(madeUp()) else { fail("a picture becomes a PNG") }
        let sample = home.appending(path: "made-up.png")
        try png.write(to: sample)
        func tool(_ script: String) throws -> URL {
            let url = home.appending(path: UUID().uuidString)
            try "#!/bin/sh\necho \"$@\" >> '\(home.path)/calls'\nfor last; do :; done\n\(script)\n".write(to: url, atomically: true, encoding: .utf8)
            try files.setAttributes([.posixPermissions: 0o755], ofItemAtPath: url.path)
            return url
        }
        func calls() -> String { (try? String(contentsOf: home.appending(path: "calls"), encoding: .utf8)) ?? "" }
        func left() -> [String] { (try? files.contentsOfDirectory(atPath: room.path)) ?? [] }
        let count = Count()
        func shot(_ tool: URL, allowed: Bool = true) -> AreaScreenshot {
            AreaScreenshot(tool: tool, allowed: { allowed }, ask: { count.asked += 1 }, room: room)
        }

        let takes = try tool("stat -f %Lp \"$(dirname \"$last\")\" > '\(home.path)/mode'; cp '\(sample.path)' \"$last\"")
        let without = await shot(takes, allowed: false).take()
        check(without == .notAllowed && count.asked == 1, "without the right macOS is asked, once for a press")
        check(calls().isEmpty, "without the right nothing is taken")

        let taken = await shot(takes).take()
        check(taken == .taken(png, .png), "the picture comes back as it was taken")
        check(count.asked == 1, "with the right nobody is asked")
        check(calls().hasPrefix("-i -t png "), "the person chooses the area")
        let mode = try String(contentsOf: home.appending(path: "mode"), encoding: .utf8)
        check(mode == "700\n", "only this user reads it")
        check(left().isEmpty, "nothing of it stays on the disk")
        check(taken.page["type"] == "image/png" && taken.page["picture"] == png.base64EncodedString(), "the page gets it")

        let escape = await shot(try tool("exit 1")).take()
        check(escape == .givenUp && left().isEmpty, "Escape gives up")
        let empty = await shot(try tool(": > \"$last\"; exit 1")).take()
        check(empty == .failed && left().isEmpty, "an empty file is no picture, and goes too")
        let missing = await shot(home.appending(path: "no-such-tool")).take()
        check(missing == .failed && left().isEmpty, "no tool is said")

        try files.createDirectory(at: room.appending(path: "crash"), withIntermediateDirectories: true)
        AreaScreenshot.clear(room)
        check(!files.fileExists(atPath: room.path), "the next start clears what a crash left")
        print("PASS: a screenshot goes to the page and nowhere else")
    }
}
#else
@main struct ScreenshotTests {
    static func main() async {
        check(ChosenScreenshot.choice.filter == .screenshots, "only screenshots are offered")
        check(ChosenScreenshot.choice.selectionLimit == 1, "one tap takes one")
        let data = NSMutableData()
        let target = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(target, madeUp(), nil)
        CGImageDestinationFinalize(target)
        let png = data as Data
        let provider = NSItemProvider()
        provider.registerDataRepresentation(for: .png, visibility: .all) { done in
            done(png, nil)
            return nil
        }
        let taken = await ChosenScreenshot.read(provider)
        check(taken == .taken(png, .png), "the chosen one comes back")
        let words = await ChosenScreenshot.read(NSItemProvider(object: "words" as NSString))
        check(words == .failed, "what is no picture is refused")
        print("PASS: a phone hands over the screenshot that was tapped")
    }
}
#endif
