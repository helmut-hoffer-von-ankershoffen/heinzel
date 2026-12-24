#if os(macOS)
import AppKit
import Foundation

/// What of this app is in use, in the word hz's log explains (`AppWord` in `_desktop_behind.py`).
enum AppUse: String {
    case free, unknown, typing, sound, text, draft, dialog, desktop, seen, call, meeting, download
    /// The other computer's page doesn't say what is in use there: an older hz, or it is signed out or hangs.
    case silent
    /// The other computer could not be opened again now, so the window would not come back to it.
    case away

    /// What a page answered. It can only name what is in use on itself; any other answer is no reason to restart.
    static func page(_ said: String?) -> Self {
        guard let said else { return .silent }
        let use = Self(rawValue: said) ?? .unknown
        return [.free, .typing, .sound, .text, .draft, .dialog].contains(use) ? use : .unknown
    }
}

/// How the app finds out what of it is in use. Each is asked only when those before it hold nothing.
@MainActor struct AppUseQuestions {
    /// What the app sees at once: its windows, a sheet, a call, a countdown, a download, a prompt nobody sent yet.
    var own: () -> AppUse?
    /// Whether someone types in the app, or something is left in a text or in its built-in browser.
    var surfaces: () async -> Bool
    /// What the page in the window says; nil when there is none.
    var page: () async -> AppUse?
    /// Whether that page opens again after a restart, with nobody there to sign in.
    var returns: () async -> Bool

    func answer() async -> AppUse {
        if let use = own() { return use }
        if await surfaces() { return .desktop }
        if let page = await page() {
            guard page == .free else { return page }
            guard await returns() else { return .away }
        }
        return own() ?? .free  // the others took a moment
    }
}

/// What this Mac's hz says about this app.
struct AppUpdate: Equatable {
    /// hz here is newer than this app.
    let behind: Bool
    /// The app may restart now for all hz knows; whether somebody sees or uses it, only the app knows.
    let mayRestart: Bool
}

/// Restarts this app for its update while no page can ask for that: its window shows another computer, or none.
///
/// The page of this Mac's own workspace asks its hz every few seconds and counts down in front of the person. Another
/// computer's page must not decide about this Mac, so then the app asks this Mac's hz itself, seldom, and restarts only
/// while nobody sees it and nothing in it is in use.
@MainActor final class AppFollower {
    /// Between two questions to hz.
    var interval: TimeInterval = 5 * 60
    /// From the app's start, and from the end of the Mac's sleep, to the first question: hz may be starting too.
    var first: TimeInterval = 2 * 60
    /// At least between two questions, however often a window is hidden.
    var least: TimeInterval = 2 * 60
    /// How long everything has to stay unseen and unused before the restart; whoever comes back meanwhile keeps the app.
    var settles: TimeInterval = 30
    /// After a restart that hz refused, or accepted and then did not do.
    var retry: TimeInterval = 10 * 60

    /// Whether the app has to ask: hz installed it, and no page of this Mac's own workspace does.
    var asks: () -> Bool = { false }
    /// What hz says, told what held the app at the last look; nil when it can't be reached or is too old to say.
    var update: (AppUse?) async -> AppUpdate? = { _ in nil }
    var use: () async -> AppUse = { .unknown }
    var seen: () -> Bool = { AppFollower.windowSeen() }
    /// Asks hz to replace the app and open it again; false when it refused.
    var restart: () async -> Bool = { false }
    /// Notes where the window is while the app closes for a restart it asked for.
    var leave: () -> Void = {}
    var wait: (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    var clock: () -> Date = { .now }

    private var turn: Task<Void, Never>?
    private var running = false
    private var asleep = false
    private var wasSeen = true
    /// Counts the times a window came into view.
    private var appearances = 0
    private var askedAt: Date?
    private var restartedAt: Date?
    private var word: AppUse?
    /// hz closes the app within this time after it accepted; a later end of the app has another reason.
    private var restarting: Bool {
        restartedAt.map { (0..<retry).contains(clock().timeIntervalSince($0)) } ?? false
    }

    func start() {
        guard !running else { return }
        running = true
        wasSeen = seen()
        for name in [NSWindow.didChangeOcclusionStateNotification, NSWindow.willCloseNotification,
                     NSWindow.didMiniaturizeNotification, NSWindow.didDeminiaturizeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.windowsChanged() }  // a closing window is still there in this moment
            }
        }
        NotificationCenter.default.addObserver(forName: NSApplication.willTerminateNotification, object: nil,
                                               queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.closing() }
        }
        follow(after: first)
    }

    func closing() {
        if restarting { leave() }
    }

    func setSleeping(_ sleeping: Bool) {
        guard running, sleeping != asleep else { return }
        asleep = sleeping
        turn?.cancel()
        if !asleep { follow(after: first) }
    }

    /// A window was shown, hidden or closed: once nobody sees one any more, hz is asked at once.
    func windowsChanged() {
        let now = seen()
        guard running, now != wasSeen else { return }
        wasSeen = now
        if now {
            appearances += 1
        } else if !asleep, !restarting {
            let since = askedAt.map { clock().timeIntervalSince($0) } ?? least
            follow(after: since < 0 ? least : max(0, least - since))
        }
    }

    private func follow(after delay: TimeInterval) {
        turn?.cancel()
        turn = Task {
            var delay = delay
            while !Task.isCancelled {
                do { try await wait(.seconds(delay)) } catch { return }
                guard !Task.isCancelled else { return }
                delay = await look()
            }
        }
    }

    /// One question to hz, and the restart if it is due; the time until the next one.
    private func look() async -> TimeInterval {
        guard asks() else {
            word = nil
            return interval
        }
        askedAt = clock()
        guard let hz = await update(word), hz.behind, !Task.isCancelled else {
            word = nil
            return interval
        }
        word = await use()
        guard hz.mayRestart, word == .free, !Task.isCancelled else { return interval }
        let before = appearances
        do { try await wait(.seconds(settles)) } catch { return interval }
        guard !Task.isCancelled, asks() else { return interval }
        word = await use()
        guard word == .free, appearances == before, !seen(), !Task.isCancelled else { return interval }
        restartedAt = clock()
        if !(await restart()) { restartedAt = nil }
        return retry
    }

    /// Whether any window of the app is in view: not covered, minimised, on another Space or behind a locked screen.
    /// The menu bar item is a window too, and always there.
    static func windowSeen() -> Bool {
        (NSApp?.windows ?? []).contains {
            $0.isVisible && $0.occlusionState.contains(.visible) && !$0.className.contains("StatusBarWindow")
        }
    }
}

/// Where the window was when the app restarted itself: the address alone, never a key. It counts once, and for an hour.
struct WorkspaceReturn: Codable, Equatable {
    static let key = "workspaceReturn"
    static let life: TimeInterval = 60 * 60

    /// The other computer's workspace in the window; nil when there was none.
    let address: String?
    /// The window was closed: with the menu bar item there, it stays closed.
    let closed: Bool
    let at: Date

    /// The note this start of the app was opened with.
    @MainActor static let atLaunch = take()

    func keep(in defaults: UserDefaults = .standard) {
        defaults.set(try? JSONEncoder().encode(self), forKey: Self.key)
    }

    static func take(from defaults: UserDefaults = .standard, now: Date = .now) -> Self? {
        guard let data = defaults.data(forKey: key) else { return nil }
        defaults.removeObject(forKey: key)
        guard let note = try? JSONDecoder().decode(Self.self, from: data),
              (0..<life).contains(now.timeIntervalSince(note.at)) else { return nil }
        return note
    }
}
#endif
