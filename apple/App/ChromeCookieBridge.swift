#if os(macOS)
import AppKit
import Foundation
import Security
import WebKit

/// The Mac app as the taker of Core's browser bridge for the person's Chrome cookie import (bead ei58y, ADR 0173).
///
/// The app hands `hz ui attach` a bridge token of its own; Core registers it only while the flag `app_cookie_import`
/// is on in the person's own settings, so without the flag this connects to nothing and the Electron desktop keeps
/// the bridge. Connected, it serves `ChromeCookieTaker` and nothing else: the consent is this app's own alert, the
/// Keychain question names this app, and the cookies go into the built-in browser's website store only.
@MainActor
final class ChromeCookieBridge {
    nonisolated static let path = "api/browser-bridge"
    nonisolated static let hello = "hz-browser-bridge"
    nonisolated static let version = 1
    nonisolated static let chrome = "Library/Application Support/Google/Chrome"

    /// This launch's bridge token: 32 random bytes, in no file, URL or page; `hz ui attach` reads it from stdin.
    let token: String
    private let store: @MainActor @Sendable () -> WKWebsiteDataStore
    /// Made at the first attach that offers the bridge, not at launch: it reads the site list and this app's signature.
    private lazy var taker = Self.makeTaker(store: store)
    private var session: Task<Void, Never>?

    init(store: @escaping @MainActor @Sendable () -> WKWebsiteDataStore) {
        var bytes = [UInt8](repeating: 0, count: 32)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        token = Data(bytes).base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        self.store = store
    }

    private static func makeTaker(store: @escaping @MainActor @Sendable () -> WKWebsiteDataStore) -> ChromeCookieTaker {
        let released = releasedBuild()
        return ChromeCookieTaker(
            rules: ChromeCookieSites.bundled(),
            chrome: FileManager.default.homeDirectoryForCurrentUser.appending(path: chrome),
            effects: .init(
                ask: { dialog, seconds in await Self.ask(dialog, seconds: seconds) },
                password: { try ChromeCookieImport.keychainPassword() },
                write: { _, cookies in await Self.write(cookies, store: store) },
                remove: { removals in await Self.remove(removals, store: store) },
                now: { Date() },
                released: { released },
                wait: { seconds in try? await Task.sleep(for: .seconds(seconds)) },
                loadPending: { Self.loadPending() },
                savePending: { Self.savePending($0) }
            )
        )
    }

    // MARK: an import Core has not acknowledged

