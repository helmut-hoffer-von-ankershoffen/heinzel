import AppKit
import SwiftUI

@main struct WorkspaceInformationListTests {
    static let sha = "0123456789abcdef0123456789abcdef01234567"

    static var sections: [InformationSection] {
        var workspace = InformationSection(title: "Workspace", rows: [
            .plain("Name", "Wren Studio"),
            .plain("Heinzel version", "0.9.57"),
            .technical("Address", "https://wren.tail0.ts.net"),
            .status("Connection", .ok, "Online"),
        ])
        workspace.details = [.plain("Last tick", "28 Nov 2026 at 20:00")]
        workspace.link = ("Release details", URL(string: "https://example.com/releases/v0.9.57")!)
        return [
            InformationSection(title: "Application", rows: [
                .plain("Version", "0.9.59 (40)"),
                .technical("Revision", sha, display: InformationText.revision(sha)),
                .plain("First seen", nil),
            ]),
            InformationSection(title: "Device", rows: [
                .status("Internet", .ok, "Passed", detail: "A public HTTPS site answered"),
                .status("Microphone", .off, "Off", detail: "Off"),
            ]),
            workspace,
        ]
    }

    static func verifyText() {
        precondition(InformationText.revision(sha) == "0123456")
        precondition(InformationText.location("/Users/ivy/Applications/Heinzel.app", home: "/Users/ivy", mobile: false)
                     == "~/Applications/Heinzel.app")
        precondition(InformationText.location("/Applications/Heinzel.app", home: "/Users/ivy", mobile: false)
                     == "/Applications/Heinzel.app")
        precondition(InformationText.location("/private/var/containers/Bundle/Application/ABC-123/Heinzel.app",
                                              home: "/var/mobile", mobile: true) == "ABC-123/Heinzel.app")
        precondition(InformationText.build(in: "Version 27.0 (Build 25A123)") == "25A123")
        let os = InformationText.operatingSystem("macOS", OperatingSystemVersion(majorVersion: 27, minorVersion: 0, patchVersion: 0),
                                                 build: "25A123")
        precondition(os == "macOS 27.0 (25A123)", os)
        let text = InformationText.copyAll(sections)
        precondition(text.hasPrefix("## Application\n"), text)
        precondition(text.contains("Revision: " + sha), "Copy all must carry the full revision")
        precondition(text.contains("First seen: Not available"))
        precondition(text.contains("Internet: Passed - A public HTTPS site answered"))
        precondition(text.contains("Microphone: Off\n"), "A detail that repeats the state is dropped")
        precondition(text.contains("## Workspace\n") && !text.contains("Backend"))
        precondition(text.contains("Last tick: 28 Nov 2026 at 20:00"), "Collapsed details are copied too")
        precondition(text.contains("Release details: https://example.com/releases/v0.9.57"))
        print("PASS: Information text shortens for display and copies every value in full")
    }

    @MainActor static func height(width: CGFloat, size: DynamicTypeSize = .large) -> CGFloat {
        let view = InformationList(sections: sections).frame(width: width).fixedSize(horizontal: false, vertical: true)
            .environment(\.dynamicTypeSize, size)
        let host = NSHostingView(rootView: view)
        return host.fittingSize.height
    }

    /// Render one column with opaque cards and measure, in the middle column of pixels (clear of the header text),
    /// the empty space above the first header and the empty space between the first card and the second header.
    @MainActor static func verifyFirstHeaderSpacing() {
        let width: CGFloat = 375, scale: CGFloat = 2
        let palette = InformationPalette(ink: .black, muted: .black, rule: .black, panel: .black)
        let renderer = ImageRenderer(content: InformationList(sections: sections, palette: palette)
            .frame(width: width).fixedSize(horizontal: false, vertical: true))
        renderer.scale = scale
        guard let image = renderer.cgImage, let data = image.dataProvider?.data,
              let bytes = CFDataGetBytePtr(data) else { preconditionFailure("The list did not render") }
        let stride = image.bytesPerRow, step = image.bitsPerPixel / 8
        let alphaOffset = image.alphaInfo == .premultipliedFirst || image.alphaInfo == .first ? 0 : step - 1
        func ink(_ y: Int, _ x: Int) -> Bool { bytes[y * stride + x * step + alphaOffset] > 0 }
        func rowHasInk(_ y: Int) -> Bool { (0..<image.width).contains { ink(y, $0) } }
        let middle = image.width / 2
        let firstInk = (0..<image.height).first(where: rowHasInk)!
        let cardTop = (0..<image.height).first { ink($0, middle) }!
        let cardEnd = (cardTop..<image.height).first { !ink($0, middle) }!
        let nextHeader = (cardEnd..<image.height).first(where: rowHasInk)!
        let above = CGFloat(firstInk) / scale, between = CGFloat(nextHeader - cardEnd) / scale
        precondition(above > 0 && abs(above - between) <= 1,
                     "The first header has \(above) pt above it, later headers \(between) pt")
        print("PASS: the first section header has the same space above it as every later one")
    }

    @MainActor static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        verifyText()
        verifyFirstHeaderSpacing()
        let narrow = height(width: 375), wide = height(width: 940), large = height(width: 375, size: .accessibility3)
        precondition(narrow > 0 && wide > 0, "The list did not lay out")
        precondition(wide < narrow, "From 700 pt the cards sit in two columns (\(wide) pt vs \(narrow) pt)")
        precondition(large > narrow, "Accessibility sizes stack label above value (\(large) pt vs \(narrow) pt)")
        print("PASS: Information is one column on iPhone, two from 700 pt, stacked at accessibility sizes")
    }
}
