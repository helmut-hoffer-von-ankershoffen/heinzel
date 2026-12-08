import Foundation
import os

// Whether the menu bar window's page column shows anything (owner report of 2026-12-08: the whole right side of the
// window stayed blank, calendar and widgets alike, with no placeholder and no notice). The page can say "ready" and
// still draw nothing, and a dead web content process leaves the column blank while the window believes it is ready.
// This file decides from what the page measures; MenuBarSectionsPage asks it on every open, finish and termination.
// Pure and Foundation-only, so a plain swiftc test runs it.

/// What the page measures of itself, read by the app when the window opens and after every load.
struct MenuBarPageProbe: Equatable, Sendable {
    /// `document.body.scrollHeight`, in CSS pixels.
    var contentHeight: Double
    /// The rendered sections: meeting cards, the calendar and the plugins' widgets.
    var sections: Int
    /// `window.scrollY`; the column is opened at its top.
    var scrollY: Double

    /// The script that measures; its answer is `[contentHeight, sections, scrollY]`.
    static let script = """
        (() => {
          const main = document.querySelector('main');
          const sections = main ? main.querySelectorAll('section, [data-variant]').length : 0;
          return [document.body ? document.body.scrollHeight : 0, sections, window.scrollY || 0];
        })()
        """

    /// The probe from the script's answer; nil for anything else.
    static func parse(_ value: Any?) -> MenuBarPageProbe? {
        guard let list = value as? [Any], list.count == 3,
              let height = (list[0] as? NSNumber)?.doubleValue, let sections = (list[1] as? NSNumber)?.intValue,
              let scroll = (list[2] as? NSNumber)?.doubleValue, height.isFinite, scroll.isFinite else { return nil }
        return MenuBarPageProbe(contentHeight: height, sections: sections, scrollY: scroll)
    }

    /// Whether something is drawn: some height and at least one section.
    var drawsSomething: Bool { contentHeight >= 1 && sections > 0 }
}

/// What the column does next.
enum MenuBarPageVerdict: Equatable, Sendable {
    /// The page draws: show it.
    case fine
    /// Load the page again (once per blank spell).
    case reload
    /// Stop trying and say why, with a way to try again.
    case unavailable(String)
}

/// The rule: a blank page is loaded again once, then the column says why instead of staying empty.
struct MenuBarPageHealth: Equatable, Sendable {
    static let maxReloads = 1
    static let blankReason = "The calendar and widgets did not draw."
    static let silentReason = "The calendar and widgets did not answer."
    static let stoppedReason = "The calendar and widgets stopped."

    private(set) var reloads = 0

    /// A probe after the page said ready, or nil when the page did not answer the probe.
    mutating func judge(_ probe: MenuBarPageProbe?) -> MenuBarPageVerdict {
        if let probe, probe.drawsSomething {
            reloads = 0
            return .fine
        }
        return retry(probe == nil ? Self.silentReason : Self.blankReason)
    }

    /// The web content process ended (memory pressure, a crash): its view is blank from now on.
    mutating func terminated() -> MenuBarPageVerdict { retry(Self.stoppedReason) }

    /// Whether a window open keeps the loaded page instead of loading it again: only the same page, ready, still in a
    /// window, that a probe saw draw, and younger than an hour. A web view without a window or with nothing drawn is
    /// loaded again (owner report of 2026-12-08: a reopened window kept a page that drew nothing).
    static func keepsPage(sameKey: Bool, ready: Bool, hosted: Bool, drawnHeight: Double, age: TimeInterval) -> Bool {
        sameKey && ready && hosted && drawnHeight > 0 && age < 3600
    }

    /// A new page (another workspace, mode or section choice) or the person's "Try again" starts afresh.
    mutating func reset() { reloads = 0 }

    private mutating func retry(_ reason: String) -> MenuBarPageVerdict {
        guard reloads < Self.maxReloads else { return .unavailable(reason) }
        reloads += 1
        return .reload
    }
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
