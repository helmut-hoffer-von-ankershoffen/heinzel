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
    nonisolated static let chrome = "Library/Application Support/Google/Chrome"

    let socket: ChromeCookieSocket
    private let taker: () -> ChromeCookieTaker

    init(store: @escaping @MainActor @Sendable () -> WKWebsiteDataStore) {
        var made: ChromeCookieTaker?
        let taker = {
            if let made { return made }
            let fresh = Self.makeTaker(store: store)
            made = fresh
            return fresh
        }
        self.taker = taker
        socket = ChromeCookieSocket(taker: taker)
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
                held: { coming in await Self.held(coming, store: store) },
                claim: { ChromeCookiePending.claim() },
                now: { Date() },
                released: { released },
                wait: { seconds in try? await Task.sleep(for: .seconds(seconds)) },
                loadPending: { ChromeCookiePending.load() },
                savePending: { ChromeCookiePending.save($0) }
            )
        )
    }

    // MARK: an import Core has not acknowledged

    /// At launch, before any attach: take out what an import wrote that nobody acknowledged before the app ended, and
    /// remove the copies of Chrome's database an older app may have left in the temporary folder.
    func recoverAtLaunch() {
        Task.detached(priority: .utility) { ChromeCookieDatabase.removeOldCopies() }
        guard !ChromeCookiePending.load().isEmpty else { return }  // the usual start makes no taker and reads one missing file
        let taker = taker()
        Task.detached { await taker.recover() }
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

    /// Those of the cookies to come that the store has now, whole, so that they can be put back.
    static func held(
        _ coming: [ChromeCookieImport.Cookie], store: @escaping @MainActor @Sendable () -> WKWebsiteDataStore
    ) async -> ChromeCookieTaker.Held {
        let stored = await store().httpCookieStore.allCookies()
        let found = coming.compactMap { new in
            stored.first { ChromeCookieImport.same($0, host: new.host, name: new.name, path: new.path) }.map { (new: new, old: $0) }
        }
        return .init(names: Set(found.map { .init(url: $0.new.url, name: $0.new.name) })) { @MainActor in
            let jar = store().httpCookieStore
            for old in ChromeCookieTaker.toPutBack(found, now: await jar.allCookies()) { await jar.setCookie(old) }
        }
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
