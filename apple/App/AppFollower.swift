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

    /// The page in the window: what the app sees of it by itself comes first, and the page can only add to that.
    @MainActor static func page(lost: Bool, records: Bool, says: () async -> String?) async -> Self {
        if lost { return .away }
        if records { return .call }
        return page(await says())
    }
}

/// What the app knows of itself at once, whatever the page in its window says. Nothing has a default here, so the app
/// has to state each.
struct AppFacts {
    /// A window is in view.
    var seen: Bool
    /// The app starts, or is on its way to a workspace.
    var opening: Bool
    /// A sheet, an alert or another dialog.
    var dialog: Bool
    /// A microphone of this Mac is on, in whatever app.
    var microphone: Bool
    /// The app's own player plays; it also does so with another computer in the window, or none.
    var plays: Bool
    /// A countdown is up, or a meeting starts or ends soon.
    var meeting: Bool
    var downloads: Bool
    /// A text sent here from another app waits for its composer.
    var received: Bool
    /// A prompt that nobody sent yet.
    var unsent: Bool

    var use: AppUse? {
        if seen { return .seen }
        if opening { return .unknown }
        if dialog { return .dialog }
        if microphone { return .call }
        if plays { return .sound }
        if meeting { return .meeting }
        if downloads { return .download }
        return received || unsent ? .draft : nil
    }
}

/// How the app finds out what of it is in use. Each is asked only when those before it hold nothing.
@MainActor struct AppUseQuestions {
    /// What the app knows at once (`AppFacts`).
    var own: () -> AppUse?
    /// Whether someone types in the app, or something is left in a text or in its built-in browser.
    var surfaces: @MainActor () async -> Bool
    /// What the page in the window says; nil when there is none.
    var page: @MainActor () async -> AppUse?
    /// Whether the app still knows that workspace after a restart.
    var known: () -> Bool
    /// Whether its page signs in again then, with nobody there to do it.
    var signsIn: @MainActor () async -> Bool

    func answer() async -> AppUse {
        if let use = own() { return use }
        if await surfaces() { return .desktop }
        if let page = await page() {
            guard page == .free else { return page }
            guard known(), await signsIn() else { return .away }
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
    var update: @MainActor (AppUse?) async -> AppUpdate? = { _ in nil }
    var use: @MainActor () async -> AppUse = { .unknown }
    var seen: () -> Bool = { AppFollower.windowSeen() }
    /// What the app knows of its use at once, without asking a page.
    var own: () -> AppUse? = { .unknown }
    /// Asks hz to replace the app and open it again; false when it refused.
    var restart: @MainActor () async -> Bool = { false }
    /// Notes where the window is while the app closes for a restart it asked for.
    var leave: () -> Void = {}
    var wait: @MainActor (Duration) async throws -> Void = { try await Task.sleep(for: $0) }
    var clock: () -> Date = { .now }
    /// Seconds this Mac was awake: the wait for hz's quit goes on after a sleep.
    var awake: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }

    private var turn: Task<Void, Never>?
    private var running = false
    private var asleep = false
    private var wasSeen = true
    private var askedAt: Date?
    private var restartedAt: TimeInterval?
    private var word: AppUse?
    /// Somebody saw a window after the restart was asked for, and what they left there is in use or not known yet.
    private var visited = false
    private var leftover: Task<Void, Never>?
    private var closes = false
    /// hz closes the app within this time after it accepted; a later end of the app has another reason.
    private var restarting: Bool { restartedAt.map { awake() - $0 < retry } ?? false }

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
        if closes { leave() }
    }

    /// The app is asked to quit. It refuses only its own restart, whose request may be a minute old by now: hz fetches,
    /// unpacks and checks the new app first. Whoever came back meanwhile keeps the app, and hz tries again later. A
    /// person's quit, the Dock's, a logout: each of them ends the app at once.
    func staysOpen(installer: Bool = AppFollower.installerQuits()) -> Bool {
        closes = false
        guard installer, restarting else { return false }
        if own() != nil || visited {
            restartedAt = nil  // hz asks once for each restart
            return true
        }
        closes = true
        return false
    }

    /// Whether hz's installer asks for the quit that is handled now: it does so through osascript (`_QUIT_SCRIPT` in
    /// `_desktop_lifecycle.py`). Cmd-Q sends no event; the Dock, a logout and other apps send their own.
    static func installerQuits() -> Bool {
        guard let event = NSAppleEventManager.shared().currentAppleEvent, event.eventClass == AEEventClass(kCoreEventClass),
              event.eventID == AEEventID(kAEQuitApplication),
              let sender = event.attributeDescriptor(forKeyword: AEKeyword(keySenderPIDAttr)) else { return false }
        return runsScripts(sender.int32Value)
    }

    static func runsScripts(_ process: Int32) -> Bool {
        var path = [UInt8](repeating: 0, count: 4 * Int(MAXPATHLEN))
        let length = proc_pidpath(process, &path, UInt32(path.count))
        return length > 0 && String(decoding: path.prefix(Int(length)), as: UTF8.self) == "/usr/bin/osascript"
    }

    func setSleeping(_ sleeping: Bool) {
        guard running, sleeping != asleep else { return }
        asleep = sleeping
        turn?.cancel()
        if !asleep { follow(after: restarting ? retry : first) }
    }

    /// A window was shown, hidden or closed: once nobody sees one any more, hz is asked at once. A look under way ends
    /// with that, so the time everything has to stay unseen begins anew.
    func windowsChanged() {
        let now = seen()
        guard running, now != wasSeen else { return }
        wasSeen = now
        leftover?.cancel()
        if restarting {
            if now { visited = true } else {
                leftover = Task {
                    let left = await use()
                    if left == .free, !Task.isCancelled { visited = false }
                }
            }
        } else if !now, !asleep {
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
        do { try await wait(.seconds(settles)) } catch { return interval }
        guard !Task.isCancelled, asks() else { return interval }
        word = await use()
        guard word == .free, !seen(), !Task.isCancelled else { return interval }
        (restartedAt, visited) = (awake(), false)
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

    /// `origin` is what the window shows. An app hidden with Cmd-H has a window, though none is `open` to AppKit then.
    static func note(origin: URL?, open: Bool, hidden: Bool, menuBarItem: Bool, at: Date = .now) -> Self {
        Self(address: origin?.scheme == "https" ? origin?.absoluteString : nil,
             closed: !open && !hidden && menuBarItem, at: at)
    }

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

/// How the window goes back to the computer it showed, unless the person was faster.
@MainActor struct WayBack {
    /// Opens the workspace at this address. The link the person clicked meanwhile, by its id, still opens afterwards.
    var open: @MainActor (_ address: String, _ keeping: UUID?) async -> Void
    /// The link that waits to be opened.
    var link: () -> UUID?
    var arrived: () -> Bool
    /// Another value once the window went somewhere else.
    var place: () -> [Int]
    /// Somebody looks at the app by now, or it is on its way already.
    var taken: () -> Bool
    var wait: @MainActor (Duration) async throws -> Void = { try await Task.sleep(for: $0) }

    func go(to address: String) async {
        for delay in [20, 60, 0] {  // that computer may not answer in the first moment
            await open(address, link())
            let before = place()
            guard !arrived(), delay > 0 else { return }
            try? await wait(.seconds(delay))
            guard place() == before, !taken() else { return }
        }
    }
}
#endif