    /// Where the names of an unacknowledged import wait across a restart: this person's Application Support, 0600.
    nonisolated static func pendingFile() -> URL? {
        guard let folder = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
            return nil
        }
        return folder.appending(path: Bundle.main.bundleIdentifier ?? "team.heinzel.apple")
            .appending(path: "chrome-cookie-import-pending.json")
    }

    nonisolated static func loadPending() -> [ChromeCookieTaker.Removal] {
        guard let file = pendingFile(), let data = try? Data(contentsOf: file), data.count <= 4 << 20,
              let items = (try? JSONSerialization.jsonObject(with: data)) as? [[String: String]] else { return [] }
        return items.compactMap { item in
            guard let url = item["url"], let name = item["name"], ChromeCookieTaker.host(ofURL: url) != nil else { return nil }
            return ChromeCookieTaker.Removal(url: url, name: name)
        }
    }

    nonisolated static func savePending(_ removals: [ChromeCookieTaker.Removal]) {
        guard let file = pendingFile() else { return }
        let manager = FileManager.default
        guard !removals.isEmpty else {
            try? manager.removeItem(at: file)
            return
        }
        let items = removals.map { ["url": $0.url, "name": $0.name] }
        guard let data = try? JSONSerialization.data(withJSONObject: items) else { return }
        try? manager.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? manager.removeItem(at: file)
        manager.createFile(atPath: file.path, contents: data, attributes: [.posixPermissions: 0o600])
    }

    /// Serve the bridge of the service at `origin` until its socket ends; a newer call replaces an older one. When
    /// Core did not register this app's token (the flag is off, or another desktop holds the bridge), the hello is
    /// refused and nothing more happens until the next attach.
    func connect(origin: URL) {
        session?.cancel()
        guard var parts = URLComponents(url: origin.appending(path: Self.path), resolvingAgainstBaseURL: false),
              parts.host == "127.0.0.1", parts.scheme == "http" else { return }
        parts.scheme = "ws"
        guard let url = parts.url else { return }
        var request = URLRequest(url: url)
        request.setValue(Self.origin(of: origin), forHTTPHeaderField: "Origin")
        let token = token, taker = taker
        session = Task.detached {
            await taker.recover()
            await Self.serve(request, token: token, taker: taker)
        }
    }

    func disconnect() {
        session?.cancel()
        session = nil
    }

    static func origin(of url: URL) -> String {
        "\(url.scheme ?? "http")://\(url.host() ?? "127.0.0.1")" + (url.port.map { ":\($0)" } ?? "")
    }

    private nonisolated static func serve(_ request: URLRequest, token: String, taker: ChromeCookieTaker) async {
        let socket = URLSession(configuration: .ephemeral).webSocketTask(with: request)
        socket.maximumMessageSize = 1 << 20
        socket.resume()
        defer { socket.cancel(with: .goingAway, reason: nil) }
        let greeting: [String: Any] = ["hello": hello, "version": version, "token": token]
        guard let first = try? JSONSerialization.data(withJSONObject: greeting),
              (try? await socket.send(.string(String(decoding: first, as: UTF8.self)))) != nil,
              case let .string(ready)? = try? await socket.receive(),
              let answer = (try? JSONSerialization.jsonObject(with: Data(ready.utf8))) as? [String: Any],
              answer["ready"] as? Bool == true, answer["version"] as? Int == version else { return }
        await withTaskGroup(of: Void.self) { commands in
            // Each command answers on its own, so a probe is not held up by an open dialog.
            while !Task.isCancelled, case let .string(text)? = try? await socket.receive() {
                let frame = Data(text.utf8)
                commands.addTask {
                    guard let reply = await taker.answer(frame: frame) else { return }
                    do {
                        try await socket.send(.string(String(decoding: reply, as: UTF8.self)))
                    } catch {
                        // Core never saw this answer, so it has no undo record: take an import out again.
                        let id = ((try? JSONSerialization.jsonObject(with: reply)) as? [String: Any])?["id"] as? String
                        if let id { await taker.undelivered(id: id) }
                    }
                }
            }
            commands.cancelAll()
        }
    }

    // MARK: the dialog

    /// The person's answer in this app's own alert, in front; Cancel is the default, and an alert nobody answered
    /// within `seconds` closes as a Cancel.
    static func ask(_ dialog: ChromeCookieTaker.Dialog, seconds: Int) -> Bool {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.window.title = dialog.title
        alert.messageText = dialog.message
        alert.informativeText = dialog.detail
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: dialog.confirm)
        let timer = Timer(timeInterval: TimeInterval(seconds), repeats: false) { _ in
            MainActor.assumeIsolated { NSApp.abortModal() }
        }
        RunLoop.main.add(timer, forMode: .modalPanel)
        defer { timer.invalidate() }
        NSApp.activate(ignoringOtherApps: true)
        return alert.runModal() == .alertSecondButtonReturn
    }

    // MARK: the browser's cookie store

    /// Put one site's cookies into the store; the indexes of those that are not there afterwards.
    static func write(
        _ cookies: [ChromeCookieImport.Cookie], store: @MainActor () -> WKWebsiteDataStore
    ) async -> Set<Int> {
        let jar = store().httpCookieStore
        for item in cookies {
            if let made = item.httpCookie { await jar.setCookie(made) }
        }
        let stored = await jar.allCookies()
        return Set(cookies.indices.filter { index in
            let item = cookies[index]
            return !stored.contains { ChromeCookieImport.same($0, host: item.host, name: item.name, path: item.path) }
        })
    }

    /// Take the named cookies out of the store; how many of the names had one.
    static func remove(
        _ removals: [ChromeCookieTaker.Removal], store: @MainActor () -> WKWebsiteDataStore
    ) async -> Int {
        let jar = store().httpCookieStore
        let stored = await jar.allCookies()
        var removed = 0
        for removal in removals {
            guard let host = ChromeCookieTaker.host(ofURL: removal.url) else { continue }
            let path = ChromeCookieTaker.path(ofURL: removal.url)
            let found = stored.filter { ChromeCookieImport.same($0, host: host, name: removal.name, path: path) }
            for item in found { await jar.deleteCookie(item) }
            if !found.isEmpty { removed += 1 }
        }
        return removed
    }

    // MARK: this build

    /// Whether the running app is the released one: its signature valid, Developer ID, hardened runtime and no
    /// entitlement that lets other code in (`ChromeCookieTaker.released`). Read once, from the running code itself.
    nonisolated static func releasedBuild() -> Bool {
        var running: SecCode?
        guard SecCodeCopySelf([], &running) == errSecSuccess, let running else { return false }
        var requirement: SecRequirement?
        guard SecRequirementCreateWithString(AppSigningFacts.developerIDRequirement as CFString, [], &requirement) == errSecSuccess,
              let requirement, SecCodeCheckValidity(running, [], requirement) == errSecSuccess else { return false }
        var onDisk: SecStaticCode?
        var information: CFDictionary?
        guard SecCodeCopyStaticCode(running, [], &onDisk) == errSecSuccess, let onDisk,
              SecCodeCopySigningInformation(onDisk, SecCSFlags(rawValue: kSecCSSigningInformation), &information) == errSecSuccess,
              let facts = information as? [String: Any] else { return false }
        let flags = facts[kSecCodeInfoFlags as String] as? UInt32 ?? 0
        return ChromeCookieTaker.released(
            developerID: true, hardenedRuntime: flags & 0x10000 != 0,  // kSecCodeSignatureRuntime
            entitlements: facts[kSecCodeInfoEntitlementsDict as String] as? [String: Any] ?? [:]
        )
    }
}
#endif
