import Foundation
import os

// Whether the menu bar window's page column shows anything (owner report of 2026-12-08: the whole right side of the
// window stayed blank, calendar and widgets alike, with no placeholder and no notice). The page can say "ready" and
// still draw nothing, and a dead web content process leaves the column blank while the window believes it is ready.
// This file decides from what the page measures; MenuBarSectionsPage asks it on every open, finish and termination.
// Owner report of 2026-12-08 on 0.9.77: the column said only "did not draw". A script error after "ready" had unmounted
// the page; the card now names the kind of failure (`MenuBarPageFailure.code`) and the error itself.
// Pure and Foundation-only, so a plain swiftc test runs it.

/// What the page measures of itself, read by the app when the window opens and after every load.
struct MenuBarPageProbe: Equatable, Sendable {
    /// `document.body.scrollHeight`, in CSS pixels.
    var contentHeight: Double
    /// The rendered sections: meeting cards, the calendar and the plugins' widgets.
    var sections: Int
    /// `window.scrollY`; the column is opened at its top.
    var scrollY: Double
    /// Whether the document has the page's `<main>`: false for any other page (the offline page, an old app's page,
    /// a page whose script never ran or that unmounted after an error).
    var main = true
    /// The length of the text `<main>` shows: a part saying "Loading" or why it is empty draws, even with no section.
    var text = 0
    /// The error a part of the page showed in its place, if any.
    var failure: String?

    /// The script that measures; its answer is `[contentHeight, sections, scrollY, main, text, failure]`.
    static let script = """
        (() => {
          const main = document.querySelector('main');
          const sections = main ? main.querySelectorAll('section, [data-variant]').length : 0;
          const failed = main ? main.querySelector('[data-failed] [role=alert]') : null;
          return [document.body ? document.body.scrollHeight : 0, sections, window.scrollY || 0, main ? 1 : 0,
                  main ? (main.innerText || '').trim().length : 0, failed ? failed.textContent.slice(0, 300) : ''];
        })()
        """

    /// The probe from the script's answer; nil for anything else.
    static func parse(_ value: Any?) -> MenuBarPageProbe? {
        guard let list = value as? [Any], list.count == 6,
              let height = (list[0] as? NSNumber)?.doubleValue, let sections = (list[1] as? NSNumber)?.intValue,
              let scroll = (list[2] as? NSNumber)?.doubleValue, let main = (list[3] as? NSNumber)?.intValue,
              let text = (list[4] as? NSNumber)?.intValue, let failure = list[5] as? String,
              height.isFinite, scroll.isFinite else { return nil }
        return MenuBarPageProbe(contentHeight: height, sections: sections, scrollY: scroll, main: main != 0,
                                text: text, failure: failure.isEmpty ? nil : failure)
    }

    /// Whether something is drawn: some height, the page's own root, and a section or some text in it.
    var drawsSomething: Bool { contentHeight >= 1 && main && (sections > 0 || text > 0) }

    /// Why nothing is drawn; nil when something is.
    var blank: MenuBarPageFailure? {
        if drawsSomething { return nil }
        return main ? .empty : .notStarted
    }
}

/// Why the column shows no page: the kind (a short code the card shows, so a report names it) and the words.
enum MenuBarPageFailure: Equatable, Sendable {
    /// The page did not answer the probe (its web process hangs or is gone).
    case silent
    /// The web content process ended (memory pressure, a crash, sleep).
    case stopped
    /// The document is not the calendar page: no `<main>` (an offline or old page, or a script that never ran).
    case notStarted
    /// The page is there but shows nothing.
    case empty
    /// The page stopped with a script error; the error's own words.
    case crashed(String)
    /// The page loaded but never said it was ready.
    case noReady
    /// The page did not finish loading in time.
    case timedOut
    /// Heinzel could not be reached; the system's words.
    case unreachable(String)
    /// The app has no address for the page: the workspace is not open or not signed in.
    case noAddress

