import Foundation

// The menu bar window's page column is never left blank (owner report of 2026-12-08: no calendar and no widget
// column, with every widget switched on): a page that says ready but draws nothing, does not answer, or loses its web
// process is loaded again once, then named with a reason. The reason names its kind (owner report of 2026-12-08 on
// 0.9.77: "The calendar and widgets did not draw" said nothing about why). Run by
// tests/integration/apple_menu_bar_page_health_test.py.

@main
struct MenuBarPageHealthTests {
    static func probe(_ height: Double, _ sections: Int, main: Bool = true, text: Int = 0,
                      failure: String? = nil) -> MenuBarPageProbe {
        MenuBarPageProbe(contentHeight: height, sections: sections, scrollY: 0, main: main, text: text, failure: failure)
    }

    static func main() {
        // Calendar and every widget drawn: the column shows the page and the reload budget stays whole.
        var health = MenuBarPageHealth()
        let drawn = probe(840, 7, text: 400)
        precondition(health.judge(drawn) == .fine, "a drawn page is fine")
        precondition(health.reloads == 0, "a drawn page spends no reload")

        // A page that shows only "Loading" or why a part is empty draws, though it has no section yet (the meetings
        // part alone while the meetings answer is slow).
        precondition(health.judge(probe(120, 0, text: 12)) == .fine, "text without a section draws")
        // A part that failed in its place still draws: the page names it itself.
        precondition(health.judge(probe(200, 2, text: 80, failure: "Calendar could not be shown: TypeError")) == .fine)

        // Each way of drawing nothing has its own kind: reload once, then named with that kind.
        let blanks: [(MenuBarPageProbe, MenuBarPageFailure)] = [
            // The page unmounted after a script error, or another page (offline, old) is shown: no <main>.
            (probe(840, 0, main: false), .notStarted),
            (probe(0, 0, main: false), .notStarted),
            // The page's root is there but shows nothing.
            (probe(840, 0), .empty),
            (probe(0, 5, text: 20), .empty),
        ]
        for (blank, kind) in blanks {
            var health = MenuBarPageHealth()
            precondition(health.judge(blank) == .reload, "a blank page is loaded again: \(blank)")
            precondition(health.judge(blank) == .unavailable(kind), "then named \(kind.code): \(blank)")
            precondition(health.judge(blank) == .unavailable(kind), "and stays named")
            // A drawn page afterwards restores the budget.
            precondition(health.judge(drawn) == .fine && health.reloads == 0, "recovery resets the budget")
            precondition(health.judge(blank) == .reload, "a later blank spell gets its own reload")
        }

        // No answer to the probe.
        health = MenuBarPageHealth()
        precondition(health.judge(nil) == .reload, "a silent page is loaded again")
        precondition(health.judge(nil) == .unavailable(.silent), "then named")
        // "Try again" (reset) gives a fresh reload.
        health.reset()
        precondition(health.judge(nil) == .reload, "Try again starts afresh")

        // The web content process ended.
        health = MenuBarPageHealth()
        precondition(health.terminated() == .reload, "a dead process is loaded again")
        precondition(health.terminated() == .unavailable(.stopped), "then named")

        // A script error the page reported, a load that never finished, a page that never said ready, no network.
        for kind: MenuBarPageFailure in [.crashed("TypeError: null is not an object"), .timedOut, .noReady,
                                         .unreachable("Could not connect to the server.")] {
            var health = MenuBarPageHealth()
            precondition(health.failed(kind) == .reload, "\(kind.code) is loaded again")
            precondition(health.failed(kind) == .unavailable(kind), "then named \(kind.code)")
        }

        // Every kind's text says what happened and ends with its code, so a report names it.
        let all: [MenuBarPageFailure] = [.silent, .stopped, .notStarted, .empty, .crashed("Error: boom"), .noReady,
                                         .timedOut, .unreachable("offline"), .noAddress]
        precondition(Set(all.map(\.code)).count == all.count, "codes are distinct")
        for kind in all { precondition(kind.message.hasSuffix("(\(kind.code))"), kind.message) }
        precondition(MenuBarPageFailure.crashed("TypeError: x").message.contains("TypeError: x"), "the error's words")
        precondition(!all.contains { $0.message.hasPrefix("The calendar and widgets did not draw") },
                     "no kind hides behind the old catch-all text")

        // A load replaced by a newer one is not a failure.
        precondition(MenuBarPageHealth.superseded(domain: NSURLErrorDomain, code: NSURLErrorCancelled))
        precondition(MenuBarPageHealth.superseded(domain: "WebKitErrorDomain", code: 102))
        precondition(!MenuBarPageHealth.superseded(domain: NSURLErrorDomain, code: NSURLErrorCannotConnectToHost))

        // The probe's answer, as WebKit hands it over.
        precondition(MenuBarPageProbe.parse([NSNumber(value: 812), NSNumber(value: 4), NSNumber(value: 0),
                                             NSNumber(value: 1), NSNumber(value: 90), ""])
            == probe(812, 4, text: 90), "parse")
        precondition(MenuBarPageProbe.parse([NSNumber(value: 600), NSNumber(value: 0), NSNumber(value: 0),
                                             NSNumber(value: 0), NSNumber(value: 0), "Meetings could not be shown"])
            == probe(600, 0, main: false, failure: "Meetings could not be shown"), "parse a failure")
        precondition(MenuBarPageProbe.parse(nil) == nil && MenuBarPageProbe.parse(["a", 1, 2, 1, 1, ""]) == nil
            && MenuBarPageProbe.parse([NSNumber(value: 812), NSNumber(value: 4), NSNumber(value: 0)]) == nil
            && MenuBarPageProbe.parse([NSNumber(value: Double.nan), NSNumber(value: 1), NSNumber(value: 0),
                                       NSNumber(value: 1), NSNumber(value: 1), ""]) == nil,
            "anything else is no probe")

        // The log never carries the session token in the fragment.
        let url = URL(string: "http://127.0.0.1:8737/?surface=menubar-calendar&layout=sections#token=secret-value")!
        let logged = MenuBarPageLog.address(url)
        precondition(!logged.contains("secret") && !logged.contains("#"), "token logged: \(logged)")
        precondition(logged == "http://127.0.0.1:8737/?surface=menubar-calendar&layout=sections", logged)
        print("menu bar page health: ok")
    }
}
