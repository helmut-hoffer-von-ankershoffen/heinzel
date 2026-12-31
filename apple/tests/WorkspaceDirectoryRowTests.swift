import AppKit
import SwiftUI

private let ink = Color(red: 0.149, green: 0.231, blue: 0.196)

@main struct WorkspaceDirectoryRowTests {
    @MainActor static func ignoreOpen() {
        // These rows are only drawn and inspected: nothing is ever opened.
    }

    @MainActor static func ignoreAction(_: WorkspaceDirectoryRow.Action) {
        // These rows are only drawn and inspected: no action is ever performed.
    }

    @MainActor static func raster(_ view: some View, scale: CGFloat = 2) -> (rgba: [UInt8], width: Int, height: Int) {
        let renderer = ImageRenderer(content: view)
        renderer.scale = scale
        let image = renderer.cgImage!
        let stride = image.width * 4
        var rgba = [UInt8](repeating: 255, count: stride * image.height)
        rgba.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: image.width, height: image.height, bitsPerComponent: 8,
                                    bytesPerRow: stride, space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        }
        return (rgba, image.width, image.height)
    }

    @MainActor static func pixels(name: String, version: String, width: Int, active: Bool, manual: Bool,
                                  state: WorkspaceRowState? = nil) -> [UInt8] {
        let row = WorkspaceDirectoryRow(name: name, state: state ?? (active ? .connected : .online), version: version,
                                        removable: manual, busy: false, open: ignoreOpen, perform: ignoreAction)
        var offered: WorkspaceDirectoryRow.Action? = manual ? .remove : nil
        if active { offered = .disconnect }
        precondition(row.action == offered || state != nil)
        let view = row.frame(width: CGFloat(width), height: 100)
            .foregroundStyle(.black).background(.white).environment(\.colorScheme, .light)
        return raster(view).rgba
    }

    /// Changing one monospaced digit isolates the rendered version from the name, status and action.
    @MainActor static func versionX(name: String, width: Int, active: Bool = false, manual: Bool = false) -> Int {
        let first = pixels(name: name, version: "0.9.58", width: width, active: active, manual: manual)
        let second = pixels(name: name, version: "0.9.51", width: width, active: active, manual: manual)
        let pixelWidth = width * 2
        for x in 0..<pixelWidth {
            for offset in stride(from: x * 4, to: first.count, by: pixelWidth * 4) {
                // In this light fixture the caption ink is 128 on white (255). Look for a
                // glyph stroke; independently rasterized unchanged edges can round a level apart.
                if abs(Int(first[offset]) - Int(second[offset])) >= 64 { return x }
            }
        }
        preconditionFailure("Changing the version must change a visible digit stroke")
    }

    /// The approved picture: every state's mark, words and the one action beside it.
    static let expected: [(WorkspaceRowState, symbol: String, text: String, tone: WorkspaceRowState.Tone,
                           removable: WorkspaceDirectoryRow.Action?, fixed: WorkspaceDirectoryRow.Action?)] = [
        (.connected, "checkmark.circle.fill", "Connected", .ok, .disconnect, .disconnect),
        (.reconnecting, "arrow.triangle.2.circlepath", "Reconnecting…", .warn, .pause, .pause),
        (.paused, "pause.circle", "Paused", .muted, .resume, .resume),
        (.waitingForNetwork, "wifi.slash", "Waiting for network", .muted, .pause, .pause),
        (.checking, "circle.dotted", "Checking…", .muted, .remove, nil),
        (.online, "circle.fill", "Online", .ok, .remove, nil),
        (.onlineSignIn, "person.crop.circle.badge.exclamationmark", "Online · Sign in", .warn, .remove, nil),
        (.notReachable, "circle", "Not reachable", .muted, .remove, nil),
        (.serviceUnavailable, "exclamationmark.circle", "Service unavailable", .warn, .remove, nil),
        (.accessDenied, "exclamationmark.triangle.fill", "Access denied", .bad, .remove, nil),
        (.checkAddress, "exclamationmark.triangle.fill", "Check address", .bad, .remove, nil),
        (.certificateProblem, "exclamationmark.triangle.fill", "Certificate problem", .bad, .remove, nil),
        (.noNetwork, "wifi.slash", "No network", .muted, .remove, nil),
        (.tailscaleOff, "network.slash", "Waiting for Tailscale", .muted, .remove, nil),
        (.notOnTailnet, "network.slash", "Name not found on your tailnet", .muted, .remove, nil),
        (.asleep, "circle", "Asleep or offline", .muted, .remove, nil),
        (.heinzelNotRunning, "exclamationmark.circle", "Heinzel not running", .warn, .remove, nil),
        (.connecting, "progress.indicator", "Connecting…", .muted, nil, nil),
        (.localNotRunning, "circle", "Not running", .muted, nil, nil),
        (.localRunning, "circle.fill", "Running", .ok, nil, nil),
    ]

    @MainActor static func verifyStates() {
        precondition(Set(expected.map(\.0)) == Set(WorkspaceRowState.allCases), "A state has no expectation")
        for (state, symbol, text, tone, removable, fixed) in expected {
            precondition(state.symbol == symbol, "\(state): \(state.symbol)")
            precondition(state.text == text, "\(state): \(state.text)")
            precondition(state.tone == tone, "\(state): \(state.tone)")
            precondition(state.action(removable: true) == removable, "\(state) removable: \(String(describing: state.action(removable: true)))")
            precondition(state.action(removable: false) == fixed, "\(state) fixed: \(String(describing: state.action(removable: false)))")
            // A checkmark only when verifiably connected; tint and selection only for the workspace you are in.
            precondition((symbol.contains("checkmark")) == (state == .connected))
            precondition(state.isCurrent == [.connected, .reconnecting, .paused, .waitingForNetwork].contains(state))
            let row = WorkspaceDirectoryRow(name: "Wren", state: state, version: "0.9.65", busy: false, open: ignoreOpen, perform: ignoreAction)
            precondition(row.accessibilityValue.hasPrefix((state.isCurrent ? "Selected. " : "") + text + ". "), row.accessibilityValue)
        }
        // Still trying: Disconnect and Remove are in the row's menu.
        precondition(WorkspaceRowState.reconnecting.menuActions(removable: true) == [.disconnect, .remove])
        precondition(WorkspaceRowState.paused.menuActions(removable: true) == [.disconnect, .remove])
        precondition(WorkspaceRowState.paused.menuActions(removable: false) == [.disconnect])
        for state in WorkspaceRowState.allCases where ![.reconnecting, .paused, .waitingForNetwork].contains(state) {
            precondition(state.menuActions(removable: true).isEmpty, "\(state) has a menu")
        }
        // Plain flat glyphs, never emoji; the existing sign-out glyph for Disconnect.
        precondition(WorkspaceDirectoryRow.symbol(.pause) == "pause" && WorkspaceDirectoryRow.symbol(.resume) == "play")
        precondition(WorkspaceDirectoryRow.symbol(.disconnect) == "rectangle.portrait.and.arrow.right")
        precondition(WorkspaceDirectoryRow.symbol(.remove) == "minus.circle")
        precondition(WorkspaceDirectoryRow.label(.disconnect, name: "Wren") == "Disconnect from Wren")
        precondition(WorkspaceDirectoryRow.label(.remove, name: "Wren") == "Remove Wren")
        print("PASS: every row state has its mark, words, colour and at most one action")
    }

    /// The iCloud glyph follows the name on iCloud rows in every state, and VoiceOver hears it.
    @MainActor static func verifyCloudGlyph() {
        for state in [WorkspaceRowState.connected, .reconnecting, .online, .accessDenied] {
            func render(_ cloud: Bool) -> [UInt8] {
                raster(WorkspaceDirectoryRow(name: "Wren", state: state, version: "0.9.65", cloud: cloud, busy: false,
                                             open: ignoreOpen, perform: ignoreAction)
                    .frame(width: 390, height: 80).foregroundStyle(.black).background(.white)
                    .environment(\.colorScheme, .light)).rgba
            }
            precondition(render(true) != render(false), "\(state): the iCloud glyph did not render")
            let row = WorkspaceDirectoryRow(name: "Wren", state: state, version: "0.9.65", cloud: true, busy: false,
                                            open: ignoreOpen, perform: ignoreAction)
            precondition(row.accessibilityValue.contains("Synced with iCloud"))
            let manual = WorkspaceDirectoryRow(name: "Wren", state: state, version: "0.9.65", busy: false,
                                               open: ignoreOpen, perform: ignoreAction)
            precondition(!manual.accessibilityValue.contains("iCloud"))
        }
        print("PASS: iCloud rows show the iCloud glyph after the name in every state; others do not")
    }

    /// The row you are in is tinted; a blocked or other row is not.
    @MainActor static func verifySelectedTint() {
        func corner(_ state: WorkspaceRowState) -> [UInt8] {
            let image = raster(WorkspaceDirectoryRow(name: "Wren", state: state, version: "0.9.65", busy: false,
                                                     open: ignoreOpen, perform: ignoreAction)
                .frame(width: 390, height: 80).background(.white).environment(\.colorScheme, .light))
            // The leading inset at mid-height: inside the row, clear of its mark and words.
            let offset = (image.height / 2 * image.width + 4) * 4
            return Array(image.rgba[offset..<offset + 3])
        }
        for state in WorkspaceRowState.allCases {
            let pixel = corner(state)
            if state.isCurrent {
                precondition(pixel.allSatisfy { (225...248).contains($0) }, "\(state): tint \(pixel)")
            } else {
                precondition(pixel.allSatisfy { $0 >= 253 }, "\(state): untinted \(pixel)")
            }
        }
        print("PASS: only the workspace you are in is tinted")
    }

    /// This Mac's row carries its marker and says so to VoiceOver; no other row does.
    @MainActor static func verifyThisMacMarker() {
        func row(_ thisMac: Bool) -> WorkspaceDirectoryRow {
            WorkspaceDirectoryRow(name: "Studio Mac", state: .connected, version: "0.9.65", cloud: true,
                                  thisMac: thisMac, removable: false, busy: false, open: ignoreOpen, perform: ignoreAction)
        }
        func render(_ thisMac: Bool) -> [UInt8] {
            raster(row(thisMac).frame(width: 390, height: 80).foregroundStyle(.black).background(.white)
                .environment(\.colorScheme, .light)).rgba
        }
        precondition(render(true) != render(false), "The This Mac marker did not render")
        precondition(row(true).accessibilityName == "Studio Mac, this Mac")
        precondition(row(false).accessibilityName == "Studio Mac")
        precondition(row(true).action == .disconnect)
        print("PASS: this Mac's row is marked after the machine name and says so to VoiceOver")
    }

    /// The owner's report: a row said "v0.9.98" while the Mac ran 0.9.99rc7 on Dev. The row names the exact release
    /// with its pre-release suffix and the channel, the installed one when it waits for a restart, and "last seen"
    /// only for a recorded version.
    @MainActor static func verifyReleaseText() {
        func row(_ version: String?, channel: String? = nil, installed: String? = nil,
                 note: String? = nil) -> WorkspaceDirectoryRow {
            WorkspaceDirectoryRow(name: "Studio Mac", state: .online, version: version, versionNote: note,
                                  channel: channel, installed: installed, busy: false, open: ignoreOpen,
                                  perform: ignoreAction)
        }
        let live = row("0.9.99rc7", channel: "dev", installed: "0.9.99rc7")
        precondition(live.versionText == "v0.9.99rc7 · Dev", live.versionText)
        precondition(live.accessibilityValue.hasSuffix("Server version 0.9.99rc7, Dev channel"), live.accessibilityValue)
        let build = row("0.9.100.dev31", channel: "dev", installed: "0.9.100.dev32")
        precondition(build.versionText == "v0.9.100-dev.31 · Dev · v0.9.100-dev.32 installed", build.versionText)
        precondition(row("0.9.100", channel: "beta").versionText == "v0.9.100 · Beta")
        precondition(row("0.9.98", channel: "stable").versionText == "v0.9.98 · Stable")
        precondition(row("0.9.99", channel: "main").versionText == "v0.9.99 · Main")
        let pending = row("0.9.98", channel: "dev", installed: "0.9.99rc7")
        precondition(pending.versionText == "v0.9.98 · Dev · v0.9.99rc7 installed", pending.versionText)
        precondition(pending.accessibilityValue.hasSuffix("Server version 0.9.98, Dev channel, version 0.9.99rc7 installed"))
        let recorded = row("0.9.99rc6", channel: "dev", note: "last seen 1 hour ago")
        precondition(recorded.versionText == "v0.9.99rc6 · Dev · last seen 1 hour ago", recorded.versionText)
        // An older Mac answers no channel: nothing is guessed.
        precondition(row("0.9.98").versionText == "v0.9.98")
        precondition(row("0.9.98", channel: "nightly").versionText == "v0.9.98")
        // An hz up to 0.9.99 on another Mac still says Dev's earlier name.
        precondition(row("0.9.99rc7", channel: "edge").versionText == "v0.9.99rc7 · Dev")
        precondition(row(nil, channel: "dev").versionText == "Version unknown")
        precondition(render(live) != render(row("0.9.99rc7")), "The channel did not render")
        print("PASS: a row names the exact release with its rc suffix, the channel and a pending install")
    }

    @MainActor static func verifyWidgetNotice() {
        func row(_ notice: WorkspaceWidgetRowNotice?) -> WorkspaceDirectoryRow {
            WorkspaceDirectoryRow(name: "Studio", state: .connected, version: "0.9.99rc8",
                                  widgetNotice: notice, busy: false, open: ignoreOpen, perform: ignoreAction)
        }
        let plain = row(nil)
        let retry = row(.retry)
        let update = row(.update)
        precondition(retry.accessibilityName == plain.accessibilityName)
        precondition(retry.accessibilityValue == plain.accessibilityValue + ". Home Screen widgets haven’t connected yet. Retrying automatically.")
        precondition(update.accessibilityValue.contains("Update Heinzel on the computer that runs this workspace"))
        precondition(render(plain) != render(retry), "the row must render the same notice VoiceOver reads")
        precondition(render(retry) != render(update), "an unavailable backend is not an automatic retry")
        print("PASS: the widget notice renders in the row and VoiceOver reads it with the workspace")
    }

    @MainActor static func render(_ row: WorkspaceDirectoryRow) -> [UInt8] {
        raster(row.frame(width: 390, height: 80).foregroundStyle(.black).background(.white)
            .environment(\.colorScheme, .light)).rgba
    }

    /// The one list as the Mac shows it: this Mac first, then every other machine by name.
    @MainActor static func renderList(to path: String) throws {
        func row(_ name: String, _ state: WorkspaceRowState, cloud: Bool, thisMac: Bool = false) -> WorkspaceDirectoryRow {
            WorkspaceDirectoryRow(name: name, state: state, version: "0.9.67", cloud: cloud, localBackend: thisMac,
                                  thisMac: thisMac, removable: !thisMac, busy: false, open: ignoreOpen, perform: ignoreAction)
        }
        let page = VStack(alignment: .leading, spacing: 8) {
            WorkspaceDirectoryHeading { Image(systemName: "plus").frame(width: 44, height: 44) }
            VStack(spacing: 0) {
                row("Studio MacBook Air", .connected, cloud: true, thisMac: true)
                row("Attic Mini", .online, cloud: true)
                row("Lab Server", .notReachable, cloud: false)
            }
            .background(.white).clipShape(RoundedRectangle(cornerRadius: 14))
        }
        .foregroundStyle(ink)
        .padding(14).frame(width: 402)
        .background(Color(red: 0.94, green: 0.96, blue: 0.98))
        .environment(\.colorScheme, .light)
        let renderer = ImageRenderer(content: page)
        renderer.scale = 3
        let bitmap = NSBitmapImageRep(cgImage: renderer.cgImage!)
        try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: path))
        print("RENDERED:", path)
    }

    static func gallery() -> [(String, [(String, WorkspaceRowState, Bool)])] {
        [
            ("The workspace you're in", [("Studio Mac", .connected, true), ("Studio Mac", .reconnecting, true),
                                          ("Studio Mac", .paused, true), ("Studio Mac", .waitingForNetwork, true)]),
            ("Another machine", [WorkspaceRowState.checking, .online, .onlineSignIn, .notReachable, .serviceUnavailable,
                        .accessDenied, .checkAddress, .certificateProblem, .noNetwork, .connecting, .tailscaleOff, .notOnTailnet,
                        .asleep, .heinzelNotRunning].map { ("Attic Mini", $0, true) }),
            ("Added by a link", [("Lab Server", .online, false), ("Lab Server", .notReachable, false), ("Lab Server", .connected, false)]),
            ("This Mac (Mac app only)", [("This Mac", .localNotRunning, false), ("This Mac", .localRunning, false)]),
        ]
    }

    /// Draw every state with the real row view, laid out like the approved picture.
    @MainActor static func render(to path: String) throws {
        let page = VStack(alignment: .leading, spacing: 18) {
            ForEach(Array(gallery().enumerated()), id: \.offset) { _, group in
                VStack(alignment: .leading, spacing: 8) {
                    Text(group.0).font(.subheadline.weight(.semibold))
                    VStack(spacing: 0) {
                        ForEach(Array(group.1.enumerated()), id: \.offset) { _, row in
                            WorkspaceDirectoryRow(name: row.0, state: row.1, version: "0.9.65", cloud: row.2,
                                                  localBackend: row.0 == "This Mac", removable: row.0 != "This Mac",
                                                  busy: false, open: ignoreOpen, perform: ignoreAction)
                        }
                    }
                    .background(.white).clipShape(RoundedRectangle(cornerRadius: 14))
                }
            }
        }
        .foregroundStyle(ink)
        .padding(14).frame(width: 402)
        .background(Color(red: 0.94, green: 0.96, blue: 0.98))
        .environment(\.colorScheme, .light)
        let renderer = ImageRenderer(content: page)
        renderer.scale = 3
        let bitmap = NSBitmapImageRep(cgImage: renderer.cgImage!)
        try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: path))
        print("RENDERED:", path)
    }

    @MainActor static func main() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--render" {
            try render(to: CommandLine.arguments[2])
            return
        }
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--render-list" {
            try renderList(to: CommandLine.arguments[2])
            return
        }
        verifyStates()
        verifyThisMacMarker()
        verifyReleaseText()
        verifyWidgetNotice()
        verifyCloudGlyph()
        verifySelectedTint()
        var ivyPositions: [Int] = []
        var alderPositions: [Int] = []
        for width in [320, 390, 420] {
            let position = versionX(name: "Ivy", width: width)
            let longer = versionX(name: "Alder Studio", width: width)
            precondition(longer > position + 20, "Width \(width): Ivy at \(position) px, Alder Studio at \(longer) px")
            for (active, manual) in [(true, true), (true, false), (false, true)] {
                for (name, expected) in [("Ivy", position), ("Alder Studio", longer)] {
                    let actual = versionX(name: name, width: width, active: active, manual: manual)
                    precondition(actual == expected, "\(name), width \(width), active \(active), manual \(manual): \(actual) px vs \(expected) px")
                }
            }
            ivyPositions.append(position)
            alderPositions.append(longer)
            print("PASS: width", width, "places the version beside its workspace name (Ivy \(position) px, Alder Studio \(longer) px)")
        }
        precondition(Set(ivyPositions).count == 1 && Set(alderPositions).count == 1,
                     "Changing the row width moved a version: Ivy \(ivyPositions), Alder Studio \(alderPositions)")
        // The extra 44pt taken by a real action eventually wraps the version after a long name.
        // A row without an action must be able to use that space.
        let usesReleasedSpace = (7...23).contains { length in
            let name = String(repeating: "W", count: length)
            return versionX(name: name, width: 320) > versionX(name: name, width: 320, manual: true) + 60
        }
        precondition(usesReleasedSpace, "An unused row action must release horizontal space")
        print("PASS: rows without an action use the available width")
    }
}