    /// The code shown on the card and logged.
    var code: String {
        switch self {
        case .silent: "no-answer"
        case .stopped: "process-ended"
        case .notStarted: "not-started"
        case .empty: "empty"
        case .crashed: "script-error"
        case .noReady: "no-ready"
        case .timedOut: "timeout"
        case .unreachable: "unreachable"
        case .noAddress: "no-address"
        }
    }

    /// The card's text: what happened, then the code.
    var message: String {
        let text = switch self {
        case .silent: "The calendar and widgets did not answer."
        case .stopped: "The calendar and widgets stopped."
        case .notStarted: "The calendar page did not start: Heinzel showed another page."
        case .empty: "The calendar page drew nothing."
        case .crashed(let error): "The calendar page stopped with an error: \(error)"
        case .noReady: "The calendar page loaded but did not start."
        case .timedOut: "The calendar page did not load in time."
        case .unreachable(let error): "Heinzel could not be reached: \(error)"
        case .noAddress: "Heinzel's workspace is not open or not signed in."
        }
        return "\(text) (\(code))"
    }
}

/// What the column does next.
enum MenuBarPageVerdict: Equatable, Sendable {
    /// The page draws: show it.
    case fine
    /// Load the page again (once per blank spell).
    case reload
    /// Stop trying and say why, with a way to try again.
    case unavailable(MenuBarPageFailure)
}

/// The rule: a page that fails is loaded again once, then the column says why instead of staying empty.
struct MenuBarPageHealth: Equatable, Sendable {
    static let maxReloads = 1
    /// Seconds a load may take before the column says so (longer than the service worker's 15 s page bound).
    static let loadSeconds = 25.0

    private(set) var reloads = 0

    /// A probe after the page said ready, or nil when the page did not answer the probe.
    mutating func judge(_ probe: MenuBarPageProbe?) -> MenuBarPageVerdict {
        guard let probe else { return failed(.silent) }
        guard let blank = probe.blank else {
            reloads = 0
            return .fine
        }
        return failed(blank)
    }

    /// The web content process ended (memory pressure, a crash): its view is blank from now on.
    mutating func terminated() -> MenuBarPageVerdict { failed(.stopped) }

    /// Any other failure: loaded again once, then named.
    mutating func failed(_ failure: MenuBarPageFailure) -> MenuBarPageVerdict {
        guard reloads < Self.maxReloads else { return .unavailable(failure) }
        reloads += 1
        return .reload
    }

    /// Whether a window open keeps the loaded page instead of loading it again: only the same page, ready, still in a
    /// window, that a probe saw draw, and younger than an hour. A web view without a window or with nothing drawn is
    /// loaded again (owner report of 2026-12-08: a reopened window kept a page that drew nothing).
    static func keepsPage(sameKey: Bool, ready: Bool, hosted: Bool, drawnHeight: Double, age: TimeInterval) -> Bool {
        sameKey && ready && hosted && drawnHeight > 0 && age < 3600
    }

    /// Whether a navigation error only says a newer load replaced it (cancelled, or WebKit's "frame load
    /// interrupted"): the newer load decides, so the column is not named unavailable for it.
    static func superseded(domain: String, code: Int) -> Bool {
        (domain == NSURLErrorDomain && code == NSURLErrorCancelled) || (domain == "WebKitErrorDomain" && code == 102)
    }

    /// A new page (another workspace, mode or section choice) or the person's "Try again" starts afresh.
    mutating func reset() { reloads = 0 }
}

/// The page column's diagnostics in the unified log (subsystem `team.heinzel.apple`, category `menubar-page`):
/// phases, the address without its token, load errors and HTTP status, process ends, sizes and the probe.
enum MenuBarPageLog {
    static let logger = Logger(subsystem: "team.heinzel.apple", category: "menubar-page")

    /// The address as logged: never the fragment, which carries the session token.
    static func address(_ url: URL?) -> String {
        guard let url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return "none" }
        parts.fragment = nil
        return parts.string ?? "unreadable"
    }

    static func note(_ text: String) {
        logger.notice("\(text, privacy: .public)")
    }
}
