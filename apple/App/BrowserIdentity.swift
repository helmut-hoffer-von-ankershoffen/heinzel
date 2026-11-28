import Foundation

/// What websites in the browser pane see on the Mac: the desktop Chrome of the Chromium the Electron app ships, so
/// sites that only admit Chrome (music.youtube.com) load. `chromeMajor` follows CHROMIUM_VERSION in
/// desktop/src/chrome-identity.js; a desktop test fails when they differ.
enum BrowserIdentity {
    static let chromeMajor = 156

    /// Chrome's reduced macOS User-Agent: frozen platform string, major version only, no WebKit or app token.
    static var macChromeUserAgent: String {
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/\(chromeMajor).0.0.0 Safari/537.36"
    }

    /// The pane's User-Agent on this platform; nil keeps WebKit's own (iOS has no desktop Chrome to match).
    static var guestUserAgent: String? {
        #if os(macOS)
        macChromeUserAgent
        #else
        nil
        #endif
    }
}
