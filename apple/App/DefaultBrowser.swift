import Foundation
#if os(macOS)
import AppKit
#endif

/// The app the system opens https links with, as the Browser panel's "Open in …" names it (ADR 0140).
/// macOS answers through `NSWorkspace`; iOS has no API that names the default browser, so the panel says
/// "Open in default browser" there.
@MainActor
enum DefaultBrowser {
    nonisolated static let iconSide = 32
    /// A `data:` URL the panel accepts; larger icons are dropped rather than sent.
    nonisolated static let maxIconURL = 8100
    nonisolated static let maxName = 80
    private static let refresh: TimeInterval = 60
    private static var cached: (at: Date, value: [String: String]?)?

    /// `{name, icon}` for the panel's state, asked again at most once a minute; nil where the system does not say.
    static func current(now: Date = Date()) -> [String: String]? {
        if let cached, now.timeIntervalSince(cached.at) < refresh { return cached.value }
        let value = lookup()
        cached = (now, value)
        return value
    }

    /// The display name without its `.app` suffix and control characters, or nil when nothing is left.
    nonisolated static func displayName(_ raw: String) -> String? {
        var name = String(raw.unicodeScalars.filter { !CharacterSet.controlCharacters.contains($0) })
        if name.lowercased().hasSuffix(".app") { name = String(name.dropLast(4)) }
        name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? nil : String(name.prefix(maxName))
    }

    /// The panel's dictionary for a name and optional PNG bytes.
    nonisolated static func entry(name raw: String, png: Data?) -> [String: String]? {
        guard let name = displayName(raw) else { return nil }
        var result = ["name": name]
        if let png, png.starts(with: [0x89, 0x50, 0x4E, 0x47]) {
            let url = "data:image/png;base64," + png.base64EncodedString()
            if url.count <= maxIconURL { result["icon"] = url }
        }
        return result
    }

    private static func lookup() -> [String: String]? {
        #if os(macOS)
        guard let probe = URL(string: "https://example.com/"),
              let app = NSWorkspace.shared.urlForApplication(toOpen: probe) else { return nil }
        let bundle = Bundle(url: app)
        let name = (bundle?.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
            ?? (bundle?.object(forInfoDictionaryKey: "CFBundleName") as? String)
            ?? FileManager.default.displayName(atPath: app.path)
        return entry(name: name, png: smallIcon(NSWorkspace.shared.icon(forFile: app.path)))
        #else
        return nil
        #endif
    }

    #if os(macOS)
    /// The app's icon drawn at 32 pixels as PNG bytes.
    static func smallIcon(_ image: NSImage) -> Data? {
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: iconSide, pixelsHigh: iconSide, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0
        ), let context = NSGraphicsContext(bitmapImageRep: bitmap) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        image.draw(in: NSRect(x: 0, y: 0, width: iconSide, height: iconSide))
        NSGraphicsContext.restoreGraphicsState()
        return bitmap.representation(using: .png, properties: [:])
    }
    #endif
}
