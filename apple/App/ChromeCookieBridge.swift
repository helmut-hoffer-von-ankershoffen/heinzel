#if os(macOS)
import AppKit
import Foundation
import Security
import WebKit

/// The Mac app as the taker of Core's browser bridge for the person's Chrome cookie import (bead ei58y, ADR 0173).
///
/// The app hands `hz ui attach` a bridge token of its own; Core keeps it in a slot of its own, so the desktop app keeps
/// the browser agents open tabs in. Connected, it serves `ChromeCookieTaker` and nothing else: the consent is this app's
/// own alert, the Keychain question names this app, and the cookies go into the built-in browser's website store only.
@MainActor
final class ChromeCookieBridge {
    nonisolated static let path = "api/browser-bridge"
    nonisolated static let hello = "hz-browser-bridge"
    nonisolated static let version = 1
    /// How often in a row, and how many seconds apart, a socket that is refused or finds no service is tried again: a
    /// restart of the service takes less than that.
    nonisolated static let attempts = 12
    nonisolated static let pause = 5.0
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
                loadPending: { ChromeCookiePending.load() },
                savePending: { ChromeCookiePending.save($0) }
            )
        )
    }

    // MARK: an import Core has not acknowledged

    /// At launch, before any attach: take out what an import wrote that nobody acknowledged before the app ended.
    func recoverAtLaunch() {
        guard !ChromeCookiePending.load().isEmpty else { return }  // the usual start makes no taker and reads one missing file
        let taker = taker
        Task.detached { await taker.recover() }
    }

    /// Serve the bridge of the service at `origin`; a newer call replaces an older one. When its socket ends it is
    /// opened again, since a service that restarts itself hands this app's token on. One that does not know the token
    /// refuses the hello, and the next attach registers it.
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
            var refused = 0
            while !Task.isCancelled, refused < Self.attempts {
                refused = await Self.serve(request, token: token, taker: taker) ? 0 : refused + 1
                try? await Task.sleep(for: .seconds(Self.pause))
            }
        }
    }

    func disconnect() {
        session?.cancel()
        session = nil
    }

    static func origin(of url: URL) -> String {
        "\(url.scheme ?? "http")://\(url.host() ?? "127.0.0.1")" + (url.port.map { ":\($0)" } ?? "")
    }

    /// Serve one socket until it ends; whether Core took this app's token.
    private nonisolated static func serve(_ request: URLRequest, token: String, taker: ChromeCookieTaker) async -> Bool {
        let socket = URLSession(configuration: .ephemeral).webSocketTask(with: request)
        socket.maximumMessageSize = 1 << 20
        socket.resume()
        defer { socket.cancel(with: .goingAway, reason: nil) }
        let greeting: [String: Any] = ["hello": hello, "version": version, "token": token]
        guard let first = try? JSONSerialization.data(withJSONObject: greeting),
              (try? await socket.send(.string(String(decoding: first, as: UTF8.self)))) != nil,
              case let .string(ready)? = try? await socket.receive(),
              let answer = (try? JSONSerialization.jsonObject(with: Data(ready.utf8))) as? [String: Any],
              answer["ready"] as? Bool == true, answer["version"] as? Int == version else { return false }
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
        return true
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

    /// Whether the running app is the released one: its signature valid, Heinzel's Developer ID, hardened runtime and no
    /// entitlement that lets other code in (`ChromeCookieTaker.released`). Read once, from the running code itself.
    nonisolated static func releasedBuild() -> Bool {
        var running: SecCode?
        guard SecCodeCopySelf([], &running) == errSecSuccess, let running else { return false }
        var requirement: SecRequirement?
        guard SecRequirementCreateWithString(AppSigningFacts.releasedRequirement as CFString, [], &requirement) == errSecSuccess,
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
